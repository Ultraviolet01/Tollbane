"""The other AIs, and taking turns: when one is out of credit, too busy or down, the next one does the work.

People's emails only go to a service that doesn't learn from them. Gemini's free plan does, so Tollbane asks Google which plan
the key is on, and until the answer is "paid" Gemini only gets to look up companies' public contact pages.
"""
import ipaddress
import json
import re
import secrets
import socket
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

from .ai import CONTACT, FIND, AIError, Asker, Claude, asked, checked_contact, site_name, site_names
from .reader import hide, mask
from .services import ServiceError, call, plain


SUGGEST = ("How do customers of this subscription company cancel, or reach customer support? Suggest the pages on the company's own website that show it, "
           "and the email and phone if you know them. Every page is opened and checked afterwards, so give your best suggestion. "
           "Leave out sales, press, privacy and jobs. Leave a field empty if you have no idea.")


class Gemini(Asker):
    name, asks_plan = "Gemini", "gemini-3.1-pro-preview"        # a model with no free plan: only a paid key gets an answer

    def __init__(self, url, model):
        self.url, self.model, self.paid, self.checked = url.rstrip("/"), model, False, 0

    @property
    def private(self):
        """May it see people's emails? Asked of Google itself, once an hour."""
        if time.time() >= self.checked:
            self.checked = time.time() + 3600
            try:
                self._post(self.asks_plan, {"contents": [{"role": "user", "parts": [{"text": "Say ok"}]}], "generationConfig": {"maxOutputTokens": 50}}, 20)
                self.paid = True
            except AIError:
                self.paid = False                         # any doubt means no
        return self.paid

    def _post(self, model, body, timeout):
        try:
            return call("Gemini", "POST", f"{self.url}/v1beta/models/{model}:generateContent", body, timeout=timeout)
        except ServiceError as err:
            if b"free_tier" in err.body:
                self.paid = False                         # billing was switched off again
            raise _trouble(err) from None

    def _ask(self, system, text, schema, effort, tools=None, timeout=60):
        out = self._post(self.model, {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": text}]}],
                                      "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema}, **({"tools": tools} if tools else {})}, timeout)
        try:
            said = out["candidates"][0]
            if said.get("finishReason") not in (None, "STOP"):
                raise AIError(str(said["finishReason"]))
            return _fits(json.loads("".join(p.get("text", "") for p in said["content"]["parts"] if not p.get("thought"))), schema)
        except (KeyError, IndexError, ValueError, TypeError):
            raise AIError("unreadable answer") from None

    def find_contact(self, company):
        """With a web search if the plan has one."""
        try:
            return suggest(self, company, [{"google_search": {}}], 40)
        except AIError:
            return suggest(self, company)


def suggest(ai, company, *more):
    """The AI suggests pages. We open them ourselves, and keep only what is really there."""
    schema = {**CONTACT, "required": [*CONTACT["required"], "page"], "properties": {**CONTACT["properties"], "page": {"type": "string", "description": "The https page on the company's own site that shows the contact"}}}
    found = ai._ask(FIND if more else SUGGEST, f"Company, as named on a bank statement: {company}", schema, "low", *more)
    opened = []
    for url in dict.fromkeys(u for u in (found["page"], found["cancel_page"]) if u):
        page = read_page(url, site_names(company))
        if page:
            opened.append({"type": "web_fetch_tool_result", "content": {"type": "web_fetch_result", "url": page[0], "content": {"source": {"type": "text", "data": page[1]}}}})
    return checked_contact(company, found, opened)


class Chat(Asker):
    """An AI that speaks the way OpenAI's does. Neither of these learns from what it's sent."""
    private, path, most, at_once, waits = True, "/v1/chat/completions", 10_000, 1, (15, 30, 0)      # most: letters in one piece

    def __init__(self, url, model):
        self.url, self.model = url.rstrip("/"), model

    def _body(self, system, schema, effort):
        raise NotImplementedError

    def _ask(self, system, text, schema, effort, waits=(0,)):
        if len(text) > self.most * 2:
            raise AIError(f"too long for {self.name}")
        system, more = self._body(system, schema, effort)
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}], **more}
        for wait in waits:                                # the limits count by the minute
            try:
                out = call(self.name, "POST", self.url + self.path, body, timeout=90 if waits[0] else 40)
                break
            except ServiceError as err:
                trouble = _trouble(err)
                if not wait or err.code not in (429, 502, 503) or "paused" in str(trouble):
                    raise trouble from None
                time.sleep(wait)
        try:
            if out["choices"][0].get("finish_reason") not in (None, "stop"):
                raise AIError("unreadable answer")
            return _fits(json.loads(out["choices"][0]["message"]["content"]), schema)
        except (KeyError, IndexError, ValueError, TypeError):
            raise AIError("unreadable answer") from None

    def read_receipts(self, emails):
        """Nobody waits for this one, so it can be done in pieces and slow down when asked."""
        pieces, size = [], self.most
        for i, m in enumerate(emails):
            n = sum(len(m[k]) for k in ("from", "subject", "text")) + 80
            if size + n > self.most:
                pieces.append((i, []))
                size = 0
            pieces[-1][1].append(m)
            size += n
        with ThreadPoolExecutor(self.at_once) as pool:
            answers = list(pool.map(lambda p: Patient(self).read_receipts(p[1]), pieces))
        return [{**r, "email": r["email"] + first} for (first, piece), found in zip(pieces, answers) for r in found if 1 <= r["email"] <= len(piece)]

    def find_contact(self, company):
        return suggest(self, company)


class Patient(Asker):
    def __init__(self, ai):
        self.ai = ai

    def _ask(self, *what):
        return self.ai._ask(*what, waits=self.ai.waits)


