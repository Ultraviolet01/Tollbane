"""Google sign-in, looking through Gmail, and sending from it: only what was approved, only from the connected account."""
import base64
import email
import json
import re
import threading
import time
from datetime import datetime, timedelta
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit
from types import SimpleNamespace

import pytest

from test_web import ADA, BEN, OWNER, Browser, Telegram, sign_in, with_phone
from tollbane import gmail, lock, web
from tollbane.ai import AIError
from tollbane.config import Config
from tollbane.demo import SAMPLE
from tollbane.gmail import READ, SEND
from tollbane.house import House
from tollbane.services import ServiceError

YES = "Your membership has been cancelled. Your reference is FG48213."
b64 = lambda t: base64.urlsafe_b64encode(t.encode()).decode().rstrip("=")


@pytest.fixture
def google(clock, monkeypatch):
    monkeypatch.setattr(gmail, "PACE", 0)
    monkeypatch.setattr(gmail, "WAITS", (0.01, 0.01))
    class H(BaseHTTPRequestHandler):
        def go(self):
            body = self.rfile.read(int(self.headers["Content-Length"] or 0))
            path, query = unquote(urlsplit(self.path).path), {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            code, out = 200, {}
            user = (self.headers["Authorization"] or "").removeprefix("Bearer acc-")
            box = [m for m in H.box if m["to"] in ("", user)]
            if path == "/token":
                form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                H.tokens.append(form)
                if form["grant_type"] == "authorization_code":
                    out = {"access_token": "acc", "scope": H.scope, "id_token": f"h.{b64(json.dumps({'sub': 'id-' + H.who, 'email': H.who, 'email_verified': True, 'name': 'Ada Obi'}))}.s"}
                    if H.lasting:
                        out["refresh_token"] = "ref-" + H.who
                else:
                    who = form["refresh_token"].removeprefix("ref-")
                    code, out = 400 if who in H.gone else H.refresh, {"access_token": "acc-" + who, "expires_in": 3600}
            elif path == "/revoke":
                H.revoked.append(parse_qs(body.decode())["token"][0])
            elif path.endswith("/send"):
                H.sent.append(email.message_from_bytes(base64.urlsafe_b64decode(json.loads(body)["raw"]), policy=default))
                H.senders.append(user)
                code, out = H.sending, {"id": f"g{len(H.sent)}", "threadId": f"th{len(H.sent)}"}
            elif path.endswith("/messages"):
                H.searches.append(query["q"])
                tags = re.findall(r'subject:"(TB-\w+)"', query["q"])
                out = {"messages": [{"id": m["id"]} for m in reversed(box) if (any(t in m["subject"] for t in tags) if tags else m["receipt"])]}
            elif "/threads/" in path:
                out = {"messages": [{"id": m["id"]} for m in box if m["thread"] == path.rsplit("/", 1)[1]]}
            else:
                m = next(m for m in box if m["id"] == path.rsplit("/", 1)[1])
                H.opened.append(m["id"])
                part = {"mimeType": m["kind"], "body": {"data": b64(m["text"])}}
                out = {"id": m["id"], "threadId": m["thread"], "internalDate": str(m["at"] * 1000),
                       "payload": {"mimeType": "multipart/alternative", "headers": [{"name": "From", "value": m["from"]}, {"name": "Subject", "value": m["subject"]}, *([{"name": "Authentication-Results", "value": m["checks"]}] if m["checks"] else [])], "parts": [part]}}
            if "/gmail/v1/" in path and H.old:           # the pass has run out, whatever we think
                H.old.pop()
                H.sent, code, out = H.sent[:-1] if path.endswith("/send") else H.sent, 401, {"error": {"code": 401}}
            if self.command == "GET" and H.too_fast:
                H.too_fast.pop()
                code, out = 403, {"error": {"code": 403, "errors": [{"reason": "rateLimitExceeded"}]}}
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_GET = do_POST = go

        def log_message(self, *_):
            pass
    H.tokens, H.revoked, H.sent, H.box, H.searches, H.opened = [], [], [], [], [], []
    H.too_fast, H.gone, H.senders, H.old = [], set(), [], []
    H.who, H.scope, H.refresh, H.sending, H.lasting = "ada@gmail.com", f"openid email profile {READ} {SEND}", 200, 200, True

    def arrive(sender, subject, text, days_ago=0, receipt=True, thread="", kind="text/plain", checks=None, to=""):
        H.box.append({"id": f"m{len(H.box)}", "thread": thread or f"t{len(H.box)}", "from": sender, "subject": subject, "text": text, "receipt": receipt, "kind": kind, "to": to,
                      "checks": f"mx.google.com; dkim=pass; dmarc=pass (p=REJECT) header.from={sender.split('@')[1].strip('>')}" if checks is None else checks,
                      "at": int((clock() - timedelta(days=days_ago)).timestamp())})
    H.arrive = arrive
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{s.server_port}"
    yield H
    s.shutdown()


class Reader:
    """Stands in for Claude: reads the simple receipts these tests write. `lies` are added to every answer."""
    lies, down, said = [], False, []                      # `said` is what it answers about each notice()

    def read_receipts(self, emails):
        if self.down:
            raise AIError("daily limit reached")
        out = []
        for i, m in enumerate(emails, 1):
            hit = re.search(r"(\w+) (charged|will charge) you (?:USD|\$) ?([\d.]+) (monthly|yearly|once)(?: on (\S+))?", m["text"])
            if hit:
                out.append({"email": i, "kind": "charge" if hit[2] == "charged" else "upcoming", "company": hit[1], "amount": hit[3], "currency": "USD",
                            "every_days": {"monthly": 30, "yearly": 365, "once": 0}[hit[4]], "date": hit[5] or "", "in_days": -1})
            hit = re.search(r"#(\d+)$", m["text"])
            if hit:
                out.append({"email": i, "amount": "", "currency": "", "every_days": 0, "date": "", "in_days": -1, **self.said[int(hit[1])]})
        return out + self.lies

    def find_contact(self, company):
        return {}

    def wants(self, text):
        return []

    def agrees_cancelled(self, text):
        return True


def build(tmp_path, clock, google, mode="live", **more):
    h = House(Config(**{**dict(data_dir=tmp_path / "d", mode=mode, guests=mode, owner_id=OWNER, signups="open", site_url="https://t.example/", google_client_id="cid", google_client_secret="sec",
                               google_token_url=google.url + "/token", google_revoke_url=google.url + "/revoke", gmail_url=google.url), **more}), Telegram(quiet=True), clock)
    h.ai = h.owner.bot.services.ai = Reader()
    return with_phone(h)


@pytest.fixture
def house(tmp_path, clock, google):
    return build(tmp_path, clock, google)


def start(b, path="/google"):
    return {k: v[0] for k, v in parse_qs(urlsplit(b.get(path, follow=False).where).query).items()}


def with_google(house, b=None, path="/google"):
    b = b or Browser(house)
    asked = start(b, path)
    return b.get(f"/gmail/back?state={asked['state']}&code=abc")


def me(house, address="ada@gmail.com"):
    return house.app(house.accounts.by_google("id-" + address)["id"])


def finish_scan(house, app):
    app.bot.scanner.thread.join(10)
    assert not app.bot.scanner.busy


def ready(house, address="ada@gmail.com"):
    """Signed in with Google, with something to cancel and a contact."""
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.upload(SAMPLE.read_bytes()) if b.get("/add") else None
    b.get("/account").post("/account", name="Ada Obi", email=address)
    b.post("/sub/1/contact", contact="help@fitgym.com")
    return b, app


def approve(b, app, answer="yes"):
    b.post("/sub/1/route", route="gmail")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    page = b.text
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer=answer)
    return page


# signing in -----------------------------------------------------------------------------------------

def test_google_signs_in_connects_gmail_and_scans_by_itself(house, google):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 40)
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 10)
    b = Browser(house).get("/login")
    assert "Connect Gmail" in b.text and "Continue with Telegram" in b.text and "t.me" not in b.text
    asked = start(b)
    assert asked["scope"] == f"openid email profile {READ} {SEND}" and asked["redirect_uri"] == "https://t.example/gmail/back" and asked["code_challenge_method"] == "S256"
    b = with_google(house, b)
    assert web.SESSION in b.cookies and ("small print" in b.text or "$191.88" in b.text)
    app = me(house)
    finish_scan(house, app)
    assert "$191.88" in b.get("/found").text and "Checked 2 emails" in b.text
    b.get("/home")
    assert "1 charge needs you." in b.text and "ada@gmail.com" in b.text and "Scan now" in b.text
    assert [n in b.text for n in ("Overview", "Approvals", "Settings")] == [True] * 3
    assert "ref-ada" not in b.get("/export").text and not house.telegram.sent


