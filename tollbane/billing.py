"""Who takes the money, whether leaving may cost a fee, and where the company says to cancel.

All of it is plain code reading emails Gmail has checked really came from the sender. Links with a private code in them
are never saved: the person opens the email itself instead.
"""
import re
from datetime import date, timedelta
from urllib.parse import quote, urlsplit

from .checker import address
from .leaks import brand

STORES = {
    "apple": ("Apple", "https://apps.apple.com/account/subscriptions", "On your iPhone, open Settings, tap your name, then Subscriptions. Deleting the app doesn’t cancel it."),
    "google": ("Google Play", "https://play.google.com/store/account/subscriptions", "Open Google Play, tap your picture, then Payments & subscriptions. Deleting the app doesn’t cancel it."),
    "amazon": ("Amazon", "https://www.amazon.com/gp/css/homepage.html", "Open Your Account, then Memberships & Subscriptions."),
    "paypal": ("PayPal", "https://www.paypal.com/myaccount/autopay/", "Open Settings, then Payments, then Automatic payments.")}
ONLY = ("apple", "google", "amazon")                      # the app's company can't stop these. PayPal is different: the company still has to cancel
PLATFORMS = {"stripe.com", "paystack.com", "flutterwave.com", "paddle.com", "paddle.net", "lemonsqueezy.com", "fastspring.com", "chargebee.com", "recurly.com"}
CLOSE = 10                                                # days: a receipt from the store and one from the app are about the same payment

HOMES = r"(?:com|co\.uk|de|fr|it|es|nl|se|pl|ca|in|ae|sg|co\.jp|com\.(?:au|br|mx|tr))"
SAID = [("apple", r"\b(?:billed|subscribed|purchased|managed)\s+(?:through|via|by)\s+(?:your\s+|the\s+)?(?:apple(?!\s+(?:pay|card))|app store|itunes)\b"),
        ("google", r"\b(?:billed|subscribed|purchased|managed)\s+(?:through|via|by)\s+(?:your\s+|the\s+)?google play\b"),
        ("amazon", r"\b(?:billed|subscribed|purchased|managed)\s+(?:through|via|by)\s+(?:your\s+)?amazon(?!\s+(?:pay|web))\b"),
        ("paypal", r"\b(?:billed|paid|charged)\s+(?:through|via|with|using|to)\s+(?:your\s+)?paypal\b|\bpayment method:?\s+paypal\b")]
ON_STATEMENT = [("apple", r"\bAPPLE\.COM/BILL|\bITUNES"), ("google", r"\bGOOGLE\s?\*(?!\s?(?:ADS|CLOUD|GSUITE|WORKSPACE|DOMAINS))|\bGOOGLE PLAY"),
                ("paypal", r"\bPAYPAL\s?\*|^PP\s?\*"), ("amazon", r"\b(?:AMAZON|AMZN)\s?(?:PRIME|DIGITAL)|\bPRIME VIDEO")]
YEAR = r"(?:annual|yearly|12[- ]month|one[- ]year|1[- ]year)"
COMMITMENT = rf"\b{YEAR}\b[^.\n]{{0,40}}\b(?:paid|billed|payable|charged)\s+monthly\b|\b{YEAR} (?:commitment|contract)\b|\bminimum (?:term|contract|commitment)\b"
FEE = r"\b(?:early[- ]termination|termination|cancell?ation|early[- ]exit|exit) (?:fee|charge)s?\b"
NOT = r"\b(?:no|not|without|zero|never|free of|waived?|don.t|doesn.t)\b[^.\n]{0,25}$"
CANCEL = r"\b(?:cancel|end|stop)\b.{0,25}\b(?:subscription|plan|membership|trial|auto-?renew\w*)|^\W*cancel(?: here| now| anytime)?\W*$|\bunsubscribe from (?:this|your|the) plan"
MANAGE = r"\bmanage\b.{0,25}\b(?:subscription|plan|membership|trial|billing)"


# reading one email -----------------------------------------------------------------------------------

def base(domain):
    """The part of a web address somebody has to buy: mail.canva.com is canva.com."""
    parts = domain.lower().strip(".").split(".")
    n = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "ac") else 2
    return ".".join(parts[-n:])


def verified(sender, checks):
    """The sender's domain, if Gmail says the email really came from there. Otherwise nothing."""
    domain = address(sender).rpartition("@")[2]
    said = re.search(r"\bdmarc=pass\b.*?\bheader\.from=([\w.-]+)", checks or "", re.I | re.S)
    return domain if domain and said and (checks or "").lstrip().lower().startswith("mx.google.com") and base(said[1]) == base(domain) else ""


def _sender_store(sender, domain, words):
    if base(domain) == "apple.com":
        return "apple"
    if base(domain) == "google.com" and address(sender).startswith("googleplay"):
        return "google"
    if re.fullmatch(rf"amazon\.{HOMES}", base(domain)) and not re.search(r"\baws\b|amazon web services", f"{sender} {words}", re.I):
        return "amazon"
    if re.fullmatch(rf"paypal\.{HOMES}", base(domain)):
        return "paypal"
    return ""


def biller(m, words):
    """apple, google, amazon, paypal, or direct."""
    found = _sender_store(m["from"], m["domain"], words) if m.get("domain") else ""
    if found:
        return found
    for name, pattern in SAID:
        for hit in re.finditer(pattern, words, re.I):
            if not re.search(r"\b(?:if|unless|when|or)\b[^.\n]{0,40}$", words[:hit.start()], re.I):       # "If you subscribed through Apple" is only advice
                return name
    return "direct"


def fee(words):
    for name, pattern in (("commitment", COMMITMENT), ("fee", FEE)):
        if any(not re.search(NOT, words[:hit.start()], re.I) for hit in re.finditer(pattern, words, re.I)):
            return name
    return ""


