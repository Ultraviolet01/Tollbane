"""After a cancellation: did the charges really stop?

The bank often shows the store's name, or a longer form of the company's, so a charge that might be theirs is put to the
person instead of being passed over. Plain arithmetic on saved charges, no AI.
"""
import re
from datetime import date, timedelta

from . import billing, leaks
from .leaks import GRACE, brand, money

CLOSE = 4                 # days: a receipt and the bank's line for the same payment
LOOK_UP = {"apple": "Apple lists what each payment was for at reportaproblem.apple.com.",
           "google": "Google Play lists what each payment was for under Payments & subscriptions, then Budget & history.",
           "paypal": "PayPal lists who each payment went to under Activity.", "amazon": "Amazon lists your payments under Your Account."}
TAKERS = (("apple", r"apple(?:com)?(?:bill)?|itunes"), ("google", r"google(?:play\w*|commerce|payments?)?"), ("paypal", r"paypal"), ("amazon", r"(?:amazon|amzn)(?:digital|prime)?"))


def _plus(day, n):
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def taker(c):
    """The store or payment service this line names, when it doesn't say who the money was for."""
    key = c["company_key"].partition("#")[0]
    if c["source"] == "statement" and re.search(r"\b(?:APPLE\.?\s?COM|ITUNES)\b", c["raw"], re.I):
        names = re.sub(r"(?:apple|itunes|com|bill)", "", c["raw"].partition("*")[2].lower())
        return "" if re.search(r"[a-z]{3}", names) else "apple"            # APPLE.COM/BILL *LUCIE says who it was for
    return next((name for name, pattern in TAKERS if re.fullmatch(pattern, key)), "")


def _alike(sub, c):
    """"Lucie AI" may be Lucie, and Lucie in another currency may be the same Lucie."""
    a, b = brand(sub["company_key"]).partition("#"), brand(c["company_key"]).partition("#")
    if a[2] != b[2] and b[2]:
        return False                                      # their other Gmail has its own one
    if a[0] == b[0]:
        return True
    long, short = (c["company"], a[0]) if len(b[0]) > len(a[0]) else (sub["company"], b[0])
    words, so_far = re.findall(r"[a-z0-9+&]+", long.lower()), ""
    for w in words:
        so_far += w
        if so_far == short:
            return len(short) >= 4 and not any(re.fullmatch(p, short) for _, p in TAKERS)
    return False


def _since(store, sub):
    """Charges from the day it would have been billed, or from after they left, whichever came first."""
    left, due = sub["confirmed_at"][:10], _plus(sub["next_bill"], -1)
    return store.all("SELECT * FROM charges WHERE date>? OR date>=? ORDER BY date, id", left, due)


def hint(store, c):
    """Another company's receipt for the same amount on nearly the same day. It helps the person decide, and never decides for them."""
    same = store.all("SELECT * FROM charges WHERE id!=? AND source='gmail' AND currency=? AND cents=? AND date BETWEEN ? AND ?", c["id"], c["currency"], c["cents"], _plus(c["date"], -CLOSE), _plus(c["date"], CLOSE))
    other = next((x for x in same if not taker(x)), None) if taker(c) else None
    return f"You also have a receipt from {other['company']} for the same amount on {other['date']}, so it may be that one." if other else ""


