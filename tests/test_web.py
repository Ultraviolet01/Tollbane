"""The website: signing in, keeping people apart, and the same approval lock as the chat."""
import json
import re
import threading
import urllib.error
import urllib.request
from html import unescape
from urllib.parse import urlencode

import pytest

from tollbane import web
from tollbane.accounts import code_for
from tollbane.ai import AIError
from tollbane.app import server
from tollbane.config import Config
from tollbane.demo import SAMPLE, Screen
from tollbane.house import House

OWNER, ADA, BEN = 7, 21, 22


class Telegram(Screen):
    def api(self, method, **_):
        return {"username": "Test_bot"} if method == "getMe" else {}

    def send(self, chat, text, buttons=None):
        self.to = chat
        return super().send(chat, text, buttons)


class Browser:
    def __init__(self, house):
        self.house, self.cookies, self.token = house, {}, ""

    def _go(self, method, path, body=b"", headers=()):
        r = web.respond(self.house, method, path, {"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), "Host": "x.example", **dict(headers)}, body)
        for c in r.cookies:
            name, value = c.split(";")[0].split("=", 1)
            self.cookies[name] = value
            assert "Secure" in c and "HttpOnly" in c and "SameSite=Lax" in c
        self.code, self.where, self.raw, self.text = r.code, r.headers.get("Location"), r.body, unescape(r.body.decode("utf-8", "replace"))
        token = re.search(r'(?:name="token" value|data-token)="(\w+)"', self.text)
        self.token = token[1] if token else self.token
        return self

    def get(self, path, follow=True):
        self._go("GET", path)
        while follow and self.where:
            self._go("GET", self.where)
        return self

    def post(self, path, follow=True, **form):
        self._go("POST", path, urlencode({"token": self.token, **form}).encode())
        return self.get(self.where) if follow and self.where else self

    def upload(self, data, name="s.csv"):
        self._go("POST", "/statement", data, {"X-Token": self.token, "X-File-Name": name})
        return json.loads(self.raw)


def with_phone(h):
    """Lets a test type to the bot and tap its buttons as anybody."""
    n = [0]

    def send(who, **body):
        n[0] += 1
        h.handle({"update_id": n[0], **body})
    chat = lambda who: {"id": who, "type": "private"}
    h.type = lambda who, text: send(who, message={"message_id": 1, "from": {"id": who, "first_name": f"P{who}", "username": f"u{who}"}, "chat": chat(who), "text": text})
    h.tap = lambda who, data: send(who, callback_query={"id": "q", "from": {"id": who}, "data": data, "message": {"message_id": 1, "chat": chat(who)}})
    return h


@pytest.fixture
def house(tmp_path, clock):
    h = House(Config(data_dir=tmp_path / "d", mode="practice", owner_id=OWNER, signups="open", webhook_secret="s" * 20), Telegram(quiet=True), clock)
    return with_phone(h)


def begin(house):
    b = Browser(house).get("/login?with=telegram")
    b.link = re.search(r"https://t\.me/Test_bot\?start=(\w+)", b.text)[1]
    return b


def sign_in(house, who):
    b = begin(house)
    house.type(who, f"/start {b.link}")
    assert json.loads(b.get("/login/state").raw) == {"state": "asked"}
    number = re.search(r'class="number">(\d\d)<', b.get("/login").text)[1]
    house.tap(who, next(x["callback_data"] for x in house.telegram.sent[-1]["buttons"] if x["text"] == number))
    return b.get("/login")


# signing in -----------------------------------------------------------------------------------------

def test_signing_in_and_out(house):
    b = sign_in(house, ADA)
    assert "Choose a file" in b.text and web.SESSION in b.cookies
    b.get("/connections")
    assert "@u21" in b.text
    old = dict(b.cookies)
    b.post("/logout")
    b.cookies = old
    assert b.get("/home", follow=False).where == "/login"


def test_a_wrong_number_or_a_no_signs_nobody_in(house):
    for pick in ("wrong", "It wasn't me"):
        b = begin(house)
        house.type(ADA, f"/start {b.link}")
        right = re.search(r'class="number">(\d\d)<', b.get("/login").text)[1]
        buttons = house.telegram.sent[-1]["buttons"]
        assert len(buttons) == 4 and right in [x["text"] for x in buttons]
        house.tap(ADA, next(x["callback_data"] for x in buttons if (x["text"] == pick if pick != "wrong" else x["text"] != right)))
        assert "match" in b.get("/login").text and web.SESSION not in b.cookies
        house.tap(ADA, next(x["callback_data"] for x in buttons if x["text"] == right))      # no second try
        assert web.SESSION not in b.get("/login").cookies


def test_only_the_person_who_opened_the_link_can_answer_it(house):
    b = begin(house)
    house.type(ADA, f"/start {b.link}")
    house.type(BEN, f"/start {b.link}")                   # the link works once
    assert "expired or was already used" in house.telegram.sent[-1]["text"]
    row = house.accounts.signin(b.cookies[web.SIGNIN])
    house.tap(BEN, f"web:{row['id']}:{row['number']}")
    assert house.accounts.signin(b.cookies[web.SIGNIN])["state"] == "asked"
    assert not house.accounts.person(BEN)


def test_the_link_alone_does_not_open_a_session(house):
    b = begin(house)
    thief = Browser(house)
    thief.cookies[web.SIGNIN] = b.link                    # the code is not the browser's secret
    house.type(ADA, f"/start {b.link}")
    row = house.accounts.signin(b.cookies[web.SIGNIN])
    house.tap(ADA, f"web:{row['id']}:{row['number']}")
    assert web.SESSION not in thief.get("/login").cookies
    assert web.SESSION in b.get("/login").cookies


def test_signin_and_session_run_out(house, clock):
    b = begin(house)
    clock.forward(minutes=11)
    house.type(ADA, f"/start {b.link}")
    assert "expired" in house.telegram.sent[-1]["text"]
    b = sign_in(house, ADA)
    clock.forward(days=31)
    assert b.get("/home", follow=False).where == "/login"


def test_closed_means_only_the_owner(house):
    house.cfg.signups = "closed"
    b = begin(house)
    house.type(ADA, f"/start {b.link}")
    assert "isn't open" in house.telegram.sent[-1]["text"]
    assert "only invited people" in b.get("/login").text and not house.accounts.person(ADA)
    house.type(ADA, "/start")
    assert "isn't open" in house.telegram.sent[-1]["text"]
    before = len(house.telegram.sent)
    house.type(ADA, "/subs")
    assert len(house.telegram.sent) == before and ADA not in house.apps
    assert "Choose a file" in sign_in(house, OWNER).text


def test_there_is_a_limit_on_people(house):
    house.cfg.max_people = 1
    house.type(ADA, "/start")
    house.type(BEN, "/start")
    assert house.accounts.person(ADA) and not house.accounts.person(BEN)


# forms ----------------------------------------------------------------------------------------------

def test_forms_from_elsewhere_change_nothing(house):
    b = sign_in(house, ADA)
    b.upload(SAMPLE.read_bytes())
    good = b.token
    for bad in ("", "x" * 32, "é"):
        b.token = bad
        assert b.post("/sub/1/keep").code == 403 and b.post("/erase").code == 403
        assert "out of date" in b.upload(SAMPLE.read_bytes())["error"] if bad != "é" else True
    b.token = good
    assert house.app(ADA).store.sub(1)["status"] == "active" and house.accounts.person(ADA)


def test_strangers_see_only_public_pages(house):
    b = Browser(house)
    for path in ("/home", "/sub/1", "/sub/1/evidence", "/history", "/export", "/connections", "/approve/1"):
        assert b.get(path, follow=False).where == "/login"
    assert b.post("/sub/1/cancel", follow=False).where == "/login"
    assert "sign in" in b.upload(b"x")["error"]
    for path in ("/nothing", "/static/../web.py", "/static/", "/sub/99999999999", "/.env"):
        assert b.get(path).code == 404
    assert "Practice mode" not in b.get("/").text and "made-up company replies" in b.text and "made-up company replies" in b.get("/login").text and "frame-ancestors 'none'" in web.HEADERS["Content-Security-Policy"]


# a whole cancellation -------------------------------------------------------------------------------

def later(house, clock, seconds):
    clock.forward(seconds=seconds)
    house.tick()


def test_cancelling_from_the_website(house, clock):
    b = sign_in(house, ADA)
    assert b.upload(b"")["error"] and "CSV or PDF" in b.upload(b"hello", "a.docx")["error"] and b.upload(b"%PDF-junk", "a.pdf")["error"]
    assert b.upload(SAMPLE.read_bytes()) == {"go": "/found"}
    assert "$1,163.76" in b.get("/found").text
    assert "4 charges need you." in b.get("/home").text
    app = house.app(ADA)
    fit = app.store.one("SELECT id FROM subscriptions WHERE company='Fitgym'")["id"]
    b.post(f"/sub/{fit}/cancel")
    assert "What do they" in b.text
    assert "one email address" in b.post("/account", name="Ada", email="no", next=f"/sub/{fit}/reach").text
    b.post("/account", name="Ada Obi", email="ada@example.com", next=f"/sub/{fit}/reach")
    assert "Cancel Fitgym." in b.text
    b.post(f"/sub/{fit}/contact", contact="help@fitgym.example")
    b.post(f"/sub/{fit}/route", route="email")
    assert "Approve and send" in b.text and "help@fitgym.example" in b.text and "Ada Obi" in b.text
    later(house, clock, 60)
    assert not app.store.all("SELECT * FROM jobs")        # nothing happens without a yes
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    assert "don't recognise" in b.post(f"/approve/{a['id']}", nonce="000000000000", answer="yes").text
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    assert "in a moment." in b.text and app.busy() and house.busy()
    assert "already approved" in b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes").text
    assert len(app.store.all("SELECT * FROM jobs")) == 1  # one yes, one email
    before = b.get(f"/sub/{fit}/state").raw
    later(house, clock, 16)
    later(house, clock, 3)
    assert b.get(f"/sub/{fit}/state").raw != before
    assert "Not proof" in b.get(f"/sub/{fit}").text and "You're all set!" in b.text and "Ask for written proof" in b.text
    b.post(f"/sub/{fit}/followup")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    later(house, clock, 16)
    later(house, clock, 3)
    b.get(f"/sub/{fit}")
    assert ">Proven<" in b.text and "<mark class=nb>has been cancelled</mark>" in b.text and "<mark class=nb>FG-48213</mark>" in b.text
    assert "$480.00 a year" in b.text and b.get(f"/sub/{fit}/evidence").raw[:2] == b"PK"
    assert "No entry has been changed" in b.get("/history").text
    assert "3 charges need you." in b.get("/home").text and "Already cancelled" in b.text
    clock.forward(days=35)
    b = sign_in(house, ADA)
    b.get("/add").upload(b"Date,Description,Amount,Currency\n2027-01-28,SQ *FITGYM 0423,-40.00,USD\n2027-01-30,GREEN GROCER 118,-50.00,USD\n")
    assert "charged you" in b.get(f"/sub/{fit}").text and "To my bank," not in b.text         # a dispute needs its own yes
    b.post(f"/sub/{fit}/dispute")
    assert "To my bank," in b.text and "FG-48213" in b.text


def test_stop_and_no_from_the_website(house, clock):
    b = sign_in(house, ADA)
    b.upload(SAMPLE.read_bytes())
    app = house.app(ADA)
    b.get("/account").post("/account", name="Ada", email="ada@example.com")
    b.post("/sub/1/route", route="email")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="no")
    assert not app.store.all("SELECT * FROM jobs")
    b.post("/sub/1/route", route="email")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    assert "can't" not in b.text and "Nothing was sent." in b.post("/job/1/stop").text
    later(house, clock, 30)
    assert not app.store.all("SELECT * FROM practice_mail")


def test_doing_it_yourself_and_pasting(house):
    b = sign_in(house, ADA)
    b.upload(SAMPLE.read_bytes())
    b.post("/sub/1/self")
    assert "your way." in b.text
    b.post("/sub/1/paste", text="Thanks <script>alert(1)</script>, we got your request.")
    assert "<script>alert" not in b.raw.decode()          # nothing pasted can run
    b.post("/sub/1/paste", text="Your membership has been cancelled.")
    assert "Confirmed by you" in b.text and ">Proven<" not in b.text


def test_names_from_a_statement_are_only_text(house):
    b = sign_in(house, ADA)
    evil = '"<img src=x onerror=alert(1)>"'
    b.upload(("Date,Description,Amount,Currency\n" + "".join(f"2026-{m}-05,{evil},-10.00,USD\n" for m in (10, 11, 12))).encode())
    assert house.app(ADA).store.one("SELECT count(*) n FROM subscriptions")["n"] == 1
    for path in ("/found", "/home", "/history", "/sub/1/reach"):
        assert b"<img src=x" not in b.get(path).raw.lower()


# keeping people apart -------------------------------------------------------------------------------

def test_everyone_has_their_own_room(house):
    a, o = sign_in(house, ADA), sign_in(house, OWNER)
    a.upload(SAMPLE.read_bytes())
    assert "4 charges need you." in a.get("/home").text
    assert "Fitgym" not in o.get("/home").text and o.get("/sub/1").code == 404
    a.get("/account").post("/account", name="Ada", email="ada@example.com")
    a.post("/sub/1/route", route="email")
    mine = house.app(ADA).store.one("SELECT * FROM approvals")
    assert o.get(f"/approve/{mine['id']}").code == 404
    assert o.post(f"/approve/{mine['id']}", nonce=mine["nonce"], answer="yes").code == 404
    assert house.app(ADA).cfg.data_dir != house.owner.cfg.data_dir
    house.type(ADA, "/subs")
    assert house.telegram.to == ADA and "Fitgym" in house.telegram.sent[-1]["text"]
    house.type(OWNER, "/subs")
    assert house.telegram.to == OWNER and "Fitgym" not in house.telegram.sent[-1]["text"]


def test_guests_never_get_live_mode_or_the_owners_box(tmp_path, clock):
    h = House(Config(data_dir=tmp_path / "d", mode="live", owner_id=OWNER, signups="open", box_url="http://box", agentmail_url="http://m", agentmail_inbox="a@b"), Telegram(quiet=True), clock)
    from tollbane.services import AgentMail, PracticeMail
    guest = h.app(ADA)
    assert guest.cfg.practice and not guest.bot.services.box and isinstance(guest.bot.services.mail, PracticeMail)
    assert h.owner.bot.services.box and isinstance(h.owner.bot.services.mail, AgentMail)


def test_guests_have_an_ai_limit_and_the_owner_does_not(house, clock):
    class AI:
        find_contact = staticmethod(lambda company: {})
        agrees_cancelled = staticmethod(lambda text: True)
    house.ai = AI()
    house.cfg.guest_ai, house.cfg.guests_ai = 2, 3
    ada, ben = house.app(ADA).bot.services.ai, house.app(BEN).bot.services.ai
    ada.find_contact("x")
    assert ada.agrees_cancelled("x") and not ada.agrees_cancelled("x")
    with pytest.raises(AIError):
        ada.find_contact("x")
    assert ben.agrees_cancelled("x") and not ben.agrees_cancelled("x")
    clock.forward(days=1)
    assert ada.agrees_cancelled("x")


def test_erasing_from_the_website_or_the_chat(house):
    for way in ("website", "chat"):
        b = sign_in(house, ADA)
        b.upload(SAMPLE.read_bytes())
        if way == "website":
            assert "All gone." in b.get("/erase").post("/erase").text
        else:
            house.type(ADA, "/delete")
            house.tap(ADA, house.telegram.sent[-1]["buttons"][0]["callback_data"])
        assert not house.app(ADA).store.all("SELECT * FROM charges") and not house.accounts.person(ADA)
        assert b.get("/home", follow=False).where == "/login"


def test_after_a_restart_everyone_is_still_there(house, clock):
    b = sign_in(house, ADA)
    b.upload(SAMPLE.read_bytes())
    again = House(Config(data_dir=house.base, mode="practice", owner_id=OWNER), Telegram(quiet=True), clock)
    b.house = again
    assert "4 charges need you." in b.get("/home").text


# over real HTTP -------------------------------------------------------------------------------------

def test_served_next_to_the_webhook(house):
    s = server(house, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{s.server_port}"

    def ask(path, data=None, **headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(at + path, data, headers)) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()
    code, headers, body = ask("/")
    assert code == 200 and b"Get it in writing." in body and headers["X-Content-Type-Options"] == "nosniff"
    assert "immutable" in ask("/static/style.css?x")[1]["Cache-Control"] and ask("/health")[2] == b"ok"
    assert ask("/telegram", b"{}")[0] == 403 and ask("/hold", b"")[0] == 403
    assert ask("/account", b"x" * (web.MAX_FORM + 1))[0] == 413
    s.shutdown()


def test_the_browser_secret_is_not_in_the_link(house):
    secret = house.accounts.new_signin()
    assert secret not in code_for(secret) and len(code_for(secret)) == 41
