"""Finds subscriptions in Gmail. AI reads the receipts, and plain code keeps only what it can see in the email itself."""
import hashlib
import re
import threading
from datetime import date, datetime, timedelta, timezone

from . import after, billing, leaks, spots
from .ai import AIError, asked
from .db import iso
from .logos import key_of
from .reader import SYMBOLS, company_of, parse_amount, parse_date
from .services import ServiceError

WORDS = "receipt invoice payment paid subscription renew renewal renews renewed trial billing billed membership charged".split()
LOOK = "{" + " ".join(f"subject:{w}" for w in WORDS) + ' "next billing date" "auto-renew" "your subscription" '
LOOK += 'subject:premium subject:expires subject:expiring subject:"your plan" subject:"price change" subject:"price increase" subject:"new price" '
LOOK += '"your trial" "trial period" "trial ends" "trial will end" "trial has started" "payment failed" "payment was declined" "payment was unsuccessful"}'
DAYS, MOST, BATCH, LETTERS = 400, 600, 20, 2500
LOOKS_FOR = 4                                             # goes up when a scan learns to find more, so old emails are read once more
MONEY = re.compile(r"(?:[$£€₦]|\b[A-Z]{3}\b)\s?\d[\d,]*(?:\.\d{1,2})?|\d[\d,]*(?:\.\d{1,2})?\s?(?:[$£€₦]|\b(?:USD|GBP|EUR|NGN|CAD|AUD|INR|ZAR|KES|GHS)\b)")
WORTH = re.compile(r"\btrial\b|\bsubscription|\bmembership|\brenew|\bpremium\b|\byour plan\b|\bprice (?:change|increase)|\bnew price|\bpayment (?:failed|declined|was)", re.I)
AGAIN = {"done": timedelta(days=7), "failed": timedelta(days=1), "stopped": timedelta(minutes=2)}
AT_ONCE = threading.Semaphore(3)                          # scans running at the same time, for everybody together
SAME = 4                                                  # days between a receipt and the same charge on a statement


