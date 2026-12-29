"""What a company wants from the person before it cancels, so the person can see it and answer.

Plain rules read every reply. AI may point out more, but only by quoting words that are really in the reply.
Nothing here changes whether a cancellation is proven, and nothing is answered without the person.
"""
import re

from . import checker
from .ai import AIError
from .reader import hide

NOUNS = (r"(?:account (?:number|id|name|details)|member(?:ship)? (?:number|id|card)|customer (?:number|id)|order (?:number|id)|invoice(?: number)?|user ?name|date of birth|birth ?date|"
         r"(?:postal|billing|home|street|mailing) address|email address(?: on| linked| associated)?|post ?code|zip ?code|phone number|last (?:four|4)(?: digits)?|first and last name|full name|"
         r"reason (?:for|why)|(?:more|further|additional|some|following) (?:details|information|info))")
WANTS = r"(?:please|could you|can you|would you|we(?:'ll| will)? (?:also |just |still )?need|i(?:'ll| will| just)? (?:just )?need|requires?|required|provide|confirm|reply with|send (?:us|me)|share|let (?:us|me) know|tell (?:us|me)|what is|what's|may i have|can i (?:have|get))"
SECRET = r"\b(?:password|pass ?code|\bpin\b|(?:one[- ]time|security|verification|access) (?:code|question)|card number|cvv|cvc)\b"
FIND = {                                                  # the first that fits a sentence is the one that counts
    "secret": rf"{WANTS}[^.?!]{{0,100}}{SECRET}|{SECRET}[^.?!]{{0,60}}\b(?:needed|required)\b",
    "owner": (r"\b(?:speak|talk) (?:to|with|directly to) (?:the )?(?:account|card|policy|primary|member|customer|owner|holder)|\b(?:only|must|needs? to|has to|have to)\b[^.?!]{0,60}\b(?:account ?holder|card ?holder|account owner|owner|member (?:themsel|himsel|hersel)|in person)\b"
              r"|\b(?:account ?holder|card ?holder|account owner|owner|member)\b[^.?!]{0,60}\b(?:must|needs? to|has to|will have to|directly|themselves|personally|in person)\b"
              r"|\b(?:please |need(?:s)? (?:you )?to |must |have to )(?:call|phone|ring|visit|come (?:in|into|to))\b|\bin person\b|\b(?:verify|proof of|confirm) (?:your )?identity\b|\b(?:photo|government) id\b"
              r"|\b(?:can't|cannot|not able to|unable to|don't) (?:discuss|share|deal|speak|talk|accept|process)[^.?!]{0,60}\b(?:third part|anyone (?:else|other)|someone else|assistant|a\.?i\.?\b|bot|on (?:your|their|behalf))"),
    "page": (r"\b(?:please |need to |must |have to |can only |should |you'll |you can |simply |just )(?:be )?(?:log(?:ging)? ?in(?:to)?|sign(?:ing)? in(?:to)?|go(?:ing)? to|visit|use|us(?:e|ing)|fill(?:ing)? (?:in|out)|complet(?:e|ing)|submit(?:ting)?|click(?:ing)?|follow(?:ing)?|cancel(?:l?ed)?|done|manag(?:e|ed))\b"
             r"[^.?!]{0,90}\b(?:website|web page|portal|online|form|link|app|account (?:settings|page)|settings|dashboard|app store|google play)\b"),
    "details": rf"{WANTS}[^.?!]{{0,100}}\b{NOUNS}\b|\b{NOUNS}[^.?!]{{0,40}}\b(?:is |are )?(?:needed|required|missing)\b|\b{NOUNS}\b[^.?!]{{0,60}}\?$",
    "fee": checker.TRAPS["a fee"],
    "offer": "|".join(checker.TRAPS[k] for k in ("a pause instead of a cancellation", "a new offer", "a plan change")) + r"|\b(?:pause|freeze|keep) (?:your|it|the)\b[^.?!]{0,60}\binstead\b|\binstead of cancel",
    "refused": checker.NO,
    "question": r"^(?!.*\b(?:anything else|how did we do|rate|questions\?)).*\b(?:are you|do you|did you|have you|would you|could you|can you|which|what|when|why|who)\b.*\?$",
}
# What every company writes under every email.
FOOTER = r"\b(?:if you (?:have|need|require|did not|didn't|believe|wish)|any (?:other |further |more )?(?:questions|queries|concerns)|feel free|don't hesitate|do not hesitate|help cent(?:er|re)|unsubscribe|privacy policy|terms (?:of|and))\b"

