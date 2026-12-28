"""Real calls go wrong in many ways. None of them may lose the words, ring twice, or be called proof."""
from datetime import datetime, timedelta, timezone

import pytest

from test_box import box, build
from test_talk import CALL, Ears, Phone, call_them
from test_web import OWNER, later, sign_in
from tollbane import phone, services
from tollbane.config import Config
from tollbane.demo import SAMPLE

rows = lambda app, kind: app.store.all("SELECT * FROM proof WHERE kind=? ORDER BY id", kind)


@pytest.mark.parametrize("reason, spoke, kind", [
    ("customer-ended-call", True, "talked"), ("assistant-ended-call", True, "talked"), ("exceeded-max-duration", True, "talked"), ("customer-ended-call", False, "talked"),
    ("silence-timed-out", False, "talked"), ("voicemail", True, "nobody"), ("customer-did-not-answer", False, "nobody"), ("customer-busy", False, "nobody"), ("twilio-failed-to-connect-call", False, "nobody"),
    ("call.in-progress.error-providerfault-outbound-sip-480-temporarily-unavailable", False, "nobody"), ("call.in-progress.error-vapifault-worker-died", False, "nobody"),
    ("call.in-progress.error-vapifault-worker-died", True, "talked"),       # it broke, but they had already spoken
    ("call.start.error-vapi-number-outbound-daily-limit", False, "never"), ("call.start.error-subscription-insufficient-credits", False, "never"), ("call.start.error-get-phone-number", False, "never"),
    ("twilio-reported-customer-misdialed", False, "never"), ("assistant-not-valid", False, "never"), ("sip-outbound-unallocated-number", False, "never")])
def test_every_way_a_call_can_end(reason, spoke, kind):
    assert phone.ending(reason, spoke)[0] == kind and bool(phone.ending(reason, spoke)[1]) == (kind == "never")


def test_only_ordinary_numbers_are_rung():
    assert not phone.problem("+12125550100", ["+1"]) and not phone.problem("+2348012345678", ["+1", "+234"])
    for bad in ("+2348012345678", "+18765550100", "+19005550100", "+1212555", "+121255501001"):
        assert "Nobody was called" in phone.problem(bad, ["+1"])


def test_tries_again_only_in_office_hours():
    at = lambda *d: datetime(*d, tzinfo=timezone.utc)
    assert phone.next_try("+12125550100", at(2026, 12, 28, 15, 0)) == at(2026, 12, 28, 16, 0)                # Monday
    assert phone.next_try("+12125550100", at(2026, 12, 25, 22, 30)) == at(2026, 12, 28, 14, 5)               # Friday evening
    assert phone.next_try("+442071234567", at(2026, 12, 25, 22, 30)) == at(2026, 12, 25, 23, 30)             # hours unknown


def test_who_calls_and_by_which_rules():
    a = services.Vapi("http://v", "p", 300).assistant({"company": "Fitgym", "name": "Ada\n Obi", "email": "ada@example.com", "account": "55-1234"})
    rules = a["model"]["messages"][0]["content"]
    assert a["firstMessage"].startswith("Hello, I'm an AI assistant calling for Ada Obi. This call is recorded.")
    for must in ("Say it again to every new person", "voicemail, end the call", "account or member number 55-1234", "cannot accept anything else", "Never guess", "only the account holder", "wait quietly", "unless they said it first"):
        assert must in rules
    assert a["voicemailDetection"]["provider"] == "vapi" and "voicemailMessage" not in a and a["maxDurationSeconds"] == 300 and a["artifactPlan"]["recordingEnabled"]
    assert "account or member number" not in services.Vapi("http://v", "p", 300).assistant({"company": "x", "name": "y", "email": "z"})["model"]["messages"][0]["content"]


def test_the_time_limit_can_be_set_but_not_removed(monkeypatch):
    assert Config().max_call_seconds == 300
    for given, seconds in (("10", 600), ("999", 900), ("0", 60)):
        monkeypatch.setenv("TOLLBANE_CALL_MINUTES", given)
        assert Config().max_call_seconds == seconds


def test_what_vapi_says_is_read_right(monkeypatch):
    said = {"status": "ended", "endedReason": "customer-ended-call", "startedAt": "2026-01-01T00:00:00.000Z", "endedAt": "2026-01-01T00:01:05.000Z", "cost": 0.07,
            "artifact": {"transcript": "AI: hi\nUser: yes", "presignedMonoUrl": "http://both", "recordingUrl": "http://private"}}
    monkeypatch.setattr(services, "call", lambda *_, **__: said)
    s = services.Vapi("http://v", "p", 60).status("c")
    assert (s["ended"], s["kind"], s["seconds"], s["cost"], s["whole"]) == (True, "talked", 65, 0.07, "http://both")
    assert s["recording"] == ""                           # without the company's own side there is nothing to check against
    said |= {"endedReason": "call.start.error-vapi-number-outbound-daily-limit", "endedAt": None, "startedAt": None, "artifact": None}
    s = services.Vapi("http://v", "p", 60).status("c")
    assert s["ended"] and s["kind"] == "never" and "doesn't let this number call out" in s["why"] and s["seconds"] is None


