"""Gmail through Composio: the same promises, with somebody else holding the permission."""
import json
import re
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode

import pytest

from test_gmail import YES, build, finish_scan, google  # noqa: F401  (google is a fixture)
from test_web import ADA, OWNER, Browser, sign_in
from tollbane import web
from tollbane.composio import Composio
from tollbane.services import ServiceError


@pytest.fixture
def composio(google):
    """Holds connections, and passes Gmail calls on to the stand-in Gmail."""
    class H(BaseHTTPRequestHandler):
        def go(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)) or b"{}")
            H.calls.append((self.command, self.path, body))
            code, out, path = 200, {}, self.path.removeprefix("/")
            if self.headers["x-api-key"] != "key-1234567890":
                code = 401
            elif path == "auth_configs":
                out = {"auth_config": {"id": "ac_1", "auth_scheme": "OAUTH2", "is_composio_managed": True}, "toolkit": {"slug": "gmail"}}
            elif path == "connected_accounts/link":
                account = f"ca_{len(H.accounts) + 1}"
                H.accounts[account] = {"user": body["user_id"], "status": "INITIATED", "email": google.who}
                out = {"connected_account_id": account, "redirect_url": f"https://connect.composio.dev/link/{account}", "link_token": "x", "expires_at": "x"}
            elif path == "connected_accounts/complete_auth":
                account = body["session_uri"].removeprefix("session-of-")
                if H.accounts[account]["user"] != body["user_id"]:
                    H.accounts[account]["status"], code = "FAILED", 400
                else:
                    H.accounts[account]["status"] = "ACTIVE"
                    out = {"connected_account_id": account, "toolkit_slug": "gmail"}
            elif path == "tools/execute/proxy":
                a = H.accounts.get(body["connected_account_id"], {})
                if a.get("status") != "ACTIVE" or a["user"] != body["user_id"]:
                    code = 400
                elif body["endpoint"].endswith("/profile"):
                    out = {"status": 200, "data": {"emailAddress": a["email"]}, "headers": {}}
                else:
                    query = urlencode([(p["name"], p["value"]) for p in body["parameters"]])
                    try:
                        with urllib.request.urlopen(urllib.request.Request(body["endpoint"] + "?" + query, json.dumps(body["body"]).encode() if "body" in body else None, method=body["method"])) as r:
                            out = {"status": r.status, "data": json.loads(r.read())}
                    except urllib.error.HTTPError as err:
                        out = {"status": err.code, "data": {}}
            else:
                account, _, action = path.removeprefix("connected_accounts/").partition("/")
                if self.command == "GET":
                    out = {"id": account, "status": H.accounts[account]["status"]}
                elif action == "revoke":
                    H.accounts[account]["status"] = "REVOKED"
                    H.revoked.append(account)
                else:
                    H.accounts[account]["status"] = "DELETED"
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_GET = do_POST = do_DELETE = go

        def log_message(self, *_):
            pass
    H.calls, H.accounts, H.revoked = [], {}, []
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{s.server_port}"
    yield H
    s.shutdown()


@pytest.fixture
def house(tmp_path, clock, google, composio):
    return build(tmp_path, clock, google, google_client_id="", google_client_secret="", composio_key="key-1234567890", composio_config="ac_1", composio_url=composio.url)


def connect(house, b=None, path="/gmail"):
    b = b or Browser(house)
    account = b.get(path, follow=False).where.rsplit("/", 1)[1]
    return b.get(f"/gmail/back?session_uri=session-of-{account}")


def me(house, address="ada@gmail.com"):
    return house.app(house.accounts.by_google("gmail:" + address)["id"])


def test_connecting_gmail_signs_you_in_and_scans(house, google, composio):
    google.arrive("Netflix <info@netflix.com>", "Your receipt", "Netflix charged you $15.99 monthly", 10)
    page = Browser(house).get("/login").text
    assert "Connect Gmail" in page and "Composio" in page and "full access" in page
    b = connect(house)
    app = me(house)
    finish_scan(house, app)
    assert web.SESSION in b.cookies and "$191.88" in b.get("/found").text and "ada@gmail.com" in b.get("/settings").text
    link = next(c[2] for c in composio.calls if c[1].endswith("/link"))
    assert link["auth_config_id"] == "ac_1" and link["callback_url"] == "https://t.example/gmail/back" and "ada" not in link["user_id"]
    assert "key-1234567890" not in b.get("/export").text + b.get("/privacy").text and "Composio keeps the permission" in b.text
    google.arrive("Hulu <info@hulu.com>", "Your receipt", "Hulu charged you $7.99 monthly", 1)
    b.post("/scan")
    finish_scan(house, app)
    assert app.store.one("SELECT 1 FROM charges WHERE company='Hulu'")


def test_a_link_sent_to_somebody_else_connects_nothing(house, composio):
    """The sender must not end up with the Gmail of whoever opens the link."""
    sender, victim = Browser(house), Browser(house)
    account = sender.get("/gmail", follow=False).where.rsplit("/", 1)[1]
    assert victim.get(f"/gmail/back?session_uri=session-of-{account}").code == 400      # Google sends the victim's browser back, which never started this
    assert sender.get("/gmail/back").code == 400                                        # the sender never sees the session address
    assert composio.accounts[account]["status"] == "INITIATED" and not house.accounts.everyone()
    sender.get("/gmail", follow=False)
    assert sender.get(f"/gmail/back?status=success&connected_account_id={account}").code == 400   # the unprotected kind of return is refused
    other = Browser(house)
    other.get("/gmail", follow=False)
    assert other.get(f"/gmail/back?session_uri=session-of-{account}").code == 400 and not house.accounts.everyone()   # somebody else's session


