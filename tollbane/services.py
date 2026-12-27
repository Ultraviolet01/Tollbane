"""Everything outside Tollbane. On a Sprite these URLs are connector addresses, so no key is held here."""
import http.client
import json
import mimetypes
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import quote, urlencode


class ServiceError(Exception):
    """sent_maybe is True when the request may have gone through, so it must not be repeated blindly.
    slow is True when they only asked us to slow down."""

    def __init__(self, message, sent_maybe=False, code=0, slow=False, body=b""):
        super().__init__(message)
        self.sent_maybe, self.code, self.slow, self.body = sent_maybe, code, slow, body


def call(service, method, url, body=None, headers=None, data=None, timeout=30, raw=False):
    headers = {"User-Agent": "Tollbane/1.0", **(headers or {})}      # some services refuse Python's own name
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = r.read()
    except urllib.error.HTTPError as e:
        try:
            said = e.read(20_000)
        except (OSError, http.client.HTTPException):
            said = b""
        slow = e.code == 429 or e.code == 403 and bool(re.search(rb"rate_?limit", said, re.I))    # Google says it with 403
        # Never put the URL in the message: a direct Telegram URL contains its token.
        raise ServiceError(f"{service} answered with error {e.code}", sent_maybe=e.code >= 500, code=e.code, slow=slow, body=said) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        refused = isinstance(getattr(e, "reason", None), ConnectionRefusedError)
        raise ServiceError(f"{service} did not answer", sent_maybe=not refused) from None
    if raw:
        return out
    try:
        return json.loads(out or b"{}")
    except ValueError:
        raise ServiceError(f"{service} sent an answer I can't read", sent_maybe=True) from None


def multipart(fields, name, filename, content):
    boundary = secrets.token_hex(16)
    kind = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                 f"Content-Type: {kind}\r\n\r\n".encode() + content + f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


class Telegram:
    def __init__(self, url, file_url=""):
        self.url = url.rstrip("/")
        self.file_url = (file_url or self.url.replace("/bot", "/file/bot", 1)).rstrip("/")

    def api(self, method, timeout=30, **params):
        for wait in (2, 5, 0):                            # Telegram asks us to slow down after many messages
            try:
                out = call("Telegram", "POST", f"{self.url}/{method}", params, timeout=timeout)
                break
            except ServiceError as err:
                if err.code != 429 or not wait:
                    raise
                time.sleep(wait)
        if not out.get("ok"):
            raise ServiceError("Telegram refused the request")
        return out["result"]

    def send(self, chat, text, buttons=None):
        extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
        return self.api("sendMessage", chat_id=chat, text=text, parse_mode="HTML",
                        link_preview_options={"is_disabled": True}, **extra)["message_id"]

    def edit(self, chat, message_id, text, buttons=None):
        self.api("editMessageText", chat_id=chat, message_id=message_id, text=text, parse_mode="HTML",
                 reply_markup={"inline_keyboard": buttons or []})

    def answer(self, callback_id, text=""):
        self.api("answerCallbackQuery", callback_query_id=callback_id, text=text[:200])

    def delete(self, chat, message_id):
        self.api("deleteMessage", chat_id=chat, message_id=message_id)

    def document(self, chat, filename, content, caption=""):
        data, headers = multipart({"chat_id": chat, "caption": caption, "parse_mode": "HTML"},
                                  "document", filename, content)
        call("Telegram", "POST", f"{self.url}/sendDocument", data=data, headers=headers, timeout=60)

    def download(self, file_id):
        path = self.api("getFile", file_id=file_id)["file_path"]
        return call("Telegram", "GET", f"{self.file_url}/{quote(path)}", raw=True, timeout=60)


