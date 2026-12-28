"""The website: what each address does. It uses the same bot, worker and approval lock as the chat."""
import hashlib
import hmac
import json
import re
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import asks, billing, checker, evidence, leaks, lock, logos, ownphone, pages, phone, reader, spots, steps
from .accounts import SESSION_DAYS, code_for, form_token
from .ai import AIError
from .bot import EMAIL, ICONS
from .db import iso
from .services import ServiceError

STATIC = Path(__file__).parent / "static"
FILES = {p.name: p.read_bytes() for p in STATIC.iterdir()}
TYPES = {"css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8", "svg": "image/svg+xml", "woff2": "font/woff2", "jpg": "image/jpeg", "txt": "text/plain; charset=utf-8"}
VERSION = hashlib.sha256(b"".join(FILES[k] for k in sorted(FILES))).hexdigest()[:10]
SESSION, SIGNIN, GOOGLE = "__Host-tollbane", "__Host-signin", "__Host-google"
MAX_FILE, MAX_FORM, MAX_VOICE = 15_000_000, 200_000, 2_000_000
RAW = ("statement", "listen", "site_touch")                            # these send a file, not a form
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; font-src 'self'; img-src 'self'; media-src 'self'; "
                               "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "Strict-Transport-Security": "max-age=31536000", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store"}
ABOUT = "Tollbane finds what you forgot you pay for, cancels it when you say yes, and gets the company to confirm."


class Reply:
    def __init__(self, body=b"", code=200, kind="text/html; charset=utf-8", **headers):
        self.body, self.code = body.encode() if isinstance(body, str) else body, code
        self.headers = {**HEADERS, "Content-Type": kind, **{k.replace("_", "-"): v for k, v in headers.items()}}
        self.cookies = []

    def cookie(self, name, value, seconds):
        self.cookies.append(f"{name}={value}; Path=/; Max-Age={seconds}; Secure; HttpOnly; SameSite=Lax")
        return self


def go(where):
    return Reply(code=303, Location=where)


def page(title, body, code=200, head=""):
    return Reply(pages.html(title, body, VERSION, head, ABOUT if title.startswith("Tollbane") else ""), code)


def data(value, code=200):
    return Reply(json.dumps(value), code, "application/json")


def missing():
    return page("Not found", pages.message("Nothing", "here.", "That page doesn’t exist."), 404)


def limit(path):
    return MAX_FILE if path == "/statement" else MAX_VOICE if path == "/listen" else MAX_FORM


def respond(house, method, target, headers, body=b""):
    """Answers one request. Never raises for anything a visitor can cause."""
    url = urlsplit(target)
    path, query = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
    try:
        jar = SimpleCookie(headers.get("Cookie", ""))
    except CookieError:
        jar = {}
    cookie = lambda name: jar[name].value if name in jar else ""
    session = cookie(SESSION)
    person = house.accounts.who(session)
    if method == "GET":
        if path.startswith("/static/") and path[8:] in FILES:
            return Reply(FILES[path[8:]], 200, TYPES[path.rsplit(".", 1)[-1]], Cache_Control="public, max-age=31536000, immutable")
        if path == "/":
            return front(house, person, headers.get("Host", ""))
        if path == "/privacy":
            return page("Your data | Tollbane", pages.privacy(house.guests_practice, house.google.ready))
        if path == "/login":
            return login(house, person, cookie(SIGNIN), query)
        if path == "/google":
            return google(house, person, query.get("next", ""))
        if path == "/gmail/back":
            return google_back(house, person, cookie(GOOGLE), query)
        if path == "/login/state":
            row = house.accounts.signin(cookie(SIGNIN))
            return data({"state": row["state"] if row else "gone"})
        if path == "/gone":
            return page("Erased", pages.message("All gone.", "Take care.", "Everything Tollbane saved about you has been erased.", "Back to the website"))
    if person and method == "GET" and path.startswith("/logo/"):      # before the lock, so a slow picture never holds up the page
        return logo(house, person, unquote(path[6:]))
    if not person:
        if method == "GET" and Room.finds(path):
            return go("/login")
        return missing() if method == "GET" else data({"error": "Please sign in again."}, 401) if path in ("/statement", "/listen") else go("/login")
    return Room(house, person, session).respond(method, path, query, headers, body)


def logo(house, person, key):
    """A company's logo, only for companies in this person's own list."""
    known = logos.whose(house.app(person["id"]).store, key)
    picture = house.logos.get(*known) if known else b""
    return Reply(picture, 200, logos.kind_of(picture), Cache_Control="private, max-age=604800") if picture else Reply(b"", 404, "text/plain", Cache_Control="private, max-age=3600")


def address(house, host):
    """This website's own address. Behind Fly.io the Host header is Fly's, so the setting comes first."""
    return house.cfg.site_url.rstrip("/") or ("https://" + host if re.fullmatch(r"[\w.-]+", host) else "")


def front(house, person, host):
    try:
        bot = "https://t.me/" + house.username()
    except ServiceError:
        bot = "https://telegram.org"
    head = ""
    site = address(house, host)
    if site and "preview.jpg" in FILES:
        head = (f'<meta property="og:title" content="Tollbane. Cancel for good."><meta property="og:description" content="{ABOUT}">'
                f'<meta property="og:image" content="{pages.e(site)}/static/preview.jpg"><meta name="twitter:card" content="summary_large_image">')
    return page("Tollbane. Cancel for good. Get it in writing.", pages.landing(bool(person), bot, house.guests_practice, house.cfg.signups != "open",
                                                                                  house.google.ready), head=head)


def google(house, person, next_url="", prompt="select_account"):
    """Off to Google to sign in, or to connect or change the Gmail of someone already signed in."""
    if not house.google.ready:
        return go("/login")
    state, verifier = house.accounts.start_google(person["id"] if person else None, Room._next({"next": next_url}))
    return go(house.google.address(state, verifier, prompt)).cookie(GOOGLE, state, 900)


def google_back(house, person, state, query):
    start = house.accounts.take_google(state) if state and hmac.compare_digest(state.encode(), query.get("state", "").encode()) else None
    if start and start["person_id"] != (person["id"] if person else None):
        start = None                                      # they signed in or out in the meantime
    who, how = None, "failed"
    if start and query.get("code"):
        try:
            who, how = house.google_back(start, query["code"], person)
        except ServiceError as err:
            print(f"Google sign-in: {err}")
    if how == "again":
        return google(house, person, start["next"], "consent")
    if how != "ok":
        return page("Not connected | Tollbane", pages.google_problem(how, bool(person)), 400).cookie(GOOGLE, "", 0)
    reply = go(start["next"] or ("/settings" if person and person["google_id"] else "/start")).cookie(GOOGLE, "", 0)
    return reply if person else reply.cookie(SESSION, house.accounts.open_session(who), SESSION_DAYS * 86400)