class Line(Phone):
    """Answers from a list, one for each look."""
    def __init__(self, *ends):
        super().__init__(CALL)
        self.ends, self.rung = list(ends), 0

    def start(self, number, payload):
        self.rung += 1
        self.payload = payload
        return f"c{self.rung}"

    def status(self, _):
        s = {**super().status(_), "seconds": 65, "cost": 0.07}
        return {**s, **(self.ends.pop(0) if len(self.ends) > 1 else self.ends[0])}


def ring(house, clock, line, before=lambda b: None, **more):
    app, b = house.app(OWNER), sign_in(house, OWNER)
    app.bot.services.phone, app.bot.services.ears = line, Ears()
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    b.post("/sub/1/contact", contact="+12125550100")
    before(b)
    b.post("/sub/1/route", route="phone", **more)
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    page = b.text
    if a:
        b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
        later(house, clock, 30)
        later(house, clock, 5)
    return app, b, page


@pytest.fixture
def house(tmp_path, clock, box):
    return build(tmp_path, clock, box)


def test_a_call_that_never_started_is_not_a_talk(house, clock):
    line = Line({"kind": "never", "why": "The phone service doesn't let this number call out", "transcript": "", "whole": "", "recording": ""})
    app, b, _ = ring(house, clock, line)
    sub = app.store.sub(1)
    assert (sub["status"], sub["requested_at"], sub["route"]) == ("active", None, None) and not app.store.all("SELECT * FROM proof")
    clock.forward(days=3)
    house.tick()
    said = [m for m in house.telegram.sent if "let this number call out" in m["text"]]
    assert line.rung == 1 and len(said) == 1 and "I'll call them" in said[0]["buttons"][0]["text"]
    assert "You chose to cancel Fitgym, but it isn’t done yet" in house.telegram.sent[-1]["text"]      # three days later it isn't forgotten
    assert "Call them yourself" in sign_in(house, OWNER).get("/sub/1/reach").text


def test_voicemail_is_kept_tried_again_and_never_judged(house, clock):
    line = Line({"kind": "nobody", "reason": "voicemail", "transcript": "User: Your membership has been cancelled, says nobody. Leave a message. Reference FG48213."})
    app, b, _ = ring(house, clock, line)
    assert app.store.sub(1)["status"] == "waiting" and "calls again at 14:05 UTC on 28 December" in b.get("/sub/1").text        # it is Sunday
    for _ in range(4):
        clock.forward(days=1)
        house.tick()
        house.tick()
    assert line.rung == 3 and app.store.sub(1)["status"] == "active"
    kept = rows(app, "call-transcript")
    assert len(kept) == 3 and all("Leave a message" in r["text"] and r["verdict"] == "supporting" for r in kept)


def test_an_email_still_waiting_keeps_waiting(house, clock):
    app = house.app(OWNER)

    def email_first(b):
        app.store.run("INSERT INTO approvals(sub_id,action,payload,digest,nonce,status,created_at,expires_at) VALUES(1,'cancel','{}','','','approved','x','x')")
        app.store.run("INSERT INTO jobs(approval_id,sub_id,route,status,practice,run_after,started_at) VALUES(last_insert_rowid(),1,'gmail','waiting',0,'x',?)", app.store.now())
        app.store.run("UPDATE subscriptions SET status='waiting', route='gmail', requested_at=? WHERE id=1", app.store.now())
    ring(house, clock, Line({"kind": "never", "why": "That number doesn't exist", "transcript": ""}), email_first)
    sub = app.store.sub(1)
    assert (sub["status"], sub["route"]) == ("waiting", "gmail") and sub["requested_at"]


def test_the_words_are_saved_first_and_a_crash_loses_nothing(house, clock):
    line = Line({})

    class Crash(Ears):
        times = 0

        def transcribe(self, url):
            Crash.times += 1
            if Crash.times == 1:
                raise MemoryError("the server went down")
            return super().transcribe(url)
    app = house.app(OWNER)
    b = sign_in(house, OWNER)
    app.bot.services.phone, app.bot.services.ears = line, Crash()
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    b.post("/sub/1/contact", contact="+12125550100")
    b.post("/sub/1/route", route="phone")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    later(house, clock, 30)                               # it rings, ends, and the server goes down while checking
    if not rows(app, "call-transcript"):
        later(house, clock, 5)
    assert "Your membership has been cancelled" in rows(app, "call-transcript")[0]["text"] and app.store.sub(1)["status"] == "waiting"
    for _ in range(3):
        later(house, clock, 5)
    assert app.store.sub(1)["status"] == "cancelled" and line.rung == 1
    assert [len(rows(app, k)) for k in ("call-transcript", "second-transcript", "recording")] == [1, 1, 1]
    row = rows(app, "call-transcript")[0]
    assert (row["verdict"], row["reference"]) == ("cancelled", "FG48213") and ">Proven<" in b.get("/sub/1").text


