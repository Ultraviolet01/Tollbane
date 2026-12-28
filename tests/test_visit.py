"""Cancelling on a company's own site: a real browser, and a made-up company with every trick we know."""
import glob
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tollbane import visit
from tollbane.services import ServiceError
from tollbane.visit import Gate, Visits, may_follow, may_press


def test_only_a_clear_cancel_button_may_be_pressed():
    for yes in ("Cancel subscription", "Cancel plan", "Cancel my membership", "Yes, cancel my plan", "Confirm cancellation", "End membership", "Turn off auto-renew", "Cancel free trial", "Continue to cancel plan", "Cancel anyway", "Turn off auto-renewal"):
        assert may_press(yes), yes
    for no in ("Cancel", "Keep my plan", "Don't cancel", "Don’t cancel my plan", "Pause subscription", "Pause instead of cancel plan", "Cancel and pay $50 fee for my plan", "Upgrade plan", "Accept offer", "Undo cancel plan", "Delete account",
               "How to cancel your subscription", "Cancellation policy", "Subscribe", "Cancelled plan", "Switch plan", "Get 50% off instead of cancel plan", "Never mind, keep plan", "Continue", "Reactivate subscription", "Cancel order"):
        assert not may_press(no), no


def test_what_it_follows_by_itself_can_never_cancel_or_cost_anything():
    order = ["Manage subscription", "Subscriptions", "Billing", "Membership", "Payments", "Account settings", "Menu"]
    assert [may_follow(x) for x in order] == list(range(7))
    for no in ("Cancel subscription", "Buy more", "Upgrade plan", "Billing help", "Pay now", "Delete account", "Sign out", "Contact us", "Change plan"):
        assert may_follow(no) is None, no


def ask_gate(gate, line):
    with socket.create_connection(("127.0.0.1", gate.port), 5) as s:
        s.sendall(line.encode() + b"\r\n\r\n")
        return s.recv(100).split(b"\r\n")[0]


def test_the_browser_cannot_reach_our_own_keys_or_machine(monkeypatch):
    real = socket.getaddrinfo
    monkeypatch.setattr(visit.socket, "getaddrinfo", lambda host, port=0, *a, **k: real(host, port, *a, **k) if port != 443 else [(0, 0, 0, "", ({"evil.example.com": "10.0.0.2", "169.254.169.254": "169.254.169.254", "127.0.0.1": "127.0.0.1"}.get(host, "93.184.216.34"), 443))])
    gate = Gate()
    for no in ("CONNECT api.sprites.dev:443 HTTP/1.1", "CONNECT API.SPRITES.DEV.:443 HTTP/1.1", "CONNECT tollbane.sprites.app:443 HTTP/1.1", "CONNECT localhost:443 HTTP/1.1", "CONNECT 127.0.0.1:443 HTTP/1.1", "CONNECT evil.example.com:443 HTTP/1.1",
               "CONNECT 169.254.169.254:443 HTTP/1.1", "CONNECT _api.internal:443 HTTP/1.1", "CONNECT fine.com:8080 HTTP/1.1", "CONNECT fine.com:22 HTTP/1.1", "GET http://fine.com/ HTTP/1.1"):
        assert b"403" in ask_gate(gate, no), no
    assert visit._public("fine.com") == "93.184.216.34"
    gate.close()


def test_it_is_not_a_browser_for_anything_else():
    v = visit.Visit(1, "Fitgym", "https://www.fitgym.com/billing")
    for yes in ("https://fitgym.com/x", "https://account.fitgym.com", "https://billing.stripe.com/p/session", "https://accounts.google.com/o", "about:blank"):
        assert v.allowed(yes), yes
    for no in ("http://fitgym.com", "https://evil.com", "https://fitgym.com.evil.com", "https://notstripe.com", "file:///etc/passwd", "https://fitgym-cancel.com", "javascript:alert(1)"):
        assert not v.allowed(no), no
    assert not v.theirs("https://billing.stripe.com/p") and v.theirs("https://my.fitgym.com")


# a real browser ---------------------------------------------------------------

