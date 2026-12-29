"""Box: proof, what is learned about companies, and locked backups that really come back."""
import json
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import pytest

from test_web import ADA, BEN, OWNER, Browser, Telegram, sign_in, with_phone
from tollbane import backup
from tollbane.config import Config
from tollbane.demo import SAMPLE
from tollbane.house import House
from tollbane.services import Box, ServiceError
from tollbane.vault import Vault


@pytest.fixture
def box():
    """Behaves like Box through the gateway: no deleting, and a name can only be used once in a folder."""
    class H(BaseHTTPRequestHandler):
        def go(self):
            path, body = unquote(urlsplit(self.path).path), self.rfile.read(int(self.headers["Content-Length"] or 0))
            if H.down:
                return self.reply(500, {})
            if path == "/2.0/folders":
                ask = json.loads(body)
                key = (ask["parent"]["id"], ask["name"])
                old = next((i for i, k in H.folders.items() if k == key), None)
                if old:
                    return self.reply(409, {"context_info": {"conflicts": [{"id": old}]}})
                H.folders[f"d{len(H.folders)}"] = key
                return self.reply(201, {"id": f"d{len(H.folders) - 1}"})
            if path.startswith("/upload/files/"):
                about = json.loads(re.search(rb'name="attributes"\r\n\r\n(.*?)\r\n', body)[1])
                content = body.split(b"\r\n\r\n", 2)[2].rsplit(b"\r\n--", 1)[0]
                there = path.split("/")[3]
                if there == "content":
                    key = (about["parent"]["id"], about["name"])
                    old = next((i for i, f in H.files.items() if f["key"] == key), None)
                    if old:
                        return self.reply(409, {"context_info": {"conflicts": {"id": old}}})
                    there = f"f{len(H.files)}"
                    H.files[there] = {"key": key, "versions": []}
                H.files[there]["versions"].append(content)
                return self.reply(201, {"entries": [{"id": there}]})
            m = re.fullmatch(r"/2\.0/folders/(\w+)/items", path)
            if m:
                return self.reply(200, {"entries": [{"type": "file", "id": i, "name": f["key"][1]} for i, f in H.files.items() if f["key"][0] == m[1]]})
            return self.reply(200, H.files[path.split("/")[3]]["versions"][-1])

        def reply(self, code, out):
            data = out if isinstance(out, bytes) else json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_GET = do_POST = go

        def log_message(self, *_):
            pass
    H.folders, H.files, H.down = {}, {}, False

    def named(name):
        return next((f for f in H.files.values() if f["key"][1] == name), None)

    def inside(folder):
        ids = [i for i, k in H.folders.items() if k[1] == folder]
        return {f["key"][1]: f["versions"][-1] for f in H.files.values() if f["key"][0] in ids}
    H.named, H.inside = named, inside
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{s.server_port}"
    yield H
    s.shutdown()


def build(tmp_path, clock, box, name="d", **more):
    return with_phone(House(Config(**{**dict(data_dir=tmp_path / name, mode="live", guests="live", owner_id=OWNER, signups="open", box_url=box.url), **more}), Telegram(quiet=True), clock))


@pytest.fixture
def house(tmp_path, clock, box):
    return build(tmp_path, clock, box)


def care(house):
    house.next_care = 0
    house.care(background=False)


def test_adding_replacing_and_finding_folders(box):
    b = Box(box.url)
    first = b.put(("Tollbane", "Proof", "A/B: C"), "x.txt", b"one")
    assert b.put(("Tollbane", "Proof", "A/B: C"), "x.txt", b"two") == first and box.files[first]["versions"] == [b"one", b"two"]
    assert Box(box.url).folder(("Tollbane", "Proof")) == b.folder(("Tollbane", "Proof")) and len(box.folders) == 3      # another server finds the same ones
    assert b.get(first) == b"two" and [i["name"] for i in b.items(("Tollbane", "Proof", "A/B: C"))] == ["x.txt"]
    box.down = True
    with pytest.raises(ServiceError):
        b.put(("Tollbane",), "y.txt", b"")