def test_coming_back_is_the_same_account(house, google):
    with_google(house)
    first = me(house)
    google.lasting = False                                # Google gives the lasting permission only the first time
    b = with_google(house)
    assert me(house) is first and "Overview" in b.get("/home").text and len(house.accounts.everyone()) == 1
    google.who = "new@gmail.com"                          # never seen, and no lasting permission: ask properly
    b = Browser(house)
    asked = start(b)
    back = b.get(f"/gmail/back?state={asked['state']}&code=x", follow=False)
    assert "prompt=consent" in back.where and web.SESSION not in b.cookies


def test_telegram_first_must_still_connect_gmail(house, google):
    b = sign_in(house, ADA)
    assert "One more step:" in b.text
    for path in ("/home", "/approvals", "/settings", "/add", "/sub/1"):
        assert b.get(path, follow=False).where == "/connect"
    assert b.post("/scan", follow=False).where == "/connect"
    with_google(house, b)
    assert house.accounts.person(ADA)["google_id"] == "id-ada@gmail.com" and "Overview" in b.get("/home").text
    b2 = with_google(house)                               # from now on Google alone opens the same account
    assert "@u21" in b2.get("/settings").text


def test_only_the_browser_that_started_can_finish(house, google):
    a, thief = Browser(house), Browser(house)
    asked = start(a)
    assert "Nothing was" in thief.get(f"/gmail/back?state={asked['state']}&code=x").text and web.SESSION not in thief.cookies
    assert "Nothing was" in a.get("/gmail/back?state=wrong&code=x").text and not google.tokens
    asked = start(a)
    b = sign_in(house, ADA)
    b.cookies[web.GOOGLE] = a.cookies[web.GOOGLE]         # started signed out, finished signed in
    assert "Nothing was" in b.get(f"/gmail/back?state={asked['state']}&code=x").text and not google.tokens


def test_both_boxes_are_needed(house, google):
    for scope in (f"openid email {SEND}", f"openid email {READ}"):
        google.scope = scope
        assert "Both boxes" in with_google(house).text
    assert not house.accounts.everyone() and len(google.revoked) == 2
    b = Browser(house)
    assert b.get(f"/gmail/back?state={start(b)['state']}&error=access_denied").code == 400


def test_closed_and_full_houses(house, google):
    house.cfg.signups = "closed"
    assert "Not open" in with_google(house).text and not house.accounts.everyone()
    o = sign_in(house, OWNER)
    with_google(house, o)
    assert "Overview" in with_google(house).get("/home").text  # the owner, by Google


# changing Gmail and Telegram -------------------------------------------------------------------------

def link_telegram(house, b, who):
    b.get("/telegram?again=1")
    code = re.search(r"start=(\w+)", b.text)[1]
    house.type(who, f"/start {code}")
    number = re.search(r'class="number">(\d\d)<', b.get("/telegram").text)[1]
    house.tap(who, next(x["callback_data"] for x in house.telegram.sent[-1]["buttons"] if x["text"] == number))
    return b.get("/telegram")


def test_telegram_can_be_added_changed_and_removed(house, google):
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    assert "Optional" in b.get("/settings").text and app.cfg.chat == 0
    link_telegram(house, b, ADA)
    assert "@u21" in b.get("/settings").text and app.cfg.chat == ADA
    house.type(ADA, "/subs")
    assert house.telegram.to == ADA
    link_telegram(house, b, BEN)
    house.type(BEN, "/subs")
    assert house.telegram.to == BEN and app.cfg.chat == BEN
    n = len(house.telegram.sent)
    house.type(ADA, "/subs")                              # the old one no longer works
    assert len(house.telegram.sent) == n
    b.get("/settings").post("/telegram/off")
    house.type(BEN, "/subs")
    assert app.cfg.chat == 0 and len(house.telegram.sent) == n
    assert len(house.accounts.everyone()) == 1


def test_telegram_can_sign_in_to_a_google_account(house, google):
    b = with_google(house)
    link_telegram(house, b, ADA)
    other = Browser(house)
    other.get("/login?with=telegram")
    house.type(ADA, "/start " + re.search(r"start=(\w+)", other.text)[1])
    number = re.search(r'class="number">(\d\d)<', other.get("/login").text)[1]
    house.tap(ADA, next(x["callback_data"] for x in house.telegram.sent[-1]["buttons"] if x["text"] == number))
    assert "ada@gmail.com" in other.get("/login").get("/settings").text and len(house.accounts.everyone()) == 1


def test_two_accounts_of_one_person_become_one(house, google):
    house.type(OWNER, "/start")                           # the owner used the bot first
    house.owner.bot.take_statement("s.csv", SAMPLE.read_bytes())
    b = with_google(house)                                # and later came in with Google
    link_telegram(house, b, OWNER)
    assert "Fitgym" in b.get("/home").text and house.accounts.everyone() == [OWNER]
    assert house.owner.bot.services.gmail.address == "ada@gmail.com" and not google.revoked
    assert "Fitgym" in with_google(house).get("/home").text


def test_accounts_with_their_own_gmail_are_never_mixed(house, google):
    a = sign_in(house, ADA)
    with_google(house, a)
    google.who = "ben@gmail.com"
    b = with_google(house)
    assert "already has its own" in link_telegram(house, b, ADA).text
    assert house.accounts.person(ADA)["google_id"] == "id-ada@gmail.com" and me(house, "ben@gmail.com").cfg.chat == 0
    google.who = "ada@gmail.com"
    assert "already used" in with_google(house, b).text and me(house, "ben@gmail.com").bot.services.gmail.address == "ben@gmail.com"


def another(house, google, b, address):
    google.who = address
    return with_google(house, b, "/google?next=/settings")


def test_changing_gmail(house, google):
    b = with_google(house)
    app = me(house)
    assert "Disconnect" in b.get("/settings").text and "isn’t connected" in b.post("/gmail/remove", email="ben@gmail.com").text
    another(house, google, b, "ada2@gmail.com")
    text = b.get("/settings").text
    assert "ada@gmail.com" in text and "ada2@gmail.com" in text and me(house, "ada2@gmail.com") is app and not google.revoked
    b.post("/gmail/remove", email="ada@gmail.com")
    assert google.revoked == ["ref-ada@gmail.com"] and not house.accounts.by_google("id-ada@gmail.com")
    assert app.bot.services.gmail.addresses == ["ada2@gmail.com"] and "ada2@gmail.com" in b.get("/home").text
    google.who = "ada2@gmail.com"
    assert "Overview" in with_google(house).get("/home").text and len(house.accounts.everyone()) == 1        # the one that is left signs in


def test_erasing_tells_google(house, google):
    b = with_google(house)
    finish_scan(house, me(house))
    b.get("/erase").post("/erase")
    assert google.revoked == ["ref-ada@gmail.com"] and not house.accounts.everyone()
    assert b.get("/home", follow=False).where == "/login"


def test_an_older_database_still_opens(tmp_path, clock):
    import sqlite3
    from tollbane.accounts import Accounts
    c = sqlite3.connect(tmp_path / "site.db")
    c.executescript("CREATE TABLE people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL, joined_at TEXT NOT NULL); INSERT INTO people VALUES(21,'Ada','ada','x');"
                    "CREATE TABLE signins(id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, number INTEGER NOT NULL, state TEXT NOT NULL, person_id INTEGER, name TEXT, username TEXT, expires_at TEXT NOT NULL);")
    c.commit()
    a = Accounts(tmp_path / "site.db", clock)
    assert a.by_telegram(21)["id"] == 21 and a.person(21)["google_id"] is None and a.new_signin(21)


# scanning -------------------------------------------------------------------------------------------

