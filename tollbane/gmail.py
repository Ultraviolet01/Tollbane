"""The person's own Gmail, reached through our own Google app or through Composio.

Tollbane may read Gmail to find receipts and company replies, and send an email once it is approved.
It never changes or deletes anything.
"""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import quote, urlencode

from .composio import Composio
from .services import ServiceError, call, plain

READ = "https://www.googleapis.com/auth/gmail.readonly"
SEND = "https://www.googleapis.com/auth/gmail.send"


class Google:
    """Asking for permission with our own Google app. Knows nothing about any one person."""

    name = "google"

    def __init__(self, cfg):
        self.cfg = cfg

    @property
    def ready(self):
        return bool(self.cfg.google_client_id and self.cfg.site_url)

    @property
    def _back(self):
        return self.cfg.site_url.rstrip("/") + "/gmail/back"

    def address(self, state, verifier, prompt):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return self.cfg.google_auth_url + "?" + urlencode({
            "client_id": self.cfg.google_client_id, "redirect_uri": self._back, "response_type": "code", "scope": f"openid email profile {READ} {SEND}",
            "access_type": "offline", "prompt": prompt, "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})

    def begin(self, accounts, person_id, next_url, prompt="select_account"):
        """Returns (state for the browser's cookie, address to send them to)."""
        state, verifier = accounts.start_google(person_id, next_url)
        return state, self.address(state, verifier, prompt)

    def returned(self, state, query):
        """True if this browser started it: the cookie and Google's answer carry the same state."""
        return bool(state) and secrets.compare_digest(state.encode(), query.get("state", "").encode())

    def finish(self, start, query):
        if not query.get("code"):
            return None
        got = self.exchange(query["code"], start["verifier"])
        if got["id"] and got["email"] and not got["allowed"]:
            self.revoke(got["token"])                     # they left a box unticked
        return {**got, "keep": {"refresh": got["refresh"]} if got["refresh"] else None}

    def drop(self, kept, for_good=True):
        if for_good:
            self.revoke(kept.get("refresh"))

    def exchange(self, code, verifier):
        """Returns who they are and what they allowed."""
        got = self.token(grant_type="authorization_code", code=code, redirect_uri=self._back, code_verifier=verifier)
        who = _claims(got.get("id_token", ""))
        return {"id": str(who.get("sub", "")), "email": who["email"].lower() if who.get("email") and who.get("email_verified") in (True, "true") else "",
                "name": str(who.get("name") or who.get("given_name") or ""), "refresh": got.get("refresh_token", ""),
                "token": got.get("refresh_token") or got.get("access_token"), "allowed": {READ, SEND} <= set(got.get("scope", "").split())}

    def revoke(self, token):
        if token:
            try:
                self._post(self.cfg.google_revoke_url, {"token": token}, raw=True)
            except ServiceError:
                pass                                      # already forgotten on our side

    def token(self, **fields):
        secret = {"client_secret": self.cfg.google_client_secret} if self.cfg.google_client_secret else {}
        return self._post(self.cfg.google_token_url, {"client_id": self.cfg.google_client_id, **secret, **fields})

    def _post(self, url, fields, raw=False):
        return call("Google", "POST", url, data=urlencode(fields).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"}, raw=raw)


def door(cfg):
    """How people connect Gmail."""
    return Composio(cfg) if cfg.composio_key else Google(cfg)


class Gmail:
    """One person's Gmail."""

    def __init__(self, cfg, store):
        self.google, self.composio, self.cfg, self.store = Google(cfg), Composio(cfg), cfg, store
        self.lock, self.access, self.until, self.looked = threading.Lock(), "", 0, 0

    @property
    def address(self):
        """The connected Gmail address, or "" if there is none."""
        return (self.store.get("gmail") or {}).get("email", "")

    def connect(self, email, keep):
        """`keep` is what we need later: Google's lasting permission, or the name of the connection at Composio."""
        old = self.store.get("gmail") or {}
        if old:
            self._door(old).drop(old, for_good=old["email"] != email)
        self.store.put("gmail", {"email": email, **keep})
        self.access, self.until = "", 0
        self.store.log("Gmail connected", "ok", email)

    def _door(self, kept):
        return self.composio if "account" in kept else self.google

    def disconnect(self, tell_google=True):
        kept = self.store.get("gmail") or {}
        self.store.put("gmail", {})
        self.access, self.until = "", 0
        if kept:
            if tell_google:
                self._door(kept).drop(kept)
            self.store.log("Gmail disconnected", "ok", kept["email"])

    def _headers(self):
        with self.lock:
            if time.monotonic() >= self.until:
                kept = self.store.get("gmail") or {}
                if not kept:
                    raise ServiceError("Gmail isn't connected")
                try:
                    got = self.google.token(grant_type="refresh_token", refresh_token=kept["refresh"])
                except ServiceError as err:
                    if err.code == 400:                   # permission taken back, or it ran out
                        self.store.put("gmail", {})
                        self.store.log("Gmail disconnected", "error", "Google no longer accepts the permission.")
                        raise ServiceError("Google says Gmail needs to be connected again") from None
                    raise ServiceError(str(err)) from None    # nothing has been sent yet, so it's safe to try again
                self.access, self.until = got["access_token"], time.monotonic() + min(int(got.get("expires_in", 3600)), 3600) - 300
            return {"Authorization": f"Bearer {self.access}"}

    def _get(self, path, **query):
        return self._call("GET", path, query)

    def _call(self, method, path, query=None, body=None):
        kept, query = self.store.get("gmail") or {}, query or {}
        if "account" not in kept:
            address = f"{self.cfg.gmail_url}/gmail/v1/users/me/{path}" + (f"?{urlencode(query)}" if query else "")
            return call("Gmail", method, address, body, self._headers())
        try:
            return self.composio.gmail(kept, method, path, query.items(), body)
        except ServiceError as err:
            if err.code in (400, 401, 403, 404, 410) and not self.composio.alive(kept):
                self.store.put("gmail", {})
                self.store.log("Gmail disconnected", "error", "The permission has ended.")
                raise ServiceError("Gmail needs to be connected again") from None
            raise

    # reading ------------------------------------------------------------------

    def search(self, query, limit):
        """Message ids, newest first."""
        ids, page = [], ""
        while len(ids) < limit:
            got = self._get("messages", q=query, maxResults=min(100, limit - len(ids)), **({"pageToken": page} if page else {}))
            ids += [m["id"] for m in got.get("messages", [])]
            page = got.get("nextPageToken")
            if not page:
                break
        return ids[:limit]

    def read(self, message_id):
        m = self._get(f"messages/{quote(message_id, safe='')}", format="full")
        head = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        return {"id": m["id"], "thread": m.get("threadId", ""), "from": head.get("from", ""), "subject": head.get("subject", ""),
                "at": int(m.get("internalDate", 0)) // 1000, "text": _words(m.get("payload", {}))}

    def read_many(self, ids, done=lambda: None):
        """Yields the messages it could read, a few at a time."""
        def one(i):
            try:
                return self.read(i)
            except ServiceError as err:
                return err
        with ThreadPoolExecutor(6) as pool:
            for got in pool.map(one, ids):
                done()
                yield got

    def replies(self, tags, threads):
        """Messages about our requests, from anyone but the person. Not too often."""
        if time.monotonic() < self.looked:
            return []
        self.looked = time.monotonic() + (300 if "account" in (self.store.get("gmail") or {}) else 60)   # Composio counts every call
        ids = self.search("{" + " ".join(f'subject:"{t}"' for t in tags) + "}", 100) if tags else []
        for thread in threads:
            try:
                ids += [m["id"] for m in self._get(f"threads/{quote(thread, safe='')}", format="minimal").get("messages", [])]
            except ServiceError as err:
                if err.code != 404:                       # a deleted conversation is not a problem
                    raise
        return list(dict.fromkeys(ids))

    # sending ------------------------------------------------------------------

    def send(self, payload):
        """Returns Gmail's ids for the message and the conversation."""
        if not self.address or self.address != payload["from"]:
            raise ServiceError("That Gmail account is no longer connected")
        raw = base64.urlsafe_b64encode(_message(payload).as_bytes()).decode()
        got = self._call("POST", "messages/send", body={"raw": raw})
        return got.get("id", ""), got.get("threadId", "")


def _message(payload):
    m = EmailMessage()
    try:
        m["From"] = formataddr((payload["name"], payload["from"]))
        m["To"] = payload["to"]
        m["Subject"] = " ".join(payload["subject"].split())
    except ValueError:                                    # a line break where it can't be
        raise ServiceError("The name or address on this email isn't valid") from None
    m.set_content(payload["body"])
    return m


def _words(part):
    """The words of a message. Plain text if there is some, otherwise the words on the page."""
    found = {"text/plain": "", "text/html": ""}

    def walk(p):
        data = (p.get("body") or {}).get("data")
        kind = p.get("mimeType", "")
        if data and kind in found and not p.get("filename"):
            found[kind] += base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace") + "\n"
        for child in p.get("parts") or []:
            walk(child)
    walk(part)
    text, page = found["text/plain"].strip(), found["text/html"]
    # Some companies put "please view this in a browser" in the plain part.
    return plain(page) if page and (len(text) < 80 or not re.search(r"\d", text)) else text


def _claims(id_token):
    """What Google says about them. It came straight from Google over HTTPS, so its signature needs no check."""
    try:
        body = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return claims if isinstance(claims, dict) else {}
    except (IndexError, ValueError, AttributeError):
        return {}
