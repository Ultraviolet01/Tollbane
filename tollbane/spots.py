"""Things seen in Gmail that are not a payment: trials, renewals, price rises, plans and failed payments.

AI points at them. Plain code keeps only the company, price and date it can see in the email itself, and a missing
price or date stays missing.
"""
import re
from datetime import date, timedelta

from .leaks import brand, money
from .reader import company_of

# What the email has to say, whatever AI thinks of it.
PROOF = {"trial": r"\btrial", "renewal": r"\brenew|\bcharge|\bbill|\bpayment|\btrial",
         "price_up": r"\bprice|\bpricing|\brate|\bcost|\bfee",
         "plan": r"\bplan\b|\bsubscri(?:ption|bed|ber)|\bmember|\bpremium\b|\bpro\b|\bplus\b",
         "failed": r"\bfail|\bdeclin|\bunsuccessful|\bunable\b|\bcould\s?n.t\b|\bcould not\b|\bproblem\b|\bpast due\b|\boverdue\b|\bupdate your (?:payment|card|billing)",
         "ended": r"\bcancel|\bended\b|\bexpired\b|\bterminated\b"}
KEEP = {"plan": 400, "failed": 60, "price_up": 90, "trial": 45}     # days to show one that has no end date
AFTER, SAME, AHEAD = 14, 100, 400        # days: a finished trial stays, two emails are about the same trial, the furthest end date
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split(), 1)} | {"a": 1, "an": 1, "thirty": 30}
UNITS = {"hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}


def add(store, kind, company, seen, ends=None, cents=None, currency="", period=0, box=""):
    """Saves one, or adds to what an earlier email said. Returns its id if it is worth telling the person about."""
    key = brand(company_of(company)[1] + (f"#{box}" if box else ""))
    new = {"company": company, "seen": seen.isoformat(), "ends": ends.isoformat() if ends else "", "cents": cents, "currency": currency if cents else "", "period": period}
    with store.tx():
        old = store.one("SELECT * FROM spotted WHERE company_key=? AND kind=?", key, kind)
        if not old:
            spot = store.run("INSERT INTO spotted(kind,company_key,company,seen,ends,cents,currency,period) VALUES(?,?,?,?,?,?,?,?)", kind, key, *new.values()).lastrowid
        else:
            spot, was = old["id"], {k: old[k] for k in new}
            newer, older = (new, was) if new["seen"] >= was["seen"] else (was, new)
            merged = dict(newer)
            if (date.fromisoformat(newer["seen"]) - date.fromisoformat(older["seen"])).days <= SAME:
                if not merged["cents"]:
                    merged.update(cents=older["cents"], currency=older["currency"], period=merged["period"] or older["period"])
                if not merged["ends"] and older["ends"] >= merged["seen"]:
                    merged["ends"] = older["ends"]
            elif newer is new:
                store.run("UPDATE spotted SET done=0 WHERE id=?", spot)            # a new one, long after the last
            if merged == was:
                return None
            store.run(f"UPDATE spotted SET {','.join(k + '=?' for k in merged)} WHERE id=?", *merged.values(), spot)
        row = store.one("SELECT * FROM spotted WHERE id=?", spot)
        _remind(store, row)
        return spot if any(r["id"] == spot for r in visible(store)) else None


def price(row):
    return money(row["cents"], row["currency"]) if row["cents"] else ""


def _remind(store, row):
    """A warning two days before the money goes."""
    today = store.now()[:10]
    if row["kind"] not in ("trial", "renewal", "price_up") or not row["ends"] or row["ends"] < today:
        return
    due, cost = max(today, (date.fromisoformat(row["ends"]) - timedelta(days=2)).isoformat()), price(row)
    text = {"trial": f"Your {row['company']} trial ends on {row['ends']}" + (f". Then it charges {cost}." if cost else ". The price isn't shown."),
            "renewal": f"{row['company']} will charge you{f' {cost}' if cost else ''} on {row['ends']}.",
            "price_up": f"{row['company']} goes up{f' to {cost}' if cost else ' in price'} on {row['ends']}."}[row["kind"]] + " Cancel before then if you don't want it."
    old = store.one("SELECT * FROM reminders WHERE id=?", row["reminder"]) if row["reminder"] else None
    if old and (old["text"] == text or old["done"] and row["ends"] in old["text"]):
        return
    if old and not old["done"]:
        store.run("UPDATE reminders SET due=?, text=? WHERE id=?", due, text, old["id"])
    else:
        new = store.run("INSERT INTO reminders(sub_id,kind,due,text) VALUES(NULL,'trial',?,?)", due, text).lastrowid
        store.run("UPDATE spotted SET reminder=? WHERE id=?", new, row["id"])
        store.log("trial guard set", "ok", f"{row['company']} {row['ends']}")


def _subs(store, key):
    return [s for s in store.all("SELECT * FROM subscriptions ORDER BY cents DESC") if brand(s["company_key"]) == key]


def over(store, row):
    """True once it no longer matters: dismissed, cancelled, paid or long ago."""
    if row["done"]:
        return True
    today, seen, key = store.now()[:10], row["seen"], row["company_key"]
    plus = lambda day, n: (date.fromisoformat(day) + timedelta(days=n)).isoformat()
    if row["ends"]:
        if plus(row["ends"], AFTER if row["kind"] == "trial" else 0) < today:
            return True
    elif plus(seen, KEEP.get(row["kind"], 0)) < today:
        return True
    if store.one("SELECT 1 FROM spotted WHERE company_key=? AND kind='ended' AND seen>=?", key, seen):
        return True
    if any(s["status"] in ("waiting", "not_proven") or s["status"] == "cancelled" and s["confirmed_at"] >= seen for s in _subs(store, key)):
        return True                                       # it is already on the list as that
    if row["kind"] == "price_up" and not row["cents"]:
        return False
    since = "date>=?" if row["kind"] == "failed" else "date>?"               # a card can fail and then work on the same day
    paid = store.all(f"SELECT company_key FROM charges WHERE {since} AND cents>=?", seen, row["cents"] if row["kind"] == "price_up" else 0)
    return any(brand(c["company_key"]) == key for c in paid)


def visible(store):
    """What to show, soonest first."""
    rows = []
    for row in store.all("SELECT * FROM spotted WHERE kind!='ended' ORDER BY ends='', ends, seen DESC"):
        known = any(s["status"] != "cancelled" and s["cents"] for s in _subs(store, row["company_key"]))
        if not over(store, row) and not (known and row["kind"] in ("plan", "renewal", "failed")):
            rows.append(row)
    trials = {r["company_key"] for r in rows if r["kind"] in ("trial", "renewal")}
    return [r for r in rows if r["kind"] != "plan" or r["company_key"] not in trials]


def outdated(store, reminder):
    """A reminder about a trial that has been dealt with in the meantime."""
    row = store.one("SELECT * FROM spotted WHERE reminder=?", reminder["id"])
    return bool(row and over(store, row))


def dismiss(store, row):
    store.run("UPDATE spotted SET done=1 WHERE id=?", row["id"])
    store.log("choice", "keep", row["company"])


def subscription(store, row, currency):
    """The person wants to cancel it, so it becomes a subscription, which everything after this knows how to handle."""
    old = next((s for s in _subs(store, row["company_key"]) if s["status"] != "cancelled"), None)
    if old:
        return old
    period = row["period"] or 30
    after = row["ends"] or (date.fromisoformat(row["seen"]) + timedelta(days=period)).isoformat()
    args = (row["cents"] or 0, row["currency"] or currency, period, row["seen"], after)
    key = company_of(row["company"])[1] + "".join(row["company_key"].partition("#")[1:])
    past = store.one("SELECT * FROM subscriptions WHERE company_key=? AND currency=?", key, args[1])
    if past:                                              # cancelled before, and started again
        store.run("UPDATE subscriptions SET cents=?, currency=?, period_days=?, last_charge=?, next_bill=?, status='active', route=NULL, requested_at=NULL, confirmed_at=NULL, confirmed_by=NULL WHERE id=?", *args, past["id"])
        return store.sub(past["id"])
    return store.sub(store.run("INSERT INTO subscriptions(company_key,company,cents,currency,period_days,last_charge,next_bill) VALUES(?,?,?,?,?,?,?)",
                               key, row["company"], *args).lastrowid)


# checking the email ----------------------------------------------------------------------------------

INVITED = r"\b(?:start|try|claim|get|activate|begin)\b[^.\n]{0,40}\b(?:free|trial)\b"
HAS_IT = (r"\btrial\b[^.\n]{0,50}\b(?:has (?:started|begun|been)|started|is (?:active|ending|about)|ends?|ending|expires?|expiring|will (?:end|expire|convert|renew)|is over)\b"
          r"|\b(?:welcome|started|activated|enjoy|remaining|left|signed up|joined|thanks for)\b[^.\n]{0,50}\btrial\b")


def says(kind, text):
    if kind == "trial" and re.search(INVITED, text, re.I) and not re.search(HAS_IT, text, re.I):
        return False                                      # an advert for a trial, not a trial
    return bool(re.search(PROOF[kind], text, re.I))


def end_day(text, sent, day, in_days):
    """The end date, if the email shows it: as a date, or as a number of days."""
    if day and sent <= day <= sent + timedelta(days=AHEAD):
        if _shows_day(text, day):
            return day
        in_days = (day - sent).days if in_days < 0 else in_days                    # it did the sum itself, so check the sum
    if in_days > 0 or in_days == 0 and re.search(r"\btoday\b", text, re.I):
        if in_days == 1 and re.search(r"\btomorrow\b", text, re.I) or in_days == 0:
            return sent + timedelta(days=in_days)
        for number, unit in re.findall(r"\b(\d{1,3}|[a-z]+)[\s-]+(?:free[\s-]+)?(hour|day|week|month|year)s?\b", text.lower()):
            n = int(number) if number.isdigit() else NUMBERS.get(number, 0)
            if n and abs(n * UNITS[unit] - in_days) <= (1 if unit in ("month", "year") else 0):
                return sent + timedelta(days=in_days)
    return None


def _shows_day(text, d):
    month = MONTHS[d.month - 1]
    named = rf"\b{month}[a-z]*\.?\s+0?{d.day}(?:st|nd|rd|th)?\b(?!:)|\b0?{d.day}(?:st|nd|rd|th)?\s+(?:of\s+)?{month}"
    a, b, y = f"0?{d.day}", f"0?{d.month}", rf"(?:{d.year}|{d.year % 100:02d})"
    numbers = rf"\b{d.year}[-/.]{b}[-/.]{a}\b|\b(?:{a}[-/.]{b}|{b}[-/.]{a})[-/.]{y}\b"
    return bool(re.search(named, text, re.I) or re.search(numbers, text))