def test_a_backup_is_locked_and_brings_everything_back(house, tmp_path, clock, box):
    house.type(OWNER, "/start")
    b = sign_in(house, ADA)
    b.get("/add").upload(SAMPLE.read_bytes())
    b.get("/account").post("/account", name="Ada Obi", email="ada@example.com")
    (house.app(ADA).cfg.data_dir / "proof").mkdir()
    (house.app(ADA).cfg.data_dir / "proof" / "p.jpg").write_bytes(b"picture")
    care(house)
    files = box.inside("Locked backups")
    assert len(files) == 3 and all(re.fullmatch(r"site\.locked|[0-9a-f]{24}\.locked", n) for n in files)     # scrambled, so it says nothing about whose it is
    assert not any(w in c for c in files.values() for w in (b"Ada", b"ada@example.com", b"Fitgym", b"SQLite"))
    code = house.recovery_code()
    with pytest.raises(backup.BackupError, match="isn't right"):
        backup.restore(Box(box.url), tmp_path / "new", code[:-1] + ("A" if code[-1] != "A" else "B"))
    with pytest.raises(backup.BackupError, match="doesn't open"):
        backup.restore(Box(box.url), tmp_path / "new", backup.code_of(b"x" * 32))
    assert not (tmp_path / "new").exists()
    assert backup.restore(Box(box.url), tmp_path / "new", code.lower().replace("-", " ")) == 2
    again = build(tmp_path, clock, box, "new")
    assert again.app(ADA).store.get("profile")["name"] == "Ada Obi" and again.app(ADA).store.one("SELECT 1 FROM subscriptions WHERE company='Fitgym'")
    assert (tmp_path / "new" / "people" / str(ADA) / "proof" / "p.jpg").read_bytes() == b"picture" and again.app(ADA).store.log_intact()
    assert again.recovery_code() == code and Browser(again).get("/login").code == 200
    old = Browser(again)
    old.cookies = b.cookies
    assert "Fitgym" in old.get("/home").text                                       # still signed in
    with pytest.raises(backup.BackupError, match="already a Tollbane"):
        backup.restore(Box(box.url), tmp_path / "new", code)


def test_once_a_day_and_trouble_is_said_once(house, clock, box):
    care(house)
    n = sum(len(f["versions"]) for f in box.files.values())
    care(house)
    assert sum(len(f["versions"]) for f in box.files.values()) == n
    box.down = True
    clock.forward(days=1)
    care(house)
    care(house)
    said = [r["result"] for r in house.owner.store.all("SELECT result FROM activity WHERE action='backup saved to Box'")]
    assert said == ["ok", "error"] and house.backup_state()[1]
    box.down = False
    care(house)
    assert not house.backup_state()[1] and sum(len(f["versions"]) for f in box.files.values()) > n


def test_erasing_overwrites_the_copy(house, box):
    b = sign_in(house, ADA)
    care(house)
    name = house.backup.name(ADA)
    assert box.named(name)["versions"][-1].startswith(b"TOLLBANE1")
    b.get("/erase").post("/erase")
    care(house)
    assert all(v.startswith(b"Erased") for v in box.named(name)["versions"][-2:])
    assert backup.restore(Box(box.url), house.base.parent / "after", house.recovery_code()) == 1


def test_googles_keys_still_open_on_a_new_server(house, box):
    sign_in(house, ADA)
    house.app(ADA).store.put("gmails", [{"email": "ada@gmail.com", "refresh": Vault(house.base).close("ada@gmail.com", "ref-ada")}])
    care(house)
    after = house.base.parent / "after"
    backup.restore(Box(box.url), after, house.recovery_code())
    kept = next(json.loads(r[0])[0]["refresh"] for db in after.rglob("tollbane.db") if (r := sqlite3.connect(db).execute("SELECT value FROM state WHERE key='gmails'").fetchone()))
    (after / "stranger").mkdir()                                              # another server, with another key
    assert "ref-ada" not in kept and Vault(after).open("ada@gmail.com", kept) == "ref-ada" and Vault(after / "stranger").open("ada@gmail.com", kept) == ""


