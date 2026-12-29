"""Google: signing in, and the person's own Gmail.

Tollbane may read Gmail to find receipts and company replies, and send an email once it is approved.
The only email that needs no approval is a reminder from the person's own address to that same address.
It can't change or delete anything: it never asks Google for that.
"""
import base64
import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr
from functools import partial
from html import unescape
from urllib.parse import quote, urlencode

from .billing import owner_key, verified
from .services import ServiceError, call, plain
from .vault import Vault, locked

READ = "https://www.googleapis.com/auth/gmail.readonly"
SEND = "https://www.googleapis.com/auth/gmail.send"
# Times here are clock times. The other kind of timer stands still while the server sleeps, so an old pass would look new.
PACE = 0.6                                                # seconds between two emails. Google allows about 110 a minute for each person
WAITS = (20, 40, 60)                                      # Google counts by the minute, so this is long enough


class Google:
    """Asking for permission. Knows nothing about any one person."""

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


class Mailboxes:
    """Every Gmail one person has connected. The first is the main one."""

    def __init__(self, cfg, store):
        self.google, self.cfg, self.store = Google(cfg), cfg, store
        self.lock, self.open, self.vault = threading.RLock(), {}, Vault(cfg.key_dir or cfg.data_dir)
        kept = store.get("gmail")
        if kept is not None:                              # saved when there could only be one
            with store.tx():
                store.put("gmails", [kept] if kept else [])
                store.run("DELETE FROM state WHERE key='gmail'")
                if kept:
                    for r in store.all("SELECT company_key FROM charges WHERE source='gmail' UNION SELECT company_key FROM spotted"):
                        owner_key(store, r["company_key"], kept["email"], store.clock().date())

        if any(not locked(k["refresh"]) for k in self._kept):       # saved before they were locked
            self.store.put("gmails", [{**k, "refresh": self.vault.close(k["email"], self.vault.open(k["email"], k["refresh"]))} for k in self._kept])
            self.store.scrub()

    @property
    def _kept(self):
        """As they are in the database: the address, and Google's key in its lock."""
        return self.store.get("gmails") or []

    @property
    def saved(self):
        """With the keys opened. One that doesn't open is left out, so that Gmail has to be connected again."""
        opened = [{**k, "refresh": self.vault.open(k["email"], k["refresh"])} for k in self._kept]
        return [k for k in opened if k["refresh"]]

    @property
    def addresses(self):
        return [k["email"] for k in self._kept]

    @property
    def address(self):
        """The main Gmail address, or "" if none is connected."""
        return next(iter(self.addresses), "")

    @property
    def boxes(self):
        with self.lock:
            return [self.open.setdefault(a, Gmail(self, a)) for a in self.addresses]

    def connect(self, email, refresh):
        with self.lock:
            new = {"email": email, "refresh": self.vault.close(email, refresh)}
            old = self._kept
            self.store.put("gmails", [new if k["email"] == email else k for k in old] if email in self.addresses else [*old, new])
            self.open.pop(email, None)
        self.store.log("Gmail connected", "ok", email)

    def lost(self, email):
        """Google no longer accepts this one."""
        with self.lock:
            self.store.put("gmails", [k for k in self._kept if k["email"] != email])
            self.open.pop(email, None)

    def disconnect(self, email=None, tell_google=True):
        """One of them, or all."""
        keys = {k["email"]: k["refresh"] for k in self.saved}
        for kept in [k for k in self._kept if email in (None, k["email"])]:
            self.lost(kept["email"])
            if tell_google and kept["email"] in keys:
                self.google.revoke(keys[kept["email"]])
            self.store.log("Gmail disconnected", "ok", kept["email"])

    def send(self, payload):
        """Only ever from the address that was approved."""
        box = next((b for b in self.boxes if b.address == payload["from"]), None)
        if not box:
            raise ServiceError("That Gmail account is no longer connected")
        return box.send(payload)

    def remind(self, subject, body):
        """A note from the main Gmail to itself. It can't go to anyone else: there is no address to give."""
        box = next(iter(self.boxes), None)
        if box:
            box.send({"name": "Tollbane", "from": box.address, "to": box.address, "subject": subject, "body": body})


