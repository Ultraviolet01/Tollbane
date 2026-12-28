"""Decides whether a cancellation is proven. Kept apart from the code that asks for it.

The rules are strict on purpose: anything unclear is "not proven". AI may only
lower a verdict, never raise one.
"""
import re
from dataclasses import dataclass

CANCELLED, PENDING, NOT_PROVEN = "cancelled", "pending", "not_proven"

THING = r"(?:subscription|membership|account|plan|service|contract|it|this|that|auto-?renew(?:al)?)"
YES = [
    rf"\b(?:has|have) (?:now |already |just )?been (?:successfully |fully )?(?:cancel+ed|terminated)\b",
    rf"\b{THING}(?: \w+){{0,4}} (?:is|was) (?:now |already |officially )?(?:successfully )?(?:cancel+ed|terminated)\b",
    rf"\b(?:we|i)(?:'ve| have)? (?:now |just |successfully )*(?:cancel+ed|terminated) (?:your|the|that|this|it)\b",
    r"\bcancel+ation (?:is |has been |was )?(?:now )?(?:confirmed|complete[d]?|processed|successful)\b",
    r"\b(?:confirm|confirming|confirms) (?:that )?(?:the |your )?cancel+ation\b",
    r"\bsuccessfully cancel+ed\b",
]
# A "not" only matters when it is about the cancelling: "you will not be charged again" is good news.
_NEG = r"\b(?:not|never|unable|cannot|no longer able|fail(?:ed)?|declined?|refused?|\w+n't)\b"
NO = (rf"{_NEG}(?:(?!\b(?:and|but|so)\b)[^.,;!?]){{0,60}}?\b(?:cancel|terminat)"
      r"|\b(?:cancel|terminat)\w*[^.,;!?]{0,30}\b(?:failed|unsuccessful|declined|rejected|"
      r"not (?:yet )?(?:been )?(?:complete|process|confirm|possible|go))")
IF = r"\b(?:if|once|until|unless|after you|when you)\b|\?"                  # a condition anywhere
IF_BEFORE = (r"\b(?:to (?:confirm|complete|finish|process|finali[sz]e)|would|could|should|please|"
             r"needs? to|must|will|shall|request|before|when)\b")               # or leading up to the yes
PENDING_WORDS = (r"\b(?:received your (?:request|email|message)|looking into|being (?:processed|reviewed)|"
                 r"will be (?:processed|cancel+ed|reviewed)|within \d+|get back to you|opened a (?:ticket|case))\b")
TRAPS = {
    "a fee": r"\b(?:termination|cancel+ation|early|exit|admin(?:istration)?) (?:fee|charge)\b(?! (?:does not|doesn't) apply)",
    "a pause instead of a cancellation": r"\b(?:paused|(?:on|a) (?:hold|pause|freeze)|frozen)\b",
    "a new offer": r"\b(?:months? free|discount(?:ed)?|special offer|\d+% off|half price|free months?)\b",
    "a plan change": r"\b(?:downgraded|switched|moved|changed) (?:you |your \w+ )?to\b",
}
REF = re.compile(r"\b(?:reference|ref|confirmation|cancel+ation|case|ticket|request)\b"
                 r"(?:\s*(?:number|no\.?|code|id|#))?\s*(?:is|:|#|-|=)*\s*#?\s*([A-Z0-9][A-Z0-9-]{3,24})", re.I)
# Said and refused before the yes, these no longer matter. A fee or another plan always does.
PASSES = ("a pause instead of a cancellation", "a new offer")
LONG_AGO = r"\b(?:previous(?:ly)?|former|earlier|other|old|last year|in 20\d\d)\b(?: \w+)? (?:membership|subscription|account|plan|request)|\b(?:cancel+ed|terminated) (?:back )?in (?:\w+ )?20\d\d\b"
DIGITS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine".split())} | {"oh": "0"}


@dataclass
class Verdict:
    status: str
    reason: str
    reference: str = ""


