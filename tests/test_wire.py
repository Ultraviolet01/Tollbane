"""Real HTTP against local stand-ins, to check addresses and message shapes."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tollbane.app import Tollbane, server
from tollbane.config import Config
from tollbane.demo import SAMPLE
from tollbane.services import ServiceError, call

SAID = "Your membership has been cancelled. Your reference is FG48213."


@pytest.fixture
def world(tmp_path, clock):
    seen, box = [], []

    class H(BaseHTTPRequestHandler):
        def go(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.path, body))
            p, out = self.path, {}
            if p.startswith("/bot/"):
                out = {"ok": True, "result": {"message_id": len(seen), "file_path": "docs/a.csv"}}
            elif p == "/file/docs/a.csv":
                return self.reply(SAMPLE.read_bytes())
            elif p == "/mail/v0/inboxes/me%40agentmail.to/messages/send":
                out = {"message_id": "<m1>", "thread_id": "t1"}
            elif p.startswith("/mail/v0/inboxes/me%40agentmail.to/messages?"):
                out = {"messages": box}
            elif p == "/mail/v0/inboxes/me%40agentmail.to/messages/%3Cr1%3E":
                out = {"text": SAID}
            elif p == "/vapi/call":
                out = {"id": "c1"}
            elif p == "/vapi/call/c1":
                out = {"status": "ended", "endedReason": "customer-ended-call", "artifact": {"transcript": "AI: hi\nUser: " + SAID, "recordingUrl": "http://private", "presignedCustomerUrl": "http://rec"}}
            elif p.startswith("/dg/v1/listen"):
                out = {"results": {"channels": [{"alternatives": [{"transcript": "hi " + SAID}]}]}}
            elif p == "/box/2.0/folders":
                out = {"id": f"f{len(seen)}"}
            elif p == "/box/upload/files/content":
                out = {"entries": [{"id": "99"}]}
            else:
                return self.reply(b"{}", 404)
            self.reply(json.dumps(out).encode())

        def reply(self, data, code=200):
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = go

        def log_message(self, *_):
            pass

    web = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{web.server_port}"
    cfg = Config(data_dir=tmp_path / "d", mode="live", owner_id=7, telegram_url=at + "/bot", telegram_file_url=at + "/file",
                 webhook_secret="s" * 20, agentmail_url=at + "/mail", agentmail_inbox="me@agentmail.to", vapi_url=at + "/vapi",
                 vapi_phone_id="p1", deepgram_url=at + "/dg", box_url=at + "/box")
    app = Tollbane(cfg, clock=clock)
    n = [0]

    def send(**body):
        n[0] += 1
        app.handle({"update_id": n[0], **body})

    chat = {"id": 7, "type": "private"}
    app.type = lambda t: send(message={"message_id": 5, "from": {"id": 7}, "chat": chat, "text": t})
    app.file = lambda: send(message={"message_id": 5, "from": {"id": 7}, "chat": chat, "document": {"file_id": "f", "file_name": "a.csv", "file_size": 9}})
    app.press = lambda d: send(callback_query={"id": "q", "from": {"id": 7}, "data": d, "message": {"message_id": 5, "chat": chat}})
    app.approve = lambda: app.press("ok:{id}:{nonce}".format(**dict(app.store.one("SELECT * FROM approvals ORDER BY id DESC"))))
    app.seen, app.box = seen, box
    yield app
    web.shutdown()


def test_live_email_and_call_and_box(world, clock):
    a = world
    a.file()
    a.type("/account")
    a.type("Ada Obi, ada@example.com")
    a.press("route:1:email")
    a.type("support@fitgym.com")
    a.approve()
    clock.forward(seconds=20)
    a.tick()
    sent = next(json.loads(b) for m, p, b in a.seen if p.endswith("/messages/send"))
    assert sent["to"] == ["support@fitgym.com"] and "Ada Obi" in sent["text"]
    a.box.append({"message_id": "<r1>", "thread_id": "t1", "from": "Help <help@fitgym.com>", "subject": "Re"})
    a.tick()
    assert a.store.sub(1)["status"] == "cancelled"
    a.press("route:2:phone")
    a.type("+1 (555) 555-0100")
    a.approve()
    clock.forward(seconds=20)
    a.tick()
    a.tick()
    assert a.store.sub(2)["status"] == "cancelled"
    ring = next(json.loads(b) for m, p, b in a.seen if p == "/vapi/call")
    assert ring["customer"]["number"] == "+15555550100" and "AI assistant" in ring["assistant"]["firstMessage"]
    assert sum(p == "/box/upload/files/content" for _, p, _ in a.seen) == 4     # a pack and a receipt for each
    assert not a.store.all("SELECT * FROM activity WHERE result='error'")
    assert any(b"sendDocument" in p.encode() and b"receipt.html" in b for _, p, b in a.seen)


def test_webhook_needs_the_secret(world):
    web = server(world, 0)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web.server_port}"
    body = {"update_id": 500, "message": {"message_id": 1, "from": {"id": 7}, "chat": {"id": 7, "type": "private"}, "text": "/start"}}
    for headers in ({}, {"X-Telegram-Bot-Api-Secret-Token": "wrong"}):
        with pytest.raises(ServiceError):
            call("x", "POST", url + "/telegram", body, headers, raw=True)
    assert not world.seen
    good = {"X-Telegram-Bot-Api-Secret-Token": "s" * 20}
    for _ in range(2):                                    # Telegram retries must not repeat anything
        call("x", "POST", url + "/telegram", body, good, raw=True)
    assert len(world.seen) == 1
    call("x", "POST", url + "/tick", {}, good, raw=True)
    web.shutdown()


def test_stays_awake_while_a_job_runs_and_stop_still_works(world, clock, monkeypatch):
    from types import SimpleNamespace
    from tollbane import app as main
    a = world
    a.file()
    a.type("/account")
    a.type("Ada Obi, ada@example.com")
    a.press("route:1:email")
    a.type("support@fitgym.com")
    a.approve()
    web = server(a, 0)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web.server_port}"
    monkeypatch.setattr(main.shutil, "which", lambda _: "sprite-env")
    monkeypatch.setattr(main.subprocess, "run", lambda cmd, **_: SimpleNamespace(       # an older Sprite: no keep-awake
        returncode=int(cmd[1] == "keep-awake"), stdout=json.dumps({"sprite_url": url}).encode()))
    monkeypatch.setattr(main, "_awake_until", 0)
    with pytest.raises(ServiceError):
        call("x", "POST", url + "/hold", {}, raw=True)    # needs the secret like everything else
    assert not a.held.is_set()
    assert a.worker.busy()
    main.keep_awake(a)
    assert a.held.is_set() and main._awake_until > 0
    a.worker.stop(a.store.one("SELECT id FROM jobs ORDER BY id DESC")["id"])
    assert not a.worker.busy()
    for _ in range(50):
        if main._awake_until == 0:
            break
        time.sleep(.1)
    assert main._awake_until == 0                         # the open request ended with the job
    web.shutdown()


def test_errors_never_show_the_token():
    with pytest.raises(ServiceError) as err:
        call("Telegram", "GET", "http://127.0.0.1:9/bot123:SECRET/getMe")
    assert "SECRET" not in str(err.value) and not err.value.sent_maybe


def test_claude_request_and_answers(tmp_path):
    from tollbane.ai import AIError, Claude
    asked, plan = [], {"stop": "end_turn", "text": '{"confirmed_cancelled": true}'}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            asked.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            events = [("message_start", {"message": {"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [], "stop_reason": None,
                                                     "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}}),
                      ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
                      ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": plan["text"]}}),
                      ("content_block_stop", {"index": 0}),
                      ("message_delta", {"delta": {"stop_reason": plan["stop"], "stop_sequence": None}, "usage": {"output_tokens": 1}}),
                      ("message_stop", {})]
            data = "".join(f"event: {n}\ndata: {json.dumps({'type': n, **d})}\n\n" for n, d in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    web = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Claude(f"http://127.0.0.1:{web.server_port}", "claude-opus-5-6")
    assert c.agrees_cancelled("cancelled") is True
    path, body = asked[0]
    assert path.startswith("/v1/messages") and body["output_config"]["format"]["type"] == "json_schema" and body["fallbacks"] == "default"
    plan["stop"] = "refusal"
    assert c.agrees_cancelled("cancelled") is None            # nobody could look
    with pytest.raises(AIError):
        c.extract_charges("x")
    web.shutdown()


def test_a_voice_note_reaches_deepgram_as_sound(world):
    from tollbane.services import Deepgram
    assert Deepgram(world.cfg.deepgram_url).hear(b"OggS", "audio/ogg", ["Eleven Labs"]).startswith("hi ")
    method, path, body = world.seen[-1]
    assert body == b"OggS" and "keyterm=Eleven+Labs" in path and "mip_opt_out=true" in path


def test_calls_use_a_name_vapi_accepts_and_only_ring_where_they_can(world):
    from tollbane.lock import Locked
    from tollbane.services import Vapi
    v = Vapi(world.cfg.vapi_url, "p1", 60, "claude-haiku-5-5")
    v.start("+15555550100", {"company": "Fitgym", "name": "Ada", "email": "a@b.co"})
    assert json.loads(world.seen[-1][2])["assistant"]["model"]["model"] == "claude-haiku-5-5"
    assert v.status("c1")["recording"] == "http://rec"
    world.file()
    world.type("/account")
    world.type("Ada Obi, ada@example.com")
    with pytest.raises(Locked, match="start with \\+1"):
        world.bot.draft(world.store.sub(1), "cancel", "phone", "+2348012345678")
