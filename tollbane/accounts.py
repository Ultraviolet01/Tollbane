"""Who may use the website, and who is signed in. Kept apart from everyone's charges and history.

There are no passwords. The browser gets a secret, and a code made from that secret goes to
Telegram. The person then taps the number their browser shows, so a sign-in link that somebody
else sent them is no use on its own.
"""
import hashlib
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from .db import iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL, joined_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS signins(
  id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, number INTEGER NOT NULL, state TEXT NOT NULL,
  person_id INTEGER, name TEXT, username TEXT, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, person_id INTEGER NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_use(day TEXT NOT NULL, person_id INTEGER NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(day, person_id));
"""
SIGNIN_MINUTES, SESSION_DAYS, MAX_WAITING = 10, 30, 500


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def code_for(secret):
    return "w" + _hash("code:" + secret)[:40]


def form_token(session):
    """Goes in every form, so another website can't press our buttons."""
    return _hash("form:" + session)[:32]


class Accounts:
    def __init__(self, path, clock=None):
        self.clock, self.lock = clock or (lambda: datetime.now(timezone.utc)), threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def _run(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args)

    def _one(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def _now(self):
        return iso(self.clock())

    # people -------------------------------------------------------------------

    def person(self, person_id):
        return self._one("SELECT * FROM people WHERE id=?", person_id)

    def everyone(self):
        with self.lock:
            return [r["id"] for r in self.conn.execute("SELECT id FROM people")]

    def join(self, person_id, name, username):
        self._run("INSERT INTO people VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, username=excluded.username",
                  person_id, name[:80], username[:40], self._now())

    def forget(self, person_id):
        for table, column in (("people", "id"), ("sessions", "person_id"), ("signins", "person_id")):
            self._run(f"DELETE FROM {table} WHERE {column}=?", person_id)

    # signing in ---------------------------------------------------------------

    def new_signin(self):
        """Returns the secret for the browser's cookie."""
        secret = secrets.token_urlsafe(32)
        with self.lock:
            self._run("DELETE FROM signins WHERE expires_at<=?", self._now())
            self._run("DELETE FROM signins WHERE id NOT IN (SELECT id FROM signins ORDER BY id DESC LIMIT ?)", MAX_WAITING - 1)
            self._run("INSERT INTO signins(code,number,state,expires_at) VALUES(?,?,'new',?)", code_for(secret), 10 + secrets.randbelow(90),
                      iso(self.clock() + timedelta(minutes=SIGNIN_MINUTES)))
        return secret

    def signin(self, secret):
        return self._one("SELECT * FROM signins WHERE code=? AND expires_at>?", code_for(secret), self._now()) if secret else None

    def claim(self, code, person_id, name, username):
        """Someone opened the link in Telegram. Returns the sign-in and three numbers to choose from, or None."""
        with self.lock:
            if not self._run("UPDATE signins SET state='asked', person_id=?, name=?, username=? WHERE code=? AND state='new' AND expires_at>?",
                             person_id, name, username, code, self._now()).rowcount:
                return None
            row = self._one("SELECT * FROM signins WHERE code=?", code)
        numbers = {row["number"]}
        while len(numbers) < 3:
            numbers.add(10 + secrets.randbelow(90))
        return row, sorted(numbers)

    def refuse(self, code):
        self._run("UPDATE signins SET state='closed' WHERE code=? AND state='new'", code)

    def answer(self, signin_id, person_id, number):
        """Returns the sign-in if the right person tapped the right number. One try only."""
        with self.lock:
            row = self._one("SELECT * FROM signins WHERE id=? AND person_id=? AND state='asked' AND expires_at>?", signin_id, person_id, self._now())
            if not row:
                return None
            ok = number == row["number"]
            self._run("UPDATE signins SET state=? WHERE id=?", "ok" if ok else "no", signin_id)
        return row if ok else None

    def finish(self, secret):
        """Swaps an approved sign-in for a session. Works once."""
        with self.lock:
            row = self.signin(secret)
            if not row or row["state"] != "ok":
                return None
            self._run("DELETE FROM signins WHERE id=?", row["id"])
            self._run("DELETE FROM sessions WHERE expires_at<=?", self._now())
            session = secrets.token_urlsafe(32)
            self._run("INSERT INTO sessions VALUES(?,?,?)", _hash(session), row["person_id"], iso(self.clock() + timedelta(days=SESSION_DAYS)))
        return session

    def who(self, session):
        if not session:
            return None
        return self._one("SELECT p.* FROM sessions s JOIN people p ON p.id=s.person_id WHERE s.token_hash=? AND s.expires_at>?",
                         _hash(session), self._now())

    def sign_out(self, session):
        self._run("DELETE FROM sessions WHERE token_hash=?", _hash(session))

    # AI costs the owner money -------------------------------------------------

    def use_ai(self, person_id, each, everyone):
        """True if a guest may use AI once more today."""
        day = self._now()[:10]
        with self.lock:
            mine = self._one("SELECT coalesce(max(n),0) n FROM ai_use WHERE day=? AND person_id=?", day, person_id)["n"]
            total = self._one("SELECT coalesce(sum(n),0) n FROM ai_use WHERE day=?", day)["n"]
            if mine >= each or total >= everyone:
                return False
            self._run("DELETE FROM ai_use WHERE day<?", day)
            self._run("INSERT INTO ai_use VALUES(?,?,1) ON CONFLICT(day,person_id) DO UPDATE SET n=n+1", day, person_id)
        return True
