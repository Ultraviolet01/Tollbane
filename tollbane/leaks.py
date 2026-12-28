"""The leak checks. Plain arithmetic on saved charges, no AI."""
import re
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

PERIODS = [(7, 6, 8), (14, 13, 15), (30, 26, 35), (91, 85, 98), (365, 350, 380)]
NAMES = {7: "week", 14: "2 weeks", 30: "month", 91: "3 months", 365: "year"}
TIMES = {7: 52, 14: 26, 30: 12, 91: 4, 365: 1}       # in a year
GRACE = 3            # days a charge can take to post
SIGNS = {"USD": "$", "GBP": "£", "EUR": "€", "NGN": "₦"}


def money(cents, currency):
    sign = SIGNS.get(currency)
    return f"{sign}{cents / 100:,.2f}" if sign else f"{cents / 100:,.2f} {currency}"


def totals(subs, currency):
    """What they cost in a year, one amount for each currency: [cents, currency], the person's own first."""
    sums = {}
    for s in subs:
        sums[s["currency"]] = sums.get(s["currency"], 0) + yearly(s)
    return sorted(([cents, c] for c, cents in sums.items() if cents), key=lambda x: (x[1] != currency, -x[0]))


def total(subs, currency):
    return " + ".join(money(*x) for x in totals(subs, currency))


def brand(key):
    """"spotifypremium" and "spotify" are the same company. The same company on another Gmail (after the #) is another subscription."""
    key, on, box = key.partition("#")
    return re.sub(r"(?<=\w{3})(?:pro|professional|premium|plus|standard|basic|individual|family|teams?|business|personal|unlimited|pbc)$", "", key) + on + box


def price(sub):
    """A trial can become a subscription before anyone knows what it costs."""
    return f"{money(sub['cents'], sub['currency'])} a {NAMES[sub['period_days']]}" if sub["cents"] else "Price not shown"


def yearly(sub):
    return sub["cents"] * TIMES[sub["period_days"]]


def _d(text):
    return date.fromisoformat(text)


def _period(gaps):
    if not gaps:
        return None
    middle = median(gaps)
    for days, low, high in PERIODS:
        if low <= middle <= high and sum(low <= g <= high for g in gaps) * 3 >= len(gaps) * 2:
            return days
    return None