class Scanner:
    def __init__(self, store, cfg, services, tell):
        self.store, self.cfg, self.services, self.tell = store, cfg, services, tell
        self.thread, self.alone = None, False

    @property
    def busy(self):
        return bool(self.thread and self.thread.is_alive())

    @property
    def state(self):
        now = self.store.get("scan") or {}
        if now.get("state") == "running" and not self.busy:
            now["state"] = "stopped"                      # Tollbane restarted in the middle
        return now

    def due(self):
        """Is it time to look again without being asked?"""
        last = self.state
        if last and last["state"] == "done" and self.services.gmail and set(self.services.gmail.addresses) - set(last.get("boxes") or self.services.gmail.addresses):
            return True                                   # it was connected just as the last scan ended
        if not last or last["state"] == "running" or not self.store.get("weekly", True):
            return False                                  # the very first look starts when Gmail is connected
        if last["at"] <= iso(self.store.clock() - AGAIN[last["state"]]) or last["state"] == "done" and self.store.get("looks_for", 1) < LOOKS_FOR:
            return True
        # Something was cancelled: look right after the day it would have been charged.
        today = self.store.now()[:10]
        for sub in self.store.all("SELECT next_bill FROM subscriptions WHERE status='cancelled'"):
            day = (date.fromisoformat(sub["next_bill"]) + timedelta(days=leaks.GRACE + 1)).isoformat()
            if last["at"][:10] < day <= today:
                return True
        return False

    def next_day(self):
        """When the next scan starts by itself, or None."""
        last = self.state
        if last.get("state") != "done" or not self.store.get("weekly", True):
            return None
        return (datetime.strptime(last["at"], "%Y-%m-%dT%H:%M:%SZ") + AGAIN["done"]).date()

    def start(self, background=True, alone=False):
        """Returns False if there is nothing to scan with, or a scan is already running."""
        if self.busy or not (self.services.gmail and self.services.gmail.address and self.services.ai):
            return False
        self.alone = alone                                # nobody asked for this one, so stay quiet if there is nothing new
        self._put(state="running", read=0, total=0, found=0, at=self.store.now(), note="")
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        if not background:
            self.thread.join()
        return True

    def _put(self, **new):
        self.store.put("scan", {**(self.store.get("scan") or {}), **new})

    def _run(self):
        try:
            with AT_ONCE:
                self._scan()
        except (ServiceError, AIError) as err:
            self.store.log("Gmail scan stopped", "error", str(err))
            self._put(state="failed", note=str(err) if isinstance(err, ServiceError) else "Tollbane’s AI is paused for the moment, so receipts can’t be read. Nothing is lost, and it tries again by itself every day."
                      if "paused" in str(err) else "Tollbane has used its AI allowance for today. Please try again tomorrow."
                      if "limit" in str(err) else "The receipts couldn't be read. Please try again.")
        except Exception as err:                          # a strange email must not end in silence
            self.store.log("Gmail scan stopped", "error", type(err).__name__)
            self._put(state="failed", note="Something went wrong while reading. Please try again.")

    def _scan(self):
        if self.store.get("looks_for", 1) < LOOKS_FOR:
            self.store.run("DELETE FROM mail_seen")
            for row in self.store.all("SELECT * FROM spotted"):
                if leaks.brand(row["company_key"]) != row["company_key"]:       # it was saved under a longer name, so it is found again
                    self.store.run("DELETE FROM reminders WHERE id=? AND done=0", row["reminder"])
                    self.store.run("DELETE FROM spotted WHERE id=?", row["id"])
            self.store.run("DELETE FROM clues WHERE kind IN ('fee','place')")
            self.store.put("looks_for", LOOKS_FOR)
        self.spotted, asked.names = set(), set()
        looked, trouble, notes, new, self.total, self.count = set(), [], [], 0, 0, 0
        while box := next((b for b in self.services.gmail.boxes if b.address not in looked), None):      # one may be added in the meantime
            looked.add(box.address)
            try:
                found, unread = self._look(box)
                new += found
                notes += [f"{unread} emails couldn't be opened."] if unread else []
            except ServiceError as err:                   # the others can still be read
                trouble.append(err)
                notes.append(f"{box.address} couldn't be read. {err}.")
                self.store.log("Gmail scan stopped", "error", f"{box.address}: {err}")
        if trouble and len(trouble) == len(looked):
            raise trouble[0]
        self._put(done_at=self.store.now())               # so a subscription with only old receipts counts as over
        found = after.scan(self.store)
        subs = len({f["sub_id"] for f in found})
        self._put(state="done", read=self.total, found=subs, note=" ".join(notes), boxes=sorted(looked))
        self.store.log("Gmail scanned", "ok", f"{self.total} emails checked, {new} charges and {len(self.spotted - {None})} trials or plans found. Only company, price and date are kept."
                       + (f" Read by {' and '.join(sorted(asked.names))}." if asked.names else ""))
        self.tell(found, [s for s in spots.visible(self.store) if s["id"] in self.spotted], self.total, self.alone)

    def _look(self, gmail):
        """Reads one Gmail. Returns how many charges were new, and how many emails couldn't be opened."""
        ids = gmail.search(f"newer_than:{DAYS}d -in:chats -from:me {LOOK}", MOST, patient=True)
        seen = {r["id"] for r in self.store.all("SELECT id FROM mail_seen")}
        ids = [i for i in ids if i not in seen]
        self.total += len(ids)
        self._put(total=self.total)
        batch, unread, new = [], 0, 0

        def one_more():
            self.count += 1
            if self.count % 5 == 0:
                self._put(read=self.count)
        for got in gmail.read_many(ids, one_more):
            if isinstance(got, ServiceError):
                unread += 1
                if got.slow or got.code in (0, 401, 403) and unread > 10:
                    raise got                             # Gmail is not answering, so stop asking
                continue
            words = got["subject"] + " " + got["text"][:LETTERS]
            if not MONEY.search(words) and not WORTH.search(words):
                self._remember([got])
                continue
            batch.append(got)
            if len(batch) == BATCH:
                new += self._read(batch)
                batch = []
        if batch:
            new += self._read(batch)
        return new, unread

    def _read(self, batch):
        said = self.services.ai.read_receipts([{"from": m["from"][:120], "subject": m["subject"][:200], "sent": _day(m).isoformat(), "text": m["text"][:LETTERS]} for m in batch])
        new = 0
        with self.store.tx():
            for r in said:
                m = batch[r["email"] - 1] if 1 <= r["email"] <= len(batch) else None
                new += bool(m and self._keep(m, r))
            self._remember(batch)
        return new

    def _remember(self, messages):
        for m in messages:
            self.store.run("INSERT OR IGNORE INTO mail_seen VALUES(?)", m["id"])

    def _keep(self, m, r):
        """Saves one receipt if the email itself shows the company and the price. Trials and plans are saved apart."""
        text = f"{m['from']}\n{m['subject']}\n{m['text'][:LETTERS]}"
        amount, currency = parse_amount(r["amount"]), r["currency"].upper()
        shown = bool(amount and amount[0] and _shows_price(text, amount[0], currency))
        full = r["company"][:60].strip()
        company, key = company_of(re.split(r"\s+[-–—|]\s+|:\s", full)[0] or full)      # "Lucie: Your Personal AI" is Lucie
        if key == "unknown" or key not in re.sub(r"[^a-z0-9+]", "", text.lower()):
            return False
        day, cents = _day(m), amount[0] if shown else None
        period = min(leaks.NAMES, key=lambda d: abs(d - r["every_days"])) if r["every_days"] > 0 else 0
        if r["kind"] == "charge" and not (shown and period):
            return False                                  # a one-off purchase is nobody's business
        plain = key
        key = billing.owner_key(self.store, key, m["box"], day)
        if r["kind"] not in ("charge", "ended") or r["kind"] == "charge":
            billing.learn(self.store, m, company, key, day, r["kind"] == "charge")
        if key_of(full) != plain and billing.biller(m, text) in ("apple", "google"):
            billing.note(self.store, leaks.brand(key), "app", full, day)
        if r["kind"] != "charge":
            self._spot(r, company, key.partition("#")[2], day, f"{m['subject']}\n{m['text'][:LETTERS]}", cents, currency, period)
            return False
        if key != plain and self.store.one("SELECT 1 FROM charges WHERE company_key=? AND currency=? AND cents=? AND date=?", plain, currency, cents, day.isoformat()):
            return False                                  # the same receipt, forwarded to another of their addresses
        near = (key, currency, cents, (day - timedelta(days=SAME)).isoformat(), (day + timedelta(days=SAME)).isoformat())
        if self.store.one("SELECT 1 FROM charges WHERE company_key=? AND currency=? AND cents=? AND date BETWEEN ? AND ?", *near):
            return False                                  # the same payment, from a statement or a second email
        print_ = hashlib.sha256(f"gmail|{m['id']}|{cents}|{currency}".encode()).hexdigest()
        return self.store.run("INSERT OR IGNORE INTO charges(date,company_key,company,raw,cents,currency,fingerprint,source,period) VALUES(?,?,?,?,?,?,?,'gmail',?)",
                              day.isoformat(), key, company, "Receipt in Gmail", cents, currency, print_, period).rowcount

    def _spot(self, r, company, box, sent, text, cents, currency, period):
        """A trial, renewal, price rise, plan, failed payment, or the end of one."""
        ends = spots.end_day(text, sent, parse_date(r["date"]), r["in_days"])
        kind = "renewal" if r["kind"] == "upcoming" else r["kind"]
        if kind == "renewal" and not ends:
            kind = "plan"                                 # they have it, but nobody knows when it is charged
        if not spots.says(kind, text):
            return
        self.spotted.add(spots.add(self.store, kind, company, sent, ends if kind in ("trial", "renewal", "price_up") else None, cents, currency, period, box))


def _day(m):
    return datetime.fromtimestamp(m["at"], timezone.utc).date()


def _shows_price(text, cents, currency):
    """True if this exact price, in this currency, is printed in the email."""
    if not re.fullmatch(r"[A-Z]{3}", currency):
        return False
    signs = [s for s, code in SYMBOLS.items() if code == currency] + (["$"] if currency in ("CAD", "AUD", "NZD", "SGD") else [])
    for m in re.finditer(r"\d[\d,]*(?:\.\d{1,2})?", text):
        value = parse_amount(m[0])
        around = text[max(0, m.start() - 5):m.end() + 5]
        if value and value[0] == cents and (currency in around.upper() or any(s in around for s in signs)):
            return True
    return False
