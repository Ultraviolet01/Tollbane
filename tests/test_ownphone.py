"""Calling a company from your own phone, with Tollbane's help."""
import json

import pytest

from test_box import box, build
from test_web import ADA, BEN, OWNER, sign_in
from tollbane import asks, ownphone
from tollbane.demo import SAMPLE
from tollbane.services import ServiceError


@pytest.fixture
def house(tmp_path, clock, box):
    return build(tmp_path, clock, box)


def ready(house, who=ADA):
    b = sign_in(house, who)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada <b>Obi</b>", email="ada@example.com")
    return b, house.app(who)


def test_everything_they_need_is_on_one_page(house):
    b, app = ready(house)
    assert "Call them yourself" in b.get("/sub/1/reach").text
    page = b.get("/sub/1/call")
    assert "won’t guess one" in page.text and "tel:" not in page.text.replace('type="tel"', "")
    assert "Ada &lt;b&gt;Obi&lt;/b&gt;" in page.raw.decode() and "ada@example.com" in page.text and "$40.00 a month" in page.text
    b.post("/sub/1/contact", contact="+234 801 234 5678", next="call")       # any country: it is their own phone
    assert 'href="tel:+2348012345678"' in b.text and "Before you hang up" in b.text
    assert all(a in b.text and x in b.text for a, x in ownphone.ANSWERS)
    assert not app.store.all("SELECT * FROM jobs") and not app.store.all("SELECT * FROM approvals")       # nothing leaves Tollbane


def test_a_yes_is_theirs_and_never_called_proven(house):
    b, app = ready(house)
    b.post("/sub/1/call", how="cancelled", words="Sam said I won't be charged again", reference="fg 48213")
    sub = app.store.sub(1)
    assert (sub["status"], sub["confirmed_by"], sub["route"]) == ("cancelled", "user", "called")
    assert "Confirmed by you" in b.text and ">Proven<" not in b.text and "didn’t hear it from the company" in b.text
    assert "Sam said I won't be charged again" in b.text and "FG 48213" in b.text
    assert app.store.one("SELECT reference FROM proof")["reference"] == "FG 48213"
    assert b.get("/sub/1/call").text == b.get("/sub/1").text                 # done, so there is nothing to call about


@pytest.mark.parametrize("how, words, status, wants", [
    ("later", "They'll email me tomorrow", "waiting", []),
    ("wants", "They need my account number to go on", "not_proven", ["details"]),
    ("wants", "", "not_proven", ["question"]),
    ("wants", "There is an early termination fee of $50", "not_proven", ["fee"]),
    ("refused", "", "not_proven", ["refused"]),
    ("refused", "He was rude", "not_proven", ["refused"])])
def test_other_endings(house, how, words, status, wants):
    b, app = ready(house)
    b.post("/sub/1/call", how=how, words=words)
    assert app.store.sub(1)["status"] == status and [n["kind"] for n in asks.still(app.store, 1)] == wants
    assert ("needs something" in b.text) == bool(wants) and "Telegram when they answer" not in b.text
    if wants:
        assert "Help me call them" in b.text


def test_nobody_answered_changes_nothing(house):
    b, app = ready(house)
    b.post("/sub/1/call", how="nobody")
    assert app.store.sub(1)["status"] == "active" and not app.store.all("SELECT * FROM proof") and "Here’s how to reach them" in b.text
    assert app.store.one("SELECT 1 FROM activity WHERE action='you called them'")


def test_mistakes_keep_what_was_typed(house):
    b, app = ready(house)
    b.post("/sub/1/call", how="cancelled", words="card 4242 4242 4242 4242")
    assert b.code == 400 and "Nothing was saved" in b.text and "card 4242 4242 4242 4242</textarea>" in b.text and 'value="cancelled" required checked' in b.text
    assert b.post("/sub/1/call", how="bribe", words="x").code == 400 and b.post("/sub/1/call", words="x").code == 400
    assert b.post("/sub/1/call", how="later", reference="9" * 41).code == 400
    assert app.store.sub(1)["status"] == "active" and not app.store.all("SELECT * FROM proof")
    assert sign_in(house, BEN).get("/sub/1/call").code == 404


def test_saying_it_instead_of_typing(house):
    b, app = ready(house)

    class Ears:
        def hear(self, audio, kind, names):
            if audio == b"down":
                raise ServiceError("Deepgram did not answer")
            return "" if audio == b"quiet" else f"They said yes {kind}"
    say = lambda audio, kind="audio/webm;codecs=opus", token=None: b._go("POST", "/listen", audio, {"X-Token": b.token if token is None else token, "Content-Type": kind})
    b.get("/sub/1/call")
    assert "data-mic" not in b.text and say(b"x").code == 400
    app.bot.services.listen = Ears()
    assert "data-mic" in b.get("/sub/1/call").text
    assert json.loads(say(b"x").raw) == {"text": "They said yes audio/webm"} and json.loads(say(b"x", "audio/mp4").raw)["text"].endswith("audio/mp4")
    assert say(b"quiet").code == 400 and say(b"down").code == 502 and say(b"x", "text/html").code == 400 and say(b"").code == 400
    assert say(b"x", token="wrong").code == 403
    app.bot.may_listen = lambda: False
    assert say(b"x").code == 429


def test_in_telegram_too(house):
    house.type(OWNER, "/start")
    b, app = ready(house, OWNER)
    house.tap(OWNER, "ring:1")
    said = house.telegram.sent[-1]
    assert "Say:" in said["text"] and "Ada &lt;b&gt;Obi" in said["text"] and len(said["buttons"]) == len(ownphone.OUTCOMES)
    house.tap(OWNER, "rang:1:nobody")
    assert app.store.sub(1)["status"] == "active"
    house.tap(OWNER, "rang:1:cancelled")
    house.type(OWNER, "Yes it's done, reference number FG48213")
    assert (app.store.sub(1)["status"], app.store.sub(1)["confirmed_by"]) == ("cancelled", "user")
    assert "FG48213" in " ".join(m["text"] for m in house.telegram.sent[-3:])
    house.tap(OWNER, "rang:2:later")
    app.bot.services.listen = type("E", (), {"hear": lambda *_: "They will email me"})()
    app.bot.tg.download = lambda _: b"OggS"
    house.send(OWNER, message={"message_id": 9, "from": {"id": OWNER}, "chat": {"id": OWNER, "type": "private"}, "voice": {"file_id": "v", "duration": 4}}) if hasattr(house, "send") else app.bot._voice({"file_id": "v", "duration": 4})
    assert app.store.sub(2)["status"] == "waiting" and "They will email me" in app.store.one("SELECT text FROM proof WHERE sub_id=2")["text"]