def test_the_ai_is_not_believed_without_the_email(house, google):
    google.arrive("Spotify <no-reply@spotify.com>", "Receipt", "Spotify charged you $11.99 monthly", 3)
    base = {"email": 1, "kind": "charge", "company": "Spotify", "amount": "11.99", "currency": "USD", "every_days": 30, "date": "", "in_days": -1}
    Reader.lies = [{**base, "company": "Fitgym"}, {**base, "amount": "99.00"}, {**base, "currency": "GBP"}, {**base, "email": 9}, {**base, "amount": "free"}]
    try:
        with_google(house)
        finish_scan(house, me(house))
    finally:
        Reader.lies = []
    rows = me(house).store.all("SELECT * FROM charges")
    assert [(r["company"], r["cents"], r["currency"], r["source"]) for r in rows] == [("Spotify", 1199, "USD", "gmail")]


def test_what_a_scan_keeps_and_what_it_leaves(house, google, clock):
    google.arrive("Shop <a@shop.com>", "Your order receipt", "Shop charged you $80.00 once", 5)
    google.arrive("News <a@news.com>", "Our subscription news", "Lots of words and no price", 5)
    google.arrive("Cloudbox <a@cloudbox.com>", "Payment receipt", "<html><p>Cloudbox charged you $99.00 yearly</p></html>", 60, kind="text/html")
    google.arrive("Paper <a@paper.com>", "Your trial", "Paper will charge you $12.00 monthly on 2027-01-05", 1)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    assert [r["company"] for r in app.store.all("SELECT * FROM charges")] == ["Cloudbox"]
    assert "a year" in b.get("/found").text and "$99.00" in b.text
    note = app.store.one("SELECT * FROM reminders")
    assert note["due"] == "2027-01-03" and "Paper will charge you $12.00 on 2027-01-05" in note["text"]
    opened = len(google.opened)
    google.arrive("Cloudbox <a@cloudbox.com>", "Payment receipt", "Cloudbox charged you $5.00 monthly", 0)
    b.get("/home").post("/scan")
    finish_scan(house, app)
    assert len(google.opened) == opened + 1               # old emails are not read again


def test_a_receipt_and_the_bank_line_are_one_payment(house, google):
    for days in (29, 60, 90):
        google.arrive("Fitgym <a@fitgym.com>", "Receipt", "Fitgym charged you $40.00 monthly", days)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(SAMPLE.read_bytes())
    b.get("/home").post("/scan")
    finish_scan(house, app)
    rows = app.store.all("SELECT * FROM charges WHERE company='Fitgym'")
    assert len(rows) == 3 and {r["source"] for r in rows} == {"statement"}
    assert not app.store.one("SELECT 1 FROM leaks l JOIN subscriptions s ON s.id=l.sub_id WHERE s.company='Fitgym' AND l.kind='duplicate'")


def test_scanning_from_the_chat(house, google):
    b = sign_in(house, ADA)
    house.type(ADA, "/scan")
    assert "isn't connected yet" in house.telegram.sent[-1]["text"]
    with_google(house, b)
    app = house.app(ADA)
    finish_scan(house, app)
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 2)
    house.type(ADA, "/scan")
    finish_scan(house, app)
    said = [m["text"] for m in house.telegram.sent]
    assert any("I checked 1 email in your Gmail" in t for t in said) and any("Netflix" in t for t in said)


def test_when_a_scan_goes_wrong_it_says_so(house, google, monkeypatch):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 2)
    monkeypatch.setattr(Reader, "down", True)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    assert "stopped early" in b.get("/scan").text and "allowance" in b.text and not app.busy()
    monkeypatch.setattr(Reader, "down", False)
    b.post("/scan")                                       # nothing was marked as read, so nothing is lost
    finish_scan(house, app)
    assert app.store.one("SELECT 1 FROM charges")


# sending and hearing back ----------------------------------------------------------------------------

def test_nothing_leaves_before_the_yes_and_then_exactly_once(house, google, clock):
    b, app = ready(house)
    assert "ada@gmail.com" in approve(b, app, "no")
    clock.forward(seconds=60)
    house.tick()
    assert not google.sent
    approve(b, app)
    assert "in a moment." in b.text and not google.sent
    clock.forward(seconds=16)
    house.tick()
    house.tick()
    asked = json.loads(app.store.one("SELECT payload FROM approvals ORDER BY id DESC")["payload"])
    assert len(google.sent) == 1 and google.sent[0]["To"] == "help@fitgym.com" and google.sent[0]["From"] == "Ada Obi <ada@gmail.com>"
    assert google.sent[0]["Subject"] == asked["subject"] and google.sent[0].get_content().strip() == asked["body"].strip()


def test_the_companys_answer_is_found_in_gmail(house, google, clock):
    b, app = ready(house)
    approve(b, app)
    clock.forward(seconds=16)
    house.tick()
    tag = json.loads(app.store.one("SELECT payload FROM approvals ORDER BY id DESC")["payload"])["tag"]
    app.bot.services.gmail.boxes[0].looked = 0
    google.arrive("Ada <ada@gmail.com>", f"Please cancel [{tag}]", "Hello, " + YES, receipt=False, thread="th1")   # our own words prove nothing
    google.arrive("Fraud <help@fitgym-pay.com>", f"Re: [{tag}]", YES, receipt=False)
    house.tick()
    assert app.store.sub(1)["status"] == "waiting"
    app.bot.services.gmail.boxes[0].looked = 0
    google.arrive("Fitgym <help@fitgym.com>", "Your request", YES, receipt=False, thread="th1")   # no code in the subject, but the same conversation
    house.tick()
    assert app.store.sub(1)["status"] == "cancelled" and app.store.sub(1)["confirmed_by"] == "company" and ">Proven<" in b.get("/sub/1").text


def test_stop_changed_requests_and_other_accounts(house, google, clock):
    b, app = ready(house)
    approve(b, app)
    assert "Nothing was sent." in b.post("/job/1/stop").text
    approve(b, app)
    app.store.run("UPDATE approvals SET payload=replace(payload, 'help@fitgym.com', 'other@evil.com') WHERE status='approved'")
    clock.forward(seconds=16)
    house.tick()
    assert not google.sent and app.store.one("SELECT note FROM jobs ORDER BY id DESC")["note"].startswith("The request changed")
    approve(b, app)
    google.who = "someone@gmail.com"
    with_google(house, b)
    b.get("/settings").post("/gmail/remove", email="ada@gmail.com")        # a different Gmail since the yes
    clock.forward(seconds=16)
    house.tick()
    assert not google.sent and "no longer connected" in app.store.one("SELECT note FROM jobs ORDER BY id DESC")["note"]


def test_permission_taken_back(house, google, clock):
    b, app = ready(house)
    approve(b, app)
    google.refresh, app.bot.services.gmail.boxes[0].until = 400, 0
    clock.forward(seconds=16)
    house.tick()
    assert not google.sent and "connected again" in app.store.one("SELECT note FROM jobs ORDER BY id DESC")["note"]
    assert "Gmail is" in b.get("/home").text and "disconnected." in b.text


def test_an_unclear_send_is_never_repeated(house, google, clock):
    b, app = ready(house)
    approve(b, app)
    google.sending = 500
    clock.forward(seconds=16)
    for _ in range(4):
        house.tick()
        clock.forward(minutes=5)
    assert len(google.sent) == 1 and app.store.one("SELECT status FROM jobs ORDER BY id DESC")["status"] == "unknown"


def test_the_approvals_page(house, google, clock):
    b, app = ready(house)
    assert "Nothing is waiting" in b.get("/approvals").text
    b.post("/sub/1/route", route="gmail")
    assert "Cancel Fitgym" in b.get("/approvals").text and "Review" in b.text and "1 waiting for your yes" in b.get("/home").text
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="no")
    assert "Rejected" in b.get("/approvals?show=rejected").text and "Cancel Fitgym" in b.text
    approve(b, app)
    assert "Sending soon" in b.get("/approvals?show=approved").text
    b.post("/sub/2/contact", contact="a@streambox.com")
    b.post("/sub/2/route", route="gmail")
    clock.forward(hours=25)
    assert "Ran out" in b.get("/approvals?show=rejected").text and "Nothing is waiting" in b.get("/approvals?show=nonsense").text


def test_the_chat_can_approve_and_warns_about_another_address(house, google, clock):
    b, app = ready(house, address="ada@work.com")
    link_telegram(house, b, ADA)
    b.post("/sub/1/route", route="gmail")                 # asked on the website, answered in the chat
    house.type(ADA, "/approvals")
    m = house.telegram.sent[-1]
    assert "From:</b> ada@gmail.com" in m["text"] and "They may refuse" in m["text"]
    house.tap(ADA, next(x["callback_data"] for x in m["buttons"] if "Approve" in x["text"]))
    clock.forward(seconds=16)
    house.tick()
    assert len(google.sent) == 1