def test_only_reading_and_sending_are_possible(house, composio):
    c, kept = Composio(house.cfg), {"account": "ca_1", "user": "u"}
    before = len(composio.calls)
    for method, path in (("DELETE", "messages/1"), ("POST", "messages/1/trash"), ("POST", "messages/1/modify"), ("POST", "messages/batchDelete"), ("GET", "settings/filters"),
                         ("PUT", "settings/vacation"), ("GET", "messages/1/../../settings"), ("POST", "messages/send/x"), ("GET", "messages/1\n")):
        with pytest.raises(ServiceError, match="not allowed"):
            c.gmail(kept, method, path)
    assert len(composio.calls) == before


def test_a_whole_cancellation(house, google, composio, clock):
    google.arrive("Fitgym <a@fitgym.com>", "Receipt", "Fitgym charged you $40.00 monthly", 5)
    b = connect(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/account").post("/account", name="Ada Obi", email="ada@gmail.com")
    b.post("/sub/1/contact", contact="help@fitgym.com")
    b.post("/sub/1/route", route="gmail")
    a = app.store.one("SELECT * FROM approvals")
    clock.forward(seconds=60)
    house.tick()
    assert not google.sent
    b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer="yes")
    clock.forward(seconds=16)
    house.tick()
    house.tick()
    assert len(google.sent) == 1 and google.sent[0]["To"] == "help@fitgym.com"
    google.arrive("Fitgym <help@fitgym.com>", "Your request", YES, receipt=False, thread="th1")
    app.bot.services.gmail.looked = 0
    house.tick()
    assert app.store.sub(1)["status"] == "cancelled" and app.store.sub(1)["confirmed_by"] == "company"


def test_an_unclear_send_is_never_repeated(house, google, composio, clock):
    connect(house)
    app = me(house)
    finish_scan(house, app)
    google.sending = 503
    with pytest.raises(ServiceError) as err:
        app.bot.services.gmail.send({"from": "ada@gmail.com", "to": "a@b.co", "name": "Ada", "subject": "x", "body": "x"})
    assert err.value.sent_maybe


def test_coming_back_changing_and_erasing(house, google, composio):
    b = connect(house)
    app = me(house)
    finish_scan(house, app)
    connect(house)                                        # signing in again makes a new connection to the same Gmail
    assert me(house) is app and len(house.accounts.everyone()) == 1
    assert composio.accounts["ca_1"]["status"] == "DELETED" and not composio.revoked   # revoking would end the new one too
    google.who = "ada2@gmail.com"
    connect(house, b, "/gmail?next=/settings")
    assert composio.revoked == ["ca_2"] and app.bot.services.gmail.address == "ada2@gmail.com"
    b.get("/erase").post("/erase")
    assert composio.revoked == ["ca_2", "ca_3"] and not house.accounts.everyone()


def test_a_connection_that_ended(house, google, composio):
    b = connect(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/home")
    composio.accounts["ca_1"]["status"] = "EXPIRED"
    b.post("/scan")
    finish_scan(house, app)
    assert "One more step:" in b.get("/home").text


def test_telegram_first_and_closed_houses(house, google, composio):
    b = sign_in(house, ADA)
    assert "One more step:" in b.text and "Composio" in b.text
    connect(house, b)
    assert "Overview" in b.get("/home").text and house.accounts.person(ADA)["google_id"] == "gmail:ada@gmail.com"
    house.cfg.signups, google.who = "closed", "ben@gmail.com"
    assert "Not open" in connect(house).text and composio.revoked == ["ca_2"]


def test_the_owner_saves_the_key(tmp_path, clock, google, composio):
    off = dict(site_url="https://t.example", google_client_id="", google_client_secret="", composio_url=composio.url)
    h = build(tmp_path, clock, google, **off)
    guest, owner = sign_in(h, ADA), sign_in(h, OWNER)
    assert guest.get("/setup").code == 404 and guest.post("/setup", composio_key="key-1234567890").code == 404
    page = owner.get("/setup").text
    assert "https://t.example/gmail/back" in page and "verifier" in page
    assert "didn’t accept" in owner.post("/setup", composio_key="wrong-key-123").text and not h.codes_file.exists()
    assert "works through Composio" in owner.post("/setup", composio_key="key-1234567890").text and "key-1234567890" not in owner.text
    made = next(c[2] for c in composio.calls if c[1] == "/auth_configs" and c[2]["auth_config"]["type"] == "use_composio_managed_auth")
    assert "credentials" not in made["auth_config"]       # other scopes would make Google refuse
    assert h.codes_file.stat().st_mode & 0o777 == 0o600 and guest.get("/home", follow=False).where == "/connect"
    assert build(tmp_path, clock, google, **off).via == "composio"


def test_when_composio_is_away(house, composio):
    house.cfg.composio_url = "http://127.0.0.1:9"
    assert Browser(house).get("/gmail").code == 503
