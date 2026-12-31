"""Everything Tollbane does is saved here.

The activity table can only be added to: the database itself refuses edits and
deletes, and each line carries a hash of the line before it, so a changed
history is detectable.
"""
import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS charges(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, company_key TEXT NOT NULL,
  company TEXT NOT NULL, raw TEXT NOT NULL, cents INTEGER NOT NULL,
  currency TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE,
  source TEXT NOT NULL DEFAULT 'statement', period INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS mail_seen(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS statements(
  id INTEGER PRIMARY KEY, start TEXT, end TEXT, rows INTEGER, skipped INTEGER, at TEXT, sure INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS subscriptions(
  id INTEGER PRIMARY KEY, company_key TEXT NOT NULL, company TEXT NOT NULL,
  cents INTEGER NOT NULL, currency TEXT NOT NULL, period_days INTEGER NOT NULL,
  last_charge TEXT NOT NULL, next_bill TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active', route TEXT,
  requested_at TEXT, confirmed_at TEXT, confirmed_by TEXT,
  UNIQUE(company_key, currency));
CREATE TABLE IF NOT EXISTS leaks(
  id INTEGER PRIMARY KEY, sub_id INTEGER NOT NULL, kind TEXT NOT NULL,
  key TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL, UNIQUE(sub_id, kind, key));
CREATE TABLE IF NOT EXISTS companies(
  company_key TEXT PRIMARY KEY, email TEXT, phone TEXT, url TEXT, added_by TEXT, cancel_url TEXT);
CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY, sub_id INTEGER NOT NULL, action TEXT NOT NULL,
  payload TEXT NOT NULL, digest TEXT NOT NULL, nonce TEXT NOT NULL,
  status TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
  approved_by INTEGER, approved_at TEXT, used_at TEXT);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, approval_id INTEGER NOT NULL UNIQUE, sub_id INTEGER NOT NULL,
  route TEXT NOT NULL, status TEXT NOT NULL, practice INTEGER NOT NULL,
  run_after TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, external_id TEXT,
  thread_id TEXT, stop_requested INTEGER NOT NULL DEFAULT 0, nudged INTEGER NOT NULL DEFAULT 0,
  message_id INTEGER, started_at TEXT, finished_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS proof(
  id INTEGER PRIMARY KEY, sub_id INTEGER NOT NULL, job_id INTEGER, route TEXT NOT NULL,
  kind TEXT NOT NULL, source TEXT NOT NULL, external_id TEXT UNIQUE, text TEXT,
  file TEXT, sha256 TEXT NOT NULL, reference TEXT, verdict TEXT NOT NULL,
  reason TEXT NOT NULL, practice INTEGER NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS needs(
  id INTEGER PRIMARY KEY, sub_id INTEGER NOT NULL, proof_id INTEGER, kind TEXT NOT NULL,
  quote TEXT NOT NULL, at TEXT NOT NULL, done_at TEXT);
CREATE TABLE IF NOT EXISTS reminders(
  id INTEGER PRIMARY KEY, sub_id INTEGER, kind TEXT NOT NULL, due TEXT NOT NULL,
  text TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS spotted(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, company_key TEXT NOT NULL, company TEXT NOT NULL,
  seen TEXT NOT NULL, ends TEXT NOT NULL DEFAULT '', cents INTEGER, currency TEXT NOT NULL DEFAULT '',
  period INTEGER NOT NULL DEFAULT 0, done INTEGER NOT NULL DEFAULT 0, reminder INTEGER,
  UNIQUE(company_key, kind));
CREATE TABLE IF NOT EXISTS clues(
  company_key TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, seen TEXT NOT NULL, PRIMARY KEY(company_key, kind));
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS updates(id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS practice_mail(
  id INTEGER PRIMARY KEY, thread_id TEXT, sender TEXT, subject TEXT, text TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL, result TEXT NOT NULL,
  detail TEXT NOT NULL, sub_id INTEGER, job_id INTEGER, prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS activity_no_edit BEFORE UPDATE ON activity
  BEGIN SELECT RAISE(ABORT, 'the activity log cannot be edited'); END;
CREATE TRIGGER IF NOT EXISTS activity_no_delete BEFORE DELETE ON activity
  BEGIN SELECT RAISE(ABORT, 'the activity log cannot be edited'); END;
"""


def private(path):
    """Only this program's own user may open the file. SQLite gives its helper files the same rights."""
    for p in Path(path).parent.glob(Path(path).name + "*"):
        p.chmod(0o600)


def iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, path, clock=None):
        self.path = path
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = threading.RLock()
        self._depth = 0
        self._open()

    def _open(self):
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        private(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA secure_delete=ON")      # what is deleted is overwritten, not only forgotten
        self.conn.executescript(SCHEMA)
        for table, column, kind in (("companies", "cancel_url", "TEXT"), ("charges", "source", "TEXT NOT NULL DEFAULT 'statement'"),
                                    ("charges", "period", "INTEGER NOT NULL DEFAULT 0"), ("statements", "sure", "INTEGER NOT NULL DEFAULT 1")):       # made by an older version
            if not any(c["name"] == column for c in self.conn.execute(f"PRAGMA table_info({table})")):
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

    def now(self):
        return iso(self.clock())

    @contextmanager
    def tx(self):
        with self.lock:
            outer = self._depth == 0
            if outer:
                self.conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if outer:
                    self.conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self.conn.execute("COMMIT")

    def run(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args)

    def all(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def one(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def sub(self, sub_id):
        return self.one("SELECT * FROM subscriptions WHERE id=?", sub_id)

    def job(self, job_id):
        return self.one("SELECT * FROM jobs WHERE id=?", job_id)

    def get(self, key, default=None):
        row = self.one("SELECT value FROM state WHERE key=?", key)
        return json.loads(row["value"]) if row else default

    def put(self, key, value):
        self.run("INSERT INTO state VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 key, json.dumps(value))

    def log(self, action, result="ok", detail="", sub_id=None, job_id=None):
        with self.tx():
            last = self.one("SELECT hash FROM activity ORDER BY id DESC LIMIT 1")
            prev = last["hash"] if last else ""
            row = (self.now(), action, result, detail, sub_id, job_id)
            self.run("INSERT INTO activity(at,action,result,detail,sub_id,job_id,prev,hash) "
                     "VALUES(?,?,?,?,?,?,?,?)", *row, prev, _hash(row, prev))

    def log_intact(self):
        prev = ""
        for r in self.all("SELECT * FROM activity ORDER BY id"):
            row = (r["at"], r["action"], r["result"], r["detail"], r["sub_id"], r["job_id"])
            if r["prev"] != prev or r["hash"] != _hash(row, prev):
                return False
            prev = r["hash"]
        return True

    def scrub(self):
        """Leaves no trace of old versions of anything in the file."""
        with self.lock:
            self.conn.execute("VACUUM")
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def erase(self):
        """The owner's right to delete everything, history included."""
        with self.lock:
            self.conn.close()
            for suffix in ("", "-wal", "-shm"):
                self.path.with_name(self.path.name + suffix).unlink(missing_ok=True)
            self._open()


def _hash(row, prev):
    return hashlib.sha256(json.dumps([*row, prev]).encode()).hexdigest()
