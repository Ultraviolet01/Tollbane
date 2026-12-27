"""Sending from the person's own Gmail: only what they approved, only from the account they connected."""
import base64
import email
import json
import threading
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from test_web import ADA, BEN, OWNER, Telegram, sign_in, with_phone
from tollbane.config import Config
from tollbane.demo import SAMPLE
from tollbane.gmail import SEND
from tollbane.house import House
from tollbane.services import ServiceError
from tollbane.web import HEADERS


@pytest.fixture
def google():
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body, headers = self.rfile.read(int(self.headers["Content-Length"])), self.headers
            code, out = 200, {}
            if self.path == "/token":
                form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                H.tokens.append(form)
                if form["grant_type"] == "authorization_code":
                    claims = base64.urlsafe_b64encode(json.dumps({"email": H.who, "email_verified": True}).encode()).decode().rstrip("=")
                    out = {"access_token": "acc", "refresh_token": "ref-" + H.who, "scope": H.scope, "id_token": f"h.{claims}.s"}
                else:
                    code, out = H.refresh, {"access_token": "acc"}
            elif self.path == "/revoke":
                H.revoked.append(parse_qs(body.decode())["token"][0])
            else:
                H.sent.append((headers["Authorization"], email.message_from_bytes(base64.urlsafe_b64decode(json.loads(body)["raw"]), policy=default)))
                code, out = H.sending, {"id": f"g{len(H.sent)}"}
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass
    H.tokens, H.revoked, H.sent, H.who, H.scope, H.refresh, H.sending = [], [], [], "ada@gmail.com", f"openid email {SEND}", 200, 200
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{s.server_port}"
    yield H
    s.shutdown()


@pytest.fixture
def house(tmp_path, clock, google):
    h = House(Config(data_dir=tmp_path / "d", mode="live", guests="live", owner_id=OWNER, signups="open", site_url="https://t.example/", google_client_id="cid",
                     google_client_secret="sec", google_token_url=google.url + "/token", google_revoke_url=google.url + "/revoke", gmail_url=google.url), Telegram(quiet=True), clock)
    return with_phone(h)


def ready(house, who=ADA, address="ada@gmail.com"):
    b = sign_in(house, who)
    b.upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email=address)
    b.post("/sub/1/contact", contact="help@fitgym.com")
    return b, house.app(who)


def start(b, path="/gmail/connect"):
    where = b.get(path, follow=False).where
    return {k: v[0] for k, v in parse_qs(urlsplit(where).query).items()}


def connect(b):
    asked = start(b, "/gmail/connect?next=/sub/1/reach")
    return b.get(f"/gmail/back?state={asked['state']}&code=abc")


def approve(b, app, answer="yes"):
    b.post("/sub/1/route", route="gmail")
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    page = b.text
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer=answer)
    return page


def test_it_asks_only_for_sending(house, google):
    b, app = ready(house)
    assert "Send from your Gmail" in b.text and "Connect" in b.text
    asked = start(b)
    assert asked["scope"] == f"openid email {SEND}" and asked["redirect_uri"] == "https://t.example/gmail/back"
    assert asked["access_type"] == "offline" and asked["code_challenge_method"] == "S256"
    b = connect(b)
    assert b.where is None and "Cancel Fitgym." in b.text and app.bot.services.gmail.address == "ada@gmail.com"
    assert google.tokens[-1]["client_secret"] == "sec" and google.tokens[-1]["code_verifier"]
    assert "ref-ada" not in b.get("/export").text and "form-action 'self'" in HEADERS["Content-Security-Policy"]


def test_nothing_leaves_before_the_yes_and_then_exactly_once(house, google, clock):
    b, app = ready(house)
    connect(b)
    page = approve(b, app, "no")
    clock.forward(seconds=60)
    house.tick()
    assert not google.sent
    page = approve(b, app)
    assert "ada@gmail.com" in page and "in a moment." in b.text and not google.sent
    clock.forward(seconds=16)
    house.tick()
    house.tick()
    assert len(google.sent) == 1
    auth, m = google.sent[0]
    asked = json.loads(app.store.one("SELECT payload FROM approvals ORDER BY id DESC")["payload"])
    assert auth == "Bearer acc" and m["To"] == "help@fitgym.com" and m["From"] == "Ada Obi <ada@gmail.com>" and m["Subject"] == asked["subject"]
    assert m.get_content().strip() == asked["body"].strip()  # word for word what was approved
    assert app.store.sub(1)["status"] == "waiting" and "paste it" in b.get("/sub/1").text


def test_stop_keeps_it_from_leaving(house, google, clock):
    b, app = ready(house)
    connect(b)
    approve(b, app)
    assert "Nothing was sent." in b.post("/job/1/stop").text
    clock.forward(seconds=30)
    house.tick()
    assert not google.sent


