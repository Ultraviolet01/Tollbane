"""The website route from the person's side: what they see, what needs a yes, and what is kept."""
import io
import json
import zipfile

import pytest

from test_alerts import FIT
from test_gmail import build, finish_scan, google, me, with_google  # noqa: F401
from test_visit import browser, site  # noqa: F401
from tollbane import lock, web
from tollbane.visit import Mine, Visits


@pytest.fixture
def ready(tmp_path, clock, google, site, monkeypatch):  # noqa: F811
    """Ada with Fitgym on her list, and a real browser that opens the made-up site."""
    house = build(tmp_path, clock, google, browser="everyone")
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(FIT)
    b.post("/account", name="Ada Obi", email="ada@gmail.com", next="/home")
    app.store.run("INSERT INTO companies(company_key,url,added_by,cancel_url) VALUES('fitgym','https://fitgym.com/help','web','https://fitgym.com/billing')")
    visits = Visits(**browser())
    app.bot.services.web = Mine(visits, app.cfg.owner_id)
    monkeypatch.setattr(web.Room, "_site_of", lambda self, sub: site.url + "/billing")
    yield b, app, site
    for v in visits.open_.values():
        v.close()
        v.join(10)


def touch(b, **what):
    b._go("POST", "/sub/1/web/do", json.dumps(what).encode(), {"X-Token": b.token})
    return json.loads(b.raw)


def yes(b, app, answer="yes"):
    a = app.store.one("SELECT * FROM approvals ORDER BY id DESC")
    return a, b.post(f"/approve/{a['id']}", nonce=a["nonce"], answer=answer)


def test_from_their_site_to_proven(ready):
    b, app, site = ready  # noqa: F811
    assert "On their website, together" in b.get("/sub/1/reach").text
    page = b.get("/sub/1/web").text
    assert "It isn’t saved" in page and "Each press that could cancel is shown to you first" in page
    assert "data-live" in b.post("/sub/1/web", do="open").text
    app.bot.services.web.get(1).ask("scroll", 0)
    state = json.loads(b.get("/sub/1/web/state").raw)
    assert state["mark"] and b.get("/sub/1/web/shot").raw[:3] == b"\xff\xd8\xff"
    b.get("/sub/1/web")
    page = b.post("/sub/1/web", do="find").text                             # shown, not pressed
    assert "“Cancel plan”" in page and "This one button, once" in page and not [h for h in site.hits if h == "/sure"]
    _, page = yes(b, app, "no")
    assert "data-live" in page.text and not [h for h in site.hits if h == "/sure"]
    b.post("/sub/1/web", do="find")
    _, page = yes(b, app)
    assert "/sure" in " ".join(site.hits) and "wants something more" in page.text and app.store.sub(1)["status"] == "active"      # a press proves nothing
    b.post("/sub/1/web", do="find")
    a, page = yes(b, app)
    sub = app.store.sub(1)
    assert (sub["status"], sub["confirmed_by"], sub["route"]) == ("cancelled", "company", "web") and ">Proven<" in page.text and "FG48213" in page.text
    assert app.bot.services.web.get(1) is None                               # and the browser is gone
    assert not [h for h in site.hits if "/buy" in h]
    with pytest.raises(lock.Locked):
        lock.approve(app.store, app.cfg, a["id"], a["nonce"], app.cfg.owner_id)
    pack = zipfile.ZipFile(io.BytesIO(b.get("/sub/1/evidence").raw))
    assert sum(n.endswith(".jpg") for n in pack.namelist()) == 2 and "Pressed “Confirm cancellation”" in pack.read("receipt.html").decode()
    assert "Pressed a button on their site: Fitgym" in b.get("/history").text


def test_what_they_type_is_not_kept(ready):
    b, app, _ = ready
    b.get("/sub/1/web").post("/sub/1/web", do="open")
    v = app.bot.services.web.get(1)
    v.ask("scroll", 0)
    v.page_to = v.ask("read")["page"]
    assert touch(b, do="type", text="SECRET-WORD").get("mark")
    for bad in ({"do": "tap", "x": "a", "y": 1}, {"do": "key", "key": "F12"}, {"do": "press"}, {}):
        assert "error" in touch(b, **bad)
    b._go("POST", "/sub/1/web/do", b"{}", {"X-Token": "wrong"})
    assert b.code == 403
    v.close()
    v.join(10)
    app.store.run("PRAGMA wal_checkpoint(TRUNCATE)")
    assert b"SECRET-WORD" not in b"".join(p.read_bytes() for p in app.cfg.data_dir.rglob("*") if p.is_file())
    assert json.loads(b.get("/sub/1/web/state").raw) == {"over": True}


def test_a_fee_is_never_a_cancellation(ready, monkeypatch):
    b, app, site = ready  # noqa: F811
    monkeypatch.setattr(web.Room, "_site_of", lambda self, sub: site.url + "/fee")
    b.get("/sub/1/web").post("/sub/1/web", do="open")
    b.post("/sub/1/web", do="find")
    _, page = yes(b, app)
    assert "mentioned a fee" in page.text and app.store.sub(1)["status"] == "active"
    assert "doesn’t" not in b.post("/sub/1/web", do="done").text and app.store.sub(1)["status"] == "active"


def test_pressing_it_yourself_is_confirmed_by_you(ready, monkeypatch):
    b, app, site = ready  # noqa: F811
    monkeypatch.setattr(web.Room, "_site_of", lambda self, sub: site.url + "/done")
    b.get("/sub/1/web").post("/sub/1/web", do="open")
    b.post("/sub/1/web", do="done")
    assert app.store.sub(1)["status"] == "cancelled" and app.store.sub(1)["confirmed_by"] == "user"


def test_who_may_use_it(tmp_path, clock, google):  # noqa: F811
    for mode, who, there in (("live", "everyone", True), ("live", "owner", False), ("live", "", False), ("practice", "everyone", False)):
        house = build(tmp_path / f"{mode}{who}", clock, google, mode=mode, browser=who)
        b = with_google(house)
        app = me(house)
        assert bool(app.bot.services.web) is there and bool(house.owner.bot.services.web) is (mode == "live" and who != "")
        if not there:
            finish_scan(house, app)
            b.get("/add").upload(FIT)
            assert b.get("/sub/1/web", follow=False).code == 303 and "together" not in b.get("/sub/1/reach").text


def test_only_their_own_site_is_opened(tmp_path, clock, google):  # noqa: F811
    house = build(tmp_path, clock, google, browser="everyone")
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(FIT + b"2026-10-04,NETFLIX,-9.00\n2026-11-04,NETFLIX,-9.00\n2026-12-04,NETFLIX,-9.00\n")
    room = web.Room(house, house.accounts.person(app.cfg.owner_id), "x")
    subs = {r["company"]: r for r in app.store.all("SELECT * FROM subscriptions")}
    assert room._site_of(subs["Fitgym"]) == "" and room._site_of(subs["Netflix"]) == "https://netflix.com/"
    app.store.run("INSERT INTO companies(company_key,email,url,added_by) VALUES('fitgym','a@fitgym.com','https://typed-by-the-person.com','user')")
    assert room._site_of(subs["Fitgym"]) == ""
