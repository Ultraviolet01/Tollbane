"""A locked copy of everything in Box, once a day, and the way back from it.

Each person has a file of their own, so erasing an account can overwrite just that one. The files are locked with a key
that only this server and the owner's recovery code hold: Box, and anybody who gets into it, sees noise.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import zipfile

FOLDER, MARK, MOST = ("Tollbane", "Locked backups"), b"TOLLBANE1", 45_000_000


class BackupError(Exception):
    pass


# the key and its recovery code -----------------------------------------------------------------------

def load_key(base):
    """The key for this server. Made the first time it is needed."""
    path = base / "backup.key"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(secrets.token_bytes(32))
    return path.read_bytes()


def code_of(key):
    text = base64.b32encode(key + hashlib.sha256(key).digest()[:3]).decode()
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


def key_of(code):
    try:
        raw = base64.b32decode(re.sub(r"[^A-Z2-7]", "", code.upper()))
    except ValueError:
        raw = b""
    if len(raw) != 35 or hashlib.sha256(raw[:32]).digest()[:3] != raw[32:]:
        raise BackupError("That recovery code isn't right. Check it for a missing or wrong letter.")
    return raw[:32]


# locking ---------------------------------------------------------------------------------------------

def lock(key, name, data):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = secrets.token_bytes(12)
    return MARK + nonce + AESGCM(key).encrypt(nonce, data, name.encode())


def unlock(key, name, data):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not data.startswith(MARK):
        raise BackupError(f"{name} is not a Tollbane backup.")
    try:
        return AESGCM(key).decrypt(data[9:21], data[21:], name.encode())
    except InvalidTag:
        raise BackupError(f"{name} doesn't open with this code, or it was changed.") from None


# what goes in ----------------------------------------------------------------------------------------

def copy_db(conn, guard):
    """A whole copy of a database, even while it is being used."""
    whole = sqlite3.connect(":memory:")
    with guard:
        conn.backup(whole)
    return whole.serialize()


def _zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), content, zipfile.ZIP_DEFLATED)
    return out.getvalue()


class Backup:
    def __init__(self, house, box):
        self.house, self.box, self.base, self.key = house, box, house.base, load_key(house.base)

    def name(self, person_id):
        """Says nothing about who it belongs to."""
        return hmac.new(self.key, str(person_id).encode(), hashlib.sha256).hexdigest()[:24] + ".locked"

    def run(self):
        """Returns how many files were sent. What hasn't changed is left alone."""
        accounts = self.house.accounts
        site = {"site.db": copy_db(accounts.conn, accounts.lock)}
        if (self.base / "google.json").exists():
            site["google.json"] = (self.base / "google.json").read_bytes()
        done = self._send("site.locked", site)
        for person_id in {self.house.cfg.owner_id, *accounts.everyone()}:
            app = self.house.app(person_id)
            at = app.cfg.data_dir.relative_to(self.base)
            files = {str(at / "tollbane.db"): copy_db(app.store.conn, app.store.lock)}
            pictures = {str(at / "proof" / p.name): p.read_bytes() for p in (app.cfg.data_dir / "proof").glob("*") if p.is_file() and p.suffix not in (".wav", ".mp3")}      # recordings are big, and already in the owner's Box
            if sum(map(len, pictures.values())) < MOST:
                files |= pictures
            done += self._send(self.name(person_id), files)
        return done

    def _send(self, name, files):
        data = _zip(files)
        mark = hashlib.sha256(data).hexdigest()
        if self.house.accounts.note("backup:" + name) == mark:
            return 0
        self.box.put(FOLDER, name, lock(self.key, name, data))
        self.house.accounts.note("backup:" + name, mark)
        return 1

    def forget(self, person_id):
        """Box can't delete through Fly.io, so the copy is overwritten, twice, because Box keeps the version before."""
        name = self.name(person_id)
        if self.house.accounts.note("backup:" + name):
            for _ in range(2):
                self.box.put(FOLDER, name, b"Erased " + secrets.token_hex(8).encode())
            self.house.accounts.note("backup:" + name, "")


def restore(box, base, code):
    """Puts everything back on a new server. Returns how many people came back."""
    if (base / "site.db").exists():
        raise BackupError(f"There is already a Tollbane in {base}. Move it away first, so nothing is overwritten.")
    key, people, files = key_of(code), 0, {}
    found = {i["name"]: i["id"] for i in box.items(FOLDER) if i["name"].endswith(".locked")}
    if "site.locked" not in found:
        raise BackupError("There is no backup in this Box.")
    for name, file_id in found.items():
        data = box.get(file_id)
        if data.startswith(b"Erased "):
            continue
        with zipfile.ZipFile(io.BytesIO(unlock(key, name, data))) as z:
            for inside in z.namelist():
                to = (base / inside).resolve()
                if not to.is_relative_to(base.resolve()):
                    raise BackupError(f"{name} has a file that doesn't belong there.")
                files[to] = z.read(inside)
        people += name != "site.locked"
    for to, content in files.items():                     # only once every file has opened
        to.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with os.fdopen(os.open(to, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(content)
    with os.fdopen(os.open(base / "backup.key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(key)
    return people