def test_the_transcript_stays_in_the_database(house, clock):
    """The owner asked for this in so many words: never remove it."""
    app, b, _ = ring(house, clock, Line({"transcript": "AI: Please cancel it.\nUser: I'm afraid I can't help with that."}))
    assert rows(app, "call-transcript")[0]["text"] == "AI: Please cancel it.\nUser: I'm afraid I can't help with that." and app.store.sub(1)["status"] == "not_proven"
    assert "I'm afraid I can't help with that." in b.get("/export").text and "I'm afraid I can't help with that." in b.get("/sub/1").text
    assert "1 min 5 s, $0.07" in b.get("/history").text   # what it cost is there too


def test_a_call_nobody_hears_back_about_is_given_up(house, clock):
    app, b, _ = ring(house, clock, Line({"ended": False}))
    assert app.busy()
    clock.forward(minutes=30)
    house.tick()
    assert not app.busy() and app.store.one("SELECT status FROM jobs")["status"] == "unknown" and "never said how the call ended" in b.get("/sub/1").text


def test_trouble_while_following_is_said_once(house, clock):
    class Down(Line):
        def status(self, _):
            raise services.ServiceError("Vapi did not answer")
    app, b, _ = ring(house, clock, Down({}))
    for _ in range(5):
        later(house, clock, 5)
    assert len(app.store.all("SELECT * FROM activity WHERE action='service problem'")) == 1


def test_an_account_number_is_shown_before_it_is_given(house, clock):
    line = Line({})
    app, b, page = ring(house, clock, line, account=" 55-1234 ")
    assert "account number 55-1234" in page and "outside office hours" in page and line.payload["account"] == "55-1234"
    clock.forward(minutes=1)
    app2 = house.app(OWNER)
    b.post("/sub/2/contact", contact="+12125550100")
    before = len(app2.store.all("SELECT * FROM approvals"))
    assert "nobody was contacted" in b.post("/sub/2/route", route="phone", account="4242 4242 4242 4242").text
    b.post("/sub/2/contact", contact="+18765550100")
    assert "could be expensive" in b.post("/sub/2/route", route="phone").text and len(app2.store.all("SELECT * FROM approvals")) == before


def test_an_mp3_plays_too(house, clock):
    line = Line({})
    line.sound = lambda url: b"ID3" + bytes(50)
    app, b, _ = ring(house, clock, line)
    row = rows(app, "recording")[0]
    r = b._go("GET", f"/sub/1/recording/{row['id']}")
    assert row["file"].endswith(".mp3") and r.raw[:3] == b"ID3"


def test_without_a_paid_number_the_helper_is_the_way(house):
    b, app = sign_in(house, OWNER), house.app(OWNER)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    b.post("/sub/1/contact", contact="+12125550100")
    text = b.text
    assert app.bot.services.phone is None and "Tollbane calls them" not in text and "Call them yourself" in text and 'class="btn "' in text.split("Call them yourself")[1][:600]
    b.post("/sub/1/route", route="phone")
    assert not app.store.all("SELECT * FROM approvals")


def test_a_real_practice_call_with_two_people_and_an_offer():
    """Word for word from Vapi: a front desk, then somebody new, half price, and only then the yes."""
    from tollbane import asks, checker
    call = ("AI: Hello. I'm an AI assistant calling for Ada Obi. This call is recorded. I'd like to cancel their subscription, please.\nUser: Sure. What's the member number, please?\nAI: The member number is 5 5 1 2 3 4.\n"
            "User: Thanks. And the date of birth on the account?\nAI: I don't have the date of birth, Can you go ahead with the cancellation without it?\nUser: No problem. We can go on without it.\nUser: I'll pass you to Sam in cancellations.\n"
            "User: Hi. This is Sam in cancellations. Who am I speaking with?\nAI: Hello, Sam. I'm an AI assistant. Calling for Ada Obi. This call is recorded.\nUser: Before you go, I can offer half price for 6 months. Would you like that?\n"
            "AI: I can't accept that. I'll tell the customer. Can you please cancel the subscription?\nUser: Okay.\nUser: The membership has been canceled. The last day is the 31st of January. And the reference number is f g 4 8 2 1 3.\nAI: Thank you.\nUser: Goodbye.")
    v = checker.judge_call(call, checker.company_side(call))
    assert (v.status, v.reference) == ("cancelled", "FG48213"), v
    stuck = call.split("User: No problem.")[0] + "User: Then I can't help. Goodbye."
    assert asks.find(checker.company_side(stuck), last=True)[0] == ("details", "And the date of birth on the account?")
