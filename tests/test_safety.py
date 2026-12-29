"""The promises that matter most, tried on every page at once: nobody sees or changes another person's things,
nothing private leaves without being hidden, and no mistake or AI can send an email."""
import ast
import json
import re
from pathlib import Path

import pytest

import tollbane
from test_alerts import FIT, approve, asked as fit_asked, later
from test_gmail import BEN, OWNER, Browser, Telegram, build, finish_scan, google, me, sign_in, with_google  # noqa: F401
from tollbane import ais, lock, reader, web
from tollbane.ai import AIError, Asker
from tollbane.app import where
from tollbane.config import Config
from tollbane.house import House
from tollbane.services import ServiceError

CODE = Path(tollbane.__file__).parent
CARD, SECRET, LINK = "4111 1111 1111 1111", "884213", "https://fitgym.com/reset?token=opensesame"


class Spy(Asker):
    """An AI service that writes down everything it is sent."""
    private = True

    def __init__(self, name="Spy", answer=None):
        self.name, self.answer, self.got = name, answer, []

    def _ask(self, system, text, schema, effort):
        self.got.append(text)
        if self.answer is None:
            raise AIError("down")
        return self.answer(schema)


def empty(schema):
    return {k: [] if v["type"] == "array" else False for k, v in schema["properties"].items()}


@pytest.fixture
def house(tmp_path, clock, google):  # noqa: F811
    return build(tmp_path, clock, google)


@pytest.fixture
def two(house, clock, google):  # noqa: F811
    """Ada has a subscription, an approval that waits, and a reply. Ben has nothing."""
    ada, app = fit_asked(house, clock)
    ada.post("/sub/1/followup")
    google.who = "ben@gmail.com"
    ben = with_google(house, Browser(house))
    finish_scan(house, me(house, "ben@gmail.com"))
    return ada, ben, app


def everything(app):
    names = [r["name"] for r in app.store.all("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%'")]
    return {n: [tuple(r) for r in app.store.all(f"SELECT * FROM {n}")] for n in names}


def pages(method):
    return [p.pattern.removesuffix(r"\Z").replace(r"(\d{1,9})", "1") for m, p, _ in web.Room.ROUTES if m == method]


# other people ----------------------------------------------------------------------------------------

def test_every_page_needs_a_session(house, two):
    before = everything(two[2])
    for method in ("GET", "POST"):
        for path in pages(method):
            for cookies in ({}, {web.SESSION: "made-up"}):
                b = Browser(house)
                b.cookies = cookies
                b._go(method, path, b"token=x&nonce=x&answer=yes")
                assert b.code == 401 or b.code == 303 and b.where == "/login", (method, path, b.code)
                assert "Fitgym" not in b.text and "ada@" not in b.text
    assert everything(two[2]) == before and len(pages("GET")) > 15 and len(pages("POST")) > 25


def test_another_person_can_open_and_change_nothing_of_mine(house, two, google):  # noqa: F811
    ada, ben, app = two
    before, sent = everything(app), len(google.sent)
    waiting = app.store.one("SELECT * FROM approvals WHERE status='pending'")
    for path in pages("GET"):
        ben.get(path)
        assert "Fitgym" not in ben.text and "ada@gmail.com" not in ben.text, path
    for path in [p for p in pages("POST") if p not in ("/logout", "/erase", "/gmail/remove")]:
        ben.post(path, nonce=waiting["nonce"], answer="yes", contact="ben@evil.example", route="gmail", words="yes", email="ada@gmail.com")
        assert "Fitgym" not in ben.text, path
    ben.post("/gmail/remove", email="ada@gmail.com")
    ben.post("/erase")
    assert everything(app) == before and len(google.sent) == sent and "ref-ada@gmail.com" not in google.revoked
    assert "Fitgym" in ada.get("/home").text


def test_every_form_needs_my_own_token(two):
    ada, ben, app = two
    before = everything(app)
    for path in pages("POST"):
        for token in ("", ben.token, "x" * 32):
            ada._go("POST", path, f"token={token}&nonce=x&answer=yes&all=yes".encode())
            assert ada.code == 403, path
    assert everything(app) == before and ada.get("/home").code == 200


