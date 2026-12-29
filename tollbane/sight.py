"""Reads the words in a screenshot, on this server, and says what they mean. The picture goes to nobody.

It never decides alone. The person is asked too, and the result is "Confirmed by you", because anybody can make a picture.
"""
import re
import shutil
import subprocess

from . import checker

DATE = r"(?:\d{1,2}[ ./-]\w{2,9}|\w{3,9}\.? \d{1,2}|\d{1,2}[./-]\d{1,2}|20\d\d-\d\d)"
# App Store, Google Play and most account pages say it with a word and a date, not with a sentence.
OFF = (rf"^(?:status:? )?(?:cancel+ed|expired)\b(?! ?\?)", rf"\bexpire[sd]\b(?: on)?:? {DATE}", rf"\b(?:subscription|membership|plan|access) (?:ends|ended|expires)\b(?: on)?:? {DATE}", r"^resubscribe$", r"\bwon'?t (?:be renewed|renew)\b", r"\bauto-?renew(?:al)?:? (?:is )?(?:turned )?off\b")
ON = (rf"\b(?:auto-?)?renews\b(?: on)?:? {DATE}", rf"\bnext (?:payment|billing(?: date)?|charge|bill)\b.{{0,20}}{DATE}", r"^cancel (?:subscription|membership|plan|(?:free )?trial)$", r"^(?:status:? )active$", rf"\btrial ends\b.{{0,20}}{DATE}", r"\bwill (?:renew|be renewed|be charged)\b")
ASKING = r"\b(?:if|before|when) you cancel\b|\bcancel (?:your|this|the) \w+\?|\bare you sure\b|\bcontinue to cancel\b"


def words(data):
    """The text in a picture, or None if this computer can't read pictures."""
    if not shutil.which("tesseract"):
        return None
    limits = ["prlimit", "--as=1500000000", "--cpu=15"] if shutil.which("prlimit") else []      # a picture can be made to unpack into something huge
    try:
        done = subprocess.run([*limits, "tesseract", "stdin", "stdout", "-l", "eng"], input=data, capture_output=True, timeout=20, env={"PATH": "/usr/bin:/bin:/usr/local/bin", "OMP_THREAD_LIMIT": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode("utf-8", "replace")[:20_000] if done.returncode == 0 else ""


def _lines(text):
    """A phone cuts sentences short, so a line that starts with a small letter goes on from the one before."""
    out = []
    for ln in text.replace("’", "'").splitlines():
        ln = re.sub(r"\s+", " ", ln).strip(" |")
        if out and out[-1] and re.match(r"[a-z]", ln):
            out[-1] += " " + ln
        else:
            out.append(ln)
    return [ln for ln in out if re.search(r"\w{2}", ln)]


def meaning(text, company=""):
    """{kind, words, named}. kind: "yes" it says cancelled, "no" it says something else, "" nothing clear."""
    lines = _lines(text)
    find = lambda patterns: next((ln for ln in lines for p in patterns if re.search(p, ln, re.I) and not re.search(r"\bcard\b", ln, re.I)), "")
    said = checker.judge_text("\n".join(lines))
    clear = said.status == checker.CANCELLED and next((s for s, marks in checker.key_words("\n".join(lines)) if marks), "")
    asking, on, off = find((ASKING,)), find(ON), clear or find(OFF)
    trap = find(tuple(checker.TRAPS.values()) + (checker.PENDING_WORDS, checker.NO))
    flat = re.sub(r"[^a-z0-9]", "", text.lower())
    named = not company or not lines or any(w in flat for w in re.findall(r"[a-z0-9]{3,}", company.lower()))
    against = asking or on or trap
    if off and against:                                   # a list of several, or a page that says both
        return {"kind": "", "words": f"{off}” and “{against}"[:240], "named": named, "both": True}
    return {"kind": "yes" if off else "no" if against else "", "words": (off or against)[:240].rstrip("."), "named": named, "both": False}


def look(data, company=""):
    text = words(data)
    return None if text is None else meaning(text, company)


def told(seen, company):
    """What to say about it, next to the question."""
    if not seen:
        return "Tollbane can’t check a picture itself, so please look carefully."
    out = (f"Tollbane read this in it: “{seen['words']}”. That says it’s cancelled." if seen["kind"] == "yes" else
           f"Careful. Tollbane read this in it: “{seen['words']}”. That doesn’t say it’s cancelled." if seen["kind"] == "no" else
           f"Tollbane read “{seen['words']}” in it, so it isn’t clear. A screenshot of only this subscription works best." if seen["both"] else
           "Tollbane couldn’t find clear words about cancelling in it.")
    return out + ("" if seen["named"] else f" It doesn’t show the name {company}, so check that it’s the right one.")


def outcome(seen, yes):
    """One line for the history and the evidence: who said what."""
    if not yes:
        return "You said it doesn't clearly show the cancellation."
    if not seen:
        return "You said it shows the cancellation."
    return (f"You said it shows the cancellation, and Tollbane read “{seen['words']}” in it." if seen["kind"] == "yes" else
            f"You said it shows the cancellation, but Tollbane read “{seen['words']}” in it." if seen["words"] else
            "You said it shows the cancellation. Tollbane couldn't find clear words in it.")
