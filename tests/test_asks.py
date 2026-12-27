"""When a company wants something from the person: they see it, and only they answer."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from test_box import box, build
from test_talk import call_them
from test_web import ADA, BEN, OWNER, later, sign_in, with_phone
from tollbane import asks, backup, checker, gmail, lock
from tollbane.ai import AIError
from tollbane.demo import SAMPLE

kinds = lambda text, ai=None: [k for k, _ in asks.find(text, ai)]


@pytest.mark.parametrize("text, want", [
    ("Hi Ada, thanks for writing. Could you please provide your account number and postal address so we can find you?", ["details"]),
    ("We need a few more details to process this request.", ["details"]),
    ("Please reply with the last four digits of your phone number.", ["details"]),
    ("For security reasons, we need to speak to the account holder directly.", ["owner"]),
    ("Please call us on 0800 123 456 to complete your cancellation.", ["owner"]),
    ("We can't discuss this account with a third party.", ["owner"]),
    ("You must come into your home club in person to cancel.", ["owner"]),
    ("Please log in to your account settings and choose Cancel plan.", ["page"]),
    ("Cancellations can only be done through our website.", ["page"]),
    ("Please confirm your password so I can go ahead.", ["secret"]),
    ("I just need the security code we sent to your phone.", ["secret"]),
    ("There is an early termination fee of $50.", ["fee"]),
    ("Before you go, how about 50% off for three months?", ["offer"]),
    ("We are unable to cancel your membership at this time.", ["refused"]),
    ("Are you sure you want to leave?", ["question"]),
    ("We've received your request and will get back to you within 2 days.", []),
    ("Your membership has been cancelled. If you have any questions, please call us or visit our website.", []),
    ("Thanks for your message.\n\nIs there anything else I can help with?", []),
    ("Please send your invoice number.\n\nOn 27 December 2026 Ada Obi wrote:\n> please reply with a reference number", ["details"]),
    ("Thanks!\n> Please provide your account number", [])])
def test_what_they_want(text, want):
    assert kinds(text) == want


def test_ai_can_only_point_at_words_that_are_there():
    text = "Hello. Pop your joining date on a postcard, would be ace."
    ai = lambda *found: SimpleNamespace(wants=lambda _: [dict(zip(("kind", "quote"), f)) for f in found])
    assert kinds(text) == []
    assert asks.find(text, ai(("details", "Pop your  joining date on a postcard"))) == [("details", "Pop your  joining date on a postcard")]
    assert asks.find(text, ai(("fee", "You must pay $900 to leave"), ("nonsense", "Pop your joining date"), ("details", "ace"))) == []

    offer = "What if we gave you two months on us?"
    assert kinds(offer) == ["question"] and kinds(offer, ai(("offer", offer))) == ["offer"]

    def down(_):
        raise AIError("paused")
    assert kinds("Please send your account number.", SimpleNamespace(wants=down)) == ["details"]


def test_secrets_never_go_in_an_email():
    assert asks.unsafe("my card is 4242 4242 4242 4242") and asks.unsafe("password: hunter2") and asks.unsafe("The security code is 991 122")
    assert not asks.unsafe("Account number 1234567890123, born 1 May 1990, call +1 555 555 0100") and not asks.unsafe("I don't have a PIN for this")


def ask_them(house, clock, who, reply, contact="help@fitgym.com"):
    """Practice mode, with our own words in the made-up company's mouth."""
    app, b = house.app(who), sign_in(house, who)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    b.post("/sub/1/contact", contact=contact)
    b.post("/sub/1/route", route="email")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    app.bot.services.mail.text = lambda _: reply
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    for _ in range(3):
        later(house, clock, 20)
    return app, b


@pytest.fixture
def house(tmp_path, clock, box):
    return build(tmp_path, clock, box, mode="practice")


def test_the_person_sees_it_answers_it_and_approves_it(house, clock):
    app, b = ask_them(house, clock, ADA, "Hello Ada,\n\nPlease send us your <i>account number</i> so we can find you.")
    home = b.get("/home")
    assert "Fitgym needs" in home.text and "They need more details" in home.text and 'aria-label="1 need an answer from you"' in home.text and "Nothing needs you" not in home.text
    assert "Please send us your &lt;i&gt;account number&lt;/i&gt;" in home.raw.decode()
    page = b.get("/sub/1")
    assert "something" in page.text and "Your answer to Fitgym" in page.text and "The whole conversation" in page.text
    refused = b.post("/sub/1/answer", words="My card is 4242 4242 4242 4242")
    assert refused.code == 400 and "full card number" in refused.text and "4242 4242 4242 4242</textarea>" in refused.text
    jobs = len(app.store.all("SELECT * FROM jobs"))
    b.post("/sub/1/answer", words="My account number is 55-1234.")
    assert "Approve and send" in b.text and "55-1234" in b.text and "I still want my Fitgym subscription cancelled" in b.text
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    sent = json.loads(a["payload"])
    assert a["action"] == "answer" and sent["subject"].startswith("Re: Please cancel my Fitgym") and sent["tag"] in sent["subject"] and sent["to"] == "help@fitgym.com"
    later(house, clock, 60)
    assert len(app.store.all("SELECT * FROM jobs")) == jobs and asks.still(app.store, 1)      # not sent, and still open, until the yes
    app.bot.services.mail.text = lambda _: "Your membership has been cancelled. Reference FG48213."
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    for _ in range(3):
        later(house, clock, 20)
    assert app.store.sub(1)["status"] == "cancelled" and not asks.still(app.store, 1)
    text = b.get("/sub/1").text
    assert text.index("account number</i>") < text.index("55-1234") < text.rindex("has been cancelled")
    assert "from you" not in b.get("/home").text


