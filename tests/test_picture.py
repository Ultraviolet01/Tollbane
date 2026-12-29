"""A screenshot added on the website: kept, shown only to its owner, and never called the company's own word."""
import io
import json
import zipfile

import pytest

from test_alerts import approve, asked
from test_gmail import Browser, build, finish_scan, google, me, with_google  # noqa: F401
from tollbane import evidence, sight, web

PNG, JPG, WEBP = b"\x89PNG\r\n\x1a\n" + b"p" * 50, b"\xff\xd8\xff" + b"j" * 50, b"RIFF\x00\x00\x00\x00WEBP" + b"w" * 50


@pytest.fixture
def house(tmp_path, clock, google):  # noqa: F811
    return build(tmp_path, clock, google)


@pytest.fixture
def waiting(house, clock, google):  # noqa: F811
    b, app = asked(house, clock)
    approve(house, clock, b, app)
    b.get("/sub/1")
    return b, app


@pytest.fixture(autouse=True)
def eyes(monkeypatch):
    """What is written in the picture. The real reader is tried in test_sight.py."""
    said = {"text": "Your Fitgym membership has been cancelled."}
    monkeypatch.setattr(sight, "words", lambda data: said["text"])
    return said


def show(b, data=PNG, sub=1, token=None):
    b._go("POST", f"/sub/{sub}/picture", data, {"X-Token": b.token if token is None else token})
    return b.code, json.loads(b.raw)


def test_adding_one_and_saying_yes(waiting):
    b, app = waiting
    assert 'data-upload="/sub/1/picture"' in b.text and "Telegram" not in b.text.split("Or show a screenshot")[1].split("</div>")[0]
    assert show(b) == (200, {"go": "/sub/1"})
    page = b.get("/sub/1").text
    assert "Does it clearly say your Fitgym subscription is cancelled?" in page and app.store.sub(1)["status"] == "waiting"      # nothing is decided yet
    picture = app.store.one("SELECT * FROM proof WHERE kind='screenshot'")
    assert page.count(f'src="/sub/1/picture/{picture["id"]}"') == 1
    b._go("GET", f"/sub/1/picture/{picture['id']}")
    assert b.raw == PNG and b.code == 200
    page = b.get("/sub/1").post("/sub/1/pictured", answer="yes").text
    assert app.store.sub(1)["confirmed_by"] == "user" and "Confirmed by you" in page and "didn’t hear it from the company itself" in page and ">Proven<" not in page
    assert "Tollbane read “Your Fitgym membership has been cancelled” in it" in page
    assert "Does it clearly say" not in page and f"/sub/1/picture/{picture['id']}" in page                    # still there to look at
    _, pack = evidence.build(app.store, app.cfg, 1)
    files = zipfile.ZipFile(io.BytesIO(pack))
    assert any(files.read(n) == PNG for n in files.namelist())


def test_both_look_at_it(waiting, eyes):
    b, app = waiting
    show(b)
    page = b.get("/sub/1").text
    assert "Tollbane read this in it: “Your Fitgym membership has been cancelled”. That says it’s cancelled." in page and "Yes, it’s cancelled" in page
    b.post("/sub/1/pictured", answer="no")                                    # reading it is never enough by itself
    assert app.store.sub(1)["status"] == "not_proven"
    eyes["text"] = "Fitgym Premium\nRenews 24 December 2027\nCancel Subscription"
    show(b, JPG)
    page = b.get("/sub/1").text
    assert "Careful. Tollbane read this in it: “Renews 24 December 2027”. That doesn’t say it’s cancelled." in page and "I’m sure it’s cancelled" in page
    page = b.post("/sub/1/pictured", answer="yes").text                       # they may know better, and it is written down who said what
    assert "but Tollbane read “Renews 24 December 2027” in it" in page and app.store.sub(1)["confirmed_by"] == "user" and ">Proven<" not in page


def test_when_it_cannot_be_read(waiting, eyes):
    b, app = waiting
    eyes["text"] = None
    show(b)
    assert "Tollbane can’t check a picture itself" in b.get("/sub/1").text
    app.store.put("picture", app.store.one("SELECT max(id) id FROM proof")["id"])                # one that was waiting before this existed
    eyes["text"] = "Streambox. Your plan was cancelled."
    page = b.get("/sub/1").text
    assert "That says it’s cancelled. It doesn’t show the name Fitgym" in page


def test_not_clearly_is_not_proof(waiting):
    b, app = waiting
    show(b, JPG)
    page = b.get("/sub/1").post("/sub/1/pictured", answer="no").text
    assert app.store.sub(1)["status"] == "not_proven" and "doesn't clearly show" in page and "Does it clearly say" not in page
    assert 'data-upload="/sub/1/picture"' in page and "do you have a screenshot?" in page
    assert show(b, WEBP)[0] == 200                                            # they can try again with a better one
    before = app.store.sub(1)["status"]
    b.get("/sub/1").post("/sub/1/pictured", answer="yes")
    assert before == "not_proven" and app.store.sub(1)["status"] == "cancelled"
    b.post("/sub/1/pictured", answer="no")                                    # an old button does nothing
    assert app.store.sub(1)["status"] == "cancelled" and show(b)[0] == 409


@pytest.mark.parametrize("data", [b"", b"hello", b"<svg onload=alert(1)>", b"RIFF\x00\x00\x00\x00WAVE", b"%PDF-1.4", b"<html>"])
def test_only_real_pictures(waiting, data):
    b, app = waiting
    assert show(b, data)[0] == 400 and not app.store.one("SELECT 1 FROM proof WHERE kind='screenshot'")


def test_there_is_a_limit(waiting):
    b, app = waiting
    assert [show(b, PNG + bytes([i]))[0] for i in range(web.MOST_PICTURES + 1)] == [200] * web.MOST_PICTURES + [409]
    assert web.limit("/sub/1/picture") == 8_000_000 and web.limit("/sub/1/paste") == web.MAX_FORM


def test_nobody_else_can_add_or_see_one(house, waiting, google):  # noqa: F811
    b, app = waiting
    show(b)
    number = app.store.one("SELECT id FROM proof WHERE kind='screenshot'")["id"]
    google.who = "ben@gmail.com"
    ben = with_google(house, Browser(house))
    finish_scan(house, me(house, "ben@gmail.com"))
    ben.get("/settings")
    ben._go("GET", f"/sub/1/picture/{number}")
    assert ben.code == 404
    ben._go("POST", "/sub/1/picture", PNG, {"X-Token": ben.token})
    assert ben.code == 404
    assert show(b, token=ben.token)[0] == 403 and show(b, token="")[0] == 403
    nobody = Browser(house)
    nobody._go("POST", "/sub/1/picture", PNG)
    assert nobody.code == 401
    nobody._go("GET", f"/sub/1/picture/{number}")
    assert nobody.code == 303 and nobody.where == "/login"
    b._go("GET", "/sub/1/picture/1")                                          # a proof that isn't a picture
    assert b.code == 404 or number == 1