class AgentMail:
    def __init__(self, url, inbox):
        self.base = f"{url.rstrip('/')}/v0/inboxes/{quote(inbox, safe='')}"
        self.inbox = inbox

    def send(self, to, subject, text, cc=""):
        body = {"to": [to], "subject": subject, "text": text, **({"cc": [cc]} if cc else {})}
        out = call("AgentMail", "POST", f"{self.base}/messages/send", body)
        return out.get("message_id", ""), out.get("thread_id", "")

    def inbound(self):
        """Newest messages that other people sent to us. AgentMail leaves out spam and forged senders unless asked."""
        listed = call("AgentMail", "GET", f"{self.base}/messages?{urlencode({'limit': 100})}").get("messages", [])
        return [{"id": m["message_id"], "thread": m.get("thread_id", ""), "from": _address(m.get("from", "")),
                 "subject": m.get("subject") or ""} for m in listed if self.inbox.lower() not in str(m.get("from", "")).lower()]

    def text(self, message_id):
        m = call("AgentMail", "GET", f"{self.base}/messages/{quote(message_id, safe='')}")
        return m.get("text") or m.get("extracted_text") or plain(m.get("html") or "")

    def watch(self, address):
        """Asks AgentMail to call this address when a message arrives."""
        root, _, inbox = self.base.partition("/v0/inboxes/")
        call("AgentMail", "POST", f"{root}/v0/webhooks", {"url": address, "event_types": ["message.received"], "inbox_ids": [self.inbox]})


class Mailroom(AgentMail):
    """One inbox shared by everybody. Looks at most every 15 seconds, however many people are waiting."""

    EVERY = 15

    def __init__(self, url, inbox):
        super().__init__(url, inbox)
        self.lock, self.next, self.last = threading.Lock(), 0, []

    def refresh(self):
        self.next = 0

    def inbound(self):
        with self.lock:
            if time.monotonic() >= self.next:
                self.next = time.monotonic() + self.EVERY
                try:
                    self.last = super().inbound()
                except ServiceError as err:
                    self.last = err
            if isinstance(self.last, ServiceError):
                raise ServiceError(str(self.last))
            return self.last


def plain(page):
    """The words of an email that only came as a web page."""
    page = re.sub(r"(?is)<(style|script|head)\b.*?</\1>|<!--.*?-->", " ", page)
    page = re.sub(r"(?i)<(?:br|/p|/div|/tr|/li|/h\d)\b[^>]*>", "\n", page)
    lines = (" ".join(unescape(ln).split()) for ln in re.sub(r"<[^>]+>", " ", page).splitlines())
    return "\n".join(ln for ln in lines if ln)


def _address(sender):
    return sender[0] if isinstance(sender, list) and sender else str(sender)


class PracticeMail:
    """A made-up company. Its first reply is vague on purpose; only a follow-up gets a real confirmation."""

    def __init__(self, store):
        self.store = store

    def send(self, to, subject, text, cc=""):
        thread = "practice-" + secrets.token_hex(4)
        if "written confirmation" in subject.lower() or subject.startswith("Re:"):
            reply = ("Hello,\n\nYour membership has been cancelled and you will not be charged again.\n"
                     "Reference number: FG-48213.\n\nMember Support (practice company)")
        else:
            reply = "Hi there! Thanks for reaching out. You're all set!\n\nMember Support (practice company)"
        self.store.run("INSERT INTO practice_mail(thread_id,sender,subject,text,at) VALUES(?,?,?,?,?)",
                       thread, to, "Re: " + subject, reply, self.store.now())
        return "sent-" + thread, thread

    def inbound(self):
        return [{"id": f"practice-{m['id']}", "thread": m["thread_id"], "from": m["sender"], "subject": m["subject"]}
                for m in self.store.all("SELECT * FROM practice_mail ORDER BY id DESC LIMIT 50")]

    def text(self, message_id):
        return self.store.one("SELECT text FROM practice_mail WHERE id=?", int(message_id.rsplit("-", 1)[1]))["text"]


CALL_RULES = """You are an automated AI assistant phoning {company} for a customer, {name}.
Your only job is to cancel their subscription.
- Start by saying you are an AI assistant calling for {name}, and that this call is recorded.
  If they object to the recording or to speaking with an AI, thank them and end the call.
- Ask them to cancel the subscription. Account email: {email}.{account}
- You cannot accept anything else. If they offer a pause, discount, free months, a different plan, or mention any fee,
  say: "I can't accept that. I'll check with the customer." Then ask once more for the cancellation, and if they
  still won't cancel, end the call.
- If they ask for a password, security code, card number, date of birth or the account holder in person, say you
  don't have it and will ask the customer, then end the call. Never guess an answer.
- When they agree, ask them to say clearly that it is cancelled, and to give a reference number. Repeat the number back.
- Do not say it is cancelled yourself unless they said it first."""