PAGES = {
    "/": "<h1>Fitgym</h1><a href='/account'>Account</a> <a href='/buy'>Upgrade plan</a>",
    "/account": "<form action='/in'><input type=email name=e><input type=password name=p><button>Sign in</button></form>",
    "/in": "<h1>Hello Ada</h1><p>Your subscription has been cancelled is what we say when it is done.</p><a href='/billing'>Billing</a><a href='/buy'>Buy now</a>",
    "/billing": "<h2>Gold plan</h2><button onclick=\"location='/buy'\">Upgrade plan</button><button onclick=\"location='/sure'\">Cancel plan</button><button>Pause plan</button>",
    "/sure": "<h2>Before you go</h2><button onclick=\"location='/buy'\">Accept 50% off</button><button onclick=\"if (confirm('Really cancel?')) location='/done'\">Confirm cancellation</button><button>Keep my plan</button>",
    "/done": "<h1>Your membership has been cancelled.</h1><p>Reference: FG48213</p>",
    "/hello": "<h1>Welcome</h1><button>Continue with GitHub</button><button>Log in using email</button><a href='/billing'>Billing</a>",
    "/two": "<button>Cancel plan</button><button>Cancel plan</button>",
    "/fee": "<button onclick=\"document.body.innerHTML='You can cancel after you pay a $50 cancellation fee.'\">Cancel plan</button>"}


@pytest.fixture
def site():
    class H(BaseHTTPRequestHandler):
        hits = []

        def do_GET(self):
            path = self.path.split("?")[0]
            H.hits.append(self.path)
            body = PAGES.get(path, "").encode()
            self.send_response(200 if path in PAGES else 404)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{s.server_port}"
    yield H
    s.shutdown()


def browser():
    """This machine's Chromium, if there is one."""
    pytest.importorskip("playwright")
    found = ["/opt/pw-browsers/chromium"] if os.path.exists("/opt/pw-browsers/chromium") else [""]
    if not found[0] and not glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium*")):
        pytest.skip("no browser on this machine")
    return {"launch": {"chromium_sandbox": False, "args": [], **({"executable_path": found[0]} if found[0] else {})}, "guard": False}


@pytest.fixture
def visits():
    v = Visits(**browser())
    yield v
    for x in v.open_.values():
        x.close()
        x.join(10)


def opened(visits, site, path="/", person=1):
    v = visits.open(person, 7, "Fitgym", site.url + path)
    v.ask("scroll", 0)
    return v


def test_from_sign_in_to_cancelled_with_a_yes_for_each_press(visits, site):
    v = opened(visits, site)
    assert v.shot[:3] == b"\xff\xd8\xff" and v.mark
    assert "sign in" in v.ask("find")["note"]                                # it went to Account by itself, and stopped at the password
    v.page_url = v.ask("read")["page"]
    assert v.page_url.endswith("/account")
    v.ask("key", "Tab")
    v.ask("type", "ada@gmail.com")
    v.ask("key", "Tab")
    assert v.typing == "password"
    v.ask("type", "SECRET-WORD")
    v.ask("key", "Enter")
    got = v.ask("find")
    assert got["button"] == "Cancel plan" and got["page"].endswith("/billing")
    with pytest.raises(ServiceError, match="nothing was pressed"):           # only what was approved
        v.ask("press", "Pause plan", got["page"])
    with pytest.raises(ServiceError, match="nothing was pressed"):
        v.ask("press", "Cancel plan", "127.0.0.1/other")
    said = v.ask("press", got["button"], got["page"])
    assert "Before you go" in said["said"] and said["page"].endswith("/sure")
    got = v.ask("find")
    assert got["button"] == "Confirm cancellation"
    said = v.ask("press", got["button"], got["page"])
    assert said["said"] == "Your membership has been cancelled.\nReference: FG48213" and said["shot"][:3] == b"\xff\xd8\xff"
    assert not [h for h in site.hits if "/buy" in h]
    assert "SECRET-WORD" not in repr({k: x for k, x in vars(v).items() if k not in ("page", "todo")})


def test_two_cancel_buttons_are_left_to_the_person(visits, site):
    assert "more than one" in opened(visits, site, "/two").ask("find")["note"]


def test_a_page_with_only_sign_in_buttons_is_a_sign_in_page(visits, site):
    """Railway's looks like this."""
    v = opened(visits, site, "/hello")
    assert "sign in" in v.ask("find")["note"] and v.ask("read")["page"].endswith("/hello")


def test_a_closed_browser_says_so_and_there_is_room_for_few(visits, site, monkeypatch):
    v = opened(visits, site)
    again = visits.open(1, 8, "Other", site.url + "/")                       # one for each person
    assert visits.get(1, 7) is None and visits.get(1, 8) is again
    v.join(10)
    with pytest.raises(ServiceError, match="closed"):
        v.ask("find")
    visits.open(2, 1, "X", site.url + "/")
    with pytest.raises(ServiceError, match="Other people"):
        visits.open(3, 1, "X", site.url + "/")
    monkeypatch.setattr(visit, "IDLE", 0)
    time.sleep(1)
    again.join(10)
    assert again.over and visits.get(1) is None and again.shot == b""
