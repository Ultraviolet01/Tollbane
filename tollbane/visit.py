"""Cancelling on a company's own website, together with the person.

A private browser on this server opens the company's page. The person sees it live and signs in themselves. Plain code
then looks for the way to cancel. It may follow links like "Billing" by itself, but it never presses anything that could
cancel, cost money or change a plan: each of those presses needs its own yes.

Nothing typed is saved or logged, and the browser forgets everything when it closes.
"""
import hashlib
import ipaddress
import queue
import re
import select
import socket
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as TooSlow
from urllib.parse import urlsplit

from .ai import site_name, site_names
from .billing import base
from .services import ServiceError

WIDTH, HEIGHT = 390, 640
IDLE, LONGEST, MOST = 240, 1200, 2                        # seconds without a sign of the person, seconds in all, browsers open at once
STEPS = 5                                                 # links it follows by itself before it gives up

# Where a company may send people to sign in or manage a plan. Any other site is refused, so this is never a free browser.
HELPERS = ("accounts.google.com", "appleid.apple.com", "login.microsoftonline.com", "login.live.com", "github.com", "auth0.com", "okta.com", "clerk.accounts.dev", "workos.com", "stytch.com",
           "stripe.com", "paddle.com", "chargebee.com", "recurly.com", "lemonsqueezy.com")

NEVER = (r"\b(?:pay|buy|upgrade|purchase|pause|freeze|snooze|skip|keep|stay|accept|claim|offer|discount|save \d|free months?|downgrade|switch|change plan|resume|reactivate|renew now|restart|delete|"
         r"don't|do not|undo|never ?mind|not now|go back|how to|help|learn|why|policy|faq|cancell?ed)\b|\d+% off")
THING = r"(?:subscription|plan|membership|trial|renewal|auto-?renew(?:al|ing)?|service|contract|premium|pro)"
CANCEL = (rf"^(?:yes,? |confirm (?:and )?|continue to |proceed to |i (?:still )?want to )?(?:cancel|end|stop|terminate|turn off|disable|unsubscribe from)\b.{{0,30}}\b{THING}\b"
          rf"|^(?:confirm|complete|finish|continue(?: with| to)?) (?:my |the |your )?cancell?(?:ation|ing)?\b|^(?:yes,? cancel|cancel anyway|yes, i'm sure|cancel (?:now|immediately|at (?:the )?(?:period|end).*))$")
LEADS = [r"^(?:manage|view|edit) (?:my |your )?(?:subscriptions?|plan|membership)", r"^(?:my |your )?subscriptions?\b", r"^(?:manage )?billing\b|^plans? (?:&|and) billing", r"^(?:my |your )?(?:membership|plan)$",
         r"^payments?(?: (?:&|and) (?:plans?|subscriptions?|billing))?$", r"^(?:my |your )?(?:account|settings)(?: settings)?$", r"^(?:open )?(?:account |user |profile )?menu$|^(?:my )?profile$"]

LOOK = """() => { const out = []; let n = 0;
  const clean = (t) => (t || '').replace(/[\\u2018\\u2019]/g, "'").replace(/\\s+/g, ' ').trim();
  for (const e of document.querySelectorAll('a,button,[role=button],[role=link],[role=menuitem],[role=tab],input[type=submit],input[type=button]')) {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 4 || r.height < 4 || s.visibility === 'hidden' || s.opacity === '0' || e.disabled || e.getAttribute('aria-disabled') === 'true') continue;
    const label = clean(e.innerText || e.value || e.getAttribute('aria-label') || e.title);
    if (!label || label.length > 80) continue;
    e.setAttribute('data-tollbane', ++n); out.push([n, label]);
  }
  return out; }"""
SIGN_IN = "() => [...document.querySelectorAll('input[type=password],input[type=email],input[autocomplete=username],input[autocomplete=one-time-code]')].some((e) => e.getClientRects().length)"
ENTER = r"^(?:sign|log) ?in\b|^(?:continue|sign in|log in) with \w+"
FOCUS = "() => { let e = document.activeElement; while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement; return e && (e.isContentEditable || ['INPUT', 'TEXTAREA'].includes(e.tagName)) ? (e.type || 'text') : ''; }"