def test_only_the_owner_sees_the_code(house):
    b = sign_in(house, ADA)
    assert "Backup" not in b.get("/settings").text and b.post("/recovery").code == 404
    house.type(OWNER, "/start")
    o = sign_in(house, OWNER)
    assert "Backup" in o.get("/settings").text and house.recovery_code() not in o.text
    assert house.recovery_code() in o.post("/recovery").text and o.get("/recovery").code == 404


def ask(house, who, clock, answer, days=2, added="web", to="help@fitgym.com"):
    """One real request, by the person's own email, and the company's answer."""
    app = house.app(who)
    app.bot.take_statement("s.csv", SAMPLE.read_bytes())
    app.bot.save_profile("Ada Obi", f"p{who}@example.com")
    sub = app.store.one("SELECT * FROM subscriptions WHERE company='Fitgym'")
    app.store.run("INSERT OR REPLACE INTO companies(company_key,email,added_by) VALUES('fitgym',?,?)", to, added)
    a, _ = app.bot.draft(sub, "cancel", "own", to)
    from tollbane import lock
    lock.approve(app.store, app.cfg, a["id"], a["nonce"], who)
    app.worker.tick()
    clock.forward(days=days)
    job = app.store.one("SELECT j.*, a.payload FROM jobs j JOIN approvals a ON a.id=j.approval_id")
    app.worker._judge_reply(job, {"id": f"r{who}", "from": "Fitgym <help@fitgym.com>", "subject": "", "thread": ""}, answer)
    return app, sub


def test_what_one_person_learns_helps_the_next(house, tmp_path, clock, box):
    ask(house, ADA, clock, "We have paused your membership instead.")
    app, _ = ask(house, BEN, clock, "Your membership has been cancelled. Your reference is FG48213.", days=4)
    care(house)
    page = json.loads(box.inside("Companies")["fitgym.json"])
    text = json.dumps({**page, "requests": [{**r, "id": ""} for r in page["requests"]]})
    assert all(re.fullmatch(r"[0-9a-f]{20}", r["id"]) for r in page["requests"])
    assert page["company"] == "Fitgym" and [r["ended"] for r in page["requests"]] == ["unclear", "cancelled"] and page["requests"][0]["tricks"] == ["a pause instead of a cancellation"]
    assert not any(w in text for w in ("Ada", "example.com", "FG48213", "40.00", "4000", str(ADA), str(BEN)))
    known = house.memory.about("fitgym")
    assert "asked them 2 times, and 1 ended in a clear yes" in known and "Watch out for a pause" in known
    house.type(OWNER, "/start")
    house.owner.bot.take_statement("s.csv", SAMPLE.read_bytes())
    o = sign_in(house, OWNER)
    o.get("/account").post("/account", name="Me", email="me@example.com")
    assert "Watch out for a pause" in o.get("/sub/1/reach").text
    fresh = build(tmp_path, clock, box, "other")                                  # a new server reads what Box remembers
    care(fresh)
    assert fresh.memory.about("fitgym") == known


def test_lies_are_not_learned(house, clock, box):
    ask(house, ADA, clock, "Your membership has been cancelled.", added="owner")   # an address they typed themselves
    assert not house.accounts.lessons()
    house.memory.learn("x", "fit/gym", "Fitgym", "gmail", "cancelled")
    house.memory.learn("x", "fitgym", "Fitgym", "gmail", "made up")
    assert not house.accounts.lessons()


def test_proof_goes_to_the_owners_box_and_nobody_elses(house, clock, box):
    house.type(OWNER, "/start")
    ask(house, OWNER, clock, "Your membership has been cancelled. Your reference is FG48213.")
    names = box.inside("Fitgym")
    assert len(names) == 2 and any(n.endswith(" receipt.html") and b"FG48213" in c for n, c in names.items())
    ask(house, ADA, clock, "Your membership has been cancelled.")
    assert len(box.inside("Fitgym")) == 2