def _spoken(text):
    """'four eight two one three' -> '48213', so two transcripts can be compared."""
    def join(m):
        return "".join(DIGITS[w] for w in re.findall(r"[a-z]+", m[0].lower()))
    word = "|".join(DIGITS)
    text = re.sub(rf"\b(?:{word})(?:[\s,.-]+(?:{word}))+\b", join, text, flags=re.I)
    # "F G 4 8 2 1 3" -> "FG48213". An "I" or "a" that starts the next sentence is not part of it.
    gap = r"(?!\.\s+(?:i|a)\s+[a-z']{2,})[\s,.-]+"
    return re.sub(rf"\b[a-z0-9](?:{gap}[a-z0-9]\b)+(?:{gap}\d+\b)?", lambda m: re.sub(r"[\s,.-]", "", m[0]) if re.search(r"\d", m[0]) else m[0], text, flags=re.I)


def find_reference(text):
    for m in REF.finditer(_spoken(text)):
        if len(re.sub(r"\D", "", m[1])) >= 3:           # a word like "email" is not a reference
            return m[1].strip("-").upper()
    return ""


def _unwrapped(lines):
    """Mail programs cut long lines at about 75 letters. A line that ends only because the next word didn't fit goes on in the next one."""
    out, width = [], 0
    for ln in lines:
        ln = ln.rstrip()
        word = ln.split(" ", 1)[0]
        if out and word and width <= 80 and width + 1 + len(word) >= 68 and not re.search(r"[.!?:;]$", out[-1]) and not re.match(r"\s|[-*•>]|\d+[.)]|[A-Z][\w ]{0,20}: ", ln):
            out[-1] += " " + ln
        else:
            out.append(ln)
        width = len(ln)
    return out


def _sentences(text):
    text = text.replace("’", "'")
    text = re.split(r"\n\s*(?:On [^\n]{5,120}(?:\n[^\n]{0,80})?\s?wrote:|-{2,} ?Original Message|From: )", text)[0]
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith(">")]   # drop our own quoted email
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", "\n".join(_unwrapped(lines))) if s.strip()]


def _clear_yes(s):
    """The words in this sentence that plainly say it is cancelled, if any."""
    m = next((m for m in (re.search(p, s, re.I) for p in YES) if m), None)
    if m and not re.search(LONG_AGO, s, re.I) and not re.search(NO, s, re.I) and not re.search(IF, s, re.I) and not re.search(IF_BEFORE, s[:m.start()], re.I):
        return m


def _traps(said):
    """What else they brought up that still stands. An offer they made before they gave in does not."""
    done = max((i for i, s in enumerate(said) if _clear_yes(s)), default=-1)
    return [name for name, pattern in TRAPS.items() if re.search(pattern, " ".join(said[done:] if name in PASSES and done >= 0 else said), re.I)]


def judge_text(text, spoken=False):
    """What do the company's own words say? On a call, where one thing follows another, a no before the yes is not the end."""
    said = _sentences(text)
    done = [i for i, s in enumerate(said) if _clear_yes(s)]
    yes, no = bool(done), any(re.search(NO, s, re.I) for s in (said[done[-1]:] if spoken and done else said))
    body = " ".join(said)
    for name in _traps(said):
        return Verdict(NOT_PROVEN, f"The company mentioned {name}. That needs your decision.", find_reference(body))
    ref = find_reference(body)
    if no:
        return Verdict(NOT_PROVEN, "The company said it has not cancelled, or gave a mixed answer.", ref)
    if yes:
        return Verdict(CANCELLED, "The company clearly said it is cancelled.", ref)
    if re.search(PENDING_WORDS, body, re.I):
        return Verdict(PENDING, "The company has the request but has not confirmed it yet.", ref)
    return Verdict(NOT_PROVEN, "The company never clearly said it is cancelled.", ref)


def key_words(text, reference=""):
    """(sentence, words to highlight) for the parts that matter. With no proof in it, the first sentences and no highlights."""
    out = []
    for s in _sentences(text):
        yes = _clear_yes(s)
        marks = ([yes[0]] if yes else []) + ([reference] if reference and reference in s.upper() else [])
        if marks:
            out.append((s, marks))
    return out or [(s, []) for s in _sentences(text)[:3]]


def checklist(text, from_company=None):
    """The same rules as judge_text, one at a time, to show the owner what is missing."""
    said = _sentences(text)
    body = " ".join(said)
    return ([(from_company, "Came from the company's own address")] if from_company is not None else []) + [
        (any(map(_clear_yes, said)) and not any(re.search(NO, s, re.I) for s in said), "Says clearly that it is cancelled"),
        (bool(find_reference(body)), "Gives a reference number"),
        (not _traps(said), "No fee, pause or new offer")]