class Okey(Chat):
    """OkeyMeta's Julian. It doesn't hold itself to a schema, so the schema goes in the request and the answer is checked.
    Its server gives up on long requests, so it gets short ones, a few at a time.
    It can bring up earlier requests from the same user, so to it every request comes from somebody new."""
    name, at_once = "OkeyMeta", 3

    def _body(self, system, schema, effort):
        return (f"{system}\n\nAnswer with one JSON object that follows this JSON schema exactly, with every required field and nothing else:\n{json.dumps(schema)}",
                {"response_format": {"type": "json_object"}, "user": secrets.token_hex(16)})


class Groq(Chat):
    """The free plan takes small pieces: 8,000 tokens a minute, and a limit for the day."""
    name, path, most, waits = "Groq", "/openai/v1/chat/completions", 13_000, (20, 45, 0)

    def _body(self, system, schema, effort):
        return system, {"reasoning_effort": effort, "max_completion_tokens": 3000,
                        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}}


KINDS = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}


def _fits(said, schema):
    """The answer, if it has the shape we asked for."""
    kind = schema["type"]
    if not isinstance(said, KINDS[kind]) or kind == "integer" and isinstance(said, bool) or said not in schema.get("enum", [said]):
        raise ValueError("wrong shape")
    if kind == "array":
        return [_fits(one, schema["items"]) for one in said]
    if kind == "object":
        return {name: _fits(said[name], schema["properties"][name]) for name in schema["required"]}
    return said


def _trouble(err):
    """"paused" is out of credit or done for the day. Anything else may be fine again in a minute."""
    minute = re.search(rb"per[ _-]?minute", err.body or b"", re.I)
    empty = err.code == 402 or not minute and re.search(rb"credit|billing|balance|quota|usage limit|per day|\b[RT]PD\b", err.body or b"", re.I)
    return AIError(f"paused: {err}" if empty else str(err))


class Turns:
    """Asks each AI in order until one answers. One that failed is left alone for a while.
    Everything private goes through here, so here is where numbers, codes, addresses and links are hidden."""
    REST = {"paused": 3600, "other": 120}

    def __init__(self, readers, searchers):
        self.readers, self.searchers, self.rest, self.last = readers, searchers, {}, ""

    def _each(self, ais, what, *args, until=lambda _: True):
        errors, spare = [], None
        for ai in ais:
            if time.time() < self.rest.get(ai.name, 0) or ais is self.readers and not ai.private:
                continue
            if ais is self.readers:
                getattr(asked, "names", set()).add(ai.name)          # even if it fails: it has seen it
            try:
                out = getattr(ai, what)(*args)
                self.last = ai.name
                if until(out):
                    return out
                spare = out
            except AIError as err:
                errors.append(str(err))
                if not re.search(r"too long|unreadable|refusal|max_tokens|SAFETY|MAX_TOKENS", str(err)):
                    self.rest[ai.name] = time.time() + self.REST["paused" if "paused" in str(err) else "other"]
        if spare is not None:
            return spare
        raise AIError("paused: no AI is available" if not errors or any("paused" in e for e in errors) else errors[-1])

    def extract_charges(self, text):
        return self._each(self.readers, "extract_charges", mask(text))

    def read_receipts(self, emails):
        return self._each(self.readers, "read_receipts", [{**m, **{k: hide(m[k]) for k in ("from", "subject", "text")}} for m in emails])

    def find_contact(self, company):
        return self._each(self.searchers, "find_contact", company, until=bool)          # if one finds nothing that checks out, the next one may

    def wants(self, text):
        return self._each(self.readers, "wants", hide(text))

    def agrees_cancelled(self, text):
        try:
            return self._each(self.readers, "judge_cancelled", hide(text))
        except AIError:
            return None


def build(cfg):
    """The AIs that are set up, in the owner's order: one for reading and one for searching the web. None if there are none."""
    makers = {"gemini": lambda: Gemini(cfg.gemini_url, cfg.gemini_model) if cfg.gemini_url else None, "okeymeta": lambda: Okey(cfg.okey_url, cfg.okey_model) if cfg.okey_url else None, "groq": lambda: Groq(cfg.groq_url, cfg.groq_model) if cfg.groq_url else None,
              "claude": lambda: Claude(cfg.claude_url, cfg.claude_model) if cfg.claude_url else None}
    made = {name: make() for name, make in makers.items()}
    pick = lambda order: [made[n] for n in dict.fromkeys(order.replace(",", " ").split()) if made.get(n)]
    return Turns(pick(cfg.ai_order), pick(cfg.ai_search)) if any(made.values()) else None


# opening a company's page ----------------------------------------------------------------------------

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None                                       # we look at every step ourselves


def _public(host):
    """Never an address inside our own network."""
    try:
        return all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
    except (OSError, ValueError):
        return False


def read_page(url, names):
    """(address, words) of a page on the company's own site, or None."""
    opener = urllib.request.build_opener(_Stay)
    for _ in range(4):
        parts = urlparse(url)
        if parts.scheme != "https" or parts.port or parts.username or site_name(url) not in names or not _public(parts.hostname):
            return None
        try:
            with opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Tollbane/1.0)", "Accept": "text/html"}), timeout=10) as r:
                if "html" not in (r.headers.get("Content-Type") or ""):
                    return None
                page = r.read(1_500_000).decode("utf-8", "replace")
                mails = " ".join(re.findall(r"mailto:([\w.+-]+@[\w.-]+)", page))        # an address can hide behind "Email us"
                return url, f"{plain(page)}\n{mails}"
        except urllib.error.HTTPError as err:
            if err.code not in (301, 302, 303, 307, 308) or not err.headers.get("Location"):
                return None
            url = urljoin(url, err.headers["Location"])
        except (OSError, ValueError):
            return None
    return None
