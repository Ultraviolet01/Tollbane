"""News and reminders for people who aren't looking: in Telegram, or by email from their own Gmail to itself."""
import re

import pytest

from test_gmail import YES, build, finish_scan, google, me, with_google  # noqa: F401
from test_web import ADA, sign_in
from tollbane.gmail import Mailboxes

FIT = b"Date,Description,Amount\n2026-10-03,FITGYM,-40.00\n2026-11-03,FITGYM,-40.00\n2026-12-03,FITGYM,-40.00\n"


@pytest.fixture
def house(tmp_path, clock, google):  # noqa: F811
    return build(tmp_path, clock, google)


def away(app):
    app.bot.seen = float("-inf")


def later(house, clock, app, **by):
    clock.forward(**by)
    for g in app.bot.services.gmail.boxes:
        g.looked = 0
    away(app)
    house.tick()


def asked(house, clock):
    """Ada, with Gmail and no Telegram, has asked Fitgym to cancel."""
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(FIT)
    b.post("/sub/1/cancel")
    b.post("/account", name="Ada Obi", email="ada@gmail.com", next="/sub/1/reach")
    b.post("/sub/1/contact", contact="help@fitgym.com")
    b.post("/sub/1/route", route="gmail")
    return b, app


def approve(house, clock, b, app):
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    later(house, clock, app, seconds=16)
    return a


def notes(google):  # noqa: F811
    return [m for m in google.sent if m["To"] == "ada@gmail.com"]