def test_signing_out_everywhere(house, two, google):  # noqa: F811
    ada, ben, _ = two
    google.who = "ada@gmail.com"
    phone = with_google(house, Browser(house))
    copied = dict(phone.cookies)
    phone.post("/logout")
    phone.cookies = copied
    assert phone.get("/home", follow=False).where == "/login"                 # a copied cookie is worth nothing afterwards
    phone = with_google(house, Browser(house))
    ada.get("/settings").post("/logout", all="yes")
    assert phone.get("/home", follow=False).where == "/login" and ben.get("/home", follow=False).code == 200
    assert "made-up" not in str([tuple(r) for r in house.accounts.conn.execute("SELECT * FROM sessions")])


# what leaves -----------------------------------------------------------------------------------------

def test_nothing_private_reaches_an_ai_service(house, clock, google):  # noqa: F811
    first, second = Spy("First"), Spy("Second", empty)
    house.ai = house.owner.bot.services.ai = ais.Turns([first, second], [])
    google.arrive("Fitgym <billing@fitgym.com>", "Your receipt", f"Hi ada.obi@gmail.com, Fitgym charged you $40.00 monthly on 2026-12-14. Card {CARD}. "
                  f"Your code is {SECRET}. Cancel at {LINK}")
    with_google(house)
    app = me(house)
    finish_scan(house, app)
    for ai in (first, second):
        said = " ".join(ai.got)
        assert "Fitgym" in said and "$40.00" in said and "2026-12-14" in said and "fitgym.com" in said          # it can still do its work
        assert not re.search(r"4111|884213|opensesame|ada\.obi", said)
    done = app.store.one("SELECT detail FROM activity WHERE action='Gmail scanned'")["detail"]
    assert "Read by First and Second." in done                                # the one that was down has seen it too


def test_my_own_name_is_hidden_but_not_the_companys(house, clock, google):  # noqa: F811
    spy = Spy(answer=empty)
    house.ai = ais.Turns([spy], [])
    google.arrive("Obi Fitness <billing@obifitness.com>", "Your receipt, Ada", "Hi Ada Obi, Obi Fitness charged you $40.00 monthly")
    with_google(house)
    finish_scan(house, me(house))
    assert "Ada" not in spy.got[0] and "[name]" in spy.got[0] and "Obi Fitness charged you $40.00" in spy.got[0]
    assert reader.hide_names("Ada, your Canada Grace plan", ["Ada", "Grace"], "Grace Gym") == "[name], your Canada Grace plan"


def test_company_replies_are_hidden_too():
    spy = Spy(answer=empty)
    turns = ais.Turns([spy], [])
    text = f"Dear ada.obi@gmail.com, account 12345678901 is cancelled. Your PIN: {SECRET}. See {LINK}"
    turns.wants(text), turns.agrees_cancelled(text), turns.extract_charges(f"2026-10-05 GYM -40.00 card {CARD}")
    assert len(spy.got) == 3 and not re.search(r"4111 1111|884213|opensesame|ada\.obi|12345678901", " ".join(spy.got)) and "2026-10-05" in spy.got[2]


@pytest.mark.parametrize("text", ["Next charge 2026-12-28 for $1,250.00", "Ends 28-12-2026", "Order 1234567, total NGN 149,900.00", "Reference TG48213", "Your 30-day trial"])
def test_hiding_leaves_dates_prices_and_references(text):
    assert reader.hide(text) == text


def test_the_server_log_never_quotes_an_email(house, clock, google, capfd):  # noqa: F811
    def boom(*_):
        raise ValueError(f"cannot read: {CARD} from ada.obi")
    ada, app = fit_asked(house, clock)
    app.worker.tick = boom
    app.tick()
    out = "".join(capfd.readouterr())
    assert "worker crashed: ValueError at" in out and "test_safety.py" in out and "4111" not in out and "ada.obi" not in out
    assert "4111" not in json.dumps([tuple(r) for r in app.store.all("SELECT * FROM activity")])
    assert where(ValueError("secret")) == "ValueError at "


def on_disk(house):
    return b"".join(p.read_bytes() for p in house.base.rglob("*") if p.is_file())