def _sort(store, sub):
    """(charges to ask about, store charges nobody can compare with a price)."""
    ask, blind = [], []
    said, through = store.get("not_theirs") or [], billing.who(store, sub)
    for c in _since(store, sub):
        own = c["company_key"] == sub["company_key"] and c["currency"] == sub["currency"]
        if own or [sub["id"], c["id"]] in said or [sub["id"], c["company_key"]] in said:
            continue
        if _alike(sub, c):
            ask.append(c)
        elif (by := taker(c)) and (not through or by == through):
            if sub["cents"] and c["currency"] == sub["currency"]:
                # A store may add tax. When nobody knows a store was involved, only the exact price is worth a question.
                if abs(c["cents"] - sub["cents"]) <= (sub["cents"] // 10 if through else 0):
                    ask.append(c)
            elif through:
                blind.append(c)
    return ask, blind


def question(store, sub, charge=None):
    """The oldest charge that might be theirs, or the one asked for. None if there is no such question."""
    asked = _sort(store, sub)[0] if sub["status"] == "cancelled" and sub["confirmed_at"] else []
    return next((c for c in asked if charge in (None, c["id"])), None)


def answer(store, sub, c, yes):
    """What the person says about one charge."""
    store.log("asked about a charge", "yes" if yes else "no", f"{money(c['cents'], c['currency'])} to {c['company']} on {c['date']}", sub["id"])
    if not yes:
        # A store charge says nothing about the next one. A company with another name is another company.
        return store.put("not_theirs", (store.get("not_theirs") or []) + [[sub["id"], c["id"] if taker(c) or brand(c["company_key"]) == brand(sub["company_key"]) else c["company_key"]]])
    if c["currency"] != sub["currency"] and not store.one("SELECT 1 FROM subscriptions WHERE company_key=? AND currency=?", sub["company_key"], c["currency"]):
        store.run("UPDATE subscriptions SET currency=?, cents=? WHERE id=?", c["currency"], c["cents"], sub["id"])
    store.put("theirs", (store.get("theirs") or []) + [c["id"]])
    store.run("UPDATE charges SET company_key=?, company=?, period=? WHERE id=?", sub["company_key"], sub["company"], sub["period_days"], c["id"])


def shown(store, day, sure=True):
    """The last day their statements reach without a hole, starting from `day`. Nothing if none of them is known to show that day.
    A statement counts from the dates printed in it, or else from its first line to its last. `sure` leaves out the ones that were hard to read."""
    until = None
    for s in store.all("SELECT start, end FROM statements WHERE end>=? AND sure>=? ORDER BY start", day, int(sure)):
        if s["start"] > (_plus(until, 1) if until else day):
            break
        until = max(until or "", s["end"])
    return until


def state(store, sub):
    """Has it stopped billing? {kind, text, until}, where kind is again, ask, early, clean, blind, part, mail or unknown."""
    if not sub["confirmed_at"]:
        return None
    out = lambda kind, text, until="": {"kind": kind, "text": text, "until": until}
    if store.one("SELECT 1 FROM leaks WHERE sub_id=? AND kind='after_cancel'", sub["id"]):
        return out("again", "Billed again after cancelling")
    ask, blind = _sort(store, sub)
    if ask:
        c = ask[0]
        return out("ask", f"Is {money(c['cents'], c['currency'])} to {c['company']} on {c['date']} {sub['company']}? Tollbane needs your answer")
    early = [c for c in store.all("SELECT * FROM charges WHERE company_key=? AND currency=? ORDER BY date", sub["company_key"], sub["currency"]) if c["id"] in (store.get("theirs") or [])]
    if early:                                             # they said yes, and it is too early to be a charge after cancelling
        c = early[-1]
        return out("early", f"It took {money(c['cents'], c['currency'])} on {c['date']}, just before it was cancelled. You can ask for that back")
    through, due = billing.STORES.get(billing.who(store, sub), ("",))[0], _plus(sub["next_bill"], GRACE)
    until = shown(store, sub["next_bill"])
    if until and until >= due:
        if blind:
            return out("blind", f"Not sure. Your statement has payments to {through}, and Tollbane can't tell if one was {sub['company']}")
        what = f"{money(sub['cents'], sub['currency'])} charge from {through}" if through and sub["cents"] else f"new charge from {sub['company']}"
        return out("clean", f"No {what} in your statement up to {until}", until)
    if (shown(store, sub["next_bill"], sure=False) or "") >= due:
        return out("part", f"Not sure. Some lines or dates in your statement couldn't be read for certain, so look for {sub['company']} in it yourself, or send it as a CSV file")
    looked = ((store.get("scan") or {}).get("done_at") or "")[:10]
    if looked >= due and store.one("SELECT 1 FROM charges WHERE company_key=? AND source='gmail'", sub["company_key"]):
        return out("mail", f"No new receipt in your Gmail up to {looked}. A bank statement would confirm it")
    last = store.one("SELECT max(end) e FROM statements")["e"]
    return out("unknown", "Not checked yet. " + (f"Your statement may not cover {sub['next_bill']}, when it was due. Send one with a payment on or before that day, or one that prints its dates" if last and last >= due else f"Send a statement from after {due}"))


def scan(store):
    """The leak checks, then the ones that were cancelled. Returns what is new. Each question is asked once."""
    found = leaks.scan(store)
    done = dict(store.get("checked") or [])
    for sub in store.all("SELECT * FROM subscriptions WHERE status='cancelled' AND confirmed_at IS NOT NULL"):
        now = state(store, sub)
        if now["kind"] == "ask":
            for c in _sort(store, sub)[0]:
                text = f"may have charged you {money(c['cents'], c['currency'])} on {c['date']}. Your statement says “{c['company']}”."
                if store.run("INSERT OR IGNORE INTO leaks(sub_id,kind,key,text,at) VALUES(?,'maybe_late',?,?,?)", sub["id"], str(c["id"]), text, store.now()).rowcount:
                    found.append({"sub_id": sub["id"], "kind": "maybe_late", "text": text, "charge": c["id"]})
        elif now["kind"] == "clean" and done.get(sub["id"]) != now["until"]:
            done[sub["id"]] = now["until"]
            store.log("checked after cancelling", "ok", now["text"], sub["id"])
    store.put("checked", list(done.items()))
    return found
