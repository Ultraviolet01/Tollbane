"""What a voice note is asking for. Plain matching, no AI, and it can only start something: a spoken yes never approves anything."""
import re
from difflib import SequenceMatcher

KEEP = r"\bkeep\b|\b(?:don.?t|do not|never|not)\s+(?:want to\s+)?(?:cancel|stop|end)\b"
CANCEL = r"\b(?:cancel|stop|end|quit|unsubscribe|get rid of|kill|drop)\b"
YES = r"^\W*(?:yes|yeah|yep|ok|okay|sure|approve|approved|confirm|send it|do it|go ahead)\b"
SCAN = r"\bscan\b|\b(?:check|read|search|look (?:through|in|at))\b.{0,20}\b(?:g?mails?|e-?mails?|inbox)\b"
LIST = r"\b(?:what|which|show|list|tell|how much|how many)\b.{0,40}\b(?:pay|paying|subscriptions?|trials?|plans?|have)\b|^\W*(?:my )?subscriptions?\W*$"


def _letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def named(text, names):
    """Which of these names were said. A name can be slightly misheard."""
    words, found = re.findall(r"[a-z0-9]+", text.lower()), []
    for name in names:
        want = _letters(name)
        if len(want) < 2:
            continue
        size = max(1, len(re.findall(r"[A-Za-z0-9]+", name)))
        said = {"".join(words[i:i + n]) for n in range(1, size + 2) for i in range(len(words) - n + 1)}
        if want in said or len(want) > 4 and any(SequenceMatcher(None, want, s).ratio() >= (0.75 if len(want) > 5 else 0.84) for s in said):
            found.append(name)
    return [n for n in found if not any(n != m and _letters(n) in _letters(m) and _letters(m) in _letters(text) for m in found)]     # "Apple Music", not "Apple"


def understand(text, names):
    """(what they want, the companies they named)."""
    said = named(text, names)
    if re.search(KEEP, text, re.I):
        return "keep", said
    if re.search(CANCEL, text, re.I):
        return "cancel", said
    if re.search(YES, text, re.I):
        return "yes", said
    if re.search(SCAN, text, re.I):
        return "scan", said
    if re.search(LIST, text, re.I):
        return "list", said
    return "", said