def analyse(charges):
    """Looks at one company's charges, oldest first. Returns None if it isn't a subscription."""
    doubles, main = [], []
    for c in charges:
        if main and c["cents"] == main[-1]["cents"] and c["cents"] > 0 \
                and (_d(c["date"]) - _d(main[-1]["date"])).days <= GRACE:
            doubles.append((main[-1], c))
        else:
            main.append(c)
    trial = None
    if len(main) >= 2 and main[0]["cents"] <= max(100, main[1]["cents"] // 10) \
            and main[1]["cents"] > main[0]["cents"] \
            and 2 <= (_d(main[1]["date"]) - _d(main[0]["date"])).days <= 95:
        trial, main = main[0], main[1:]
    gaps = [(_d(b["date"]) - _d(a["date"])).days for a, b in zip(main, main[1:])]
    period = _period(gaps)
    steady = all(a["cents"] and 0.6 <= b["cents"] / a["cents"] <= 1.67 for a, b in zip(main, main[1:]))
    changes = sum(a["cents"] != b["cents"] for a, b in zip(main, main[1:]))
    # Groceries can be regular too, but their amount moves nearly every time.
    fixed = changes <= max(1, len(gaps) // 3)
    if not (period and steady and fixed):
        if not (trial and len(main) == 1):
            return None
        period = 30
    rise = None
    for a, b in zip(main, main[1:]):
        if b["cents"] > a["cents"] * 1.03:             # small moves are tax or exchange rates
            rise = (a, b)
    return {"main": main, "trial": trial, "doubles": doubles, "period": period, "rise": rise}


def _told(charges):
    """A receipt that says "monthly" or "yearly" is enough, even if there is only one."""
    last = charges[-1]
    if last["period"]:
        return {"main": charges, "trial": None, "doubles": [], "period": last["period"], "rise": None}


def scan(store):
    """Updates subscriptions and returns new leaks. A leak is reported once."""
    groups = defaultdict(list)
    for c in store.all("SELECT * FROM charges ORDER BY date, id"):
        groups[c["company_key"], c["currency"]].append(c)
    new = []
    with store.tx():
        for (key, currency), charges in groups.items():
            found = analyse(charges) or _told(charges)
            old = store.one("SELECT * FROM subscriptions WHERE company_key=? AND currency=?", key, currency) \
                or next((s for s in store.all("SELECT * FROM subscriptions WHERE cents=0") if brand(s["company_key"]) == brand(key)), None)     # it began as a trial with no price
            if not found and not old:
                continue
            last = found["main"][-1] if found else charges[-1]
            period = found["period"] if found else old["period_days"]
            next_bill = (_d(last["date"]) + timedelta(days=period)).isoformat()
            if not old:
                sub_id = store.run(
                    "INSERT INTO subscriptions(company_key,company,cents,currency,period_days,last_charge,next_bill) "
                    "VALUES(?,?,?,?,?,?,?)", key, last["company"], last["cents"], currency, period,
                    last["date"], next_bill).lastrowid
            else:
                sub_id = old["id"]
                store.run("UPDATE subscriptions SET company_key=?, cents=?, currency=?, period_days=?, last_charge=?, next_bill=? WHERE id=?",
                          key, last["cents"], currency, period, last["date"], next_bill, sub_id)
            sub = store.sub(sub_id)
            for kind, k, text in _leaks(sub, found, charges, _covered(store, charges)):
                if store.run("INSERT OR IGNORE INTO leaks(sub_id,kind,key,text,at) VALUES(?,?,?,?,?)",
                             sub_id, kind, k, text, store.now()).rowcount:
                    store.log("leak found", kind, f"{sub['company']}: {text}", sub_id)
                    new.append({"sub_id": sub_id, "kind": kind, "text": text})
    return new


def _covered(store, charges):
    """The last day Tollbane knows about for this company. Gmail only counts if its receipts arrive there."""
    mail = (store.get("scan") or {}).get("done_at") if any(c["source"] == "gmail" for c in charges) else None
    days = [store.one("SELECT max(end) e FROM statements")["e"], (mail or "")[:10]]
    return max((d for d in days if d), default=None)


def _leaks(sub, found, charges, covered):
    if sub["confirmed_at"]:
        limit = _d(sub["confirmed_at"][:10]) + timedelta(days=GRACE)
        for c in charges:
            if _d(c["date"]) > limit:
                yield ("after_cancel", c["date"], f"charged you {money(c['cents'], c['currency'])} on {c['date']}, "
                       f"after it confirmed cancelling on {sub['confirmed_at'][:10]}.")
        return
    if not found:
        return
    stale = covered and _d(sub["last_charge"]) + timedelta(days=sub["period_days"] * 1.5) < _d(covered)
    if stale:
        return                                          # it already stopped by itself
    for a, b in found["doubles"]:
        yield ("duplicate", b["date"], f"charged {money(b['cents'], b['currency'])} twice "
               f"({a['date']} and {b['date']}).")
    if found["rise"]:
        a, b = found["rise"]
        yield ("price_rise", b["date"], f"went up from {money(a['cents'], a['currency'])} to "
               f"{money(b['cents'], b['currency'])} on {b['date']}.")
    if found["trial"]:
        first = found["main"][0]
        yield ("trial", first["date"], f"looks like a trial that became paid: "
               f"{money(found['trial']['cents'], sub['currency'])} on {found['trial']['date']}, then "
               f"{money(first['cents'], sub['currency'])} on {first['date']}.")
    if sub["status"] == "active":
        yield ("still_using", "once", f"charges {money(sub['cents'], sub['currency'])} every "
               f"{NAMES[sub['period_days']]}. Are you still using it?")


def watch_state(store, sub):
    """Honest answer to 'has it stopped billing?'"""
    if not sub["confirmed_at"]:
        return None
    if store.one("SELECT 1 FROM leaks WHERE sub_id=? AND kind='after_cancel'", sub["id"]):
        return "Billed again after cancelling"
    covered = store.one("SELECT max(end) e FROM statements")["e"]
    due = (_d(sub["next_bill"]) + timedelta(days=GRACE)).isoformat()
    if covered and covered >= due:
        return f"No new charge in your statement up to {covered}"
    looked = ((store.get("scan") or {}).get("done_at") or "")[:10]
    if looked >= due and store.one("SELECT 1 FROM charges WHERE company_key=? AND source='gmail'", sub["company_key"]):
        return f"No new receipt in your Gmail up to {looked}. A bank statement would confirm it"
    return "Not checked yet. Send me a statement from after " + due
