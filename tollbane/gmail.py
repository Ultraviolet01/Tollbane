"""Sends an approved email from the person's own Gmail.

The only Gmail permission asked for is "send". Tollbane can't read, change or delete anyone's mail.
"""
import base64
import hashlib
import json
import secrets
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import urlencode

from .db import iso
from .services import ServiceError, call

SEND = "https://www.googleapis.com/auth/gmail.send"
MINUTES = 15


class Gmail:
    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store

    @property
    def address(self):
        """The connected Gmail address, or "" if there is none."""
        return (self.store.get("gmail") or {}).get("email", "")

    # connecting ---------------------------------------------------------------

    @property
    def _back(self):
        return self.cfg.site_url.rstrip("/") + "/gmail/back"

    def begin(self, back_to=""):
        """Returns Google's address for giving permission."""
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        self.store.put("gmail_start", {"state": state, "verifier": verifier, "next": back_to, "until": iso(self.store.clock() + timedelta(minutes=MINUTES))})
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return self.cfg.google_auth_url + "?" + urlencode({
            "client_id": self.cfg.google_client_id, "redirect_uri": self._back, "response_type": "code", "scope": f"openid email {SEND}",
            "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})

    def finish(self, state, code):
        """Returns (connected, where to go next). The state proves this person started it, in this account."""
        start = self.store.get("gmail_start") or {}
        self.store.put("gmail_start", {})                 # works once
        if not code or not start or not secrets.compare_digest(start["state"].encode(), state.encode()) or start["until"] <= self.store.now():
            return False, start.get("next", "")
        got = self._token(grant_type="authorization_code", code=code, redirect_uri=self._back, code_verifier=start["verifier"])
        email = _email(got.get("id_token", ""))
        if SEND not in got.get("scope", "").split() or not got.get("refresh_token") or not email:
            self._revoke(got.get("refresh_token") or got.get("access_token"))   # they left the box unticked
            return False, start["next"]
        self.store.put("gmail", {"email": email, "refresh": got["refresh_token"]})
        self.store.log("Gmail connected", "ok", f"{email}, send only")
        return True, start["next"]

    def disconnect(self):
        kept = self.store.get("gmail") or {}
        self.store.put("gmail", {})
        if kept:
            self._revoke(kept["refresh"])
            self.store.log("Gmail disconnected", "ok", kept["email"])

    def _revoke(self, token):
        if token:
            try:
                self._post(self.cfg.google_revoke_url, {"token": token}, raw=True)
            except ServiceError:
                pass                                      # already forgotten on our side

    # sending ------------------------------------------------------------------

    def send(self, payload):
        """Returns Gmail's id for the message."""
        kept = self.store.get("gmail") or {}
        if not kept or kept["email"] != payload["from"]:
            raise ServiceError("That Gmail account is no longer connected")
        message = _message(payload)
        try:
            access = self._token(grant_type="refresh_token", refresh_token=kept["refresh"])["access_token"]
        except ServiceError as err:
            if err.code == 400:                           # permission taken back, or it ran out
                self.store.put("gmail", {})
                self.store.log("Gmail disconnected", "error", "Google no longer accepts the permission.")
                raise ServiceError("Google says Gmail needs to be connected again") from None
            raise ServiceError(str(err)) from None        # nothing has left yet, so it's safe to try again
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        return call("Gmail", "POST", f"{self.cfg.gmail_url}/gmail/v1/users/me/messages/send", {"raw": raw}, {"Authorization": f"Bearer {access}"}).get("id", "")

    def _token(self, **fields):
        secret = {"client_secret": self.cfg.google_client_secret} if self.cfg.google_client_secret else {}   # else the connector adds it
        return self._post(self.cfg.google_token_url, {"client_id": self.cfg.google_client_id, **secret, **fields})

    def _post(self, url, fields, raw=False):
        return call("Google", "POST", url, data=urlencode(fields).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"}, raw=raw)


def _message(payload):
    m = EmailMessage()
    try:
        m["From"] = formataddr((payload["name"], payload["from"]))
        m["To"] = payload["to"]
        if payload.get("cc"):
            m["Cc"] = payload["cc"]
            m["Reply-To"] = f"{payload['from']}, {payload['cc']}"
        m["Subject"] = " ".join(payload["subject"].split())
    except ValueError:                                    # a line break where it can't be
        raise ServiceError("The name or address on this email isn't valid") from None
    m.set_content(payload["body"])
    return m


def _email(id_token):
    """The address in Google's answer. It came straight from Google over HTTPS, so its signature needs no check."""
    try:
        body = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return claims["email"].lower() if claims.get("email_verified") in (True, "true") else ""
    except (IndexError, KeyError, ValueError, AttributeError):
        return ""
