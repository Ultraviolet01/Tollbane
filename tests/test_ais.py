"""Several AIs taking turns, and who may see what."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from tollbane import ais
from tollbane.ai import AIError
from tollbane.services import ServiceError
from tollbane.spots import says

RECEIPT = {"email": 1, "kind": "charge", "company": "Canva", "amount": "5.00", "currency": "USD", "every_days": 30, "date": "", "in_days": -1}
MAIL = {"from": "a@canva.com", "sent": "2026-12-27", "subject": "Receipt", "text": "Canva $5.00"}


@pytest.fixture
def web():
    """Answers by path. A plan is a list of (status, answer), and the last one repeats."""
    seen, plans = [], {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            name = next(n for n in plans if n in self.path)
            code, out = plans[name].pop(0) if len(plans[name]) > 1 else plans[name][0]
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    yield SimpleNamespace(url=url, seen=seen, plans=plans, paths=lambda: [p for p, _ in seen])
    server.shutdown()


def chat(answer):
    return {"choices": [{"message": {"content": json.dumps(answer)}, "finish_reason": "stop"}]}


def gem(answer):
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(answer)}]}}]}


def turns(web, order="gemini,okeymeta,groq", **more):
    return ais.build(SimpleNamespace(**{"ai_order": order, "ai_search": "claude,gemini,okeymeta,groq", "gemini_url": web.url + "/gem", "gemini_model": "flash", "okey_url": web.url + "/okey", "okey_model": "julian-origin",
                                        "groq_url": web.url + "/groq", "groq_model": "oss", "claude_url": "", "claude_model": "", **more}))


FREE = (429, {"error": {"message": "Quota exceeded for metric free_tier_requests, limit: 0"}})


def test_a_free_gemini_key_never_sees_an_email(web):
    web.plans |= {"/gem": [FREE], "/okey": [(200, chat({"receipts": [RECEIPT]}))]}
    t = turns(web)
    assert t.read_receipts([MAIL]) == [RECEIPT] and t.read_receipts([MAIL]) and t.last == "OkeyMeta"
    to_gemini = [b for p, b in web.seen if "/gem" in p]
    assert len(to_gemini) == 1 and "canva" not in json.dumps(to_gemini).lower()       # it only asked about the plan, once


def test_a_paid_gemini_key_goes_first(web):
    web.plans |= {"3.1-pro": [(200, gem("ok"))], "/gem": [(200, gem({"receipts": [RECEIPT]}))]}
    t = turns(web)
    assert t.read_receipts([MAIL]) == [RECEIPT] and t.last == "Gemini"


def test_the_next_one_takes_over_and_the_empty_one_rests(web):
    web.plans |= {"/okey": [(402, {"error": {"message": "Insufficient balance"}})], "/groq": [(200, chat({"confirmed_cancelled": True}))]}
    t = turns(web, "okeymeta groq")
    assert t.agrees_cancelled("cancelled") is True and t.agrees_cancelled("cancelled") is True
    assert sum("/okey" in p for p in web.paths()) == 1
    web.plans["/groq"] = [(500, {})]
    assert t.agrees_cancelled("cancelled") is None
    with pytest.raises(AIError, match="paused"):
        t.read_receipts([MAIL])


def test_an_answer_with_the_wrong_shape_is_no_answer(web):
    web.plans |= {"/okey": [(200, chat({"answer": "yes"}))], "/groq": [(200, chat({"confirmed_cancelled": "true"}))]}
    assert turns(web, "okeymeta groq").agrees_cancelled("cancelled") is None
    body = web.seen[0][1]
    assert body["model"] == "julian-origin" and "confirmed_cancelled" in body["messages"][0]["content"]


def test_groq_gets_small_pieces_and_waits_only_for_scans(web, monkeypatch):
    slept = []
    monkeypatch.setattr(ais.time, "sleep", slept.append)
    web.plans["/groq"] = [(429, {"error": {"message": "tokens per minute"}}), (200, chat({"receipts": [RECEIPT, {**RECEIPT, "email": 99}]}))]
    got = turns(web, "groq").read_receipts([{**MAIL, "text": "x" * 6000}] * 5)
    assert [r["email"] for r in got] == [1, 3, 5] and slept == [20]        # two emails in a piece, and never one that wasn't there
    web.plans["/groq"] = [(429, {"error": {"message": "tokens per minute"}})]
    assert turns(web, "groq").agrees_cancelled("cancelled") is None and slept == [20]


def test_gemini_only_suggests_a_contact(web, monkeypatch):
    found = {"email": "help@fitgym.com", "phone": "+15555550100", "cancel_page": "https://fitgym.com/cancel", "page": "https://help.fitgym.com/contact"}
    pages = {"https://help.fitgym.com/contact": "Write to help@fitgym.com"}
    monkeypatch.setattr(ais, "read_page", lambda url, names: (url, pages[url]) if url in pages else None)
    web.plans["/gem"] = [(200, gem(found))]
    assert turns(web).find_contact("Fitgym") == {"email": "help@fitgym.com", "page": "https://help.fitgym.com/contact"}
    assert web.seen[0][1]["tools"] == [{"google_search": {}}]


def test_without_web_search_its_suggestions_are_still_checked(web, monkeypatch):
    found = {"email": "help@fitgym.com", "phone": "", "cancel_page": "", "page": "https://fitgym.com/contact"}
    monkeypatch.setattr(ais, "read_page", lambda url, names: (url, "Write to help@fitgym.com") if web.paths()[-1].startswith("/okey") else None)
    web.plans |= {"/gem": [FREE, (200, gem(found))], "/okey": [(200, chat(found))]}
    t = turns(web)
    assert t.find_contact("Fitgym")["email"] == "help@fitgym.com" and t.last == "OkeyMeta"        # Gemini's page didn't open
    assert "tools" not in web.seen[1][1]


def test_okeymeta_gets_short_requests_and_keeps_the_order(web):
    web.plans["/okey"] = [(200, chat({"receipts": [RECEIPT]}))]
    got = turns(web, "okeymeta").read_receipts([{**MAIL, "text": "x" * 4000}] * 6)
    assert [r["email"] for r in got] == [1, 3, 5] and all(len(b["messages"][1]["content"]) < 10_500 for _, b in web.seen)


def test_okeymeta_cannot_tie_one_request_to_another(web):
    web.plans["/okey"] = [(200, chat({"receipts": [RECEIPT]}))]
    t = turns(web, "okeymeta")
    t.read_receipts([{**MAIL, "text": "x" * 4000}] * 6), t.read_receipts([MAIL])
    users = [b["user"] for _, b in web.seen]
    assert len(users) == len(set(users)) == 4 and all(len(u) == 32 for u in users)


def test_pages_are_only_opened_on_the_companys_own_public_site(monkeypatch):
    def no(*_, **__):
        raise AssertionError("opened")
    monkeypatch.setattr(ais.urllib.request, "build_opener", lambda *_: SimpleNamespace(open=no))
    monkeypatch.setattr(ais.socket, "getaddrinfo", lambda *_, **__: [(0, 0, 0, "", ("10.0.0.1", 443))])
    for url in ("http://fitgym.com", "https://fitgym-help.com", "https://fitgym.com:8080", "https://a@fitgym.com", "https://fitgym.com"):
        assert ais.read_page(url, {"fitgym"}) is None


def test_the_real_reasons_are_told_apart():
    trouble = lambda code, body: str(ais._trouble(ServiceError("x", code=code, body=body)))
    assert "paused" in trouble(429, b"requests per day (RPD)") and "paused" not in trouble(429, b"tokens per minute (TPM). Upgrade at /settings/billing")


def test_an_advert_for_a_trial_is_not_a_trial():
    assert not says("trial", "Start your free trial today! Get 30 days on us. Upgrade now.")
    assert says("trial", "Welcome! Your 30-day free trial has started.") and says("trial", "Your trial ends on January 4. Start your next project free.")


def test_claude_only_searches_the_web(web, monkeypatch):
    web.plans |= {"/okey": [(503, {})]}
    monkeypatch.setattr(ais.time, "sleep", lambda _: None)
    monkeypatch.setattr(ais.Claude, "_run", lambda *_, **__: pytest.fail("Claude was asked to read"))
    t = turns(web, "okeymeta", claude_url=web.url, claude_model="claude-haiku-5-5")
    assert t.agrees_cancelled("cancelled") is None
    with pytest.raises(AIError):
        t.read_receipts([MAIL])
    monkeypatch.setattr(ais.Claude, "find_contact", lambda *_: {"email": "help@fitgym.com"})
    assert t.find_contact("Fitgym") and t.last == "Claude"
