"""The approval lock. Plain code, not AI: one yes allows one exact action, once."""
import hashlib
import json
import secrets
from datetime import timedelta

from .db import iso

# Anything not named here cannot be approved, so there is no way to say yes to
# a fee, an upgrade, a pause or a discount.
# "web" is one press of one button on the company's own page, in a browser the owner is watching.
# "answer" carries the owner's own words, which they typed and then approved.
# "own" is an email the owner sends themselves. "gmail" is one Tollbane sends from the owner's Gmail.
ACTIONS = {"cancel": {"own", "gmail", "email", "phone", "web"}, "followup": {"own", "gmail", "email"}, "answer": {"own", "gmail", "email"}, "dispute": {"pack"}}
SENDS = ("email", "phone", "gmail")                       # something leaves, so there is time to press Stop


class Locked(Exception):
    """The message is safe to show to the user."""


def _canon(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _digest(sub_id, action, canon):
    return hashlib.sha256(f"{sub_id}|{action}|{canon}".encode()).hexdigest()


def propose(store, cfg, sub_id, action, payload):
    if payload.get("route") not in ACTIONS.get(action, ()):
        raise Locked("That is not something Tollbane is allowed to do.")
    if payload["route"] in ("gmail", "own", "web") and cfg.practice:
        raise Locked("Practice mode never writes to a real company.")
    if payload["route"] in ("email", "phone") and not cfg.practice and not cfg.may_send:
        raise Locked("Please send this one from your own email.")
    canon = _canon(payload)
    with store.tx():
        store.run("UPDATE approvals SET status='replaced' WHERE sub_id=? AND status='pending'", sub_id)
        approval_id = store.run(
            "INSERT INTO approvals(sub_id,action,payload,digest,nonce,status,created_at,expires_at) "
            "VALUES(?,?,?,?,?,'pending',?,?)", sub_id, action, canon, _digest(sub_id, action, canon),
            secrets.token_hex(6), store.now(),
            iso(store.clock() + timedelta(hours=cfg.approval_hours))).lastrowid
        store.log("approval asked", "pending", f"{action} by {payload['route']}", sub_id)
    return store.one("SELECT * FROM approvals WHERE id=?", approval_id)


def approve(store, cfg, approval_id, nonce, user_id):
    """Records the yes and queues exactly one job. Returns the job id."""
    with store.tx():
        a = store.one("SELECT * FROM approvals WHERE id=?", approval_id)
        if user_id != cfg.owner_id or not cfg.owner_id:
            raise Locked("Only the owner can approve.")
        if not a or not secrets.compare_digest(a["nonce"], nonce):
            raise Locked("I don't recognise that request.")
        if a["status"] != "pending":
            raise Locked({"approved": "You already approved this one.", "replaced": "A newer request replaced this one.",
                          "declined": "You already said no to this one."}.get(a["status"], "This request is closed."))
        if a["expires_at"] <= store.now():
            store.run("UPDATE approvals SET status='expired' WHERE id=?", approval_id)
            expired = True
        else:
            expired = False
            if store.one("SELECT 1 FROM jobs WHERE sub_id=? AND status IN ('queued','sending','calling')", a["sub_id"]):
                raise Locked("I'm already working on this one.")
            payload = json.loads(a["payload"])
            if not cfg.practice and payload["route"] in SENDS and store.one(
                    "SELECT count(*) n FROM jobs WHERE practice=0 AND route IN ('email','phone','gmail') AND status!='stopped' AND run_after>?",
                    iso(store.clock() - timedelta(days=1)))["n"] >= cfg.daily_requests:
                raise Locked("That's the most requests I can send for you in a day. Please try again tomorrow.")
            store.run("UPDATE approvals SET status='approved', approved_by=?, approved_at=? WHERE id=?",
                      user_id, store.now(), approval_id)
            wait = cfg.stop_window if payload["route"] in SENDS else 0
            job_id = store.run(
                "INSERT INTO jobs(approval_id,sub_id,route,status,practice,run_after) VALUES(?,?,?,'queued',?,?)",
                approval_id, a["sub_id"], payload["route"], int(cfg.practice),
                iso(store.clock() + timedelta(seconds=wait))).lastrowid
            store.log("approved", "yes", f"{a['action']} by {payload['route']}, by user {user_id}", a["sub_id"], job_id)
    if expired:
        raise Locked("This request expired. Ask me again from /subs.")
    return job_id


def decline(store, approval_id, nonce):
    with store.tx():
        a = store.one("SELECT * FROM approvals WHERE id=? AND nonce=? AND status='pending'", approval_id, nonce)
        if a:
            store.run("UPDATE approvals SET status='declined' WHERE id=?", approval_id)
            store.log("approved", "no", a["action"], a["sub_id"])
    return a


def spend(store, job):
    """Uses up the yes. Must be called before anything leaves Tollbane."""
    with store.tx():
        a = store.one("SELECT * FROM approvals WHERE id=?", job["approval_id"])
        if not a or a["status"] != "approved" or a["used_at"]:
            raise Locked("There is no unused approval for this.")
        if a["digest"] != _digest(a["sub_id"], a["action"], a["payload"]):
            raise Locked("The request changed after it was approved, so I stopped.")
        if a["approved_at"] <= iso(store.clock() - timedelta(hours=24)):
            raise Locked("The approval is more than a day old, so I didn't use it.")
        store.run("UPDATE approvals SET used_at=? WHERE id=?", store.now(), a["id"])
        store.log("approval used", "ok", a["action"], a["sub_id"], job["id"])
    return a["action"], json.loads(a["payload"])