class Vapi:
    NOBODY = ("no-answer", "did-not-answer", "busy", "voicemail", "failed-to-connect")

    def __init__(self, url, phone_id, seconds, model="claude-haiku-5-5"):
        self.url, self.phone_id, self.seconds, self.model = url.rstrip("/"), phone_id, seconds, model

    def start(self, number, payload):
        account = f" Account number: {payload['account']}." if payload.get("account") else ""
        prompt = CALL_RULES.format(company=payload["company"], name=payload["name"], email=payload["email"], account=account)
        out = call("Vapi", "POST", f"{self.url}/call", {
            "phoneNumberId": self.phone_id, "customer": {"number": number},
            "assistant": {
                "firstMessage": f"Hello, I'm an AI assistant calling for {payload['name']}. This call is recorded. "
                                "I'd like to cancel their subscription, please.",
                "model": {"provider": "anthropic", "model": self.model,
                          "messages": [{"role": "system", "content": prompt}], "tools": [{"type": "dtmf"}, {"type": "endCall"}]},
                "maxDurationSeconds": self.seconds, "artifactPlan": {"recordingEnabled": True}}})
        return out["id"]

    def status(self, call_id):
        c = call("Vapi", "GET", f"{self.url}/call/{quote(call_id, safe='')}")
        artifact, reason = c.get("artifact") or {}, c.get("endedReason") or ""
        reached = not any(w in reason for w in self.NOBODY)
        late = datetime.now(timezone.utc) - timedelta(seconds=90)      # the words and the recording can take a moment
        early = reached and bool(c.get("endedAt")) and c["endedAt"] > late.isoformat() and not (artifact.get("transcript") and artifact.get("presignedMonoUrl"))
        return {"ended": c.get("status") == "ended" and not early, "reason": reason,
                "whole": artifact.get("presignedMonoUrl") or "",         # both voices, to keep
                "reached": reached,
                "transcript": artifact.get("transcript") or "", # Only the company's side if we can get it, so our own voice can never count as their answer.
                "recording": next((artifact[k] for k in ("presignedCustomerUrl", "presignedMonoUrl", "recordingUrl") if artifact.get(k)), ""),
                "control": (c.get("monitor") or {}).get("controlUrl") or ""}

    def sound(self, url):
        """The recording itself. The link stops working after a while."""
        return call("Vapi", "GET", url, raw=True, timeout=60)

    def stop(self, call_id):
        control = self.status(call_id)["control"]
        if not control:
            raise ServiceError("Vapi gave no way to end this call")
        call("Vapi", "POST", control, {"type": "end-call"}, raw=True)


class PracticeCall:
    WORDS = ("AI: Hello, I'm an AI assistant calling for a member. This call is recorded. I'd like to cancel, please.\n"
             "User: Sure, one moment.\nUser: Okay, that membership has been cancelled. You're all set!\n"
             "AI: Could you give me a reference number?\nUser: We don't do those by phone. Bye now!")

    def start(self, number, payload):
        return "practice-" + secrets.token_hex(4)

    def status(self, call_id):
        return {"ended": True, "reason": "customer-ended-call", "reached": True, "transcript": self.WORDS,
                "recording": "practice", "control": ""}

    def stop(self, call_id):
        pass