def may_press(label):
    """Could this button cancel the plan, and nothing else?"""
    text = re.sub(r"\s+", " ", label.replace("’", "'")).strip().lower()
    return bool(re.search(CANCEL, text)) and not re.search(NEVER, re.sub(r"\bauto-?renew\w*", "plan", text))


def may_follow(label):
    """How good a link looks for finding the plan: 0 is best, None means leave it alone."""
    text = re.sub(r"\s+", " ", label).strip().lower()
    if re.search(NEVER, text) or re.search(CANCEL, text):
        return None
    return next((n for n, p in enumerate(LEADS) if re.search(p, text)), None)


def place(url):
    """The page without anything private in its address."""
    u = urlsplit(url)
    return f"{u.hostname or ''}{u.path.rstrip('/')}"


def _public(host):
    """The address to connect to, or nothing if it isn't out on the internet."""
    host = host.lower().rstrip(".")
    if host == "sprites.dev" or host.endswith((".sprites.dev", ".sprites.app", ".internal", ".local", ".localhost")) or host == "localhost":
        return ""                                         # our own keys are reachable there, without a password
    try:
        found = [a[4][0] for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
        return found[0] if found and all(ipaddress.ip_address(a).is_global for a in found) else ""
    except (OSError, ValueError):
        return ""


class Gate:
    """Everything the browser asks for goes through here. Only encrypted connections, and only to the public internet."""

    def __init__(self):
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                s, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(s,), daemon=True).start()

    def _one(self, s):
        out = None
        try:
            s.settimeout(10)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 8192:
                more = s.recv(4096)
                if not more:
                    return
                head += more
            asked = re.match(rb"CONNECT ([\w.-]+):443 HTTP/1\.[01]\r\n", head)
            to = _public(asked[1].decode()) if asked else ""
            if not to:
                return s.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            out = socket.create_connection((to, 443), 10)
            s.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            s.settimeout(None)
            while True:
                ready, _, _ = select.select([s, out], [], [], 120)
                if not ready:
                    return
                for a in ready:
                    data = a.recv(65536)
                    if not data:
                        return
                    (out if a is s else s).sendall(data)
        except OSError:
            pass
        finally:
            for x in (s, out):
                if x:
                    x.close()

    def close(self):
        self.sock.close()


