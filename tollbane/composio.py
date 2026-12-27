"""Gmail through Composio, whose Google app is already approved, so anybody can connect.

Composio keeps the Gmail permission and makes the calls for us. It grants full Gmail access and can't be
asked for less, so ALLOWED below is what stops Tollbane from ever doing more than it says.
"""
import json
import re
import secrets
from urllib.parse import quote

from .services import ServiceError, call

# Look, read, and send. Nothing that changes or deletes.
ALLOWED = {"GET": re.compile(r"(?:profile|messages|messages/[\w-]+|threads/[\w-]+)\Z"), "POST": re.compile(r"messages/send\Z")}


class Composio:
    name = "composio"

    def __init__(self, cfg):
        self.cfg = cfg

    @property
    def ready(self):
        return bool(self.cfg.composio_key and self.cfg.composio_config and self.cfg.site_url)

    def _ask(self, method, path, body=None):
        return call("Composio", method, f"{self.cfg.composio_url}/{path}", body, {"x-api-key": self.cfg.composio_key})

    def make_config(self):
        """Once, when the owner saves the key. The scopes stay as Composio had them approved: asking for others makes Google refuse."""
        return self._ask("POST", "auth_configs", {"toolkit": {"slug": "gmail"}, "auth_config": {"type": "use_composio_managed_auth", "name": "Tollbane"}})["auth_config"]["id"]

    # connecting ---------------------------------------------------------------

    def begin(self, accounts, person_id, next_url, prompt=""):
        """Returns (state for the browser's cookie, address to send them to)."""
        user = "tb-" + secrets.token_hex(12)
        got = self._ask("POST", "connected_accounts/link", {"auth_config_id": self.cfg.composio_config, "user_id": user, "callback_url": self.cfg.site_url.rstrip("/") + "/gmail/back"})
        address = got["redirect_url"]
        if not address.startswith("https://"):
            raise ServiceError("Composio sent an address I don't trust")
        state, _ = accounts.start_google(person_id, next_url, json.dumps({"account": got["connected_account_id"], "user": user}))
        return state, address

    def returned(self, state, query):
        """The cookie says which attempt this was. finish() lets Composio check that the visit belongs to it."""
        return bool(state)

    def finish(self, start, query):
        """Who connected, or None. Without session_uri a link sent to somebody else could connect their Gmail to the sender's account."""
        if not query.get("session_uri"):
            print("Composio sent no session_uri. Set the OAuth callback verifier address in its project settings.")
            return None
        made = json.loads(start["verifier"])
        done = self._ask("POST", "connected_accounts/complete_auth", {"session_uri": query["session_uri"], "user_id": made["user"]})
        if done["connected_account_id"] != made["account"] or done["toolkit_slug"].lower() != "gmail":
            return None
        email = str(self.gmail(made, "GET", "profile").get("emailAddress", "")).lower()
        return {"id": "gmail:" + email if email else "", "email": email, "name": email.split("@")[0], "allowed": True, "keep": made}

    def drop(self, kept, for_good=True):
        """Forgets a connection. Revoking ends Google's permission too, so not when the same Gmail was just connected again."""
        for method, path in ((("POST", "/revoke"),) if for_good else ()) + (("DELETE", ""),):
            try:
                self._ask(method, f"connected_accounts/{quote(kept['account'], safe='')}{path}")
            except ServiceError as err:
                print(f"Composio did not forget a connection: {err}")

    # using it -----------------------------------------------------------------

    def gmail(self, kept, method, path, query=(), body=None):
        if not ALLOWED.get(method, re.compile(r"(?!)")).match(path):
            raise ServiceError("Tollbane is not allowed to do that in Gmail")
        request = {"connected_account_id": kept["account"], "user_id": kept["user"], "endpoint": f"{self.cfg.gmail_url}/gmail/v1/users/me/{path}", "method": method,
                   "parameters": [{"name": k, "type": "query", "value": str(v)} for k, v in query]}
        if body is not None:
            request["body"] = body
        got = self._ask("POST", "tools/execute/proxy", request)
        status = int(got.get("status") or 0)
        if not 200 <= status < 300:
            raise ServiceError(f"Gmail answered with error {status}", sent_maybe=status >= 500 or not status, code=status)
        out = got.get("data")
        if isinstance(out, str):
            try:
                out = json.loads(out)
            except ValueError:
                out = None
        if not isinstance(out, dict):
            raise ServiceError("Gmail sent an answer I can't read", sent_maybe=True)
        return out

    def alive(self, kept):
        """False only when Composio says for certain that this connection has ended."""
        try:
            return self._ask("GET", f"connected_accounts/{quote(kept['account'], safe='')}").get("status") not in ("EXPIRED", "REVOKED", "FAILED", "INACTIVE")
        except ServiceError as err:
            return err.code != 404