def test_header_tricks_in_a_name_go_nowhere(house, google):
    _, app = ready(house)
    pay = {"from": "ada@gmail.com", "to": "a@b.co", "name": "Ada\r\nBcc: x@y.z", "subject": "Hi\r\nBcc: x@y.z", "body": "x"}
    with pytest.raises(ServiceError):
        app.bot.services.gmail.send(pay)
    app.bot.services.gmail.send({**pay, "name": "Ada, <x@y.z>"})
    assert google.sent[0]["Bcc"] is None and len(google.sent[0]["From"].addresses) == 1


def test_practice_reads_gmail_but_never_sends_from_it(tmp_path, clock, google):
    h = build(tmp_path, clock, google, mode="practice")
    b, app = ready(h)
    assert "Practice company" in b.get("/sub/2/reach").text and "Practice mode" in b.text
    b.post("/sub/1/route", route="gmail")
    assert not app.store.one("SELECT 1 FROM approvals")
    with pytest.raises(lock.Locked):
        app.bot.draft(app.store.sub(1), "cancel", "gmail", "help@fitgym.com")
    b.post("/sub/1/route", route="email")
    a = app.store.one("SELECT * FROM approvals")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    clock.forward(seconds=16)
    h.tick()
    h.tick()
    assert app.store.sub(1)["status"] == "not_proven" and not google.sent


# the owner's codes ----------------------------------------------------------------------------------

def test_only_the_owner_can_save_the_codes(tmp_path, clock, google):
    off = dict(site_url="", google_client_id="", google_client_secret="")
    h = build(tmp_path, clock, google, **off)
    guest, owner = sign_in(h, ADA), sign_in(h, OWNER)
    good = {"client_id": "123456789012-abcdef.apps.googleusercontent.com", "secret": "GOCSPX-verysecret"}
    assert guest.get("/setup").code == 404 and "/setup" not in guest.get("/settings").text
    assert guest.post("/setup", **good).code == 404 and not h.google_file.exists()
    assert "https://x.example/gmail/back" in owner.get("/settings").get("/setup").text
    assert owner.post("/setup", client_id="nope", secret="x").code == 400
    assert "codes are saved" in owner.post("/setup", **good).text and good["secret"] not in owner.text
    assert h.google_file.stat().st_mode & 0o777 == 0o600 and good["secret"] not in owner.get("/export").text
    asked = start(owner)
    assert asked["client_id"] == good["client_id"] and asked["redirect_uri"] == "https://x.example/gmail/back" and "Connect Gmail" in Browser(h).get("/login").text
    assert guest.get("/home", follow=False).where == "/connect"
    again = build(tmp_path, clock, google, **off)         # still there after a restart
    assert again.google.ready and again.app(BEN).bot.services.gmail.google.cfg.google_client_secret == good["secret"]


def test_the_configured_address_beats_the_host_header(house):
    b = sign_in(house, OWNER)
    assert "https://t.example/gmail/back" in b.get("/setup").text and 'content="https://t.example/static/preview.jpg"' in b.get("/").text


# the weekly scan -------------------------------------------------------------------------------------

def test_it_looks_again_every_week_and_only_speaks_if_there_is_news(house, google, clock):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 3)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    link_telegram(house, b, ADA)
    assert "Next one 3 January" in b.get("/home").text and "Next one 3 January" in b.get("/settings").text
    first, said = app.bot.scanner.thread, len(house.telegram.sent)
    clock.forward(days=6, hours=23)
    house.tick()
    assert app.bot.scanner.thread is first                # not yet
    clock.forward(hours=2)
    house.tick()
    finish_scan(house, app)
    assert app.bot.scanner.thread is not first and len(house.telegram.sent) == said   # nothing new, so no message
    clock.forward(days=7)
    google.arrive("Hulu <info@hulu.com>", "Your receipt", "Hulu charged you $7.99 monthly", 1)
    house.tick()
    finish_scan(house, app)
    text = "".join(m["text"] for m in house.telegram.sent[said:])
    assert "weekly scan found something" in text and "Hulu" in text and "Hulu" in b.get("/home").text


def test_the_weekly_scan_can_be_turned_off(house, google, clock):
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    first = app.bot.scanner.thread
    assert "Turn on" in b.get("/settings").post("/weekly", on="no").text
    clock.forward(days=20)
    house.tick()
    assert app.bot.scanner.thread is first
    assert "Turn off" in b.get("/settings").post("/weekly", on="yes").text
    house.tick()
    finish_scan(house, app)
    assert app.bot.scanner.thread is not first


def test_a_failed_scan_waits_a_day_before_trying_again(house, google, clock, monkeypatch):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 3)
    monkeypatch.setattr(Reader, "down", True)
    with_google(house)
    app = me(house)
    finish_scan(house, app)
    first = app.bot.scanner.thread
    for _ in range(3):
        house.tick()
    assert app.bot.scanner.thread is first
    monkeypatch.setattr(Reader, "down", False)
    clock.forward(days=1, minutes=1)
    house.tick()
    finish_scan(house, app)
    assert app.store.one("SELECT 1 FROM charges")


def test_it_looks_right_after_a_cancelled_plan_would_have_charged(house, google, clock):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 28)     # so the next one is due in 2 days
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/sub/1/reach")
    app.store.run("UPDATE subscriptions SET status='cancelled', confirmed_at=?, confirmed_by='company'", app.store.now())
    first = app.bot.scanner.thread
    clock.forward(days=5)
    house.tick()
    assert app.bot.scanner.thread is first
    clock.forward(days=1)                                 # 2 days, plus 4 for the charge to arrive
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 0)
    house.tick()
    finish_scan(house, app)
    assert app.bot.scanner.thread is not first and "New charge" in b.get("/home").text and "To my bank," in b.post("/sub/1/dispute").text
    again = app.bot.scanner.thread
    house.tick()
    assert app.bot.scanner.thread is again                # once, not on every tick


def test_waking_up_from_outside(house, google, monkeypatch):
    import urllib.request
    from tollbane import app as main
    monkeypatch.setattr(main.time, "sleep", lambda s: None)
    s = main.server(house, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    with urllib.request.urlopen(f"http://127.0.0.1:{s.server_port}/wake") as r:
        assert r.status == 200 and r.read() == b"ok"
    s.shutdown()


def test_the_background_work_survives_a_hanging_command(house, google, monkeypatch):
    """Seen on the real Sprite: it fell asleep during `sprite-env keep-awake`, and the worker never came back."""
    import subprocess
    from types import SimpleNamespace
    from tollbane import app as main
    asked = []

    def run(words, **_):
        asked.append(words[1])
        if len(asked) == 1:
            raise subprocess.TimeoutExpired(words, 10)
        return SimpleNamespace(returncode=1, stdout=json.dumps({"sprite_url": "http://127.0.0.1:9"}).encode())
    monkeypatch.setattr(main.shutil, "which", lambda _: "sprite-env")
    monkeypatch.setattr(main.subprocess, "run", run)
    monkeypatch.setattr(house, "held", SimpleNamespace(clear=lambda: None, wait=lambda s: None))
    monkeypatch.setattr(main, "_has_keep_awake", True)
    for _ in range(3):
        monkeypatch.setattr(main, "_awake_until", 0)
        main.keep_awake(house)
    assert asked == ["keep-awake", "info", "keep-awake", "info", "info"]     # it asks again after hanging, and stops once it knows
    ticks = []

    def tick():
        ticks.append(1)
        if len(ticks) > 2:
            raise SystemExit
        raise RuntimeError("anything")
    monkeypatch.setattr(house.owner, "tick", tick)
    monkeypatch.setattr(main.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit):
        house.owner.ticker()
    assert len(ticks) == 3


def test_an_interrupted_scan_carries_on_by_itself(house, google, clock):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 3)
    with_google(house)
    app = me(house)
    finish_scan(house, app)
    app.store.run("DELETE FROM charges")
    app.store.run("DELETE FROM mail_seen")
    app.store.put("scan", {**app.store.get("scan"), "state": "running", "at": app.store.now()})   # as a restart leaves it
    house.tick()
    assert app.bot.scanner.state["state"] == "stopped"
    clock.forward(minutes=3)
    house.tick()
    finish_scan(house, app)
    assert app.store.one("SELECT 1 FROM charges") and app.bot.scanner.state["state"] == "done"