class Visit(threading.Thread):
    """One browser, for one person and one subscription. Playwright wants everything on one thread, so requests queue up here."""

    def __init__(self, sub_id, company, start, launch=None, guard=True):
        super().__init__(daemon=True)
        self.sub_id, self.company, self.start_url, self.launch, self.guard = sub_id, company, start, launch or {}, guard
        self.names, self.home = site_names(company), base(urlsplit(start).hostname or "")
        self.todo, self.begun, self.seen = queue.Queue(), time.time(), time.time()
        self.shot, self.mark, self.host, self.note, self.typing, self.over = b"", "", "", "Opening their site…", "", False

    # from other threads -------------------------------------------------------

    def ask(self, step, *args, wait=20):
        if self.over:
            raise ServiceError("That browser is closed. Please open their site again")
        f = Future()
        self.todo.put((f, step, args))
        try:
            return f.result(wait)
        except TooSlow:
            f.cancel()
            raise ServiceError("Their site is slow to answer", sent_maybe=step == "press") from None

    def close(self):
        self.over = True
        self.todo.put(None)

    def allowed(self, url):
        u = urlsplit(url)
        host = (u.hostname or "").lower()
        if url in ("about:blank", "") or not self.guard:
            return True
        return u.scheme == "https" and (base(host) == self.home or site_name(url) in self.names or any(host == h or host.endswith("." + h) for h in HELPERS))

    def theirs(self, url):
        """The company's own page, not somebody who signs people in for it."""
        return not self.guard or base(urlsplit(url).hostname or "") == self.home or site_name(url) in self.names

    # on the browser's own thread ----------------------------------------------

    def run(self):
        from playwright.sync_api import Error, sync_playwright
        gate = Gate() if self.guard else None
        try:
            with sync_playwright() as p:
                net = {"proxy": {"server": f"http://127.0.0.1:{gate.port}", "bypass": "<-loopback>"}} if gate else {}
                b = p.chromium.launch(**{"chromium_sandbox": True, "args": ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic"], **net, **self.launch})
                try:
                    c = b.new_context(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=2, has_touch=True, service_workers="block", accept_downloads=False, permissions=[])
                    c.set_default_timeout(8000)
                    c.route("**/*", self._route)
                    c.on("page", self._page)
                    self.page = c.new_page()
                    self._go(self.start_url, Error)
                    self._loop(Error)
                finally:
                    b.close()
        except Exception as err:                          # a browser that won't start must not take anything else down
            self.note = "Their site couldn’t be opened."
            print(f"browser: {type(err).__name__}")
        finally:
            self.over, self.shot = True, b""
            if gate:
                gate.close()
            while not self.todo.empty():
                got = self.todo.get()
                if got and got[0].set_running_or_notify_cancel():
                    got[0].set_exception(ServiceError("That browser is closed. Please open their site again"))

    def _page(self, page):
        self.page = page                                  # a sign-in window becomes the one the person sees
        page.on("dialog", self._dialog)
        page.on("close", lambda: setattr(self, "page", next((x for x in page.context.pages if x is not page and not x.is_closed()), self.page)))

    def _dialog(self, d):
        ok = self.pressing and re.search(r"\bcancel", d.message, re.I) and not re.search(r"\b(?:fee|charge|pay|pause)\b", d.message, re.I)
        self.note = f"Their page asked: “{d.message[:160]}”" + ("" if ok else ". Tollbane said no.")
        d.accept() if ok else d.dismiss()
    pressing = False

    def _route(self, route):
        r = route.request
        if r.is_navigation_request() and r.frame.parent_frame is None and not self.allowed(r.url):
            self.note = f"That goes to {urlsplit(r.url).hostname or 'another place'}, which isn’t {self.company}’s site, so it stays closed."
            return route.abort()
        route.continue_()

    def _go(self, url, Error):
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=20000)
            self.note = ""
        except Error:
            self.note = self.note if "closed" in self.note else "Their site didn’t open. It may refuse browsers like this one."
        self._settle()

    def _settle(self, ms=1500):
        try:
            self.page.wait_for_load_state("load", timeout=4000)
        except Exception:
            pass
        self.page.wait_for_timeout(ms)
        if not self.allowed(self.page.url):               # a redirect can get past the check above
            self.note = f"That went to {urlsplit(self.page.url).hostname}, which isn’t {self.company}’s site, so it was closed."
            self.page.goto("about:blank")
        self._look()

    def _look(self):
        self.shot = self.page.screenshot(type="jpeg", quality=55)
        self.host = urlsplit(self.page.url).hostname or ""
        self.typing = next((t for t in (self._eval(f, FOCUS) for f in self.page.frames) if t), "")
        self.mark = hashlib.sha256(self.shot + f"{self.note}|{self.typing}|{self.host}".encode()).hexdigest()[:16]

    @staticmethod
    def _eval(frame, code):
        try:
            return frame.evaluate(code)
        except Exception:                                 # a frame can go away in the middle
            return None

    def _loop(self, Error):
        looked = 0
        while not self.over and time.time() - self.begun < LONGEST and time.time() - self.seen < IDLE:
            try:
                got = self.todo.get(timeout=0.5)
            except queue.Empty:
                got = False
            if got is None:
                return
            if got:
                f, step, args = got
                if f.set_running_or_notify_cancel():
                    try:
                        f.set_result(getattr(self, "_do_" + step)(*args))
                    except ServiceError as err:
                        f.set_exception(err)
                    except Error:
                        f.set_exception(ServiceError("Their page didn’t answer", sent_maybe=step == "press"))
            if got or time.time() - looked > 1.2:
                looked = time.time()
                try:
                    self.page.wait_for_timeout(50)
                    self._look()
                except Error:
                    pass

    def _do_tap(self, x, y):
        self.note = ""
        self.page.mouse.click(min(max(x, 0), 1) * WIDTH, min(max(y, 0), 1) * HEIGHT)
        self._settle(500)

    def _do_type(self, text):
        self.page.keyboard.insert_text(text)
        self._look()

    def _do_key(self, key):
        self.page.keyboard.press(key)
        self._settle(400)

    def _do_scroll(self, way):
        self.page.mouse.move(WIDTH / 2, HEIGHT / 2)
        self.page.mouse.wheel(0, HEIGHT * 0.7 * way)
        self.page.wait_for_timeout(300)

    def _do_back(self):
        self.page.go_back(wait_until="domcontentloaded")
        self._settle(400)

    def _buttons(self):
        """[(frame, number, label)] of everything that can be pressed right now."""
        return [(f, n, label) for f in self.page.frames for n, label in self._eval(f, LOOK) or []]

    def _text(self):
        return [ln.strip() for f in self.page.frames for ln in (self._eval(f, "() => document.body ? document.body.innerText : ''") or "").splitlines() if ln.strip()]

    def _do_find(self):
        """Follows links towards the plan. Returns {"button", "page"} for a press that needs a yes, or {"note"}."""
        been = set()
        for _ in range(STEPS + 1):
            if not self.theirs(self.page.url):
                return {"note": "Finish signing in first, then try again."}
            all_ = self._buttons()
            labels = list(dict.fromkeys(label for _, _, label in all_ if may_press(label)))
            if len(labels) == 1 and sum(label == labels[0] for _, _, label in all_) == 1:
                return {"button": labels[0], "page": place(self.page.url)}
            if labels:
                return {"note": "There’s more than one cancel button here. Please press the right one yourself, so the wrong plan is never cancelled."}
            if any(self._eval(f, SIGN_IN) for f in self.page.frames) or any(re.search(ENTER, label, re.I) for _, _, label in all_):
                return {"note": "Please sign in on their page first. Tap it in the picture, and type in the box below. An email code or password is safest: Google may refuse to sign in here."}
            here = place(self.page.url)
            links = sorted((may_follow(label), i) for i, (_, _, label) in enumerate(all_) if may_follow(label) is not None and (here, label) not in been)
            if not links:
                break
            f, n, label = all_[links[0][1]]
            been.add((here, label))
            f.click(f'[data-tollbane="{n}"]', timeout=5000)
            self._settle(1200)
        return {"note": "Tollbane didn’t find a cancel button. Look around in the picture, then try again, or press it yourself."}

    def _do_press(self, button, page):
        """Presses exactly the button that was approved, on the page it was approved for. Returns what their page says now that it didn't before."""
        same = [(f, n) for f, n, label in self._buttons() if label == button]
        if place(self.page.url) != page or len(same) != 1 or not may_press(button) or not self.theirs(self.page.url):
            raise ServiceError("Their page changed after your yes, so nothing was pressed")
        before, self.note, self.pressing = set(self._text()), "", True
        try:
            same[0][0].click(f'[data-tollbane="{same[0][1]}"]', timeout=5000)
            self._settle(2500)
        finally:
            self.pressing = False
        return self._page_now([ln for ln in self._text() if ln not in before])

    def _do_read(self):
        return self._page_now(self._text())

    def _page_now(self, lines):
        return {"said": "\n".join(lines)[:6000] if self.theirs(self.page.url) else "", "shot": self.page.screenshot(type="jpeg", quality=70), "page": place(self.page.url)}


class Visits:
    """All the browsers that are open. One for each person, and only a few in total."""

    def __init__(self, **options):
        self.open_, self.lock, self.options = {}, threading.Lock(), options

    def get(self, person_id, sub_id=None):
        v = self.open_.get(person_id)
        return v if v and not v.over and sub_id in (None, v.sub_id) else None

    def open(self, person_id, sub_id, company, start):
        with self.lock:
            old = self.open_.pop(person_id, None)
            if old:
                old.close()
            self.open_ = {p: v for p, v in self.open_.items() if not v.over}
            if len(self.open_) >= MOST:
                raise ServiceError("Other people are using the browser right now. Please try again in a few minutes")
            v = self.open_[person_id] = Visit(sub_id, company, start, **self.options)
            v.start()
        return v

    @property
    def busy(self):
        return any(not v.over for v in self.open_.values())


class Mine:
    """One person's way to the browsers."""

    def __init__(self, visits, person_id):
        self.visits, self.person_id = visits, person_id

    def get(self, sub_id):
        return self.visits.get(self.person_id, sub_id)

    def open(self, sub_id, company, start):
        return self.visits.open(self.person_id, sub_id, company, start)

    def tell(self, sub_id, note="", close=False):
        v = self.get(sub_id)
        if v and close:
            v.close()
        elif v:
            v.note = note

    def press(self, sub_id, payload):
        v = self.get(sub_id)
        if not v:
            raise ServiceError("That browser is closed, so nothing was pressed")
        return v.ask("press", payload["button"], payload["page"], wait=30)