def test_the_page_says_it_is_watching_and_does_not_ask_for_a_paste(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    later(house, clock, app, seconds=61)
    page = b.get("/sub/1").text
    assert "watching your Gmail for their reply" in page and "Last checked" in page and "You’ll get an email when they answer" in page
    assert "paste it below" not in page and "<details class=\"whole\"><summary>Did they answer somewhere else?" in page


def test_the_answer_is_emailed_from_them_to_them_only(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    assert len(google.sent) == 1 and google.sent[0]["To"] == "help@fitgym.com" and not notes(google)
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", YES, thread="th1", receipt=False)
    later(house, clock, app, seconds=61)
    (note,) = notes(google)
    assert note["Subject"] == "Fitgym: cancelled" and "ada@gmail.com" in note["From"] and google.senders[-1] == "ada@gmail.com"
    body = note.get_content()
    assert "https://t.example/sub/1" in body and "FG48213" in body and "<" not in body and "turn it off in Settings" in body
    assert "TB-" not in body + note["Subject"]                              # so it is never taken for a reply
    import inspect
    assert list(inspect.signature(Mailboxes.remind).parameters) == ["self", "subject", "body"]


def test_no_email_while_they_are_looking_or_when_it_is_off(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    b.get("/sub/1")                                                          # the page is open
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", "Please tell us your account number.", thread="th1", receipt=False)
    clock.forward(seconds=61)
    app.bot.services.gmail.boxes[0].looked = 0
    house.tick()
    assert not notes(google) and app.store.sub(1)["status"] != "cancelled"
    assert "Turn off" in b.get("/settings").text
    b.post("/alerts", on="no")
    later(house, clock, app, days=2)
    assert not notes(google) and app.bot.tells == ""


def test_what_is_left_open_is_mentioned_again_but_not_for_ever(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    later(house, clock, app, hours=2)
    assert not notes(google)
    later(house, clock, app, hours=2)
    (note,) = notes(google)
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    assert "waiting for your yes" in note["Subject"] and f"/approve/{a['id']}" in note.get_content()
    for _ in range(12):
        later(house, clock, app, minutes=30)
    assert len(notes(google)) == 1
    google.sent.clear()
    b.post("/sub/1/self")                                                    # they do it themselves, and forget
    for _ in range(24 * 12):
        later(house, clock, app, hours=1)
    assert [m["Subject"] for m in notes(google) if "Have you cancelled Fitgym yet" in m["Subject"]] == ["Have you cancelled Fitgym yet? Show Tollbane what they said, and it keeps your proof."] * 3


def test_several_things_are_one_message(house, clock, google):  # noqa: F811
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(FIT + FIT.split(b"\n", 1)[1].replace(b"FITGYM", b"STREAMBOX"))
    b.post("/account", name="Ada Obi", email="ada@gmail.com", next="/home")
    for i in (1, 2):
        b.post(f"/sub/{i}/cancel")
    later(house, clock, app, hours=25)
    (note,) = notes(google)
    text = note.get_content()
    assert note["Subject"] == "2 things are waiting for you" and "Fitgym" in text and "Streambox" in text and len(re.findall("https://", text)) == 2
    b.post("/sub/1/keep")
    b.post("/sub/2/keep")
    later(house, clock, app, days=9)
    assert not [m for m in notes(google)[1:] if "chose to cancel" in m.get_content()]


def test_with_telegram_it_is_said_there_with_buttons(house, clock, google):  # noqa: F811
    b = sign_in(house, ADA)
    with_google(house, b)
    app = house.app(ADA)
    finish_scan(house, app)
    b.get("/add").upload(FIT)
    b.post("/account", name="Ada Obi", email="ada@gmail.com", next="/home")
    b.post("/sub/1/cancel")
    later(house, clock, app, hours=25)
    last = house.telegram.sent[-1]
    assert "You chose to cancel Fitgym" in last["text"] and last["buttons"][0]["callback_data"] == "cancel:1" and not notes(google)


def test_our_own_notes_are_not_read_as_receipts(house, google):  # noqa: F811
    with_google(house)
    finish_scan(house, me(house))
    assert all("-from:me" in q for q in google.searches if "newer_than" in q)


def test_an_old_pass_after_the_server_slept_is_replaced(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    google.old.append(1)                                                     # Gmail refuses the send: nothing went out
    approve(house, clock, b, app)
    assert [m["To"] for m in google.sent] == ["help@fitgym.com"] and app.store.one("SELECT status FROM jobs")["status"] == "waiting"
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", YES, thread="th1", receipt=False)
    google.old.append(1)
    later(house, clock, app, seconds=61)
    assert app.store.sub(1)["status"] == "cancelled" and not app.store.one("SELECT 1 FROM activity WHERE action='inbox check failed'")


def test_an_hour_asleep_ends_the_pass(house, clock, google, monkeypatch):  # noqa: F811
    from tollbane import gmail
    b, app = asked(house, clock)
    box = app.bot.services.gmail.boxes[0]
    box._headers()
    before, real = len(google.tokens), gmail.time.time
    box._headers()
    assert len(google.tokens) == before
    monkeypatch.setattr(gmail.time, "time", lambda: real() + 3600)          # only the clock on the wall has moved
    box._headers()
    assert len(google.tokens) == before + 1


def test_last_checked_is_only_about_checks_that_worked(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    good = app.store.get("mail_checked")
    for _ in range(3):
        google.old += [1, 1]
        later(house, clock, app, seconds=61)
        house.tick()                                                         # too soon to ask again, which proves nothing
    assert app.store.get("mail_checked") == good
    assert len(app.store.all("SELECT 1 FROM activity WHERE action='inbox check failed'")) == 1
    google.old.clear()
    later(house, clock, app, seconds=61)
    assert app.store.get("mail_checked") == app.store.now()


def test_it_stays_up_for_a_quick_answer(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    assert not house.up()
    approve(house, clock, b, app)
    assert house.up() and app.up() and not house.busy()
    clock.forward(minutes=14)
    assert house.up()
    clock.forward(minutes=2)
    assert not house.up()                                                    # the timer wakes it from here on


def test_no_reason_to_stay_up_once_they_answered(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", YES, thread="th1", receipt=False)
    later(house, clock, app, seconds=61)
    assert app.store.sub(1)["status"] == "cancelled" and not app.up()


def test_being_woken_reads_the_reply_to_the_end_before_it_sleeps_again(house, clock, google):  # noqa: F811
    import threading
    import urllib.request
    from tollbane.app import server
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", YES, thread="th1", receipt=False)
    clock.forward(hours=3)
    app.bot.services.gmail.boxes[0].looked = 0
    away(app)
    s = server(house, 0)                                                     # nothing else is running: only the timer calls
    threading.Thread(target=s.serve_forever, daemon=True).start()
    with urllib.request.urlopen(f"http://127.0.0.1:{s.server_port}/wake") as r:
        assert r.status == 200
    s.shutdown()
    assert app.store.sub(1)["status"] == "cancelled" and notes(google)[0]["Subject"] == "Fitgym: cancelled"


def test_a_company_that_takes_days_is_still_heard(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    for _ in range(9):
        later(house, clock, app, days=1)
    assert [m["Subject"] for m in notes(google)] == ["Fitgym hasn't replied yet"] * 2                    # after 3 and 7 days
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", YES, thread="th1", receipt=False)
    later(house, clock, app, minutes=5)
    assert app.store.sub(1)["status"] == "cancelled" and notes(google)[-1]["Subject"] == "Fitgym: cancelled"


def test_silence_is_said_a_few_times_and_the_end_too(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    said = []
    for day in range(1, 90):
        before = len(notes(google))
        later(house, clock, app, days=1)
        said += [(day, m["Subject"]) for m in notes(google)[before:] if "Fitgym" in m["Subject"]]
    assert [d for d, s in said if "hasn't replied yet" in s] == [3, 7, 14] and [d for d, s in said if "never replied" in s] == [60]
    assert "It isn't cancelled" in [m for m in notes(google) if "never replied" in m["Subject"]][0].get_content()