def forwarded(text):
    """The company's words inside an email the owner forwarded, or "" if nothing was forwarded."""
    parts = re.split(r"(?im)^.*(?:forwarded message|original message).*$", text, maxsplit=1)
    if len(parts) < 2:
        return ""
    lines = [re.sub(r"^\s*>+ ?", "", ln) for ln in parts[1].strip().splitlines()]
    while lines and (not lines[0].strip() or re.match(r"\s*\**(?:from|date|sent|subject|to|cc|reply-to)\**\s*:", lines[0], re.I)):
        lines.pop(0)
    return "\n".join(lines)


def address(sender):
    m = re.search(r"([\w.+-]+@[\w.-]+)>?\s*$", sender.strip())
    return m[1].lower() if m else ""


# Anybody can have an address here.
ANYONE = set("gmail.com googlemail.com yahoo.com yahoo.co.uk ymail.com outlook.com hotmail.com hotmail.co.uk live.com msn.com icloud.com me.com mac.com aol.com proton.me protonmail.com gmx.com gmx.net zoho.com mail.com yandex.com".split())


def same_company(sender, contact):
    """A reply only counts if it comes from the domain we wrote to."""
    m = re.search(r"@([\w.-]+)>?\s*$", sender.strip())
    want = contact.rsplit("@", 1)[-1].lower().strip()
    got = m[1].lower() if m else ""
    if want in ANYONE:                                    # there, the same domain says nothing
        return address(sender) == address(contact)
    return bool(want) and (got == want or got.endswith("." + want))


def _doubt(verdict, text, ai):
    if verdict.status == CANCELLED and ai:
        agrees = ai.agrees_cancelled(text)
        if not agrees:
            return Verdict(NOT_PROVEN, "The words sound right, but the second check isn't available right now, so this isn't called proof." if agrees is None
                           else "The words sound right, but a second look was not convinced.", verdict.reference)
    return verdict


def judge_email(text, sender, contact, ai=None):
    if not same_company(sender, contact):
        return Verdict(NOT_PROVEN, "That email did not come from the company's own address.")
    return _doubt(judge_text(text), text, ai)


def turns(transcript):
    """A call as [(was it us, words)], for people to read. The proof itself stays as it came."""
    out = []
    for ln in transcript.splitlines():
        m = re.match(r"\s*(AI|Assistant|Bot|User|Customer|Agent|Company)\s*:\s*(.*)", ln, re.I)
        if m:
            out.append((m[1].lower() in ("ai", "assistant", "bot"), m[2]))
        elif ln.strip():
            out.append((out[-1][0], out.pop()[1] + " " + ln.strip()) if out else (False, ln.strip()))
    return out


def company_side(transcript):
    """Only the company's words count. What our own voice AI said is not evidence."""
    lines, keep, labelled = [], False, False
    for ln in transcript.splitlines():
        m = re.match(r"\s*(AI|Assistant|Bot|User|Customer|Agent|Company)\s*:\s*(.*)", ln, re.I)
        if m:
            labelled = True
            keep = m[1].lower() in ("user", "customer", "agent", "company")
            ln = m[2]
        if keep:
            lines.append(ln)
    return "\n".join(lines) if labelled else ""


def judge_call(transcript, second=None, ai=None):
    """A call needs a clear yes, a reference number, and a second transcript that agrees."""
    words = company_side(transcript)
    if not words.strip():
        return Verdict(NOT_PROVEN, "Nobody from the company said anything I can use.")
    v = judge_text(words, spoken=True)
    if v.status != CANCELLED:
        return v
    if not v.reference:
        return Verdict(NOT_PROVEN, "They said it is cancelled but gave no reference number.")
    if second is None:
        return Verdict(NOT_PROVEN, "I could not get a second transcript to check the call against.", v.reference)
    plain = lambda s: re.sub(r"[^A-Z0-9]", "", _spoken(s).upper())
    if plain(v.reference) not in plain(second):
        return Verdict(NOT_PROVEN, "The two transcripts disagree on the reference number.", v.reference)
    if not any(re.search(p, s, re.I) for s in _sentences(second) for p in YES):
        return Verdict(NOT_PROVEN, "The second transcript does not contain a clear yes.", v.reference)
    v = _doubt(v, words, ai)
    if v.status == CANCELLED:
        v.reason = "Clear yes, a reference number, and two separate transcripts that agree."
    return v