class Gmail:
    """One Gmail account."""

    def __init__(self, home, address):
        self.home, self.google, self.cfg, self.store, self.address = home, home.google, home.cfg, home.store, address
        self.lock, self.access, self.until, self.looked, self.pause = threading.Lock(), "", 0, 0, 0

    def _headers(self):
        with self.lock:
            if time.time() >= self.until:
                kept = next((k for k in self.home.saved if k["email"] == self.address), None)
                if not kept:
                    raise ServiceError("Gmail isn't connected")
                try:
                    got = self.google.token(grant_type="refresh_token", refresh_token=kept["refresh"])
                except ServiceError as err:
                    if err.code == 400:                   # permission taken back, or it ran out
                        self.home.lost(self.address)
                        self.store.log("Gmail disconnected", "error", f"Google no longer accepts the permission for {self.address}.")
                        raise ServiceError(f"Google says {self.address} needs to be connected again") from None
                    raise ServiceError(str(err)) from None    # nothing has been sent yet, so it's safe to try again
                self.access, self.until = got["access_token"], time.time() + min(int(got.get("expires_in", 3600)), 3600) - 300
            return {"Authorization": f"Bearer {self.access}"}

    def _call(self, method, path, body=None):
        """Gmail refusing our pass means nothing was done, so we get a new one and ask once more."""
        url = f"{self.cfg.gmail_url}/gmail/v1/users/me/{path}"
        try:
            return call("Gmail", method, url, body, self._headers())
        except ServiceError as err:
            if err.code != 401:
                raise
        with self.lock:
            self.until = 0
        return call("Gmail", method, url, body, self._headers())

    def _get(self, path, **query):
        return self._call("GET", f"{path}?{urlencode(query, doseq=True)}")

    def _patiently(self, ask):
        """For the scan, which has time: waits when Google says it is going too fast."""
        for wait in WAITS:
            try:
                return ask()
            except ServiceError as err:
                if not err.slow:
                    raise
                self.pause = max(self.pause, time.time() + wait)      # nobody starts another email until then
                time.sleep(wait)
        try:
            return ask()
        except ServiceError as err:
            raise ServiceError("Gmail asked Tollbane to slow down. Please try again in a few minutes", code=err.code, slow=True) if err.slow else err from None

    # reading ------------------------------------------------------------------

    def search(self, query, limit, patient=False):
        """Message ids, newest first."""
        ids, page = [], ""
        while len(ids) < limit:
            ask = partial(self._get, "messages", q=query, maxResults=min(100, limit - len(ids)), **({"pageToken": page} if page else {}))
            got = self._patiently(ask) if patient else ask()
            ids += [m["id"] for m in got.get("messages", [])]
            page = got.get("nextPageToken")
            if not page:
                break
        return ids[:limit]

    def read(self, message_id):
        m = self._get(f"messages/{quote(message_id, safe='')}", format="full")
        head = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        checks = next((h["value"] for h in m.get("payload", {}).get("headers", []) if h["name"].lower() == "authentication-results"), "")     # the first is Gmail's own
        return {"id": m["id"], "box": self.address, "domain": verified(head.get("from", ""), checks), "links": _links(m.get("payload", {})), "thread": m.get("threadId", ""), "from": head.get("from", ""), "subject": head.get("subject", ""),
                "at": int(m.get("internalDate", 0)) // 1000, "text": _words(m.get("payload", {}))}

    def read_many(self, ids, done=lambda: None):
        """Yields the messages it could read, a few at a time."""
        gate = threading.Lock()

        def one(i):
            with gate:
                time.sleep(max(PACE, self.pause - time.time()))
            try:
                return self._patiently(partial(self.read, i))
            except ServiceError as err:
                return err
        with ThreadPoolExecutor(6) as pool:
            for got in pool.map(one, ids):
                done()
                yield got

    def replies(self, tags, threads):
        """Messages about our requests, from anyone but the person. At most once a minute: None means it is too soon to ask again."""
        if time.time() < self.looked:
            return None
        self.looked = time.time() + 60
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
        message, more = _message(payload), {}
        if payload.get("answers"):                        # an answer belongs in the same conversation
            try:
                theirs = self._get(f"messages/{quote(payload['answers'], safe='')}", format="metadata", metadataHeaders="Message-ID")
                known = next((" ".join(h["value"].split()) for h in theirs["payload"]["headers"] if h["name"].lower() == "message-id"), "")
                if known:
                    message["In-Reply-To"] = message["References"] = known
                    more = {"threadId": theirs["threadId"]}
            except (ServiceError, KeyError, ValueError):
                pass                                      # it still arrives, as a new email
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        got = self._call("POST", "messages/send", {"raw": raw, **more})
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


def _bodies(part):
    """The plain text and the web page of a message."""
    found = {"text/plain": "", "text/html": ""}

    def walk(p):
        data = (p.get("body") or {}).get("data")
        kind = p.get("mimeType", "")
        if data and kind in found and not p.get("filename"):
            found[kind] += base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace") + "\n"
        for child in p.get("parts") or []:
            walk(child)
    walk(part)
    return found["text/plain"].strip(), found["text/html"]


def _links(part):
    """(words, address) of the links in a message."""
    text, page = _bodies(part)
    links = [(" ".join(plain(words).split()), unescape(url).strip()) for url, words in re.findall(r"""(?is)<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", page)]
    links += [(before.strip(" :-<([\"'"), url.rstrip(".,;")) for before, url in re.findall(r"""([^\n]{0,80}?)\s*(https://[^\s"'<>()\[\]]+)""", text)]
    return [(words[:80], url) for words, url in links if words and url.startswith("https://")][:300]


def _words(part):
    """The words of a message. Plain text if there is some, otherwise the words on the page."""
    text, page = _bodies(part)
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