def test_people_are_told_about_googles_warning(house, google):
    b = Browser(house).get("/login")
    assert "Google hasn’t verified this app" in b.text and "Back to safety" in b.text
    assert "Google hasn’t verified this app" in sign_in(house, ADA).text


def test_the_scan_slows_down_when_google_asks(house, google, clock):
    """Seen with a real Gmail: Google answers 403 after about 300 emails in a minute."""
    for n in range(8):
        google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 3 + 30 * n)
    google.too_fast = [1, 1]
    with_google(house)
    app = me(house)
    finish_scan(house, app)
    assert app.bot.scanner.state["state"] == "done" and not app.bot.scanner.state["note"]
    assert app.store.one("SELECT count(*) AS n FROM charges")["n"] == 8
    google.too_fast = [1] * 1000
    app.bot.scanner.start(background=False)
    assert app.bot.scanner.state["state"] == "failed" and "slow down" in app.bot.scanner.state["note"]


# trials, plans and notices ---------------------------------------------------------------------------

def notice(google, subject, text, days_ago=1, sender="Canva <no-reply@canva.com>", kind="", checks=None, html="", to="", **said):
    Reader.said.append({"kind": kind or "trial", "company": "Canva", **said})
    google.arrive(sender, subject, f"{html}{text} #{len(Reader.said) - 1}", days_ago, kind="text/html" if html else "text/plain", checks=checks, to=to)


def scanned(house, b=None):
    b = b or with_google(house)
    app = me(house)
    finish_scan(house, app)
    return b, app


def test_a_free_trial_with_no_price_is_shown_and_warned_about(house, google, clock):
    notice(google, "Your free trial has started", "Your Canva trial ends in 7 days.", 1, in_days=7)
    b, app = scanned(house)
    row = app.store.one("SELECT * FROM spotted")
    assert (row["kind"], row["ends"], row["cents"]) == ("trial", "2027-01-02", None)
    assert "Free trial ends 2 Jan. Price not shown." in b.get("/found").text
    assert "1 free trial to check." in re.sub(r"(<[^>]+>|\s)+", " ", b.get("/home").text) and "In 6 days" in b.text and "$0" not in b.text
    note = app.store.one("SELECT * FROM reminders")
    assert note["due"] == "2026-12-31" and "The price isn't shown" in note["text"]


def test_a_date_or_price_the_email_does_not_show_is_not_believed(house, google):
    notice(google, "Your free trial has started", "Enjoy your Canva trial.", 1, in_days=7, date="2027-01-09", amount="12.99", currency="USD")
    notice(google, "Trial news", "Buy a Figma sofa.", 1, company="Notion")            # another company
    notice(google, "Your subscription", "Welcome to Figma.", 1, company="Figma")      # says nothing about a trial
    b, app = scanned(house)
    rows = app.store.all("SELECT * FROM spotted")
    assert [(r["company"], r["ends"], r["cents"]) for r in rows] == [("Canva", "", None)]
    assert "End date not shown" in b.get("/home").text and not app.store.one("SELECT 1 FROM reminders")


def test_two_emails_about_one_trial_are_put_together(house, google, clock):
    notice(google, "Your trial", "Your 30-day Canva trial has started. Then $12.99 a month.", 20, in_days=30, amount="12.99", currency="USD", every_days=30)
    notice(google, "Your trial ends soon", "Your Canva trial ends on January 6, 2027.", 1, date="2027-01-06")
    b, app = scanned(house)
    row = app.store.one("SELECT * FROM spotted")
    assert row["ends"] == "2027-01-06" and row["cents"] == 1299
    assert "Free trial ends 6 Jan. Then $12.99 a month." in b.get("/home").text
    assert app.store.one("SELECT count(*) n FROM reminders")["n"] == 1 and app.store.one("SELECT due FROM reminders")["due"] == "2027-01-04"


def test_finished_and_paid_trials_are_not_shown(house, google, clock):
    notice(google, "Your trial", "Your Canva trial ends in 7 days.", 5, in_days=7)
    notice(google, "Trial cancelled", "Your Canva trial was cancelled.", 2, kind="ended")
    notice(google, "Your trial", "Your Netflix trial ends in 7 days.", 9, "Netflix <a@netflix.com>", company="Netflix", in_days=7)
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 1)
    notice(google, "Your trial", "Your Figma trial ends in 7 days.", 90, "Figma <a@figma.com>", company="Figma", in_days=7)
    b, app = scanned(house)
    from tollbane import spots
    assert spots.visible(app.store) == [] and "Netflix" in b.get("/home").text and "Trials" not in b.text


def test_price_rises_plans_and_failed_payments(house, google):
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 20)
    notice(google, "Price change", "The Netflix price is now $17.99 from 5 February.", 1, "Netflix <a@netflix.com>", kind="price_up", company="Netflix", amount="17.99", currency="USD", every_days=30, date="2027-02-05")
    notice(google, "Welcome to Canva Premium", "Your Canva plan is active.", 40, kind="plan")
    notice(google, "Payment failed", "Your Figma payment failed. $15.00 is due.", 3, "Figma <a@figma.com>", kind="failed", company="Figma", amount="15.00", currency="USD")
    notice(google, "Payment failed", "Your Netflix payment failed.", 30, "Netflix <a@netflix.com>", kind="failed", company="Netflix")     # and then it worked
    b, app = scanned(house)
    text = b.get("/home").text
    assert "Price goes up to $17.99 a month on 5 Feb." in text
    assert "says you have a plan. Price not shown." in text and "A payment failed on 24 Dec, so you may still have this plan. $15.00." in text
    assert "A payment failed on 27 Nov" not in text
    assert text.index("Price goes up") < text.index("Needs a decision") < text.index("You may also have these")


def test_cancelling_and_keeping_a_trial(house, google, clock):
    notice(google, "Your trial", "Your Canva trial ends in 7 days.", 0, in_days=7)
    notice(google, "Your trial", "Your Figma trial ends in 7 days.", 0, "Figma <a@figma.com>", company="Figma", in_days=7)
    b, app = scanned(house)
    ids = {r["company"]: r["id"] for r in app.store.all("SELECT * FROM spotted")}
    b.get("/home").post(f"/spot/{ids['Figma']}/keep")
    assert "Figma" not in b.get("/home").text and "Canva" in b.text
    b.post(f"/spot/{ids['Canva']}/cancel")
    sub = app.store.one("SELECT * FROM subscriptions")
    assert sub["company"] == "Canva" and sub["cents"] == 0 and sub["next_bill"] == "2027-01-03"
    assert b.get("/home").text.count(">Canva<") == 1                             # not on the page twice
    app.store.run("UPDATE subscriptions SET status='cancelled', confirmed_at=?, confirmed_by='company'", app.store.now())
    assert "Free trial" not in b.get("/home").text and "Canva" in b.text and "$0.00" not in b.get(f"/sub/{sub['id']}").text
    sent = len(house.telegram.sent)
    clock.forward(days=6)
    house.tick()
    assert not any("Cancel before then" in m["text"] for m in house.telegram.sent[sent:])
    google.arrive("Canva <a@canva.com>", "Receipt", "Canva charged you $12.99 monthly", 0)
    app.bot.scanner.start(background=False)
    assert app.store.one("SELECT cents FROM subscriptions")["cents"] == 1299 and "Charged you again after cancelling" in b.get("/home").text
    assert b.post("/spot/999/keep").code == 404


def test_other_people_cannot_touch_my_trials(house, google):
    notice(google, "Your trial", "Your Canva trial ends in 7 days.", 0, in_days=7)
    scanned(house)
    google.who, google.box = "ben@gmail.com", []
    other = with_google(house)
    assert other.get("/home").post("/spot/1/keep").code == 404
    assert not me(house).store.one("SELECT done FROM spotted")["done"]


