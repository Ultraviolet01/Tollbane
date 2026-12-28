"""Logos, totals in more than one currency, and the buttons under what a scan found."""
import json

import pytest

from tollbane import billing, leaks, logos
from test_web import ADA, BEN, house, sign_in  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 50


@pytest.fixture
def web(monkeypatch):
    asked, answers = [], {}

    def get(url):
        asked.append(url)
        for part, out in answers.items():
            if part in url:
                return out
        raise OSError("not found")
    monkeypatch.setattr(logos, "_get", get)
    return asked, answers


def statement(b, *rows):
    b.get("/add").upload(b"Date,Description,Amount,Currency\n" + b"".join(f"2026-{m}-03,{name},-{cents / 100:.2f},{cur}\n".encode() for m in (10, 11, 12) for name, cents, cur in rows))


def test_a_logo_is_fetched_once_and_only_for_their_own_list(house, web):  # noqa: F811
    asked, answers = web
    answers["domain=netflix.com"] = PNG
    a, b = sign_in(house, ADA), sign_in(house, BEN)
    statement(a, ("NETFLIX", 1599, "USD"), ("FITGYM", 4000, "USD"))
    assert 'src="/logo/netflix"' in a.get("/found").text and not asked        # the page itself never waits
    for _ in range(3):
        a.get("/logo/netflix")
        assert a.code == 200 and a.raw == PNG
    assert len(asked) == 1
    assert b.get("/logo/netflix").code == 404                                 # says nothing about what others have
    assert a.get("/logo/fitgym").code == a.get("/logo/%3Cb%3E").code == a.get("/logo/../../etc").code == 404 and len(asked) == 1
    from test_web import Browser
    assert Browser(house).get("/logo/netflix").code != 200


def test_only_a_real_picture_is_kept_and_a_miss_is_remembered(tmp_path, web):
    asked, answers = web
    keep = logos.Logos(tmp_path / "logos")
    answers["domain=a.com"] = b"<svg onload=alert(1)>"
    assert keep.get("site", "a.com") == b"" == keep.get("site", "a.com") and len(asked) == 1
    answers["domain=b.com"] = PNG + b"x" * logos.MOST
    assert keep.get("site", "b.com") == b""


def test_an_app_needs_its_exact_and_only_name(tmp_path, web):
    asked, answers = web
    app = lambda name, n: {"trackName": name, "artworkUrl100": f"https://is1-ssl.mzstatic.com/{n}/100x100bb.png"}
    answers["itunes"] = json.dumps({"results": [app("Lucie – Your Personal AI", 1), app("LUCIE: AI Chat", 2), app("Same", 3), app("Same", 4), {"trackName": "Bad", "artworkUrl100": "https://evil.example/x.png"}]}).encode()
    answers["mzstatic.com/1/192x192"] = PNG
    keep = logos.Logos(tmp_path / "logos")
    assert keep.get("app", "Lucie: Your Personal AI") == PNG
    assert keep.get("app", "Lucie") == keep.get("app", "Same") == keep.get("app", "Bad") == b"" and not any("evil" in u for u in asked)


def test_the_senders_own_address_says_whose_logo_it_is(house):  # noqa: F811
    b, store = sign_in(house, ADA), house.app(ADA).store
    m = {"from": "Acme <a@mail.acme.io>", "domain": "mail.acme.io", "subject": "s", "text": "t", "id": "1", "links": []}
    from datetime import date
    billing.learn(store, m, "Acme", "acme", date(2026, 12, 1), True)
    billing.learn(store, {**m, "domain": "evil.com"}, "Other", "other", date(2026, 12, 1), True)
    statement(b, ("ACME", 900, "USD"), ("OTHER", 900, "USD"))
    assert logos.whose(store, "acme") == ("site", "acme.io") and logos.whose(store, "other") is None


def test_every_currency_is_in_the_total(house):  # noqa: F811
    b = sign_in(house, ADA)
    statement(b, ("ANTHROPIC", 2150, "USD"), ("APPLE", 170000, "NGN"))
    page = b.get("/found").text
    assert "$258.00" in page and "₦20,400.00" in page and "2 charges that need" in page
    assert "$258.00 + ₦20,400.00 a year." in b.get("/home").text
    assert leaks.total([], "USD") == ""
