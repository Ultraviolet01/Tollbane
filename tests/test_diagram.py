"""Walks the architecture diagram: every box and arrow, in live mode, with stand-ins for Google and the company."""
import io
import json
import zipfile

import pytest

from test_box import box
from test_gmail import approve, build, finish_scan, google, me, with_google
from test_web import OWNER, sign_in
from tollbane import lock
from tollbane.demo import SAMPLE

LIVE = "SELECT * FROM approvals ORDER BY id DESC"


def dump(app):
    """Everything this person's server keeps, as bytes."""
    app.store.run("PRAGMA wal_checkpoint(TRUNCATE)")
    return b"".join(p.read_bytes() for p in app.cfg.data_dir.rglob("*") if p.is_file())


def test_from_gmail_to_proven_and_then_billed_again(tmp_path, clock, google, box):
    house = build(tmp_path, clock, google, box_url=box.url)
    # Connect Gmail -> Weekly scan <-> Gmail -> Reader -> Leak finder -> Leak list
    for n in range(4):
        google.arrive("Fitgym <billing@fitgym.com>", "Your receipt", "Dear PRIVATE-WORDS, Fitgym charged you $40.00 monthly", 3 + 30 * n)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    assert google.searches and all(w in google.searches[0] for w in ("receipt", "trial", "renew", "price change")) and "newer_than:400d" in google.searches[0]
    home = b.get("/home").text
    assert "Fitgym" in home and "Are you still using it?" in home and all(f"<span>{x}</span>" in home for x in ("Cancel it", "Keep", "Not sure"))
    assert b"PRIVATE-WORDS" not in dump(app)                                # the Reader keeps company, amount and date, not the email
    # Leak list -> Approve this exact action
    b.get("/account").post("/account", name="Ada Obi", email="ada@gmail.com")
    b.post("/sub/1/contact", contact="help@fitgym.com")
    page = approve(b, app)
    asked = json.loads(app.store.one(LIVE)["payload"])
    assert asked["body"] in page and "Approve and send" in page and not google.sent
    # Approve -> Approval lock -> Cancel worker -> Live status and Stop
    assert "/job/1/stop" in b.get("/sub/1").text
    clock.forward(seconds=16)
    for _ in range(4):
        house.tick()
    assert len(google.sent) == 1 and google.sent[0]["To"] == "help@fitgym.com" and google.senders == ["ada@gmail.com"]       # one yes, one email
    with pytest.raises(lock.Locked):
        lock.spend(app.store, app.store.job(1))
    # The company -> Checker -> Receipt
    app.bot.services.gmail.boxes[0].looked = 0
    google.arrive("Fitgym <help@fitgym.com>", f"Re: {asked['subject']}", "You're all set!", receipt=False, thread="th1")
    house.tick()
    assert "Not proof" in b.get("/sub/1").text
    app.bot.services.gmail.boxes[0].looked = 0
    google.arrive("Fitgym <help@fitgym.com>", f"Re: {asked['subject']}", "Your membership has been cancelled. Reference number FG-48213.", receipt=False, thread="th1")
    house.tick()
    assert ">Proven<" in b.get("/sub/1").text and "FG-48213" in b.text
    # Checker -> Charge watch: it looks by itself, right after the day they would have charged
    clock.forward(days=30)
    google.arrive("Fitgym <billing@fitgym.com>", "Your receipt", "Fitgym charged you $40.00 monthly", 0)
    clock.forward(days=1)
    house.tick()
    finish_scan(house, app)
    b = with_google(house)
    assert "New charge" in b.get("/home").text
    # Charge watch -> Billed again -> its own yes -> dispute draft
    assert "To my bank," not in b.get("/sub/1").text and "Yes, prepare the letter" in b.text
    sent = len(google.sent)
    b.post("/sub/1/dispute")
    assert "To my bank," in b.text and "FG-48213" in b.text and app.store.one(LIVE)["action"] == "dispute" and len(google.sent) == sent
    pack = zipfile.ZipFile(io.BytesIO(b.get("/sub/1/evidence").raw))
    assert "dispute-letter.txt" in pack.namelist() and any("email-reply" in n for n in pack.namelist())
    before = len(app.store.all("SELECT * FROM approvals"))
    b.post("/sub/1/dispute")
    assert len(app.store.all("SELECT * FROM approvals")) == before           # one yes is enough for this charge
    # Saved data
    assert all(app.store.one(f"SELECT 1 FROM {t}") for t in ("charges", "subscriptions", "approvals", "proof", "activity")) and app.store.log_intact()


def test_a_statement_is_read_and_not_kept(tmp_path, clock, google):
    house = build(tmp_path, clock, google)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(SAMPLE.read_bytes().replace(b"SQ *FITGYM 0423", b"SQ *FITGYM 4242424242424242") + b"2026-12-02,SALARY FROM SECRET-EMPLOYER,900.00,USD\n", "SECRET-NAME.csv")
    kinds = {r["kind"] for r in app.store.all("SELECT kind FROM leaks")}
    assert kinds == {"still_using", "trial", "price_rise", "duplicate"}      # the four checks, before anything is cancelled
    kept = dump(app)
    assert b"SECRET-NAME" not in kept and b"SECRET-EMPLOYER" not in kept and b"4242424242424242" not in kept


def test_not_sure_is_asked_again_in_a_week(tmp_path, clock, google):
    house = build(tmp_path, clock, google)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/add").upload(SAMPLE.read_bytes())
    n = b.get("/home").text.count("/unsure")
    b.post("/sub/1/unsure")
    b.post("/sub/1/unsure")
    assert b.text.count("/unsure") == n - 1 and "Tollbane asks again on 3 January" in b.text and ">Not sure<" in b.text
    assert len(app.store.all("SELECT * FROM reminders WHERE kind='decide'")) == 1
    clock.forward(days=7)
    house.tick()
    assert with_google(house).get("/home").text.count("/unsure") == n


def test_disconnecting_gmail_stops_everything_at_google(tmp_path, clock, google):
    house = build(tmp_path, clock, google)
    b = with_google(house)
    app = me(house)
    finish_scan(house, app)
    b.get("/settings").post("/gmail/remove", email="ada@gmail.com")
    assert google.revoked == ["ref-ada@gmail.com"] and not app.bot.gmails and "disconnected." in b.text
    looked = len(google.searches)
    app.bot.scanner.start(background=False)
    clock.forward(days=8)
    house.tick()
    assert len(google.searches) == looked                                    # it can't look any more, not even once a week
    assert with_google(house).get("/settings").code == 200 and me(house) is app and app.bot.gmails == ["ada@gmail.com"]


def test_the_owners_dispute_pack_reaches_box(tmp_path, clock, google, box):
    house = build(tmp_path, clock, google, mode="practice", box_url=box.url, google_client_id="")
    house.type(OWNER, "/start")
    b = sign_in(house, OWNER)
    b.get("/add").upload(SAMPLE.read_bytes())
    b.post("/sub/1/self")
    b.post("/sub/1/paste", text="Your membership has been cancelled. Reference FG48213.")
    clock.forward(days=35)
    b = sign_in(house, OWNER)
    b.upload(b"Date,Description,Amount,Currency\n2027-01-28,SQ *FITGYM 0423,-40.00,USD\n")
    app = house.app(OWNER)
    before = len(box.inside("Fitgym"))
    b.post("/sub/1/dispute")
    packs = [v for k, v in box.inside("Fitgym").items() if k.endswith(".zip")]
    assert len(box.inside("Fitgym")) > before and any("dispute-letter.txt" in zipfile.ZipFile(io.BytesIO(p)).namelist() for p in packs)
