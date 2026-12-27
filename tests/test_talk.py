"""What a person can see and keep: both sides of a call, its recording, and a copy in Box."""
import io
import json
import zipfile
from datetime import datetime, timezone

from test_box import box, build
from test_web import ADA, BEN, OWNER, later, sign_in
from tollbane import checker, services
from tollbane.demo import SAMPLE

CALL = ("AI: Hello, I'm an AI assistant calling for Ada Obi.\nUser: We can pause it <b>for you</b>.\nInstead of cancelling.\n"
        "AI: I can't accept that.\nUser: Okay. Your membership has been cancelled. Your reference number is FG48213.")


class Phone:
    def __init__(self, transcript):
        self.transcript, self.broken = transcript, False

    def start(self, number, payload):
        return "c1"

    def status(self, _):
        return {"ended": True, "reason": "customer-ended-call", "kind": "talked", "transcript": self.transcript, "recording": "http://theirs", "whole": "http://both", "control": ""}

    def sound(self, url):
        assert url == "http://both"
        if self.broken:
            raise services.ServiceError("Vapi did not answer")
        return b"RIFF" + bytes(range(100))


class Ears:
    def transcribe(self, url):
        assert url == "http://theirs"                     # the check only hears the company
        return "Your membership has been cancelled. Your reference number is F G 4 8 2 1 3."


def call_them(house, clock, transcript=CALL, broken=False):
    app = house.app(OWNER)
    app.bot.services.phone, app.bot.services.ears = Phone(transcript), Ears()
    app.bot.services.phone.broken = broken
    b = sign_in(house, OWNER)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    b.post("/sub/1/contact", contact="+15555550100")
    b.post("/sub/1/route", route="phone")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    later(house, clock, 30)
    later(house, clock, 5)
    return app, b.get("/sub/1")


def test_both_sides_of_a_call_the_recording_and_the_steps(tmp_path, clock, box):
    house = build(tmp_path, clock, box)
    app, b = call_them(house, clock)
    assert app.store.sub(1)["status"] == "cancelled"
    raw = b.raw.decode()
    assert "We can pause it &lt;b&gt;for you&lt;/b&gt;. Instead of cancelling." in raw and "I can&#x27;t accept that." in raw
    assert raw.index("calling for Ada Obi") < raw.index("can pause it") < raw.index("Every step Tollbane took") < raw.index("The call ended")
    row = app.store.one("SELECT * FROM proof WHERE kind='recording'")
    path = f"/sub/1/recording/{row['id']}"
    assert f'src="{path}"' in raw and b.get(path).raw == b"RIFF" + bytes(range(100))
    for asked, code, got in (("bytes=0-3", 206, b"RIFF"), ("bytes=102-", 206, bytes([98, 99])), ("bytes=-1", 206, bytes([99])), ("bytes=900-", 416, b""), ("junk", 200, b"RIFF" + bytes(range(100)))):
        r = b._go("GET", path, headers={"Range": asked})
        assert (r.code, r.raw) == (code, got)
    assert b.get(path.replace("/sub/1", "/sub/2")).code == 404 and b.get(f"/sub/1/recording/{row['id'] - 1}").code == 404

    kept = box.inside(app.store.sub(1)["company"])
    pack = zipfile.ZipFile(io.BytesIO(next(v for k, v in kept.items() if k.endswith(".zip"))))
    assert any(n.endswith("recording.wav") for n in pack.namelist()) and any(n.endswith("call-transcript.txt") for n in pack.namelist())
    page = next(v for k, v in kept.items() if k.endswith(".html")).decode()
    assert "<b>Tollbane:</b> I can&#x27;t accept that." in page and "&lt;b&gt;for you" in page


def test_nobody_else_can_hear_it(tmp_path, clock, box):
    house = build(tmp_path, clock, box)
    app, _ = call_them(house, clock)
    row = app.store.one("SELECT * FROM proof WHERE kind='recording'")
    b = sign_in(house, ADA)
    b.upload(SAMPLE.read_bytes())
    assert b.get(f"/sub/1/recording/{row['id']}").code == 404 and "calling for" not in b.get("/sub/1").text


def test_a_call_without_a_yes_is_kept_in_box_too(tmp_path, clock, box):
    house = build(tmp_path, clock, box)
    app, b = call_them(house, clock, "AI: Please cancel it.\nUser: No, you have to come in.", broken=True)
    assert app.store.sub(1)["status"] == "not_proven" and "No, you have to come in." in b.text and "<audio" not in b.text
    assert any(k.endswith(".zip") for k in box.inside(app.store.sub(1)["company"]))
    assert not any("Evidence for" in m["text"] for m in house.telegram.sent)


def test_emails_show_what_was_sent_and_what_came_back(tmp_path, clock, box):
    house = build(tmp_path, clock, box, mode="practice")
    b = sign_in(house, ADA)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    b.post("/sub/1/contact", contact="help@fitgym.com")
    b.post("/sub/1/route", route="email")
    app = house.app(ADA)
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    for _ in range(6):
        later(house, clock, 30)
    text = b.get("/sub/1").text
    assert "The whole conversation" in text and json.loads(a["payload"])["subject"] in text and "stop all future charges" in text
    reply = app.store.one("SELECT * FROM proof WHERE kind='email-reply'")
    assert reply and reply["text"][:40] in text


def test_a_call_is_read_only_once_its_words_and_sound_are_ready(monkeypatch):
    said = {"status": "ended", "endedReason": "customer-ended-call", "endedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"), "artifact": {"transcript": "User: Cancelled."}}
    monkeypatch.setattr(services, "call", lambda *_, **__: said)
    v = services.Vapi("http://v", "p", 60)
    assert not v.status("c")["ended"]
    said["artifact"]["presignedMonoUrl"] = "http://both"
    assert v.status("c")["ended"] and v.status("c")["whole"] == "http://both"
    said["artifact"], said["endedAt"] = {"transcript": "User: Cancelled."}, "2026-01-01T00:00:00.000Z"
    assert v.status("c")["ended"]                         # it never came, so go on without it
    said |= {"endedReason": "no-answer", "endedAt": datetime.now(timezone.utc).isoformat()}
    assert v.status("c")["ended"]


def test_turns_join_broken_lines():
    assert checker.turns("AI: a\nUser: b\nc\n\nAgent: d") == [(True, "a"), (False, "b c"), (False, "d")]