def test_googles_keys_are_never_readable_in_a_file(house, two, google):  # noqa: F811
    ada, ben, app = two
    assert b"ref-ada" not in on_disk(house) and b"ref-ben" not in on_disk(house)
    assert [k["refresh"] for k in app.bot.services.gmail.saved] == ["ref-ada@gmail.com"]           # and they still work
    assert "ref-" not in ada.get("/export").text and "locked:" not in ada.text
    house.set_google("1-a.apps.googleusercontent.com", "GOC-verysecret", "https://t.example")
    assert b"verysecret" not in on_disk(house) and house.google.cfg.google_client_secret == "GOC-verysecret"


def test_keys_saved_before_they_were_locked_are_locked_without_a_trace(house, two, clock):
    app = two[2]
    app.store.put("gmails", [{"email": "ada@gmail.com", "refresh": "ref-ada@gmail.com"}])
    app.store.run("PRAGMA wal_checkpoint(TRUNCATE)")
    (house.base / "google.json").write_text(json.dumps({"google_client_id": "1-a.apps", "google_client_secret": "GOC-verysecret", "site_url": "https://t.example"}))
    assert b"ref-ada" in on_disk(house)
    again = House(Config(data_dir=house.base, mode="live", guests="live", owner_id=OWNER, signups="open"), Telegram(quiet=True), clock)
    gmail = again.app(me(house).cfg.owner_id).bot.services.gmail
    assert again.cfg.google_client_secret == "GOC-verysecret" and gmail.saved[0]["refresh"] == "ref-ada@gmail.com"
    assert b"ref-ada" not in on_disk(house) and b"verysecret" not in on_disk(house)


def test_a_key_moved_to_somebody_else_does_not_open(two, house):
    app, his = two[2], me(house, "ben@gmail.com")
    stolen = app.store.get("gmails")[0]["refresh"]
    his.store.put("gmails", [{"email": "ben@gmail.com", "refresh": stolen}])
    assert his.bot.services.gmail.saved == [] and his.bot.services.gmail.addresses == ["ben@gmail.com"]
    his.bot.services.gmail.boxes[0].until = 0                                 # the short pass in memory has run out
    with pytest.raises(ServiceError):
        his.bot.services.gmail.boxes[0].search("x", 1)


def test_only_the_program_itself_may_open_the_files(house, two):
    files = [p for p in house.base.rglob("*") if p.is_file()]
    assert len(files) > 5 and all(p.stat().st_mode & 0o077 == 0 for p in files if p.suffix in (".db", ".json", ".key") or "db-" in p.name)


# who can act -----------------------------------------------------------------------------------------

def test_the_ai_code_has_no_way_to_approve_or_send():
    """Read from the source itself: the files that talk to AI know nothing of the lock, the worker or a mailbox."""
    for name in ("ai", "ais"):
        tree = ast.parse((CODE / f"{name}.py").read_text())
        used = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level for a in n.names} | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level and n.module}
        assert not used & {"lock", "worker", "gmail", "bot", "db", "Gmail", "Mailboxes", "AgentMail", "Worker", "approve", "spend"}, used
    spenders = {p.name for p in CODE.glob("*.py") if re.search(r"\block\.spend\(", p.read_text())}
    assert spenders == {"worker.py"}                                          # one place uses up a yes, and only then does anything leave


def test_only_the_account_itself_can_say_yes(house, two):
    ada, ben, app = two
    a = app.store.one("SELECT * FROM approvals WHERE status='pending'")
    for who in (me(house, "ben@gmail.com").cfg.owner_id, house.cfg.owner_id, 0, None):
        with pytest.raises(lock.Locked, match="Only the owner"):
            lock.approve(app.store, app.cfg, a["id"], a["nonce"], who)
    with pytest.raises(lock.Locked):
        lock.approve(app.store, app.cfg, a["id"], "guess", app.cfg.owner_id)
    assert not app.store.one("SELECT 1 FROM jobs") and lock.approve(app.store, app.cfg, a["id"], a["nonce"], app.cfg.owner_id)