def test_trials_in_the_chat(house, google):
    b = sign_in(house, ADA)
    notice(google, "Your trial", "Your Canva trial ends in 7 days.", 0, in_days=7)
    with_google(house, b)
    app = house.app(ADA)
    finish_scan(house, app)
    said = next(m for m in house.telegram.sent if "Free trial ends 3 Jan" in m["text"])
    assert not any("nothing new" in m["text"] for m in house.telegram.sent)
    house.type(ADA, "/subs")
    assert "Free trial ends 3 Jan" in house.telegram.sent[-1]["text"]
    house.tap(ADA, said["buttons"][0][1]["callback_data"] if isinstance(said["buttons"][0], list) else said["buttons"][1]["callback_data"])
    assert "Keeping" in house.telegram.sent[-1]["text"] and app.store.one("SELECT done FROM spotted")["done"]


def test_old_emails_are_read_again_when_a_scan_learns_more(house, google, clock):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 3)
    b, app = scanned(house)
    app.store.put("looks_for", 1)
    opened = len(google.opened)
    house.tick()
    finish_scan(house, app)
    assert len(google.opened) == opened + 1 and app.store.one("SELECT count(*) n FROM charges")["n"] == 1
    house.tick()
    assert not app.bot.scanner.busy and len(google.opened) == opened + 1


def test_reading_dates_in_an_email():
    from datetime import date
    from tollbane.spots import end_day
    sent, d = date(2026, 12, 20), date(2027, 1, 5)
    for text in ("ends January 5", "ends Jan. 5th, 2027", "on 5 January 2027", "by 05/01/2027", "by 1/5/27", "on 2027-01-05"):
        assert end_day(text, sent, d, -1) == d, text
    for text in ("ends soon", "January 15", "Jan 5:30 pm", "15 January"):
        assert end_day(text, sent, d, -1) is None, text
    for text, n in (("ends in 7 days", 7), ("your 7-day free trial", 7), ("a two week trial", 14), ("one month free trial", 31), ("in 48 hours", 2), ("ends tomorrow", 1), ("ends today", 0)):
        assert (end_day(text, sent, None, n) - sent).days == n, text
    assert end_day("ends in 7 days", sent, None, 30) is None and end_day("ends in 7 days", sent, None, -1) is None and end_day("January 5", sent, date(2029, 1, 5), -1) is None


def test_a_plan_name_does_not_make_another_company(house, google, clock):
    notice(google, "Payment failed", "Your Spotify Premium payment failed.", 3, "Spotify <a@spotify.com>", kind="failed", company="Spotify Premium")
    google.arrive("Spotify <a@spotify.com>", "Receipt", "Spotify charged you $11.99 monthly", 1)
    notice(google, "Your trial", "Your Canva Pro trial has started.", 5, company="Canva Pro")
    notice(google, "Your trial", "Your Canva trial ends in 7 days.", 0, in_days=7)
    b, app = scanned(house)
    text = b.get("/home").text
    assert "A payment failed" not in text and text.count("Free trial") == 1 and "ends 3 Jan" in text
    b.post(f"/spot/{app.store.one("SELECT id FROM spotted WHERE company_key='canva'")['id']}/cancel")
    clock.forward(days=8)
    google.arrive("Canva <a@canva.com>", "Receipt", "Canva charged you $12.99 monthly", 0)
    app.bot.scanner.start(background=False)
    rows = app.store.all("SELECT * FROM subscriptions WHERE company LIKE 'Canva%'")
    assert len(rows) == 1 and rows[0]["cents"] == 1299


# who bills, fees and cancel links --------------------------------------------------------------------

PAID = dict(kind="charge", amount="12.99", currency="USD", every_days=30)


def reach(house, b, company="Canva"):
    app = me(house)
    if not app.store.get("profile"):
        b.get("/account").post("/account", name="Ada Obi", email="ada@gmail.com")
    sub = app.store.one("SELECT * FROM subscriptions WHERE company LIKE ?", company + "%")
    return app, sub, b.post(f"/sub/{sub['id']}/cancel").text


def test_apple_bills_it_so_the_company_is_never_emailed(house, google, clock):
    notice(google, "Your receipt from Apple", "Canva: Design. Monthly $12.99", 3, "Apple <no_reply@email.apple.com>", **PAID)
    notice(google, "Thanks for paying", "Canva Pro receipt $12.99", 2, **PAID)             # the app's own email about the same payment
    b, app = scanned(house)
    assert "Paid through Apple" in b.get("/home").text
    app, sub, text = reach(house, b)
    assert "with Apple." in text and "apps.apple.com/account/subscriptions" in text and "Send from your Gmail" not in text
    assert not app.store.one("SELECT 1 FROM activity WHERE action='contact search'")
    b.post(f"/sub/{sub['id']}/contact", contact="help@canva.com")
    said = b.post(f"/sub/{sub['id']}/route", route="gmail").text                           # even if somebody asks for it directly
    assert "only Apple can stop them" in said and not app.store.one("SELECT 1 FROM approvals") and not google.sent
    b.post(f"/sub/{sub['id']}/self")
    assert "Open Apple" in b.get(f"/sub/{sub['id']}").text
    b.post(f"/sub/{sub['id']}/paste", text="Your subscription has been cancelled. You can use Canva until 3 January 2027.")
    assert app.store.sub(sub["id"])["status"] == "cancelled" and app.store.sub(sub["id"])["confirmed_by"] == "user"


def test_saying_it_is_not_through_apple(house, google, clock):
    notice(google, "Your receipt from Apple", "Canva. Monthly $12.99", 3, "Apple <no_reply@email.apple.com>", **PAID)
    b, app = scanned(house)
    app, sub, text = reach(house, b)
    assert "I’ll do it myself" in b.post(f"/sub/{sub['id']}/direct").text and "with Apple" not in b.text


def test_a_store_name_alone_proves_nothing(house, google):
    from datetime import date
    from tollbane import billing
    for n, (sender, text, checks) in enumerate([
            ("Apple <no_reply@email.apple.com>", "Canva receipt $12.99", ""),                                      # Gmail didn't confirm the sender
            ("Apple <no_reply@email.apple.com>", "Canva receipt $12.99", "mx.google.com; dmarc=fail header.from=email.apple.com"),
            ("Apple <no_reply@email.apple.com>", "Canva receipt $12.99", "evil.example; dmarc=pass header.from=email.apple.com"),
            ("Apple <no_reply@apple-billing.com>", "Canva receipt $12.99", None),
            ("Canva <a@canva.com>", "Canva receipt $12.99. If you subscribed through Apple, cancel there.", None),
            ("Canva <a@canva.com>", "Canva receipt $12.99. Paid with Apple Pay.", None),
            ("AWS <no-reply-aws@amazon.com>", "Amazon Web Services Canva $12.99", None)]):
        google.box = []
        google.arrive(sender, "Receipt", text, checks=checks)
        m = {"from": sender, "text": text, "domain": billing.verified(sender, google.box[0]["checks"])}
        assert billing.biller(m, text) == "direct", text
    for sender, text, want in (("Google Play <googleplay-noreply@google.com>", "", "google"), ("PayPal <service@intl.paypal.com>", "", "paypal"), ("x <a@amazon.co.uk>", "Prime", "amazon"),
                               ("Canva <a@canva.com>", "You are billed through the App Store.", "apple"), ("Canva <a@canva.com>", "Payment method: PayPal", "paypal"), ("Google <payments-noreply@google.com>", "", "direct")):
        assert billing.biller({"from": sender, "domain": sender.split("@")[1].strip(">")}, text) == want, sender


def test_paypal_means_two_steps(house, google):
    notice(google, "Receipt for your payment", "You paid $12.99 to Canva", 3, "PayPal <service@paypal.com>", **PAID)
    b, app = scanned(house)
    app, sub, text = reach(house, b)
    assert "Then stop it in PayPal too" in text and "paypal.com/myaccount/autopay" in text and "I’ll do it myself" in text


def test_a_bank_line_shows_the_store_too(house, google):
    google.box = []
    b, app = scanned(house)
    b.get("/add").upload(b"Date,Description,Amount\n" + b"".join(f"2026-{m}-03,GOOGLE *Spotify,-11.99\n".encode() for m in (10, 11, 12)))
    app, sub, text = reach(house, b, "Spotify")
    assert "with Google Play." in text