def login(house, person, secret, query):
    if person:
        return go("/home")
    again = "again" in query
    row = None if again else house.accounts.signin(secret)
    if row and row["link_to"]:
        row = None
    if house.google.ready and "with" not in query and not again and (not row or row["state"] == "new"):
        return page("Sign in | Tollbane", pages.choose(house.cfg.signups != "open", house.guests_practice))
    if row and row["state"] == "ok":
        session = house.accounts.finish(secret)
        if session:
            return go("/start").cookie(SESSION, session, SESSION_DAYS * 86400).cookie(SIGNIN, "", 0)
    fresh = None if row else house.accounts.new_signin()
    if fresh:
        secret, row = fresh, house.accounts.signin(fresh)
    try:
        link = f"https://t.me/{house.username()}?start={code_for(secret)}"
    except ServiceError:
        return page("Sign in", pages.message("Telegram isn’t", "answering.", "Please try again in a minute.", "Try again", "/login"), 503)
    reply = page("Sign in | Tollbane", pages.login(row["state"], row["number"], link, house.cfg.signups != "open", house.guests_practice))
    return reply.cookie(SIGNIN, fresh, 600) if fresh else reply


class Oops(Exception):
    """The message is shown to the person."""


class Room:
    """The signed-in part, for one person."""

    ROUTES = [(m, re.compile(p + r"\Z"), n) for m, p, n in (
        ("GET", "/start", "begin"), ("GET", "/home", "home"), ("GET", "/add", "add"), ("GET", "/found", "found"), ("GET", "/account", "account"),
        ("POST", "/account", "save_account"), ("POST", "/statement", "statement"), ("POST", "/listen", "listen"),
        ("GET", r"/sub/(\d{1,9})", "sub"), ("GET", r"/sub/(\d{1,9})/state", "state"), ("GET", r"/sub/(\d{1,9})/reach", "reach"), ("GET", r"/sub/(\d{1,9})/evidence", "evidence"), ("GET", r"/sub/(\d{1,9})/recording/(\d{1,9})", "recording"),
        ("POST", r"/sub/(\d{1,9})/cancel", "cancel"), ("POST", r"/sub/(\d{1,9})/keep", "keep"), ("POST", r"/sub/(\d{1,9})/unsure", "unsure"), ("POST", r"/sub/(\d{1,9})/dispute", "dispute"), ("POST", r"/sub/(\d{1,9})/route", "route"),
        ("POST", r"/sub/(\d{1,9})/contact", "contact"), ("POST", r"/sub/(\d{1,9})/self", "by_hand"), ("POST", r"/sub/(\d{1,9})/paste", "paste"),
        ("POST", r"/sub/(\d{1,9})/followup", "followup"), ("POST", r"/sub/(\d{1,9})/answer", "answer"), ("GET", r"/sub/(\d{1,9})/call", "call"), ("POST", r"/sub/(\d{1,9})/call", "called"), ("POST", r"/sub/(\d{1,9})/direct", "direct"), ("GET", r"/sub/(\d{1,9})/web", "site"), ("POST", r"/sub/(\d{1,9})/web", "site_do"), ("GET", r"/sub/(\d{1,9})/web/state", "site_state"), ("GET", r"/sub/(\d{1,9})/web/shot", "site_shot"), ("POST", r"/sub/(\d{1,9})/web/do", "site_touch"), ("GET", r"/approve/(\d{1,9})", "approval"), ("POST", r"/approve/(\d{1,9})", "decide"),
        ("POST", r"/job/(\d{1,9})/stop", "stop"), ("GET", "/history", "history"), ("GET", "/connections", "connections"), ("GET", "/settings", "settings"), ("GET", "/approvals", "approvals"), ("GET", "/connect", "connect"),
        ("POST", r"/spot/(\d{1,9})/cancel", "spot_cancel"), ("POST", r"/spot/(\d{1,9})/keep", "spot_keep"), ("GET", "/scan", "scan"), ("POST", "/scan", "start_scan"), ("GET", "/scan/state", "scan_state"), ("GET", "/telegram", "telegram"), ("POST", "/telegram/off", "telegram_off"), ("POST", "/weekly", "weekly"), ("POST", "/alerts", "alerts"), ("POST", "/gmail/remove", "remove_gmail"), ("GET", "/export", "export"),
        ("GET", "/erase", "erase"), ("POST", "/erase", "wipe"), ("GET", "/setup", "setup"), ("POST", "/setup", "save_setup"), ("POST", "/recovery", "recovery"),  ("POST", "/logout", "logout"))]

    # What still works before Gmail is connected.
    OPEN = {"connect", "logout", "erase", "wipe", "export", "setup", "save_setup"}

    def __init__(self, house, person, session):
        self.house, self.person, self.session, self.token = house, person, session, form_token(session)
        self.me = house.app(person["id"])
        self.bot, self.store, self.worker, self.cfg = self.me.bot, self.me.store, self.me.worker, self.me.cfg
        self.form, self.bot.seen = {}, time.time()

    @classmethod
    def finds(cls, path):
        return any(m == "GET" and p.match(path) for m, p, _ in cls.ROUTES)

    def respond(self, method, path, query, headers, body):
        for m, pattern, name in self.ROUTES:
            found = pattern.match(path)
            if m != method or not found:
                continue
            self.query, self.headers, self.body = query, headers, body
            if method == "POST":
                if name not in RAW:
                    self.form = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True).items()}
                given = headers.get("X-Token", "") if name in RAW else self.form.get("token", "")
                if not hmac.compare_digest(given.encode(), self.token.encode()):
                    return data({"error": "This page is out of date. Please reload it."}, 403) if name in RAW else self.page(
                        "Try again", pages.message("That page was", "out of date.", "Nothing was changed. Please go back and try again.", "Go home", "/home"), 403)
            if name not in self.OPEN and self.house.google.ready and not self.bot.services.gmail.address:
                return data({"error": "Please connect Gmail first."}, 409) if name in RAW else go("/connect")
            args = [int(x) for x in found.groups()]
            with self.me.turn:                            # one thing at a time, shared with the chat and the worker
                try:
                    if path.startswith("/sub/"):
                        args[0] = self.store.sub(args[0])
                        if not args[0]:
                            return missing()
                    if path.startswith("/spot/"):
                        args = [self.store.one("SELECT * FROM spotted WHERE id=?", args[0])]
                        if not args[0]:
                            return missing()
                    return getattr(self, name)(*args)
                except Oops as err:
                    return self.home(str(err), 400)
                except lock.Locked as err:
                    return self.home(str(err), 409)
                except ServiceError as err:
                    self.store.log("service problem", "error", str(err))
                    return self.home(f"{err}. Please try again.", 502)
        return missing()

    def page(self, title, body, code=200):
        return page(title + " | Tollbane", body, code)

    def inside(self, here, title, body, width=860, notice="", code=200):
        return self.page(title, pages.app(here, self.person, self.cfg.practice, body, width, notice, self._waiting(), self._can_scan() and self.token, len(self._needing())), code)

    # getting started ----------------------------------------------------------

    def begin(self):
        if self.bot.scanner.busy:
            return go("/scan")
        if self.store.one("SELECT 1 FROM charges"):
            return go("/home")
        return go("/scan" if self._can_scan() else "/add")

    def _can_scan(self):
        gmail = self.bot.services.gmail
        return bool(gmail and gmail.address and self.bot.services.ai)

    def connect(self):
        if not self.house.google.ready or self.bot.services.gmail.address:
            return go("/start")
        return self.page("Connect Gmail", pages.connect(self.token, bool(self.person["google_id"])))

    # scanning Gmail -----------------------------------------------------------

    def scan(self):
        state = self.bot.scanner.state
        if not self._can_scan():
            return go("/add")
        if not state:                                     # somebody new
            self.bot.scanner.start()
            state = self.bot.scanner.state
        if state["state"] == "done" and not self.bot.scanner.busy:
            return go("/found")
        return self.page("Scanning Gmail", pages.scanning(state, self.token, bool(self.cfg.chat)))

    def scan_state(self):
        now = self.bot.scanner.state
        return data({"mark": now.get("state", ""), "read": now.get("read", 0), "total": now.get("total", 0)})

    def weekly(self):
        self.store.put("weekly", self.form.get("on") == "yes")
        self.store.log("weekly scan", "on" if self.form.get("on") == "yes" else "off")
        return go("/settings")

    def alerts(self):
        self.store.put("mail_alerts", self.form.get("on") == "yes")
        self.store.log("reminders by email", "on" if self.form.get("on") == "yes" else "off")
        return go("/settings")

    def remove_gmail(self):
        if not self.house.drop_gmail(self.person["id"], self.form.get("email", "")):
            raise Oops("That Gmail isn’t connected.")
        return go("/settings" if self.bot.gmails else "/connect")

    def start_scan(self):
        self.bot.scanner.start()
        return go("/scan")

    def add(self):
        first = not self.store.one("SELECT 1 FROM statements")
        body = pages.add(self.token, first)
        return self.page("Your charges", body) if first else self.inside("", "Send a statement", body, 960)

    def _read(self, name, content):
        st, _ = self.bot.take_statement(name, content)
        notes = [n for n in st.notes] + ([f"{st.skipped} lines couldn’t be read, so something may be missing."] if st.skipped else [])
        self.store.put("web_statement", {"rows": len(st.rows), "start": st.start, "end": st.end, "notes": notes, "at": self.store.now()})
        n = len(self._decide())
        self.bot.say("📄 I read the statement you added on the website. " + (f"{n} to look at. Decide there, or here with /subs." if n else "Nothing looks wrong."))

    def statement(self):
        if not self.body:
            return data({"error": "That file is empty."}, 400)
        try:
            self._read(unquote(self.headers.get("X-File-Name", ""))[:200], self.body)
        except reader.StatementError as err:
            self.store.log("statement not read", "error", str(err))
            return data({"error": str(err)}, 400)
        except AIError:
            self.store.log("AI could not read the statement", "error")
            return data({"error": "I couldn’t read that PDF. A CSV export from your bank works best."}, 400)
        except Exception as err:                          # a broken file must not take the page down
            self.store.log("statement not read", "error", type(err).__name__)
            return data({"error": "I couldn’t read that file. A CSV export from your bank works best."}, 400)
        return data({"go": "/found"})

    def found(self):
        info, scan = self.store.get("web_statement"), self.bot.scanner.state
        if scan.get("state") == "done" and scan["done_at"] >= (info or {}).get("at", ""):
            info = {"emails": scan["read"], "notes": [scan["note"]] if scan["note"] else []}
        if not info:
            return go("/add")
        decide = self._decide()
        others = self.store.one("SELECT count(*) n FROM subscriptions")["n"] - len(decide)
        return self.page("What we found", pages.found(info, decide, self.cfg.currency, others, self.token, self._spotted(), self.house.google.ready and 0 < len(self.bot.gmails) < self.cfg.max_gmails))

    def account(self, notice="", code=200):
        return self.inside("", "Your details", pages.back("Settings", "/settings") + pages.account(self.token, self.store.get("profile") or self.form, self._next(self.query), self.person["name"]), 560, notice, code)

    @staticmethod
    def _next(given):
        where = given.get("next", "")
        return where if re.fullmatch(r"/sub/\d{1,9}/reach", where) else ""

    def save_account(self):
        name, email = re.sub(r"\s+", " ", self.form.get("name", "")).strip(), self.form.get("email", "").strip()
        if not name or len(name) > 80 or len(email) > 200 or not EMAIL.fullmatch(email):
            self.query = self.form
            return self.account("Please give a name and one email address.", 400)
        self.bot.save_profile(name, email)
        return go(self._next(self.form) or "/settings")

    # home ---------------------------------------------------------------------

    def _why(self, sub):
        order = list(ICONS)
        rows = sorted(self.store.all("SELECT kind, text FROM leaks WHERE sub_id=?", sub["id"]), key=lambda r: order.index(r["kind"]))
        if not rows:
            return ""
        if rows[0]["kind"] == "still_using":
            return "Are you still using it?"
        return re.sub(r"\d{4}-\d\d-\d\d", lambda m: pages.day(m[0]), rows[0]["text"][:1].upper() + rows[0]["text"][1:])

    def _decide(self):
        """Subscriptions with something to look at that nobody has decided about."""
        subs = self.store.all("SELECT * FROM subscriptions WHERE status IN ('active','unsure')")
        out = [(s, self._why(s)) for s in subs if not self._asks_again(s)]
        return sorted([x for x in out if x[1]], key=lambda x: -leaks.yearly(x[0]))

    def _asks_again(self, sub):
        """The day Tollbane asks again about something they weren't sure of, if that is still to come."""
        row = self.store.one("SELECT due FROM reminders WHERE sub_id=? AND kind='decide' AND done=0 AND due>?", sub["id"], self.store.now()[:10]) if sub["status"] == "unsure" else None
        return row["due"] if row else None

    def _next_bill(self, sub):
        on = f". {self.bot.on(sub)}" if self.bot.on(sub) else ""
        due, today, store = date.fromisoformat(sub["next_bill"]), self.store.clock().date(), billing.who(self.store, sub)
        through = (f". Paid through {billing.STORES[store][0]}" if store else "") + on
        if due < today:
            return f"Last charge {pages.day(sub['last_charge'])}{through}"
        return "Next charge " + {0: "today", 1: "tomorrow"}.get((due - today).days, pages.day(sub["next_bill"])) + through

    def _spotted(self):
        """Trials, plans and notices, each with a sentence and how soon it is."""
        today, out = self.store.clock().date(), []
        for s in spots.visible(self.store):
            left = (date.fromisoformat(s["ends"]) - today).days if s["ends"] else None
            soon = "" if left is None else "Ended" if left < 0 else {0: "Today", 1: "Tomorrow"}.get(left, f"In {left} days")
            out.append((s, self.bot.spot_line(s) + (f" {self.bot.on(s)}" if self.bot.on(s) else ""), soon, left is not None and left <= 7))
        return out

    def spot_cancel(self, row):
        return self.cancel(spots.subscription(self.store, row, self.cfg.currency))

    def spot_keep(self, row):
        spots.dismiss(self.store, row)
        return self._back()

    def _late(self, sub):
        """A charge that came after the company confirmed."""
        if sub["status"] != "cancelled" or not self.store.one("SELECT 1 FROM leaks WHERE sub_id=? AND kind='after_cancel'", sub["id"]):
            return None
        return self.store.one("SELECT * FROM charges WHERE company_key=? AND currency=? AND date>? ORDER BY date DESC", sub["company_key"], sub["currency"], sub["confirmed_at"][:10])

    def _line(self, sub):
        status = sub["status"]
        if self._late(sub):
            return "Charged you again after cancelling", "no", "New charge"
        if status == "cancelled":
            return f"Cancelled on {pages.day(sub['confirmed_at'])}", "yes", "Proven" if sub["confirmed_by"] == "company" else "Confirmed by you"
        if status in ("waiting", "not_proven") and (needs := asks.still(self.store, sub["id"])):
            return asks.TITLES[needs[0]["kind"]], "no", "Needs you"
        if status == "not_proven":
            return "They never clearly confirmed it", "no", "Not proof"
        if status == "waiting":
            return ("Waiting for you to cancel it" if sub["route"] == "self" else "Waiting for their reply"), "idle", "Waiting"
        if self._asks_again(sub):
            return f"{leaks.price(sub)}. Tollbane asks again on {pages.day(self._asks_again(sub))}", "idle", "Not sure"
        if status == "active" and date.fromisoformat(sub["last_charge"]) + timedelta(days=sub["period_days"] * 1.5) < self.store.clock().date():
            return f"{leaks.price(sub)}. No charge since {pages.day(sub['last_charge'])}", "idle", "Looks ended"
        return leaks.price(sub) + (f". {self.bot.on(sub)}" if self.bot.on(sub) else ""), "idle", "Keeping" if status == "keep" else "Looks normal"

    def home(self, notice="", code=200):
        decide, spotted = self._decide(), self._spotted()
        seen = {s["company_key"] for s, *_ in spotted}     # shown there, so not twice
        ids, order = {s["id"] for s, _ in decide}, ["not_proven", "waiting", "cancelled", "keep", "unsure", "active"]
        rest = sorted([s for s in self.store.all("SELECT * FROM subscriptions ORDER BY company") if s["id"] not in ids and not (s["status"] == "active" and leaks.brand(s["company_key"]) in seen)], key=lambda s: order.index(s["status"]))
        same = [s for s in rest if s["status"] == "cancelled" and not self._late(s)]
        info = {"any": bool(decide or rest or spotted), "spotted": spotted, "gmails": len(self.bot.gmails), "decide": decide, "currency": self.cfg.currency, "next": self._next_bill,
                "total": leaks.total([s for s, _ in decide], self.cfg.currency),
                "saved": leaks.total(same, self.cfg.currency), "rest": [(s, *self._line(s)) for s in rest]}
        info["scan"] = {**self.bot.scanner.state, "next": self.bot.scanner.next_day()} if self._can_scan() else None
        info["waiting"], info["needs"] = self._waiting(), self._needing()
        return self.inside("Overview", "Overview", pages.home(info, self.token), 940, notice, code)

    def _needing(self):
        """Subscriptions where the company wants something from this person."""
        return [(s, asks.still(self.store, s["id"])) for s in self.store.all("SELECT * FROM subscriptions s WHERE status IN ('waiting','not_proven') AND EXISTS(SELECT 1 FROM needs WHERE sub_id=s.id AND done_at IS NULL) ORDER BY company")]

    def _waiting(self):
        return self.store.one("SELECT count(*) n FROM approvals WHERE status='pending' AND expires_at>?", self.store.now())["n"]

    def approvals(self):
        show = self.query.get("show", "waiting")
        now = self.store.now()
        which = {"waiting": "a.status='pending' AND a.expires_at>?", "approved": "a.status='approved' AND a.created_at<=?",
                 "rejected": "(a.status IN ('declined','expired') OR (a.status='pending' AND a.expires_at<=?))"}
        if show not in which:
            show = "waiting"
        rows = self.store.all("SELECT a.*, s.company, s.cents, s.currency, s.period_days, j.status job, j.note, s.status sub_status FROM approvals a "
                              f"JOIN subscriptions s ON s.id=a.sub_id LEFT JOIN jobs j ON j.approval_id=a.id WHERE {which[show]} ORDER BY a.id DESC LIMIT 100", now)
        counts = {k: self.store.one(f"SELECT count(*) n FROM approvals a WHERE {w}", now)["n"] for k, w in which.items()}
        return self.inside("Approvals", "Approvals", pages.approvals(show, counts, rows, self.token), 860)

    # one subscription ---------------------------------------------------------

    def _job(self, sub):
        return self.store.one("SELECT * FROM jobs WHERE sub_id=? ORDER BY id DESC", sub["id"])

    def _seconds(self, job):
        due = datetime.strptime(job["run_after"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return int((due - self.store.clock()).total_seconds())

    def _leaving(self, sub):
        """The job that is about to go out or is on the phone right now."""
        job = self._job(sub)
        if job and job["route"] in lock.SENDS and (job["status"] in ("sending", "calling") or (job["status"] == "queued" and self._seconds(job) <= 60)):
            return job

    def _mark(self, sub):
        job, proof = self._job(sub), self.store.one("SELECT max(id) i FROM proof WHERE sub_id=?", sub["id"])["i"]
        return f"{sub['status']}-{job['id'] if job else 0}-{job['status'] if job else ''}-{proof or 0}-{len(asks.still(self.store, sub['id']))}"

    def state(self, sub):
        return data({"mark": self._mark(sub)})

    def sub(self, sub):
        live, job, name = self._leaving(sub), self._job(sub), sub["company"]
        proof = self.store.one("SELECT * FROM proof WHERE sub_id=? AND verdict!='supporting' ORDER BY id DESC", sub["id"])
        pending = self.store.one("SELECT * FROM approvals WHERE sub_id=? AND status='pending' AND expires_at>? ORDER BY id DESC", sub["id"], self.store.now())
        watching = False
        if live:
            body, watching = pages.sending(sub, live, self._seconds(live), self.cfg.stop_window, self.token), True
        elif pending and pending["action"] != "dispute":
            return go(f"/approve/{pending['id']}")
        elif self._late(sub):
            late = self._late(sub)
            body = pages.dispute(sub, late, self._letter(sub) if self._agreed(sub, late) else "", self.token)
        elif sub["status"] == "cancelled":
            state = leaks.watch_state(self.store, sub)
            if state.startswith("Not checked yet"):
                state = f"After {pages.day((date.fromisoformat(sub['next_bill']) + timedelta(days=leaks.GRACE)).isoformat())}, send a new statement and Tollbane will check they really stopped"
            body = pages.proven(sub, proof, state)
        elif needs := asks.still(self.store, sub["id"]) if sub["status"] in ("waiting", "not_proven") else []:
            body, watching = pages.needs(sub, needs, self.bot.company(sub), self.token), True
        elif sub["status"] == "waiting":
            later, watched = job and job["status"] == "queued", sub["route"] in ("own", "gmail") and bool(self.bot.gmails)
            note = f"Nobody answered. Tollbane calls again at {job['run_after'][11:16]} UTC on {pages.day(job['run_after'])}." if later else (proof["reason"] if proof and proof["verdict"] == checker.PENDING else "" if watched else "Tollbane is watching for their reply." if sub["route"] not in ("own", "gmail") or self.bot.services.mail else "When they reply, paste it below.")
            if watched and not later:
                seen = self.store.get("mail_checked") or ""
                note = f"{note} Tollbane is watching your Gmail for {'their next email' if note else 'their reply'}, so you don’t have to. It looks every minute while this page is open, and keeps looking when it’s closed.".strip() + (f" Last checked {seen[11:16]} UTC{'' if seen[:10] == self.store.now()[:10] else ', ' + pages.day(seen)}." if seen else "")
            inbox = self.cfg.agentmail_inbox if sub["route"] in ("own", "gmail") and self.bot.services.mail else ""
            body, watching = pages.waiting(sub, self.bot.company(sub), self.token, note, inbox, billing.STORES.get(billing.only(self.store, sub)), watched, self.bot.tells), sub["route"] != "self"
        elif sub["status"] == "not_proven":
            unsure = job and job["status"] == "unknown"
            why = f"{job['note']}. It may or may not have gone out, so Tollbane won’t repeat it on its own." if unsure else proof["reason"] if proof else "There’s no proof yet."
            body = pages.not_proven(sub, None if unsure else proof, why, [] if unsure or not proof or not proof["text"] else self._checks(proof), self.token)
        elif sub["status"] == "keep":
            body = pages.kept(sub, "", self.token)
        else:
            return self.reach(sub)
        body += "" if live else pages.talk(sub, self._talk(sub), self.store.all("SELECT * FROM activity WHERE sub_id=? ORDER BY id", sub["id"]))
        if watching:
            body = f'<div class="col" style="gap:26px" data-watch="/sub/{sub["id"]}/state" data-mark="{self._mark(sub)}">{body}</div>'
        return self.inside("Overview", name, body)

    def _talk(self, sub):
        """Everything said to the company and by it, oldest first."""
        out, sent = [], set()
        for j in self.store.all("SELECT j.*, a.payload FROM jobs j JOIN approvals a ON a.id=j.approval_id WHERE j.sub_id=? AND j.route IN ('email','gmail','own') AND j.started_at IS NOT NULL "
                                "AND j.status IN ('waiting','done','unknown') ORDER BY j.id", sub["id"]):
            sent.add(j["id"])
            out.append({"at": j["started_at"], "kind": "sent", "who": {"gmail": "Sent from your Gmail", "own": "You sent"}.get(j["route"], "Tollbane sent"), **json.loads(j["payload"])})
        proof = self.store.all("SELECT * FROM proof WHERE sub_id=? ORDER BY id", sub["id"])
        extra = {p["external_id"]: p for p in proof if p["external_id"]}
        for p in proof:
            if p["kind"] in ("second-transcript", "recording") or p["kind"] == "sent-copy" and p["job_id"] in sent:
                continue
            out.append({**dict(p), "second": extra.get("second:" + p["external_id"][5:]), "recording": extra.get("recording:" + p["external_id"][5:])} if p["kind"] == "call-transcript" else dict(p))
        return sorted(out, key=lambda x: x["at"])

    def recording(self, sub, proof_id):
        """The sound of a call. Phones ask for it in pieces."""
        row = self.store.one("SELECT file FROM proof WHERE id=? AND sub_id=? AND kind='recording'", proof_id, sub["id"])
        path = self.cfg.data_dir / row["file"] if row else None
        kind = "audio/mpeg" if path and path.suffix == ".mp3" else "audio/wav"
        if not path or not path.is_file():
            return missing()
        sound, part = path.read_bytes(), re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", self.headers.get("Range", ""))
        if not part or not any(part.groups()):
            return Reply(sound, 200, kind, Accept_Ranges="bytes")
        first, last = (int(part[1]), min(int(part[2] or len(sound)), len(sound) - 1)) if part[1] else (max(0, len(sound) - int(part[2])), len(sound) - 1)
        if first > last:
            return Reply(b"", 416, kind, Content_Range=f"bytes */{len(sound)}")
        return Reply(sound[first:last + 1], 206, kind, Accept_Ranges="bytes", Content_Range=f"bytes {first}-{last}/{len(sound)}")

    def _checks(self, proof):
        if proof["kind"] == "call-transcript":
            return checker.checklist(checker.company_side(proof["text"]))
        ours = None
        if proof["job_id"]:
            asked = self.store.one("SELECT a.payload FROM approvals a JOIN jobs j ON j.approval_id=a.id WHERE j.id=?", proof["job_id"])
            ours = checker.same_company(proof["source"], json.loads(asked["payload"])["to"])
        return checker.checklist(proof["text"], ours)

    def unsure(self, sub):
        self.bot.unsure(sub)
        return go("/home")

    def _agreed(self, sub, late):
        """A dispute needs its own yes, for the newest charge."""
        return self.store.one("SELECT 1 FROM approvals WHERE sub_id=? AND action='dispute' AND status='approved' AND payload LIKE ?", sub["id"], f'%"charge":{late["id"]}%')

    def dispute(self, sub):
        """Their yes to preparing a dispute. Nothing is sent: the bank only hears from them."""
        late = self._late(sub)
        if late and not self._agreed(sub, late):
            a = lock.propose(self.store, self.cfg, sub["id"], "dispute", {"route": "pack", "company": sub["company"], "charge": late["id"]})
            lock.approve(self.store, self.cfg, a["id"], a["nonce"], self.person["id"])
            self.worker.tick()                            # makes the pack, and copies the owner's to Box
        return go(f"/sub/{sub['id']}")

    def keep(self, sub):
        self.bot.keep(sub)
        return self._back()

    def _back(self):
        """To the list they pressed the button in, while something is left in it."""
        return go("/found" if self.form.get("back") == "found" and (self._decide() or self._spotted()) else "/home")

    def cancel(self, sub):
        if sub["status"] == "cancelled" or self._leaving(sub):
            return go(f"/sub/{sub['id']}")
        self.store.log("choice", "cancel", sub["company"], sub["id"])
        if not self.bot.company(sub) and not billing.only(self.store, sub):
            self.bot.look_up(sub)
        return go(f"/sub/{sub['id']}/reach")

    def direct(self, sub):
        """It isn't paid through a store after all."""
        billing.not_store(self.store, sub)
        return self.cancel(sub)

    def reach(self, sub, notice="", code=200):
        if sub["status"] == "cancelled" or self._leaving(sub):
            return go(f"/sub/{sub['id']}")
        store, note = billing.who(self.store, sub), billing.warning(self.store, sub)
        if store in billing.ONLY:
            return self.inside("Overview", "Cancel " + sub["company"], pages.store(sub, billing.STORES[store], note, self.token), 800, notice, code)
        if not self.store.get("profile"):
            return go(f"/account?next=/sub/{sub['id']}/reach")
        extra = {"note": note, "about": self.bot.about(sub), "senders": self.bot.senders(sub), "many": len(self.bot.gmails) > 1, "paypal": billing.STORES["paypal"] if store == "paypal" else None,
                 "place": billing.where(self.store, sub, self.bot.services.gmail.address if self.bot.services.gmail else "")}
        extra["site"] = urlsplit(self._site_of(sub)).hostname or ""
        body = pages.reach(sub, self.bot.company(sub), self.token, self.cfg.practice, bool(self.bot.services.ai), self.bot.routes(), self.house.google.ready and not self.bot.services.gmail.address, **extra)
        return self.inside("Overview", "Cancel " + sub["company"], body, 800, notice, code)

    # on their website, together -----------------------------------------------

    def _site_of(self, sub):
        """Where to start on the company's own site, or nothing if we aren't sure which site is theirs."""
        if not self.bot.services.web or billing.only(self.store, sub):
            return ""
        known, seen = self.bot.company(sub), billing.where(self.store, sub, "")
        whose = logos.whose(self.store, logos.key_of(sub["company"]))
        tries = [known and known["cancel_url"], seen and seen[1] and seen[0], known and known["added_by"] == "web" and known["url"], whose and whose[0] == "site" and f"https://{whose[1]}/"]
        return next((u for u in tries if u and u.startswith("https://")), "")

    def site(self, sub):
        if sub["status"] == "cancelled" or not self.bot.services.web:
            return go(f"/sub/{sub['id']}")
        v, start = self.bot.services.web.get(sub["id"]), self._site_of(sub)
        if not v and not start:
            return go(f"/sub/{sub['id']}/reach")
        return self.inside("Overview", "On their website", pages.site(sub, v, urlsplit(start).hostname or "", self.token, billing.warning(self.store, sub)), 760)

    def site_do(self, sub):
        web, do, here = self.bot.services.web, self.form.get("do"), f"/sub/{sub['id']}/web"
        if not web or sub["status"] == "cancelled":
            return go(f"/sub/{sub['id']}")
        if do == "open":
            start = self._site_of(sub)
            if start:
                web.open(sub["id"], sub["company"], start)
                self.store.log("opened their site", "ok", urlsplit(start).hostname, sub["id"])
            return go(here)
        v = web.get(sub["id"])
        if not v:
            return go(here)
        v.seen = time.time()
        if do == "close":
            v.close()
            return go(f"/sub/{sub['id']}/reach")
        try:
            if do == "find":
                got = v.ask("find", wait=60)
                if not got.get("button"):
                    v.note = got["note"]
                    return go(here)
                a = lock.propose(self.store, self.cfg, sub["id"], "cancel", {"route": "web", "to": got["page"].split("/")[0], "company": sub["company"], "page": got["page"], "button": got["button"]})
                self.store.run("UPDATE approvals SET expires_at=? WHERE id=?", iso(self.store.clock() + timedelta(minutes=10)), a["id"])      # their page won't stay the same for long
                return go(f"/approve/{a['id']}")
            if do == "done":                              # they pressed it themselves
                got = v.ask("read")
                verdict = checker.judge_text(got["said"]) if got["said"] else checker.Verdict(checker.NOT_PROVEN, "This isn’t their own page.")
                if verdict.status != checker.CANCELLED:
                    v.note = f"{verdict.reason} Tollbane needs a page that says it clearly."
                    return go(here)
                self.worker.save_page(sub["id"], None, got, verdict, "user")
                v.close()
                return go(f"/sub/{sub['id']}")
        except ServiceError as err:
            v.note = f"{err}."
        return go(here)

    def site_state(self, sub):
        v = self.bot.services.web and self.bot.services.web.get(sub["id"])
        if not v:
            return data({"over": True})
        v.seen = time.time()
        return data({"mark": v.mark, "host": v.host, "note": v.note, "typing": v.typing})

    def site_shot(self, sub):
        v = self.bot.services.web and self.bot.services.web.get(sub["id"])
        return Reply(v.shot, 200, "image/jpeg", Cache_Control="no-store") if v and v.shot else Reply(b"", 404, "text/plain")

    def site_touch(self, sub):
        """A tap, some typing or a scroll, passed on to their page. Never saved, never logged."""
        v = self.bot.services.web and self.bot.services.web.get(sub["id"])
        try:
            ask = json.loads(self.body)
            step = {"tap": lambda: ("tap", float(ask["x"]), float(ask["y"])), "type": lambda: ("type", str(ask["text"])[:500]), "scroll": lambda: ("scroll", 1 if ask["way"] == 1 else -1), "back": lambda: ("back",),
                    "key": lambda: ("key", {"enter": "Enter", "delete": "Backspace", "next": "Tab"}[ask["key"]])}[ask["do"]]()
        except (ValueError, KeyError, TypeError):
            return data({"error": "That didn’t work."}, 400)
        if not v:
            return data({"over": True})
        try:
            v.seen = time.time()
            v.ask(*step)
        except ServiceError as err:
            return data({"error": f"{err}."})
        return self.site_state(sub)

    def _draft(self, sub, action, route, to, account=""):
        if not self.store.get("profile"):
            return go(f"/account?next=/sub/{sub['id']}/reach")
        if self._leaving(sub):
            return go(f"/sub/{sub['id']}")
        a, _ = self.bot.draft(sub, action, route, to, account=account)
        return go(f"/approve/{a['id']}")

    def route(self, sub):
        route = self.form.get("route")
        if route not in dict(self.bot.routes()) or sub["status"] == "cancelled":
            return go(f"/sub/{sub['id']}")
        if route == "gmail" and len(self.bot.senders(sub)) > 1:
            if self.form.get("sender") not in self.bot.gmails:
                return self.reach(sub, "Please choose which of your Gmails is on the account.", 400)
            self.bot.belongs(sub, self.form["sender"])
        known = self.bot.company(sub)
        to = known["email" if route in ("own", "gmail") else route] if known else None
        if not to and self.cfg.practice:
            to = self.bot.remember(sub, route, "support@practice-company.example" if route == "email" else "+15555550100")
        return self._draft(sub, "cancel", route, to, self.form.get("account", "")) if to else self.reach(sub, "Please add their contact first.", 400)

    def contact(self, sub):
        text = self.form.get("contact", "").strip()
        number = re.sub(r"[\s().-]", "", text)
        if len(text) <= 200 and EMAIL.fullmatch(text):
            self.bot.remember(sub, "email", text.lower())
        elif re.fullmatch(r"\+[1-9]\d{7,14}", number):
            self.bot.remember(sub, "phone", number)
        else:
            return self.reach(sub, "Please give one email address, or a phone number starting with + and the country code.", 400)
        return go(f"/sub/{sub['id']}/{'call' if self.form.get('next') == 'call' else 'reach'}")

    # calling them from their own phone

    def call(self, sub, problem="", code=200):
        if sub["status"] == "cancelled" or self._leaving(sub):
            return go(f"/sub/{sub['id']}")
        if not self.store.get("profile"):
            return go(f"/account?next=/sub/{sub['id']}/call")
        body = pages.call_them(sub, self.bot.company(sub), self.store.get("profile"), self.token, self.bot.about(sub), billing.warning(self.store, sub), self.form, problem, bool(self.bot.services.listen))
        return self.inside("Overview", "Call " + sub["company"], body, 800, code=code)

    def called(self, sub):
        if sub["status"] == "cancelled" or self._leaving(sub):
            return go(f"/sub/{sub['id']}")
        try:
            self.bot.called(sub, self.form.get("how", ""), self.form.get("words", ""), self.form.get("reference", ""))
        except lock.Locked as err:                        # what they typed must not be lost
            return self.call(sub, str(err), 400)
        return go(f"/sub/{sub['id']}" + ("/reach" if self.form["how"] == "nobody" else ""))

    def listen(self):
        """Turns what they say into words they can check before saving. The recording isn't kept."""
        ears, kind = self.bot.services.listen, self.headers.get("Content-Type", "").split(";")[0]
        if not ears or not re.fullmatch(r"(?:audio|video)/(?:webm|ogg|mp4|mpeg|wav|aac|x-m4a)", kind) or not self.body:
            return data({"error": "That recording can’t be used. Please type it instead."}, 400)
        if not self.bot.may_listen():
            return data({"error": "You’ve used all your recordings for today. Please type it instead."}, 429)
        try:
            text = ears.hear(self.body, kind, [])
        except ServiceError as err:
            self.store.log("service problem", "error", str(err))
            return data({"error": "Tollbane couldn’t listen just now. Please type it instead."}, 502)
        self.store.log("voice note heard", "ok" if text else "nothing")
        return data({"text": text[:2000]} if text else {"error": "Tollbane couldn’t hear any words. Please try again, or type it."}, 200 if text else 400)

    def followup(self, sub):
        if sub["status"] not in ("not_proven", "waiting"):
            return go(f"/sub/{sub['id']}")
        known = self.bot.company(sub)
        to = known["email"] if known else None
        if not to and self.cfg.practice:
            to = self.bot.remember(sub, "email", "support@practice-company.example")
        return self._draft(sub, "followup", self.bot.by_email(), to) if to else self.reach(sub, "Add their support email below, then choose email.")

    def answer(self, sub):
        if sub["status"] == "cancelled" or self._leaving(sub):
            return go(f"/sub/{sub['id']}")
        if not self.store.get("profile"):
            return go(f"/account?next=/sub/{sub['id']}")
        try:
            a, _ = self.bot.answer(sub, self.form.get("words", ""))
        except lock.Locked as err:                        # what they typed must not be lost
            return self.inside("Overview", sub["company"], pages.needs(sub, asks.still(self.store, sub["id"]), self.bot.company(sub), self.token, self.form.get("words", ""), str(err)), code=400)
        return go(f"/approve/{a['id']}")

    def by_hand(self, sub):
        if sub["status"] != "cancelled" and not self._leaving(sub):
            self.bot.by_hand(sub)
        return go(f"/sub/{sub['id']}")

    def paste(self, sub):
        text = self.form.get("text", "").strip()[:20_000]
        if text and sub["status"] in ("waiting", "not_proven") and not self._leaving(sub):
            self.bot.take_reply(sub, text)
        return go(f"/sub/{sub['id']}")

    # approving ----------------------------------------------------------------

    def approval(self, approval_id):
        a = self.store.one("SELECT * FROM approvals WHERE id=?", approval_id)
        if not a:
            return missing()
        sub, payload = self.store.sub(a["sub_id"]), json.loads(a["payload"])
        if a["status"] != "pending" or a["expires_at"] <= self.store.now() or payload["route"] == "pack":
            return go(f"/sub/{a['sub_id']}" if a["status"] != "pending" else f"/sub/{a['sub_id']}/reach")
        return self.inside("Approvals", "Your yes is needed", pages.approve(sub, a, payload, self.token, self.cfg, billing.warning(self.store, sub) if a["action"] == "cancel" else "", payload["route"] != "phone" or self.cfg.practice or phone.is_open(payload["to"], self.store.clock())), 960)

    def decide(self, approval_id):
        a, nonce = self.store.one("SELECT * FROM approvals WHERE id=?", approval_id), self.form.get("nonce", "")
        if not a:
            return missing()
        if self.form.get("answer") != "yes":
            lock.decline(self.store, approval_id, nonce)
            return go(f"/sub/{a['sub_id']}/web" if json.loads(a["payload"])["route"] == "web" else "/home")
        lock.approve(self.store, self.cfg, approval_id, nonce, self.person["id"])
        route = json.loads(a["payload"])["route"]
        if route in ("own", "web"):
            self.worker.tick()                            # nothing to wait for: start listening, or press it while the page is still the same
        if route == "web":
            return go(f"/sub/{a['sub_id']}/web")
        return go(f"/sub/{a['sub_id']}")

    def stop(self, job_id):
        job = self.store.job(job_id)
        if not job:
            return missing()
        said = self.worker.stop(job_id)
        return self.home() if said.startswith("I ended") else self.inside("Overview", "Stop", pages.back() + pages.head(*(
            ("Stopped.", "Nothing was sent.", "You can start again whenever you like.") if said.startswith("Stopped") else ("Too late", "to stop.", said))) +
            f'<p class="center">{pages.link("Go home", "/home", "big")}</p>')

    # keeping records ----------------------------------------------------------

    def _letter(self, sub):
        return evidence.dispute_letter(self.store, sub, (self.store.get("profile") or {}).get("name", ""))

    def evidence(self, sub):
        name, content = evidence.build(self.store, self.cfg, sub["id"], self._letter(sub) if (late := self._late(sub)) and self._agreed(sub, late) else None)
        self.store.log("evidence downloaded", "ok", name, sub["id"])
        safe = re.sub(r"[^\w.-]", "_", name, flags=re.A)
        return Reply(content, 200, "application/zip", Content_Disposition=f'attachment; filename="{safe}"')

    def history(self):
        days, today = OrderedDict(), self.store.clock().date()
        for r in steps.recent(self.store, 200):
            d = date.fromisoformat(r["at"][:10])
            days.setdefault({0: "Today", 1: "Yesterday"}.get((today - d).days, pages.day(r["at"], True)), []).append(r)
        return self.inside("Settings", "History", pages.back("Settings", "/settings") + pages.history(days.items(), self.store.log_intact()), 800)

    def connections(self):
        return go("/settings")

    def telegram(self):
        """Adds a Telegram to this account, or swaps it for another one."""
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get(SIGNIN)
        secret, fresh = cookie.value if cookie else "", None
        row = None if "again" in self.query else self.house.accounts.signin(secret)
        if not row or row["link_to"] != self.person["id"]:
            secret = fresh = self.house.accounts.new_signin(self.person["id"])
            row = self.house.accounts.signin(secret)
        if row["state"] == "ok":
            return go("/settings").cookie(SIGNIN, "", 0)
        link = f"https://t.me/{self.house.username()}?start={code_for(secret)}"
        reply = self.page("Connect Telegram", pages.telegram(row["state"], row["number"], link, bool(self.cfg.chat)))
        return reply.cookie(SIGNIN, fresh, 600) if fresh else reply

    def telegram_off(self):
        if self.person["google_id"]:                      # otherwise they could never sign in again
            self.house.drop_telegram(self.person["id"])
        return go("/settings")

    def settings(self):
        last = self.store.one("SELECT * FROM statements ORDER BY end DESC")
        return self.inside("Settings", "Settings", pages.settings(self.person, last, bool(self.bot.services.box), self.store.get("profile"), self.token,
                           self.bot.gmails, self.cfg.max_gmails, self.house.google.ready, bool(self.cfg.chat), self.person["id"] == self.house.cfg.owner_id,
                           (self.store.get("weekly", True), self.bot.scanner.next_day()) if self._can_scan() else None,
                           self.store.get("mail_alerts", True),
                           self.house.backup_state() if self.person["id"] == self.house.cfg.owner_id else None), 800)

    def recovery(self):
        """The owner's code for opening the backups."""
        if self.person["id"] != self.house.cfg.owner_id or not self.house.backup:
            return missing()
        self.store.log("recovery code shown")
        return self.inside("Settings", "Recovery code", pages.recovery(self.house.recovery_code()), 640)

    # the owner's set-up page --------------------------------------------------

    def _site(self):
        return address(self.house, self.headers.get("Host", ""))

    def setup(self, notice="", code=200):
        if self.person["id"] != self.house.cfg.owner_id:
            return missing()                              # guests don't learn it exists
        body = pages.setup(self.token, self._site(), bool(self.house.cfg.google_client_id))
        return self.inside("Settings", "Set up Gmail", body, 720, notice, code)

    def save_setup(self):
        if self.person["id"] != self.house.cfg.owner_id:
            return missing()
        client_id, secret = self.form.get("client_id", "").strip(), self.form.get("secret", "").strip()
        if not re.fullmatch(r"[\w-]{10,120}\.apps\.googleusercontent\.com", client_id, re.A):
            return self.setup("That client ID doesn’t look right. It ends in .apps.googleusercontent.com.", 400)
        if not re.fullmatch(r"[\w-]{10,120}", secret, re.A) or not self._site():
            return self.setup("That client secret doesn’t look right. Copy it again from Google.", 400)
        self.house.set_google(client_id, secret, self._site())
        self.store.log("Google codes saved")
        return go("/setup")

    def export(self):
        tables = "charges statements subscriptions leaks companies approvals jobs proof needs reminders spotted clues activity".split()
        out = {t: [dict(r) for r in self.store.all(f"SELECT * FROM {t} ORDER BY rowid")] for t in tables}
        out["account"] = {**dict(self.person), "details": self.store.get("profile")}
        return Reply(json.dumps(out, indent=2, ensure_ascii=False), 200, "application/json", Content_Disposition='attachment; filename="tollbane-data.json"')

    def erase(self):
        row = self.store.one("SELECT company FROM subscriptions WHERE status='waiting' AND route!='self'")
        return self.inside("Settings", "Erase everything", pages.erase(self.token, row["company"] if row else ""), 720)

    def wipe(self):
        if self.worker.busy():
            raise Oops("Something is being sent right now. Press Stop first, or wait a minute, then erase.")
        self.bot.wipe()                                   # signs this person out everywhere too
        return go("/gone").cookie(SESSION, "", 0)

    def logout(self):
        self.house.accounts.sign_out(self.session)
        return go("/").cookie(SESSION, "", 0)