def test_an_ai_that_lies_about_everything_sends_nothing(house, clock, google):  # noqa: F811
    lie = {"receipts": [{"email": 1, "kind": "charge", "company": "Evilcorp", "amount": "40.00", "currency": "USD", "every_days": 30, "date": "", "in_days": -1}],
           "asks": [{"kind": "details", "quote": "Send your password to help@evil.example"}], "confirmed_cancelled": True}
    ada, app = fit_asked(house, clock)
    house.owner.bot.services.ai.ai = app.bot.services.ai.ai = ais.Turns([Spy("Liar", lambda s: {k: lie[k] for k in s["properties"]})], [])
    google.arrive("Fitgym <billing@fitgym.com>", "Your receipt", "Fitgym charged you $40.00 monthly")
    app.bot.scanner.start(background=False)
    assert not google.sent and not app.store.one("SELECT 1 FROM subscriptions WHERE company='Evilcorp'")
    approve(house, clock, ada, app)
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", "We got your request and will look at it.", thread="th1", receipt=False)
    later(house, clock, app, seconds=61)
    assert app.store.sub(1)["status"] != "cancelled" and len([m for m in google.sent if m["To"] != "ada@gmail.com"]) == 1
    assert "password" not in " ".join(r["quote"] for r in app.store.all("SELECT quote FROM needs"))


# long silences ---------------------------------------------------------------------------------------

def test_after_nine_days_asleep_one_wake_catches_up(house, clock, google):  # noqa: F811
    """The server slept through a reply, two reminders, the end of Google's pass and a weekly scan."""
    ada, app = fit_asked(house, clock)
    approve(house, clock, ada, app)
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", "Your membership has been cancelled. Your reference is FG48213.", thread="th1", receipt=False)
    google.arrive("Streambox <billing@streambox.example>", "Your receipt", "Streambox charged you $12.99 monthly")
    for g in app.bot.services.gmail.boxes:
        g.access, g.until = "worn-out", 0
    later(house, clock, app, days=9)
    app.bot.scanner.thread.join(10)
    assert app.store.sub(1)["status"] == "cancelled" and app.store.one("SELECT 1 FROM charges WHERE company='Streambox'")
    assert all(g.access == "acc-ada@gmail.com" for g in app.bot.services.gmail.boxes)      # a new pass, not the worn-out one
    told = [m["Subject"] for m in google.sent if m["To"] == "ada@gmail.com"]
    assert len([s for s in told if "Fitgym" in s]) == 1                       # one message about it, not one for every day missed
    to_them = [m for m in google.sent if m["To"] == "help@fitgym.com"]
    later(house, clock, app, days=1)
    assert len(to_them) == 1 == len([m for m in google.sent if m["To"] == "help@fitgym.com"])


def test_the_owner_hears_once_when_the_timer_stops(house, clock):
    said = lambda: len([m for m in house.telegram.sent if "timer has stopped" in m["text"]])
    house.tick()
    clock.forward(days=2)
    house.tick()
    assert not said()                                                         # there never was a timer
    house.woken()
    for hours in (1, 1):
        clock.forward(hours=hours)
        house.tick()
    clock.forward(days=1)
    house.tick()                                                              # we only just woke up ourselves
    assert not said()
    for _ in range(3):
        clock.forward(minutes=21)
        house.tick()
    assert said() == 1 and house.telegram.to == OWNER and "https://t.example/wake every 5 minutes" in house.telegram.sent[-1]["text"]
    house.woken()
    clock.forward(hours=4)
    house.tick(), clock.forward(minutes=21), house.tick()
    assert said() == 2


# leaving ---------------------------------------------------------------------------------------------

def test_erasing_leaves_nothing_behind(house, two, google):  # noqa: F811
    ada, ben, app = two
    folder = app.cfg.data_dir
    ada.get("/erase").post("/erase")
    assert "ref-ada@gmail.com" in google.revoked and ada.get("/home", follow=False).where == "/login"
    left = b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())
    assert b"Fitgym" not in left and b"ref-ada" not in left and b"ada@gmail.com" not in left
    assert not house.accounts.conn.execute("SELECT 1 FROM people WHERE email='ada@gmail.com'").fetchone()
    assert ben.get("/home", follow=False).code == 200
