"""Live mode: people send from their own address, and Tollbane listens for the answer."""
import json
import re
import threading
from urllib.parse import parse_qs, unquote, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from test_web import ADA, BEN, OWNER, Telegram, sign_in, with_phone
from tollbane import checker, lock
from tollbane.app import mail_path, server
from tollbane.config import Config
from tollbane.demo import SAMPLE
from tollbane.house import House
from tollbane.services import call, plain

INBOX = "tollbane@agentmail.to"
YES = "Your membership has been cancelled. Your reference is FG48213."


@pytest.fixture
def post():
    """A stand-in for AgentMail."""
    class H(BaseHTTPRequestHandler):
        seen, box, down = [], [], False

        def go(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            H.seen.append((self.command, self.path, json.loads(body or b"{}")))
            path = unquote(urlsplit(self.path).path)
            one = next((m for m in H.box if path.endswith("/" + m["message_id"])), None)
            out = json.dumps(one if one else {"messages": [{k: v for k, v in m.items() if k not in ("text", "html")} for m in reversed(H.box)]}).encode()
            self.send_response(500 if H.down else 200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        do_GET = do_POST = go

        def log_message(self, *_):
            pass
    H.seen, H.box = [], []
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{s.server_port}"

    def arrive(sender, subject, text="", thread="t0", **more):
        H.box.append({"message_id": f"m{len(H.box)}", "thread_id": thread, "from": sender, "subject": subject, "text": text, **more})
    H.arrive = arrive
    yield H
    s.shutdown()


@pytest.fixture
def house(tmp_path, clock, post):
    h = House(Config(data_dir=tmp_path / "d", mode="live", guests="live", owner_id=OWNER, signups="open", webhook_secret="s" * 20,
                     agentmail_url=post.url, agentmail_inbox=INBOX), Telegram(quiet=True), clock)
    return with_phone(h)


def ask(house, who, email, contact="help@fitgym.com"):
    """Signs in, writes the email and says it is sent. Returns the browser, the app and the subject line."""
    b = sign_in(house, who)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email=email)
    b.post("/sub/1/contact", contact=contact)
    b.post("/sub/1/route", route="own")
    app = house.app(who)
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    page = b.text
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    return b, app, json.loads(a["payload"])["subject"], page


def test_the_owner_of_the_account_sends_it(house, post):
    b, app, subject, page = ask(house, ADA, "ada@example.com")
    link = re.search(r'href="(mailto:[^"]+)"', page)[1]
    to, _, query = link.removeprefix("mailto:").partition("?")
    parts = {k: v[0] for k, v in parse_qs(query).items()}
    assert to == "help@fitgym.com" and parts["cc"] == INBOX and parts["subject"] == subject and "ada@example.com" in parts["body"]
    assert "https://mail.google.com/mail/?view=cm" in page and "ada@example.com" in page
    assert "Waiting for Fitgym." in b.text and INBOX in b.text
    assert not [s for s in post.seen if "send" in s[1]]    # nothing left from Tollbane's address
    assert "Practice mode" not in b.text


def test_we_got_your_email_is_not_the_last_word(house, post, clock):
    b, app, subject, _ = ask(house, ADA, "ada@example.com")
    post.arrive("Ada <ada@example.com>", subject, "Hello,\n\nPlease cancel", "t1")
    house.mail_arrived()
    assert app.store.sub(1)["status"] == "waiting" and app.store.one("SELECT kind FROM proof")["kind"] == "sent-copy"
    post.arrive("Fitgym <help@fitgym.com>", "Re: " + subject, "Hi! Thanks for reaching out, we love hearing from you.", "t1")
    house.mail_arrived()
    assert app.store.sub(1)["status"] == "not_proven" and "Not proof" in b.get("/sub/1").text
    clock.forward(days=5)
    post.arrive("Fitgym <agent@support.fitgym.com>", "Re: " + subject, YES, "other-thread")
    house.mail_arrived()
    sub = app.store.sub(1)
    assert sub["status"] == "cancelled" and sub["confirmed_by"] == "company" and ">Proven<" in b.get("/sub/1").text


def test_two_people_never_get_each_others_reply(house, post):
    _, ada, for_ada, _ = ask(house, ADA, "ada@example.com")
    _, ben, for_ben, _ = ask(house, BEN, "ben@example.com")
    assert for_ada != for_ben
    post.arrive("help@fitgym.com", "Re: " + for_ben, YES)
    house.mail_arrived()
    assert ben.store.sub(1)["status"] == "cancelled" and ada.store.sub(1)["status"] == "waiting"
    assert not ada.store.all("SELECT * FROM proof")


def test_a_forwarded_reply_counts_as_confirmed_by_you(house, post):
    b, app, subject, _ = ask(house, ADA, "ada@example.com")
    post.arrive("ada@example.com", "Fwd: " + subject, f"see below\n\n---------- Forwarded message ---------\nFrom: Fitgym <help@fitgym.com>\nDate: Mon\nSubject: x\nTo: ada\n\n{YES}")
    house.mail_arrived()
    assert app.store.sub(1)["confirmed_by"] == "user" and "Confirmed by you" in b.get("/sub/1").text


def test_a_stranger_with_the_right_words_proves_nothing(house, post):
    _, app, subject, _ = ask(house, ADA, "ada@example.com")
    post.arrive("help@fitgym-cancel.com", "Re: " + subject, YES)
    house.mail_arrived()
    assert app.store.sub(1)["status"] == "waiting" and "isn't the company's address" in house.telegram.sent[-1]["text"]


def test_our_own_code_is_not_their_reference(house, post):
    _, app, subject, _ = ask(house, ADA, "ada@example.com")
    tag = re.search(r"TB-\w{8}", subject)[0]
    post.arrive("help@fitgym.com", "Re: " + subject, f"Your membership has been cancelled. Reference: {tag}")
    house.mail_arrived()
    proof = app.store.one("SELECT * FROM proof")
    assert proof["verdict"] == "cancelled" and not proof["reference"]


def test_guests_cannot_send_from_our_address(house, post):
    b, app, *_ = ask(house, ADA, "ada@example.com")
    b.post("/sub/2/contact", contact="victim@example.com")
    assert "Let Tollbane’s address write" not in b.text
    b.post("/sub/2/route", route="email")
    assert not app.store.one("SELECT 1 FROM approvals WHERE sub_id=2")
    with pytest.raises(lock.Locked):
        app.bot.draft(app.store.sub(2), "cancel", "email", "victim@example.com")
    assert not app.bot.services.phone and app.cfg.data_dir.name == str(ADA)


def test_the_chat_does_the_same(house, post):
    house.type(OWNER, "/start")
    owner = house.owner
    owner.bot.take_statement("s.csv", SAMPLE.read_bytes())
    owner.bot.save_profile("Ola", "ola@example.com")
    house.tap(OWNER, "other:1")
    house.type(OWNER, "help@fitgym.com")
    m = house.telegram.sent[-1]
    assert "Send this from ola@example.com" in m["text"] and INBOX in m["text"]
    house.tap(OWNER, next(x["callback_data"] for x in m["buttons"] if "sent it" in x["text"]))
    house.tick()
    assert owner.store.sub(1)["status"] == "waiting" and "I'm waiting for" in house.telegram.sent[-1]["text"]
    house.tap(OWNER, "cancel:1")
    assert {"✉️ Email from my address", "✉️ Email from Tollbane's address"} <= {x["text"] for x in house.telegram.sent[-1]["buttons"]}


def test_without_an_inbox_you_paste_the_reply(tmp_path, clock):
    h = House(Config(data_dir=tmp_path / "d", mode="live", guests="live", owner_id=OWNER, signups="open"), Telegram(quiet=True), clock)
    with_phone(h)
    b, app, _, page = ask(h, ADA, "ada@example.com")
    assert "Cc" not in page and "paste it below" in b.text
    assert "Confirmed by you" in b.post("/sub/1/paste", text=YES).text


def test_guests_stay_in_practice_until_told(tmp_path, clock):
    h = House(Config(data_dir=tmp_path / "d", mode="live", owner_id=OWNER, signups="open"), Telegram(quiet=True), clock)
    assert h.guests_practice and h.app(ADA).cfg.practice and not h.owner.cfg.practice
    h = House(Config(data_dir=tmp_path / "e", mode="practice", guests="live", owner_id=OWNER), Telegram(quiet=True), clock)
    assert h.app(ADA).cfg.practice                        # guests are never more real than the owner


def test_the_inbox_is_read_once_for_everyone_and_trouble_is_said_once(house, post):
    _, ada, *_ = ask(house, ADA, "ada@example.com")
    ask(house, BEN, "ben@example.com")
    house.mail.refresh()
    post.seen.clear()
    for _ in range(5):
        house.tick()
    assert len(post.seen) == 1
    post.down = True
    for _ in range(3):
        house.mail_arrived()
    assert ada.store.one("SELECT count(*) n FROM activity WHERE action='inbox check failed'")["n"] == 1
    post.down = False


def test_agentmail_wakes_us_at_a_secret_address(house, post):
    _, app, subject, _ = ask(house, ADA, "ada@example.com")
    post.arrive("help@fitgym.com", "Re: " + subject, html=f"<style>p{{}}</style><p>{YES}</p>")
    s = server(house, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{s.server_port}"
    house.mail.refresh()
    call("x", "POST", at + "/mail/" + "0" * 40, {}, raw=True)   # a wrong address does nothing
    assert app.store.sub(1)["status"] == "waiting"
    call("x", "POST", at + mail_path("s" * 20), {"event_type": "message.received"}, raw=True)
    assert app.store.sub(1)["status"] == "cancelled"      # even when the email is only a web page
    house.mail.watch("https://me.example" + mail_path("s" * 20))
    assert post.seen[-1][1] == "/v0/webhooks" and post.seen[-1][2] == {"url": "https://me.example" + mail_path("s" * 20), "event_types": ["message.received"], "inbox_ids": [INBOX]}
    s.shutdown()


def test_a_daily_limit_on_what_tollbane_sends_itself(house, post):
    o = house.owner
    o.bot.take_statement("s.csv", SAMPLE.read_bytes())
    o.bot.save_profile("Ola", "ola@example.com")
    o.cfg.daily_requests = 1
    for sub_id in (1, 2):
        a, _ = o.bot.draft(o.store.sub(sub_id), "cancel", "email", "help@fitgym.com")
        if sub_id == 1:
            lock.approve(o.store, o.cfg, a["id"], a["nonce"], OWNER)
        else:
            with pytest.raises(lock.Locked, match="in a day"):
                lock.approve(o.store, o.cfg, a["id"], a["nonce"], OWNER)


def test_reading_emails():
    assert plain("<html><head><title>x</title></head><p>Hi&nbsp;Ada</p><div>Your plan is <b>cancelled</b>.</div></html>") == "Hi Ada\nYour plan is cancelled ."
    assert checker.forwarded("no") == ""
    assert checker.forwarded("Begin forwarded message:\n\n> From: a@b.c\n> Subject: Hi\n>\n> Done.\n> From: us") == "Done.\nFrom: us"
