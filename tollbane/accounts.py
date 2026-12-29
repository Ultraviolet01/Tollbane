"""Who may use the website, and who is signed in. Kept apart from everyone's charges and history.

There are no passwords. People sign in with Google, which also connects their Gmail, or with
Telegram. Either can be changed later without losing the account.

For Telegram the browser gets a secret, and a code made from that secret goes to the chat. The
person then taps the number their browser shows, so a sign-in link that somebody else sent them
is no use on its own.
"""
import hashlib
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from .db import iso, private

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, username TEXT NOT NULL, joined_at TEXT NOT NULL,
  telegram_id INTEGER, email TEXT NOT NULL DEFAULT '', google_id TEXT);
CREATE TABLE IF NOT EXISTS googles(google_id TEXT PRIMARY KEY, person_id INTEGER NOT NULL, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lessons(once TEXT PRIMARY KEY, company_key TEXT NOT NULL, company TEXT NOT NULL, way TEXT NOT NULL, end TEXT NOT NULL,
  days REAL, tricks TEXT NOT NULL DEFAULT '', sent INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS signins(
  id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, number INTEGER NOT NULL, state TEXT NOT NULL,
  person_id INTEGER, name TEXT, username TEXT, expires_at TEXT NOT NULL, link_to INTEGER);
CREATE TABLE IF NOT EXISTS google_starts(
  state_hash TEXT PRIMARY KEY, verifier TEXT NOT NULL, person_id INTEGER, next TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, person_id INTEGER NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_use(day TEXT NOT NULL, person_id INTEGER NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(day, person_id));
"""
SIGNIN_MINUTES, GOOGLE_MINUTES, SESSION_DAYS, MAX_WAITING = 10, 15, 30, 500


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
        private(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._add("people", telegram_id="INTEGER", email="TEXT NOT NULL DEFAULT ''", google_id="TEXT")   # made by an older version
        self._add("signins", link_to="INTEGER")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_telegram ON people(telegram_id)")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_google ON people(google_id)")
        self.conn.execute("INSERT OR IGNORE INTO googles SELECT google_id, id, email FROM people WHERE google_id IS NOT NULL")

    def _add(self, table, **columns):
        have = {c["name"] for c in self.conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in have:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                if name == "telegram_id":
                    self.conn.execute("UPDATE people SET telegram_id=id")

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

    def by_telegram(self, telegram_id):
        return self._one("SELECT * FROM people WHERE telegram_id=?", telegram_id)

    def by_google(self, google_id):
        """Any of their Google accounts signs them in."""
        return self._one("SELECT p.* FROM googles g JOIN people p ON p.id=g.person_id WHERE g.google_id=?", google_id)

    def join(self, telegram_id, name, username):
        """Someone came in through Telegram. Their Telegram ID is also their number here."""
        self._run("INSERT INTO people(id,name,username,joined_at,telegram_id) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(id) DO UPDATE SET name=excluded.name, username=excluded.username, telegram_id=excluded.telegram_id",
                  telegram_id, name[:80], username[:40], self._now(), telegram_id)

    def join_google(self, google_id, email, name):
        """Someone came in through Google. Their number is negative, so it is never mistaken for a Telegram ID."""
        person_id = -(secrets.randbelow(2 ** 50) + 1)
        self._run("INSERT INTO people(id,name,username,joined_at,email,google_id) VALUES(?,?,'',?,?,?)", person_id, name[:80] or "You", self._now(), email, google_id)
        self._run("INSERT INTO googles VALUES(?,?,?)", google_id, person_id, email)
        return person_id

    def set_google(self, person_id, google_id, email):
        """Adds a Google account. The first one is the main one."""
        with self.lock:
            self._run("INSERT INTO googles VALUES(?,?,?) ON CONFLICT(google_id) DO UPDATE SET person_id=excluded.person_id, email=excluded.email", google_id, person_id, email)
            self._run("UPDATE people SET google_id=?, email=? WHERE id=? AND (google_id IS NULL OR google_id=?)", google_id, email, person_id, google_id)

    def drop_google(self, person_id, email):
        with self.lock:
            self._run("DELETE FROM googles WHERE person_id=? AND email=?", person_id, email)
            left = self._one("SELECT * FROM googles WHERE person_id=? ORDER BY rowid", person_id)
            self._run("UPDATE people SET google_id=?, email=? WHERE id=? AND email=?", left["google_id"] if left else None, left["email"] if left else "", person_id, email)

    def set_telegram(self, person_id, telegram_id, username=""):
        self._run("UPDATE people SET telegram_id=?, username=? WHERE id=?", telegram_id, username[:40], person_id)

    def move(self, old, new):
        """One person turned out to have two accounts: the Google sign-in and open browsers go to the one that stays."""
        with self.lock:
            row = self.person(old)
            self._run("UPDATE people SET google_id=NULL WHERE id=?", old)
            self.set_google(new, row["google_id"], row["email"])
            self._run("UPDATE googles SET person_id=? WHERE person_id=?", new, old)
            self._run("UPDATE sessions SET person_id=? WHERE person_id=?", new, old)
            self._run("DELETE FROM people WHERE id=?", old)

    def forget(self, person_id):
        for table, column in (("people", "id"), ("sessions", "person_id"), ("signins", "person_id"), ("signins", "link_to"), ("google_starts", "person_id"), ("googles", "person_id")):
            self._run(f"DELETE FROM {table} WHERE {column}=?", person_id)

    # shared by everybody ------------------------------------------------------

    def note(self, name, value=None):
        """Reads a small setting, or saves it."""
        if value is None:
            row = self._one("SELECT value FROM notes WHERE name=?", name)
            return row["value"] if row else ""
        self._run("INSERT INTO notes VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", name, value)

    def notes(self, start):
        with self.lock:
            return [r["name"] for r in self.conn.execute("SELECT name FROM notes WHERE substr(name,1,?)=? AND value!=''", (len(start), start))]

    def secret(self):
        """Scrambles job numbers, so what is shared can't be traced back."""
        with self.lock:
            if not self.note("secret"):
                self.note("secret", secrets.token_hex(16))
            return self.note("secret")

    def lesson(self, once, key, company, way, end, days, trick):
        """How one request went. Later news about the same request changes its line."""
        with self.lock:
            old = self._one("SELECT * FROM lessons WHERE once=?", once)
            tricks = {t for t in [*(old["tricks"].split("|") if old else []), trick] if t}
            days = old["days"] if old and old["days"] is not None else days
            new = (key, company, way, end, days, "|".join(sorted(tricks)))
            if not old or new != tuple(old)[1:7]:
                self._run("INSERT INTO lessons VALUES(?,?,?,?,?,?,?,0) ON CONFLICT(once) DO UPDATE SET company_key=excluded.company_key, company=excluded.company, way=excluded.way, "
                          "end=excluded.end, days=excluded.days, tricks=excluded.tricks, sent=0", once, *new)

    def lessons(self, key=None):
        with self.lock:
            return self.conn.execute("SELECT * FROM lessons" + (" WHERE company_key=?" if key else "") + " ORDER BY rowid", (key,) if key else ()).fetchall()

    def unsent(self):
        with self.lock:
            return [r["company_key"] for r in self.conn.execute("SELECT DISTINCT company_key FROM lessons WHERE sent=0")]

    def sent(self, key):
        self._run("UPDATE lessons SET sent=1 WHERE company_key=?", key)

    # signing in ---------------------------------------------------------------

    def new_signin(self, link_to=None):
        """Returns the secret for the browser's cookie. link_to is set when somebody already signed in adds their Telegram."""
        secret = secrets.token_urlsafe(32)
        with self.lock:
            self._run("DELETE FROM signins WHERE expires_at<=?", self._now())
            self._run("DELETE FROM signins WHERE id NOT IN (SELECT id FROM signins ORDER BY id DESC LIMIT ?)", MAX_WAITING - 1)
            self._run("INSERT INTO signins(code,number,state,link_to,expires_at) VALUES(?,?,'new',?,?)", code_for(secret), 10 + secrets.randbelow(90), link_to,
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

    def by_code(self, code):
        return self._one("SELECT * FROM signins WHERE code=?", code)

    def set_owner(self, signin_id, person_id):
        """This Telegram belongs to an account that was made with Google."""
        self._run("UPDATE signins SET person_id=? WHERE id=?", person_id, signin_id)

    def set_state(self, signin_id, state):
        self._run("UPDATE signins SET state=? WHERE id=?", state, signin_id)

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
            if not row or row["state"] != "ok" or row["link_to"]:
                return None
            self._run("DELETE FROM signins WHERE id=?", row["id"])
        return self.open_session(row["person_id"])

    def open_session(self, person_id):
        session = secrets.token_urlsafe(32)
        with self.lock:
            self._run("DELETE FROM sessions WHERE expires_at<=?", self._now())
            self._run("INSERT INTO sessions VALUES(?,?,?)", _hash(session), person_id, iso(self.clock() + timedelta(days=SESSION_DAYS)))
        return session

    # Google -------------------------------------------------------------------

    def start_google(self, person_id=None, next_url=""):
        """Returns (state, verifier). The state goes to Google and into this browser's cookie, and must come back in both."""
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        with self.lock:
            self._run("DELETE FROM google_starts WHERE expires_at<=?", self._now())
            self._run("DELETE FROM google_starts WHERE state_hash NOT IN (SELECT state_hash FROM google_starts ORDER BY expires_at DESC LIMIT ?)", MAX_WAITING - 1)
            self._run("INSERT INTO google_starts VALUES(?,?,?,?,?)", _hash(state), verifier, person_id, next_url, iso(self.clock() + timedelta(minutes=GOOGLE_MINUTES)))
        return state, verifier

    def take_google(self, state):
        """Works once."""
        with self.lock:
            row = self._one("SELECT * FROM google_starts WHERE state_hash=? AND expires_at>?", _hash(state), self._now())
            self._run("DELETE FROM google_starts WHERE state_hash=?", _hash(state))
        return row

    def who(self, session):
        if not session:
            return None
        return self._one("SELECT p.* FROM sessions s JOIN people p ON p.id=s.person_id WHERE s.token_hash=? AND s.expires_at>?",
                         _hash(session), self._now())

    def sign_out(self, session):
        self._run("DELETE FROM sessions WHERE token_hash=?", _hash(session))

    def sign_out_all(self, person_id):
        """Every browser, for a lost phone."""
        self._run("DELETE FROM sessions WHERE person_id=?", person_id)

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