def test_a_changed_request_or_another_account_is_not_sent(house, google, clock):
    b, app = ready(house)
    connect(b)
    approve(b, app)
    app.store.run("UPDATE approvals SET payload=replace(payload, 'help@fitgym.com', 'other@evil.com')")
    clock.forward(seconds=16)
    house.tick()
    assert not google.sent and "changed after it was approved" in house.telegram.sent[-1]["text"]
    approve(b, app)
    google.who = "someone@gmail.com"
    connect(b)                                            # a different Gmail since the yes
    clock.forward(seconds=16)
    house.tick()
    assert not google.sent and "no longer connected" in house.telegram.sent[-1]["text"]


def test_only_the_person_who_started_can_finish(house, google):
    a, ada = ready(house)
    b, ben = ready(house, BEN, "ben@gmail.com")
    asked = start(a)
    assert "Nothing was connected" in b.get(f"/gmail/back?state={asked['state']}&code=x").text
    assert "Nothing was connected" in a.get("/gmail/back?state=wrong&code=x").text
    assert not google.tokens and not ada.bot.services.gmail.address and not ben.bot.services.gmail.address
    state = start(a)["state"]
    a.get(f"/gmail/back?state={state}&code=x")
    assert ada.bot.services.gmail.address
    assert "Nothing was connected" in a.get(f"/gmail/back?state={state}&code=x").text   # works once


def test_leaving_the_box_unticked_connects_nothing(house, google):
    b, app = ready(house)
    google.scope = "openid email"
    assert "left the “send email” box unticked" in connect(b).text and not app.bot.services.gmail.address and google.revoked
    asked = start(b)
    assert b.get(f"/gmail/back?state={asked['state']}&error=access_denied").code == 400


def test_permission_taken_back(house, google, clock):
    b, app = ready(house)
    connect(b)
    approve(b, app)
    google.refresh = 400
    clock.forward(seconds=16)
    house.tick()
    assert not google.sent and "connected again" in house.telegram.sent[-1]["text"] and not app.bot.services.gmail.address
    assert ">Connect<" in b.get("/connections").text.replace("<span>", "")


def test_an_unclear_send_is_never_repeated(house, google, clock):
    b, app = ready(house)
    connect(b)
    approve(b, app)
    google.sending = 500
    clock.forward(seconds=16)
    for _ in range(4):
        house.tick()
        clock.forward(minutes=5)
    assert len(google.sent) == 1 and app.store.one("SELECT status FROM jobs")["status"] == "unknown"


def test_disconnecting_and_erasing_tell_google(house, google):
    b, app = ready(house)
    connect(b)
    b.get("/connections").post("/gmail/disconnect")
    assert google.revoked == ["ref-ada@gmail.com"] and not app.bot.services.gmail.address
    connect(b)
    b.get("/erase").post("/erase")
    assert len(google.revoked) == 2


def test_the_chat_can_send_it_too_and_warns_about_another_address(house, google, clock):
    b, app = ready(house, address="ada@work.com")
    connect(b)
    house.tap(ADA, "cancel:1")
    house.tap(ADA, next(x["callback_data"] for x in house.telegram.sent[-1]["buttons"] if "my Gmail" in x["text"]))
    m = house.telegram.sent[-1]
    assert "From:</b> ada@gmail.com" in m["text"] and "They may refuse" in m["text"]
    house.tap(ADA, next(x["callback_data"] for x in m["buttons"] if "Approve" in x["text"]))
    clock.forward(seconds=16)
    house.tick()
    assert len(google.sent) == 1


def test_header_tricks_in_a_name_go_nowhere(house, google):
    b, app = ready(house)
    connect(b)
    pay = {"from": "ada@gmail.com", "to": "a@b.co", "name": "Ada\r\nBcc: x@y.z", "subject": "Hi\r\nBcc: x@y.z", "body": "x"}
    with pytest.raises(ServiceError):
        app.bot.services.gmail.send(pay)
    app.bot.services.gmail.send({**pay, "name": "Ada, <x@y.z>"})
    assert google.sent[0][1]["Bcc"] is None and len(google.sent[0][1]["From"].addresses) == 1


def test_practice_never_touches_gmail(tmp_path, clock, google):
    h = House(Config(data_dir=tmp_path / "d", mode="practice", owner_id=OWNER, signups="open", site_url="https://t", google_client_id="cid"), Telegram(quiet=True), clock)
    with_phone(h)
    assert not h.owner.bot.services.gmail and not h.app(ADA).bot.services.gmail
    b = sign_in(h, ADA)
    assert b.get("/gmail/connect", follow=False).where == "/connections" and "Not yet" in b.get("/connections").text