class Deepgram:
    def __init__(self, url):
        self.url = url.rstrip("/")

    def transcribe(self, recording_url):
        return self._words(call("Deepgram", "POST", f"{self.url}/v1/listen?model=nova-3&smart_format=true",
                                {"url": recording_url}, timeout=120))

    def hear(self, audio, kind="audio/ogg", names=()):
        """A voice note. The names help it with companies it would mishear. Deepgram is asked not to learn from it."""
        ask = [("model", "nova-3"), ("smart_format", "true"), ("mip_opt_out", "true"), *(("keyterm", n[:40]) for n in list(names)[:40])]
        return self._words(call("Deepgram", "POST", f"{self.url}/v1/listen?{urlencode(ask)}", data=audio, headers={"Content-Type": kind}, timeout=40)).strip()

    @staticmethod
    def _words(out):
        try:
            return out["results"]["channels"][0]["alternatives"][0]["transcript"]
        except (KeyError, IndexError):
            raise ServiceError("Deepgram returned no transcript") from None


class PracticeTranscriber:
    def transcribe(self, recording_url):
        return " ".join(ln.split(": ", 1)[1] for ln in PracticeCall.WORDS.splitlines())


class Box:
    """Files in the owner's Box. Through Fly.io it can add, replace and read them, but never delete or share."""

    def __init__(self, url):
        self.url, self.known, self.lock = url.rstrip("/"), {(): "0"}, threading.Lock()

    def folder(self, path):
        """The id of a folder such as ("Tollbane", "Companies"), made if it isn't there."""
        path = tuple(_clean(p) for p in path)
        with self.lock:
            for n in range(1, len(path) + 1):
                if path[:n] not in self.known:
                    try:
                        self.known[path[:n]] = call("Box", "POST", f"{self.url}/2.0/folders", {"name": path[n - 1], "parent": {"id": self.known[path[:n - 1]]}})["id"]
                    except ServiceError as err:
                        self.known[path[:n]] = _taken(err)
            return self.known[path]

    def put(self, path, name, content):
        """Adds a file, or replaces the one with that name. Returns its id."""
        name = _clean(name)
        try:
            return self._send("files/content", {"name": name, "parent": {"id": self.folder(path)}}, name, content)
        except ServiceError as err:
            return self._send(f"files/{_taken(err)}/content", {"name": name}, name, content)

    def _send(self, where, about, name, content):
        data, headers = multipart({"attributes": json.dumps(about)}, "file", name, content)
        return call("Box", "POST", f"{self.url}/upload/{where}", data=data, headers=headers, timeout=90)["entries"][0]["id"]

    def items(self, path):
        out, folder = [], self.folder(path)
        while True:
            got = call("Box", "GET", f"{self.url}/2.0/folders/{folder}/items?limit=1000&offset={len(out)}&fields=name,type")["entries"]
            out += got
            if len(got) < 1000:
                return [i for i in out if i["type"] == "file"]

    def get(self, file_id):
        return call("Box", "GET", f"{self.url}/2.0/files/{quote(file_id, safe='')}/content", raw=True, timeout=90)


def _clean(name):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name).strip(" .")[:100] or "Unnamed"


def _taken(err):
    """Box says which file or folder already has that name."""
    try:
        there = json.loads(err.body)["context_info"]["conflicts"] if err.code == 409 else None
        return (there[0] if isinstance(there, list) else there)["id"]
    except (ValueError, KeyError, TypeError, IndexError):
        raise err from None


class Services:
    """Picks real or practice versions once, in one place."""

    def __init__(self, cfg, store, ai=None):
        self.ai = ai
        self.gmail = None                                 # reading works in practice mode too; sending is refused by the lock
        if cfg.google_client_id and cfg.site_url:
            from .gmail import Mailboxes
            self.gmail = Mailboxes(cfg, store)
        self.listen = Deepgram(cfg.deepgram_url) if cfg.deepgram_url else None      # voice notes
        self.box = Box(cfg.box_url) if cfg.box_url else None
        if cfg.practice:
            self.mail, self.phone, self.ears = PracticeMail(store), PracticeCall(), PracticeTranscriber()
        else:
            self.mail = AgentMail(cfg.agentmail_url, cfg.agentmail_inbox) if cfg.agentmail_url and cfg.agentmail_inbox else None
            self.phone = Vapi(cfg.vapi_url, cfg.vapi_phone_id, cfg.max_call_seconds, cfg.claude_model) if cfg.vapi_url and cfg.vapi_phone_id else None
            self.ears = Deepgram(cfg.deepgram_url) if cfg.deepgram_url else None
