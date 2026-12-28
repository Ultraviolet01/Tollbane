"""The account number is asked for once, at the start, so the company has less reason to write back."""
import json

import pytest

from test_alerts import FIT, approve, asked, later
from test_gmail import build, finish_scan, google, me, with_google  # noqa: F401
from test_web import ADA, sign_in


@pytest.fixture
def house(tmp_path, clock, google):  # noqa: F811
    return build(tmp_path, clock, google)


def body(app):
    return json.loads(app.store.one("SELECT payload FROM approvals ORDER BY id DESC")["payload"])


def test_it_is_in_the_first_email_and_remembered(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    assert "Account or member number:" not in body(app)["body"] and "member number, if you have one" in b.get("/sub/1/reach").text      # it is optional
    page = b.post("/sub/1/route", route="gmail", account="  55-1234 ").text
    assert "Account or member number: 55-1234" in page and "Account or member number: 55-1234" in body(app)["body"]
    approve(house, clock, b, app)
    assert "Account or member number: 55-1234" in google.sent[0].get_content()
    assert 'value="55-1234"' in b.get("/sub/1/reach").text
    b.post("/sub/1/followup")
    assert "55-1234" in body(app)["body"]
    b.post("/sub/1/route", route="gmail", account="")                         # and forgotten when they clear it
    assert "Account or member number:" not in body(app)["body"] and app.bot.number(app.store.sub(1)) == ""


def test_a_card_number_or_password_never_gets_in(house, clock):
    b, app = asked(house, clock)
    before = app.store.one("SELECT count(*) n FROM approvals")["n"]
    for bad in ("4111 1111 1111 1111", "password: hunter2", "x" * 41):
        b.post("/sub/1/route", route="gmail", account=bad)
        assert b.code == 400 and "doesn't look like an account" in b.text and "Send from your Gmail" in b.text
    assert app.store.one("SELECT count(*) n FROM approvals")["n"] == before and not app.store.get("numbers")
    b.post("/sub/1/route", route="gmail", account="<b>\"1\"</b>")
    assert "<b>\"1\"" not in b.get("/sub/1/reach").raw.decode()


def test_if_they_still_ask_the_answer_is_ready(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    b.post("/sub/1/route", route="gmail", account="55-1234")
    approve(house, clock, b, app)
    google.arrive("Fitgym <help@fitgym.com>", "Re: cancel", "Please send us your account number so we can find you.", thread="th1", receipt=False)
    later(house, clock, app, seconds=61)
    assert "My account or member number is 55-1234.</textarea>" in b.get("/sub/1").text
    b.post("/sub/1/answer", words="My account or member number is 55-1234.")
    assert "/approve/" in b.text and app.store.one("SELECT status FROM approvals ORDER BY id DESC")["status"] == "pending"      # still needs a yes


def test_in_the_chat(house, clock, google):  # noqa: F811
    b = sign_in(house, ADA)
    with_google(house, b)
    app = house.app(ADA)
    finish_scan(house, app)
    b.get("/add").upload(FIT)
    app.bot.save_profile("Ada Obi", "ada@gmail.com")
    app.bot.remember(app.store.sub(1), "email", "help@fitgym.com")
    house.tap(ADA, "route:1:gmail")
    last = house.telegram.sent[-1]
    assert "Add account number" in [x["text"] for x in last["buttons"]][-1]
    house.tap(ADA, "number:1")
    house.type(ADA, "4111 1111 1111 1111")
    assert "doesn't look like" in house.telegram.sent[-1]["text"]
    house.tap(ADA, "number:1")
    house.type(ADA, "55-1234")
    last = house.telegram.sent[-1]
    assert "Account or member number: 55-1234" in last["text"] and "Change account number" in [x["text"] for x in last["buttons"]][-1]
    assert app.store.one("SELECT count(*) n FROM approvals WHERE status='pending'")["n"] == 1       # the old request can't be used


def test_people_and_companies_keep_their_own(house, clock):
    b, app = asked(house, clock)
    b.post("/sub/1/route", route="gmail", account="55-1234")
    b.get("/add").upload(FIT.replace(b"FITGYM", b"STREAMBOX"))
    other = app.store.one("SELECT * FROM subscriptions WHERE company='Streambox'")
    assert app.bot.number(other) == "" and app.bot.number(app.store.sub(1)) == "55-1234"