def test_fees_and_yearly_plans_are_pointed_out(house, google):
    notice(google, "Your receipt", "Canva $12.99. Annual plan, paid monthly.", 3, **PAID)
    notice(google, "Your receipt", "Figma $12.99. No cancellation fee, ever. No annual commitment.", 3, "Figma <a@figma.com>", company="Figma", **PAID)
    notice(google, "Your receipt", "Notion $96.00 for a year", 3, "Notion <a@notion.so>", company="Notion", kind="charge", amount="96.00", currency="USD", every_days=365)
    b, app = scanned(house)
    app, sub, text = reach(house, b)
    assert "leaving early may cost a fee" in text
    b.post(f"/sub/{sub['id']}/contact", contact="help@canva.com")
    assert "leaving early may cost a fee" in b.post(f"/sub/{sub['id']}/route", route="gmail").text and "Approve and send" in b.text
    assert "fee" not in re.sub(r"<[^>]+>", " ", reach(house, b, "Figma")[2]).lower()
    assert "You pay once a year" in reach(house, b, "Notion")[2]


def test_cancel_links_come_only_from_the_company(house, google):
    from tollbane import billing
    at = lambda company, domain, *links: billing.place({"domain": domain, "links": links}, company)
    cancel = ("Cancel subscription", "https://www.canva.com/settings/billing")
    assert at("Canva Pro", "mail.canva.com", ("Home", "https://canva.com"), ("Manage your plan", "https://canva.com/plan"), cancel) == ("link", cancel[1])
    assert at("Canva", "canva.com", ("Manage subscription", "https://canva.com/s?token=abc")) == ("mail", "")          # a private code
    assert at("Canva", "canva.com", ("Manage subscription", "https://canva.com/p/a8f3k29dk3l1")) == ("mail", "")
    assert at("Canva", "canva.com", ("Manage subscription", "https://click.mailer.net/x")) == ("mail", "")
    assert at("Canva", "stripe.com", ("Manage subscription", "https://billing.stripe.com/p/session")) == ("mail", "")
    assert at("Canva", "canva-billing.com", cancel) is None and at("Canva", "", cancel) is None and at("Canva", "evil.com", cancel) is None
    assert at("Canva", "canva.com", ("Unsubscribe", "https://canva.com/news"), ("View your design", "https://canva.com/d")) is None


def test_the_cancel_link_is_offered(house, google):
    link = '<p><a href="https://www.canva.com/settings/billing">Manage your subscription</a></p>'
    notice(google, "Your receipt", "Canva $12.99", 3, html=link, **PAID)
    notice(google, "Your receipt", "Figma $12.99", 3, "Figma <a@figma.com>", html='<a href="https://figma.com/x?key=SECRET99">Cancel plan</a>', company="Figma", **PAID)
    b, app = scanned(house)
    app, sub, text = reach(house, b)
    assert 'href="https://www.canva.com/settings/billing"' in text and "Their own page" in text and text.count("canva.com/settings/billing") == 2     # the button and its label, nowhere else
    text = reach(house, b, "Figma")[2]
    assert "mail.google.com/mail/?authuser=ada%40gmail.com#all/m1" in text and "SECRET99" not in text + b.get("/export").text


def test_the_same_in_the_chat(house, google):
    b = sign_in(house, ADA)
    notice(google, "Your receipt from Apple", "Canva. Monthly $12.99", 3, "Apple <no_reply@email.apple.com>", **PAID)
    with_google(house, b)
    app = house.app(ADA)
    finish_scan(house, app)
    app.bot.save_profile("Ada Obi", "ada@gmail.com")
    house.tap(ADA, "cancel:1")
    m = house.telegram.sent[-1]
    assert "Apple takes the payments for Canva" in m["text"] and [x["text"] for x in m["buttons"]] == ["✅ I've cancelled it", "It's not through Apple"]
    house.tap(ADA, "direct:1")
    assert "How does" in house.telegram.sent[-1]["text"] or "Here's how to reach" in house.telegram.sent[-1]["text"]


def test_links_in_plain_emails_are_read_cleanly(house, google):
    notice(google, "Your receipt", 'Canva $12.99. Manage your plan: "https://www.canva.com/plans".', 3, **PAID)
    b, app = scanned(house)
    assert app.store.one("SELECT value FROM clues WHERE kind='place'")["value"] == "https://www.canva.com/plans"
    from tollbane import billing
    assert not billing._plain('https://canva.com/plan"', "canva.com") and billing._plain("https://canva.com/my-plan", "canva.com")


def test_a_longer_company_name_is_the_same_company(house, google, clock):
    notice(google, "Your receipt", "Anthropic PBC $21.50", 24, "Anthropic <a@anthropic.com>", company="Anthropic PBC", kind="charge", amount="21.50", currency="USD", every_days=30)
    notice(google, "Renewal", "Your Anthropic plan renews on January 3, 2027.", 20, "Anthropic <a@anthropic.com>", company="Anthropic", kind="upcoming", date="2027-01-03")
    b, app = scanned(house)
    from tollbane import spots
    assert spots.visible(app.store) == []
    app.store.run("UPDATE spotted SET company_key='anthropicpbc'")                     # as an older version saved it
    app.store.put("looks_for", 3)
    app.bot.scanner.start(background=False)
    assert [r["company_key"] for r in app.store.all("SELECT * FROM spotted")] == ["anthropic"] and spots.visible(app.store) == []
    assert app.store.one("SELECT count(*) n FROM reminders")["n"] == 1


# more than one Gmail ---------------------------------------------------------------------------------

ADA2 = "ada2@gmail.com"


def two_boxes(house, google, *more):
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    another(house, google, b, ADA2)
    finish_scan(house, app)
    return b, app


def test_up_to_three_gmails(house, google):
    b, app = two_boxes(house, google)
    assert "You can connect up to 3" in b.get("/settings").text
    another(house, google, b, "ada3@gmail.com")
    assert "which is the most" in b.get("/settings").text
    assert "That’s the most" in another(house, google, b, "ada4@gmail.com").text and google.revoked == ["ref-ada4@gmail.com"]
    assert len(app.bot.services.gmail.addresses) == 3 and not house.accounts.by_google("id-ada4@gmail.com")
    google.who = ADA2
    other = with_google(house)                                                    # any of them signs in to the same account
    assert "ada3@gmail.com" in other.get("/settings").text and len(house.accounts.everyone()) == 1
    google.who = "ben@gmail.com"
    ben = with_google(house)
    google.who = ADA2
    assert "already used" in with_google(house, ben).text


def test_the_same_company_on_two_gmails_is_two_subscriptions(house, google, clock):
    for n in range(3):
        google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 5 + 30 * n, to="ada@gmail.com")
        google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 3 + 30 * n, to=ADA2)
        google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 5 + 30 * n, to=ADA2)    # forwarded from the first
    b, app = two_boxes(house, google)
    assert [(r["company"], r["last_charge"]) for r in app.store.all("SELECT * FROM subscriptions ORDER BY id")] == [("Netflix", "2026-12-22"), ("Netflix", "2026-12-24")]
    assert not app.store.one("SELECT 1 FROM leaks WHERE kind='duplicate'")
    text = b.get("/home").text
    assert "2 charges need you." in re.sub(r"(<[^>]+>|\s)+", " ", text) and "ada2@gmail.com" in text and "2 Gmails" in text
    # A statement with both payments changes nothing.
    b.get("/add").upload(b"Date,Description,Amount\n2026-12-22,NETFLIX,-15.99\n2026-12-24,NETFLIX,-15.99\n")
    assert app.store.one("SELECT count(*) n FROM charges")["n"] == 6 and not app.store.one("SELECT 1 FROM leaks WHERE kind='duplicate'")


def test_each_request_leaves_from_the_right_gmail(house, google, clock):
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 5, to="ada@gmail.com")
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 3, to=ADA2)
    b, app = two_boxes(house, google)
    b.get("/account").post("/account", name="Ada Obi", email="ada@gmail.com")
    for sub, sender in ((1, "ada@gmail.com"), (2, ADA2)):
        b.get("/home").post(f"/sub/{sub}/contact", contact="help@netflix.com")
        assert f"Send from {sender}" in b.get(f"/sub/{sub}/reach").text
        b.post(f"/sub/{sub}/route", route="gmail")
        assert f"Account email: {sender}" in b.text and "They may refuse" not in b.text
        nonce = re.search(r'name="nonce" value="(\w+)"', b.text)[1]
        b.post(re.search(r'action="(/approve/\d+)"', b.text)[1], nonce=nonce, answer="yes")
    clock.forward(seconds=16)
    house.tick()
    assert google.senders == ["ada@gmail.com", ADA2] and [m["From"] for m in google.sent] == ["Ada Obi <ada@gmail.com>", "Ada Obi <ada2@gmail.com>"]
    # Each answer is found where it arrives, and only counts for that one.
    for box in app.bot.services.gmail.boxes:
        box.looked = 0
    google.arrive("Netflix <help@netflix.com>", "Re: your request", YES, receipt=False, thread="th2", to=ADA2)
    house.tick()
    assert [app.store.sub(i)["status"] for i in (1, 2)] == ["waiting", "cancelled"]