def _own(m, company):
    """Did the company itself send this email?"""
    words = re.findall(r"[a-z0-9]+", company.lower())
    names = {"".join(words), brand("".join(words))} | ({words[0]} if words and len(words[0]) > 3 else set())
    return bool(m.get("domain")) and base(m["domain"]).split(".")[0].replace("-", "") in names


def place(m, company):
    """Where the email says to cancel: ("link", address), ("mail", ""), or nothing. Only from the company itself or a payment service."""
    if not m.get("domain"):
        return None
    own, home = _own(m, company), base(m["domain"])
    if not own and home not in PLATFORMS:
        return None
    for pattern in (CANCEL, MANAGE):
        for label, url in m.get("links", ()):
            if re.search(pattern, label, re.I):
                return ("link", url) if own and _plain(url, home) else ("mail", "")
    return None


def _plain(url, home):
    """True for an ordinary page on their own site, with no private code in it."""
    u = urlsplit(url)
    return bool(u.scheme == "https" and not u.query and not u.fragment and not u.username and not u.port and base(u.hostname or "") == home and re.fullmatch(r"[\w./:~-]{1,120}", url, re.A)
            and not any(len(p) > 24 or len(p) > 9 and re.search(r"\d", p) and re.search(r"[A-Za-z]", p) for p in u.path.split("/")))


# remembering -----------------------------------------------------------------------------------------

def owner_key(store, key, box, day):
    """The key a company is saved under. The first Gmail it is seen in has the plain one, and the same company on another Gmail gets its own."""
    first = store.one("SELECT value FROM clues WHERE company_key=? AND kind='box'", brand(key))
    if not first and box:
        store.run("INSERT INTO clues VALUES(?,'box',?,?)", brand(key), box, day.isoformat())
    return key if not box or not first or first["value"] == box else f"{key}#{box}"


def box(store, sub):
    """The Gmail this subscription belongs to, if that is known."""
    clue = store.one("SELECT value FROM clues WHERE company_key=? AND kind='box'", brand(sub["company_key"]))
    return sub["company_key"].partition("#")[2] or (clue["value"] if clue else "")


def learn(store, m, company, key, day, paid):
    """Keeps what one email about a subscription says. `paid` is True for a receipt."""
    words, key = f"{m['subject']}\n{m['text']}", brand(key)
    who = biller(m, words)
    if who != "direct" or paid:
        note(store, key, "biller", who, day)
    if fee(words):
        note(store, key, "fee", fee(words), day)
    if _own(m, company):
        note(store, key, "site", base(m["domain"]), day)
    where = place(m, company)
    if where:
        note(store, key, "place", where[1] or f"mail:{m['id']}:{m.get('box', '')}", day)


def _wins(new, seen, old, was):
    """The newest wins, but a store's receipt beats the app's own email about the same payment."""
    days = (date.fromisoformat(seen) - date.fromisoformat(was)).days
    if (new == "direct") != (old == "direct"):
        return days > CLOSE if new == "direct" else days >= -CLOSE
    return days >= 0


def note(store, key, kind, value, day):
    old, seen = store.one("SELECT * FROM clues WHERE company_key=? AND kind=?", key, kind), day.isoformat()
    if not old or _wins(value, seen, old["value"], old["seen"]):
        store.run("INSERT INTO clues VALUES(?,?,?,?) ON CONFLICT(company_key,kind) DO UPDATE SET value=excluded.value, seen=excluded.seen", key, kind, value, seen)


def _clue(store, sub, kind):
    return store.one("SELECT * FROM clues WHERE company_key=? AND kind=?", brand(sub["company_key"]), kind)


def who(store, sub):
    """apple, google, amazon or paypal if one of them takes the money, otherwise nothing."""
    clue = _clue(store, sub, "biller")
    value, seen = (clue["value"], clue["seen"]) if clue else ("", "")
    for c in store.all("SELECT * FROM charges WHERE source='statement' ORDER BY date DESC"):
        if brand(c["company_key"]) == brand(sub["company_key"]):
            said = next((n for n, p in ON_STATEMENT if re.search(p, c["raw"], re.I)), "direct")
            if not value or _wins(said, c["date"], value, seen):
                value = said
            break
    return value if value in STORES else ""


def only(store, sub):
    """The store that has to do it, because the app's company can't."""
    name = who(store, sub)
    return name if name in ONLY else ""


def not_store(store, sub):
    """The person says it isn't paid through a store."""
    note(store, brand(sub["company_key"]), "biller", "direct", store.clock().date() + timedelta(days=CLOSE + 1))


def warning(store, sub):
    """What to know about money before cancelling."""
    clue = _clue(store, sub, "fee")
    ask = "" if only(store, sub) else " Your request asks them to tell you before doing anything."
    if clue and clue["value"] == "commitment":
        return "This looks like a yearly plan paid monthly, so leaving early may cost a fee." + ask
    if clue:
        return f"An email from {sub['company']} mentions a cancellation fee." + ask
    if sub["period_days"] == 365:
        return "You pay once a year. Cancelling usually stops the next payment, and may not refund the last one."
    return ""


def where(store, sub, gmail):
    """(address to open, what to call it, the day of the email), or None."""
    clue = None if only(store, sub) else _clue(store, sub, "place")
    if not clue:
        return None
    if clue["value"].startswith("mail:"):
        _, message, box_ = (clue["value"] + ":").split(":")[:3]
        return (f"https://mail.google.com/mail/?authuser={quote(box_ or gmail)}#all/{message}", "", clue["seen"]) if (box_ or gmail) and re.fullmatch(r"\w+", message) else None
    return clue["value"], clue["value"].split("//")[1], clue["seen"]