TITLES = {"secret": "They asked for a password, code or card number", "owner": "They want to hear from you yourself", "page": "They want you to use their website or app", "details": "They need more details",
          "fee": "They mentioned a fee", "offer": "They offered something else", "refused": "They said no", "question": "They asked you a question"}
ADVICE = {"secret": "Don’t send it by email, and don’t type it here. Contact them yourself, on the number or website you already know.",
          "owner": "Tollbane can’t speak as you. Contact them yourself, then show Tollbane what they said.",
          "page": "Go to their website or app yourself, not through a link in their email. Then show Tollbane what they said.",
          "details": "Write what they asked for below, if you’re happy for them to have it.",
          "fee": "Whether you pay it is your choice. You can ask them where your contract says so.",
          "offer": "You can say no and ask again, or accept it with them yourself.",
          "refused": "You can ask them why, or contact them yourself.",
          "question": "Answer it below. Tollbane won’t answer for you."}
READY = {"offer": "No, thank you. I don't want a pause, a discount or a different plan. I want the subscription cancelled.",
         "fee": "I haven't agreed to any fee. Please show me where my contract says there is one, before doing anything.",
         "refused": "Please tell me why it can't be cancelled, and what exactly you need from me."}


def _flat(text):
    return re.sub(r"\s+", " ", text.replace("’", "'")).strip().lower()


def find(text, ai=None, last=False):
    """[(kind, their words)], at most one of each kind: the first, or the last on a call, where the earlier ones were answered."""
    out, said = {}, checker._sentences(text)
    for s in reversed(said) if last else said:
        if re.search(FOOTER, s, re.I):
            continue
        kind = next((k for k, pattern in FIND.items() if re.search(pattern, s, re.I)), None)
        if kind and kind not in out:
            out[kind] = s
    if ai and text.strip():
        try:
            more = ai.wants("\n".join(said)[:12_000])
        except AIError:
            more = []
        whole = _flat(" ".join(said)) + "\n" + _flat(hide(" ".join(said)))      # as they wrote it, and as the AI saw it
        for m in more:
            words = m["quote"].strip()
            if m["kind"] != "question" and len(words) >= 8 and _flat(words) in _flat(out.get("question", "")):
                del out["question"]                       # "How about two months on us?" is an offer
            if m["kind"] in FIND and m["kind"] not in out and len(words) >= 8 and _flat(words) in whole and not any(_flat(words) in _flat(s) or _flat(s) in _flat(words) for s in out.values()):
                out[m["kind"]] = words
    if len(out) > 1:
        out.pop("question", None)                         # the others say more
    return [(k, out[k][:400]) for k in TITLES if k in out]


# what is still open ----------------------------------------------------------------------------------

def save(store, sub_id, proof_id, found):
    """The newest reply that asks for something is the one to answer. An automatic "we got it" in between changes nothing."""
    if not found:
        return
    with store.tx():
        close(store, sub_id)
        for kind, quote in found:
            store.run("INSERT INTO needs(sub_id,proof_id,kind,quote,at) VALUES(?,?,?,?,?)", sub_id, proof_id, kind, quote, store.now())
            store.log("they need something", "needs", f"{TITLES[kind]}: {quote[:160]}", sub_id)


def close(store, sub_id):
    store.run("UPDATE needs SET done_at=? WHERE sub_id=? AND done_at IS NULL", store.now(), sub_id)


def still(store, sub_id):
    return store.all("SELECT * FROM needs WHERE sub_id=? AND done_at IS NULL ORDER BY id", sub_id)


def unsafe(text):
    """Why this shouldn't be sent in an email, or ""."""
    for run in re.findall(r"(?:\d[ -]?){13,19}", text):
        digits = [int(d) for d in re.sub(r"\D", "", run)]
        if 13 <= len(digits) <= 19 and sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(reversed(digits))) % 10 == 0:
            return "That looks like a full card number. Never send one by email."
    if re.search(r"\b(?:password|pass ?code|cvv|cvc|pin|(?:security|verification|one[- ]time) code)\b\s*(?:is|:|=|-)\s*\S", text, re.I):
        return "Never send a password or a code by email. Contact them yourself instead."
    return ""