def test_a_statement_only_company_asks_which_gmail(house, google):
    b, app = two_boxes(house, google)
    b.get("/add").upload(b"Date,Description,Amount\n" + b"".join(f"2026-{m}-03,FITGYM,-40.00\n".encode() for m in (10, 11, 12)))
    b.get("/account").post("/account", name="Ada Obi", email="ada@gmail.com")
    b.get("/home").post("/sub/1/contact", contact="help@fitgym.com")
    assert "Send from ada@gmail.com" in b.text and "Send from ada2@gmail.com" in b.text
    assert "choose which" in b.post("/sub/1/route", route="gmail").text and "choose which" in b.post("/sub/1/route", route="gmail", sender="evil@x.com").text
    assert "Account email: ada2@gmail.com" in b.post("/sub/1/route", route="gmail", sender=ADA2).text
    assert json.loads(app.store.one("SELECT payload FROM approvals ORDER BY id DESC")["payload"])["from"] == ADA2


def test_one_broken_gmail_does_not_stop_the_other(house, google, clock):
    b, app = two_boxes(house, google)
    google.gone = {"ada@gmail.com"}
    app.bot.services.gmail.boxes[0].until = 0
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 3, to=ADA2)
    b.get("/home").post("/scan")
    finish_scan(house, app)
    assert app.bot.scanner.state["state"] == "done" and "ada@gmail.com couldn't be read" in app.bot.scanner.state["note"]
    assert app.store.one("SELECT 1 FROM charges") and app.bot.services.gmail.addresses == [ADA2] and "Netflix" in b.get("/home").text
    google.gone = set()
    another(house, google, b, "ada@gmail.com")                                    # and it can be connected again
    assert sorted(app.bot.services.gmail.addresses) == ["ada2@gmail.com", "ada@gmail.com"]


def test_a_gmail_added_during_a_scan_is_read_too(house, google, monkeypatch):
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 3, to="ada@gmail.com")
    google.arrive("Figma <a@figma.com>", "Receipt", "Figma charged you $15.00 monthly", 3, to=ADA2)
    go, first = threading.Event(), Reader.read_receipts

    def slow(self, emails):
        go.wait(5)
        return first(self, emails)
    monkeypatch.setattr(Reader, "read_receipts", slow)
    b = with_google(house)
    app = me(house)
    another(house, google, b, ADA2)
    go.set()
    finish_scan(house, app)
    assert {r["company"] for r in app.store.all("SELECT * FROM subscriptions")} == {"Netflix", "Figma"}


def test_an_account_with_one_gmail_moves_over(tmp_path, clock, google):
    from tollbane.db import Store
    from tollbane.gmail import Mailboxes
    s = Store(tmp_path / "old.db", clock)
    s.put("gmail", {"email": "ada@gmail.com", "refresh": "ref-ada@gmail.com"})
    s.run("INSERT INTO charges(date,company_key,company,raw,cents,currency,fingerprint,source,period) VALUES('2026-12-01','netflix','Netflix','x',1599,'USD','f','gmail',30)")
    boxes = Mailboxes(Config(data_dir=tmp_path), s)
    assert boxes.address == "ada@gmail.com" and s.get("gmail") is None and Mailboxes(Config(data_dir=tmp_path), s).addresses == ["ada@gmail.com"]
    from tollbane import billing
    assert billing.box(s, {"company_key": "netflix"}) == "ada@gmail.com" and billing.owner_key(s, "netflix", ADA2, clock().date()) == "netflix#ada2@gmail.com"


def test_two_gmails_in_the_chat(house, google):
    b = sign_in(house, ADA)
    google.arrive("Netflix <a@netflix.com>", "Receipt", "Netflix charged you $15.99 monthly", 3, to=ADA2)
    with_google(house, b)
    app = house.app(ADA)
    finish_scan(house, app)
    another(house, google, b, ADA2)
    finish_scan(house, app)
    house.type(ADA, "/subs")
    assert "Netflix" in house.telegram.sent[-1]["text"] and ADA2 in house.telegram.sent[-1]["text"]
    app.bot.save_profile("Ada Obi", "ada@gmail.com")
    app.bot.take_statement("s.csv", b"Date,Description,Amount\n" + b"".join(f"2026-{m}-03,FITGYM,-40.00\n".encode() for m in (10, 11, 12)))
    sub = app.store.one("SELECT * FROM subscriptions WHERE company='Fitgym'")
    app.bot.remember(sub, "email", "help@fitgym.com")
    house.tap(ADA, f"route:{sub['id']}:gmail")
    assert "Which of your addresses" in house.telegram.sent[-1]["text"]
    house.tap(ADA, house.telegram.sent[-1]["buttons"][1]["callback_data"])
    assert "From:</b> ada2@gmail.com" in house.telegram.sent[-1]["text"]


def test_a_gmail_added_as_a_scan_ends_is_read_soon(house, google):
    b, app = two_boxes(house, google)
    google.arrive("Figma <a@figma.com>", "Receipt", "Figma charged you $15.00 monthly", 3, to="ada3@gmail.com")
    app.bot.services.gmail.connect("ada3@gmail.com", "ref-ada3@gmail.com")         # its own scan never started
    house.tick()
    finish_scan(house, app)
    assert app.store.one("SELECT company FROM subscriptions")["company"] == "Figma"
    house.tick()
    assert not app.bot.scanner.busy


def test_when_the_ai_account_is_empty_it_says_so(house, google, monkeypatch):
    def empty(self, emails):
        raise AIError("paused: the AI account is out of credit")
    monkeypatch.setattr(Reader, "read_receipts", empty)
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 2)
    b = with_google(house)
    finish_scan(house, me(house))
    assert "AI is paused" in b.get("/scan").text and "allowance" not in b.text


def test_all_readers_pause_when_google_says_slow_down(monkeypatch):
    monkeypatch.setattr(gmail, "WAITS", (0.3,))
    box = gmail.Gmail(SimpleNamespace(google=None, cfg=None, store=None), "ada@gmail.com")
    asked, start = [], time.monotonic()

    def read(i):
        asked.append((i, time.monotonic() - start))
        if i == "a" and len(asked) == 1:
            raise ServiceError("slow", code=403, slow=True)
        time.sleep(.02)
        return {"id": i}
    box.read = read
    monkeypatch.setattr(gmail, "PACE", 0.05)
    assert [m["id"] for m in box.read_many("abcdef")] == list("abcdef")
    assert [i for i, at in asked if .1 < at < .29] == []


def test_an_apps_slogan_is_not_its_name(house, google):
    notice(google, "Your trial has started", "Lucie: Your Personal AI free trial. Then $20.00 a month", 3, "Apple <a@email.apple.com>", company="Lucie: Your Personal AI", kind="trial", amount="20.00", currency="USD", every_days=30)
    b = with_google(house)
    finish_scan(house, me(house))
    page = b.get("/found").text
    assert ">Lucie<" in page and "Lucie Your" not in page


def test_what_a_scan_found_can_be_cancelled_or_kept_right_there(house, google):
    notice(google, "Your trial", "Canva trial ends soon. Then $12.00 a month", 3, "Canva <a@canva.com>", company="Canva", kind="trial", amount="12.00", currency="USD", every_days=30)
    notice(google, "Your trial", "Figma trial ends soon. Then $15.00 a month", 3, "Figma <a@figma.com>", company="Figma", kind="trial", amount="15.00", currency="USD", every_days=30)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    ids = {r["company"]: r["id"] for r in app.store.all("SELECT * FROM spotted")}
    page = b.get("/found").text
    assert all(f"/spot/{i}/{do}" in page for i in ids.values() for do in ("cancel", "keep"))
    assert b.post(f"/spot/{ids['Figma']}/keep", back="found", follow=False).where == "/found" and "Figma" not in b.get("/found").text
    assert b.post(f"/spot/{ids['Canva']}/keep", back="found", follow=False).where == "/home"     # nothing left in the list