def test_only_the_owner_themselves_can_do_some_things(house, clock):
    app, b = ask_them(house, clock, ADA, "For security we must speak to the account holder directly.")
    assert "They want to hear from you yourself" in b.get("/sub/1").text and "Tollbane can’t speak as you" in b.text
    b.post("/sub/1/self")
    assert not asks.still(app.store, 1) and "Then show Tollbane what they said" in b.text


def test_a_we_got_it_note_does_not_hide_what_they_asked(house, clock):
    app, b = ask_them(house, clock, ADA, "Please send us your account number.")
    b.post("/sub/1/paste", text="We've received your request.")
    assert [n["kind"] for n in asks.still(app.store, 1)] == ["details"]
    b.post("/sub/1/paste", text="Actually, there is an early termination fee of $20.")
    assert [n["kind"] for n in asks.still(app.store, 1)] == ["fee"]
    b.post("/sub/1/paste", text="Your membership has been cancelled.")
    assert not asks.still(app.store, 1)


def test_people_never_see_each_others_conversations(house, clock):
    ask_them(house, clock, ADA, "Please send us your account number, dear ADA-ONLY.")
    app, b = ask_them(house, clock, BEN, "Please send us your account number, dear BEN-ONLY.")
    for path in ("/home", "/sub/1", "/approvals", "/history", "/export", "/sub/1/evidence"):
        raw = b.get(path).raw
        assert b"ADA-ONLY" not in raw
    assert "BEN-ONLY" in b.get("/sub/1").text and "ADA-ONLY" in sign_in(house, ADA).get("/sub/1").text
    ada, ben = house.app(ADA), house.app(BEN)
    assert ada.store.path != ben.store.path and b"ADA-ONLY" not in backup.copy_db(ben.store.conn, ben.store.lock)


def test_every_answer_reaches_box_straight_away_and_locked(house, clock, box):
    def care():
        if house.carer:
            house.carer.join()                            # the ticking clock may have started one
        house.next_care = 0
        house.care(background=False)
    care()                                                # today's backup is done
    clock.forward(minutes=5)
    app, _ = ask_them(house, clock, ADA, "Please send us your account number, dear ADA-ONLY.")
    care()
    kept = box.named(house.backup.name(ADA))["versions"]
    assert b"ADA-ONLY" not in b"".join(kept)
    with zipfile.ZipFile(io.BytesIO(backup.unlock(house.backup.key, house.backup.name(ADA), kept[-1]))) as z:
        assert any(b"ADA-ONLY" in z.read(n) for n in z.namelist())
    assert not house.accounts.note("backup soon")
    box.down = True
    house._changed()
    care()
    assert house.accounts.note("backup soon") == "yes"    # tried again later


def test_telegram_shows_it_and_takes_the_answer(house, clock):
    with_phone(house)
    app, b = ask_them(house, clock, OWNER, "Please send us your account number.")
    said = house.telegram.sent[-1]
    assert "needs something from you" in said["text"] and [x["text"] for x in said["buttons"]] == ["✍️ Answer them", "I'll handle it"]
    house.tap(OWNER, said["buttons"][0]["callback_data"])
    house.type(OWNER, "password: abc")
    assert "Never send a password" in house.telegram.sent[-1]["text"] and not app.store.one("SELECT 1 FROM approvals WHERE action='answer'")
    house.type(OWNER, "It is 55-1234")
    assert "55-1234" in house.telegram.sent[-1]["text"] and "Your yes is needed" in house.telegram.sent[-1]["text"]


def test_a_call_that_needs_the_owner(tmp_path, clock, box):
    house = build(tmp_path, clock, box)
    app, b = call_them(house, clock, "AI: Please cancel it.\nUser: I can only discuss this with the account holder.")
    assert "They want to hear from you yourself" in b.text and "Call +15555550100" in b.text
    assert "no email address" in b.post("/sub/1/answer", words="It's me").text


def test_an_answer_stays_in_the_same_gmail_conversation(monkeypatch):
    seen = []

    def call(service, method, url, body=None, headers=None, **_):
        seen.append((url, body))
        return {"threadId": "t9", "payload": {"headers": [{"name": "Message-Id", "value": "<abc@fitgym.com>"}]}} if method == "GET" else {"id": "m2", "threadId": "t9"}
    monkeypatch.setattr(gmail, "call", call)
    monkeypatch.setattr(gmail.Gmail, "_headers", lambda _: {})
    g = gmail.Gmail(SimpleNamespace(google=None, cfg=SimpleNamespace(gmail_url="http://g"), store=None), "ada@gmail.com")
    g.send({"name": "Ada", "from": "ada@gmail.com", "to": "help@fitgym.com", "subject": "Re: Hi [TB-1]", "body": "x", "answers": "m1"})
    import base64
    raw = base64.urlsafe_b64decode(seen[1][1]["raw"]).decode()
    assert seen[1][1]["threadId"] == "t9" and "In-Reply-To: <abc@fitgym.com>" in raw and "References: <abc@fitgym.com>" in raw
