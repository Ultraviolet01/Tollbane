"""Turns a bank statement (CSV or PDF) into charges. The file is never written to disk."""
import csv
import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR", "₦": "NGN"}
NOISE = {"payment", "purchase", "pos", "card", "debit", "recurring", "subscription", "online", "web",
         "to", "from", "ref", "inc", "ltd", "llc", "co", "com", "www", "bill", "the", "visa",
         "mastercard", "autopay", "ach", "direct", "help", "monthly", "membership", "trial",
         "ab", "gmbh", "bv", "pte", "plc", "corp", "limited"}


class StatementError(Exception):
    """A problem the user can fix; the message is shown to them."""


@dataclass
class Row:
    date: str
    raw: str
    company: str
    key: str
    cents: int
    currency: str
    fingerprint: str = ""


@dataclass
class Statement:
    rows: list
    start: str
    end: str
    skipped: int = 0
    notes: list = field(default_factory=list)
    sure: bool = True                                     # every line was read, and every date only one way
    last: str = ""                                        # the last day with something on it. `end` can be later, when the file says so


DAY = r"(?<!\d)(?:20\d\d-\d\d?-\d\d?|\d\d?-\d\d?-20\d\d)(?!-?\d)"
CODE = r"\b((?:code|otp|pin|passcode|password)\b[^\n\d]{0,24})(?=[\w-]*\d)[\w-]{4,12}\b"


def mask(text):
    """Hide long digit runs (card and account numbers), keeping the last four. A date is not one."""
    return re.sub(rf"({DAY})|\d(?:[ -]?\d){{7,}}", lambda m: m[1] or "****" + re.sub(r"\D", "", m[0])[-4:], text)


def hide(text):
    """What an AI service gets to see of an email: no card or account numbers, codes, addresses of people, or links that could open something."""
    text = re.sub(r"(?i)\bhttps?://(?:[^\s/@]*@)?([\w.-]+)[^\s<>\"')\]]*", r"\1", text)
    text = re.sub(r"[\w.+%-]+@([\w-]+(?:\.[\w-]+)+)", r"[hidden]@\1", text)
    return re.sub(CODE, r"\1****", mask(text), flags=re.I)


def hide_names(text, names, company=""):
    """Hides the person's own names, except a word that is also in the company's name."""
    names = {n for n in names if len(n) > 2 and n.isalpha() and n.lower() not in company.lower()}
    return re.sub(rf"\b(?:{'|'.join(map(re.escape, sorted(names)))})\b", "[name]", text, flags=re.I) if names else text


def parse_amount(text):
    """Returns (cents, direction) where direction is -1, +1 or 0 when there is no sign."""
    t = text.strip().upper().replace("−", "-")
    m = re.search(r"\d[\d,]*(?:\.\d{1,2})?|\.\d{1,2}", t)
    if not m or len(re.findall(r"\d[\d,]*(?:\.\d+)?", t)) != 1:
        return None
    whole, _, frac = m[0].replace(",", "").partition(".")
    cents = int(whole or 0) * 100 + int((frac + "00")[:2])
    if "-" in t or (t.startswith("(") and t.endswith(")")) or re.search(r"\bDR\b", t):
        return cents, -1
    if "+" in t or re.search(r"\bCR\b", t):
        return cents, 1
    return cents, 0


def parse_date(text, order="DMY"):
    t = text.strip().split("T")[0]
    m = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.match(r"(\d{1,2})[ -/.]([A-Za-z]{3})[a-z]*[ -/.,]+(\d{2,4})", t)
        if m and m[2].lower() in MONTHS:
            return date(_year(m[3]), MONTHS.index(m[2].lower()) + 1, int(m[1]))
        m = re.match(r"([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})", t)
        if m and m[1].lower() in MONTHS:
            return date(int(m[3]), MONTHS.index(m[1].lower()) + 1, int(m[2]))
        m = re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", t)
        if m:
            a, b = int(m[1]), int(m[2])
            day, month = (a, b) if order == "DMY" else (b, a)
            return date(_year(m[3]), month, day)
    except ValueError:
        return None
    return None


def _year(text):
    return int(text) + 2000 if len(text) == 2 else int(text)


def date_order(samples, default):
    """31/12/2026 settles day-first; 12/31/2026 settles month-first."""
    first = second = False
    for s in samples:
        m = re.match(r"\s*(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}", s)
        if m:
            first |= int(m[1]) > 12
            second |= int(m[2]) > 12
    if first and second:
        raise StatementError("The dates in this file mix day-first and month-first, so I can't read them safely.")
    if first or second:
        return ("DMY" if first else "MDY"), True
    return default, not any(re.match(r"\s*\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}", s) for s in samples)


def company_of(raw):
    t = re.sub(r"^(SQ|TST|PAYPAL|PP|SP|PY|GOOGLE|APPLE\.COM/BILL)\s?\*\s?", "", raw.strip(), flags=re.I)
    t = re.sub(r"\.(com|net|org|io|co|tv|app)\b(/\S*)?", " ", t, flags=re.I)
    words = [w for w in re.split(r"[^A-Za-z0-9+&']+", t) if w]
    keep = []
    for w in words:
        if w.lower() in NOISE:
            continue
        if re.search(r"\d", w) and (len(w) > 3 or w.isdigit()):
            if keep:
                break
            continue
        keep.append(w)
        if len(keep) == 2:
            break
    name = " ".join(keep) or raw.strip()[:30]
    if name.isupper() or name.islower():
        name = name.title()
    return name, re.sub(r"[^a-z0-9+]", "", name.lower()) or "unknown"


ONE_DAY = r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[ -][A-Za-z]{3,9}[ -,]{1,2}\d{2,4}|[A-Za-z]{3,9} \d{1,2},? \d{4})"
PERIOD = [rf"\b(?:statement|transactions?|period|date range)\b[^\d\n]{{0,40}}?({ONE_DAY})\s*(?:to|until|through|and|-|–|—)\s*({ONE_DAY})",
          rf"\b(?:start|from|opening) date\b[^\d\n]{{0,10}}?({ONE_DAY})[^\d]{{0,40}}?\b(?:end|to|closing) date\b[^\d\n]{{0,10}}?({ONE_DAY})"]
NUMBERS = r"\s*\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"


def period(text, order, settled, days):
    """The first and last day the file says it covers, or None. It must fit every line in it, or it is about something else."""
    for pattern in PERIOD:
        for m in re.finditer(pattern, text, re.I):
            try:
                way, certain = date_order(m.groups(), order)
            except StatementError:
                continue
            if any(re.match(NUMBERS, g) for g in m.groups()) and (way != order if settled else not certain):
                continue
            first, last = parse_date(m[1], way), parse_date(m[2], way)
            if first and last and first <= min(days) and max(days) <= last and (last - first).days <= 400:
                return first, last
    return None


def _finish(found, skipped, notes, days=(), said=None, sure=True):
    if not found:
        raise StatementError("I couldn't find any charges in that file.")
    seen, rows = Counter(), []
    for day, raw, cents, currency in found:
        raw = mask(raw)
        company, key = company_of(raw)
        base = f"{day}|{raw}|{cents}|{currency}"
        seen[base] += 1       # two identical charges on one day are both real
        digest = hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()
        rows.append(Row(day.isoformat(), raw, company, key, cents, currency, digest))
    days = sorted({*days, *(day for day, *_ in found)})
    first, last = said or (days[0], days[-1])
    return Statement(rows, first.isoformat(), last.isoformat(), skipped, notes, sure and not skipped, days[-1].isoformat())


def _pick(header, *names):
    for n in names:
        for i, h in enumerate(header):
            if n == h or (len(n) > 3 and n in h):
                return i
    return None


def read_csv(data, currency, order):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    delimiter = max(",;\t", key=text[:4000].count)
    table = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    for start, line in enumerate(table[:30]):
        head = [c.strip().lower() for c in line]
        d = _pick(head, "date", "transaction date", "posted")
        n = _pick(head, "description", "narration", "merchant", "details", "payee", "name", "memo", "remarks")
        amount = _pick(head, "amount", "value")
        debit = _pick(head, "debit", "withdrawal", "money out", "paid out")
        if d is not None and n is not None and (amount is not None or debit is not None):
            break
    else:
        raise StatementError("I need columns for date, description and amount. I couldn't find them in that CSV.")
    body = table[start + 1:]
    kind = _pick(head, "type", "dr/cr")
    money = _pick(head, "currency", "ccy")
    column = debit if debit is not None else amount
    order, certain = date_order([r[d] for r in body if len(r) > d], order)
    parsed, skipped = [], 0
    for r in body:
        if len(r) <= max(d, n, column):
            skipped += any(re.search(r"\d", c) for c in r)
            continue
        cell = r[column].strip()
        if debit is not None and not cell:
            continue                                   # a deposit
        day, value = parse_date(r[d], order), parse_amount(cell)
        if not day or not value:                       # a heading, a balance or a total has no date, or no amount
            skipped += bool(re.search(r"\d", r[d]) and cell)
            continue
        code = r[money].strip().upper() if money is not None and len(r) > money else ""
        code = code or next((c for s, c in SYMBOLS.items() if s in cell), currency)
        label = r[kind].strip().lower() if kind is not None and len(r) > kind else ""
        parsed.append((day, r[n], *value, code, label))
    signed = any(p[3] < 0 for p in parsed)
    found = []
    for day, raw, cents, sign, code, label in parsed:
        if debit is None and (sign > 0 or (signed and sign == 0) or label in ("credit", "cr", "deposit")):
            continue                                   # money coming in
        found.append((day, raw, cents, code))
    days = [p[0] for p in parsed]
    before = "\n".join(" ".join(c.strip() for c in r) for r in table[:start])
    said = period(before, order, certain and any(re.match(NUMBERS, r[d]) for r in body if len(r) > d), days) if days else None
    return _finish(found, skipped, _date_note(certain, order), days, said, certain)


def _date_note(certain, order):
    if certain:
        return []
    return ["Every date in this file could be read two ways. I read them as "
            + ("day first." if order == "DMY" else "month first.")]


DATE = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2} [A-Za-z]{3,9},? \d{2,4}|[A-Za-z]{3,9} \d{1,2},? \d{4})"
MONEY = r"([-+(]?\s?[$£€₦]?\s?[-+]?\d[\d,]*\.\d{2}\)?(?:\s?(?:CR|DR))?)"
LINE = re.compile(rf"^{DATE}\s+(.+?)\s+{MONEY}(?:\s+{MONEY})?$", re.I)


def pdf_text(data):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted and not pdf.decrypt(""):
            raise StatementError("That PDF has a password. Please send an unlocked copy or a CSV.")
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    except (PyPdfError, ValueError, KeyError) as e:
        raise StatementError("I couldn't open that PDF. A CSV export from your bank works best.") from e
    if len(text.strip()) < 40:
        raise StatementError("That PDF is a scan with no text in it. Please send a CSV or the original PDF.")
    return text


def read_pdf(data, currency, order, ai=None):
    text = pdf_text(data)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    hits = [m for m in map(LINE.match, lines) if m]
    if len(hits) < 3 and ai:
        return _from_ai(text, currency, ai)
    if not hits:
        raise StatementError("I couldn't read the table in that PDF. A CSV export from your bank works best.")
    order, certain = date_order([m[1] for m in hits], order)
    found, skipped, balance, unsure = [], 0, None, False
    signed = any(parse_amount(m[3])[1] < 0 for m in hits)
    # A line that begins like a payment but doesn't end like one, for example because it was broken in two.
    skipped += sum(bool(re.match(DATE + r"\s+(?!(?:to|until|through|-|–)\s*\d)\S", ln, re.I)) and not LINE.match(ln) for ln in lines)
    days = []
    for m in hits:
        day, (cents, sign) = parse_date(m[1], order), parse_amount(m[3])
        now = parse_amount(m[4]) if m[4] else None
        now = (now[0] if now[1] >= 0 else -now[0]) if now else None
        if sign == 0 and now is not None and balance is not None and abs(now - balance) == cents:
            sign = 1 if now > balance else -1          # the running balance tells us which way it went
        balance = now if now is not None else balance
        days += [day] if day else []
        if not day:
            skipped += 1
        elif sign < 0 or (sign == 0 and not signed):
            unsure |= sign == 0
            code = next((c for s, c in SYMBOLS.items() if s in m[3]), currency)
            found.append((day, m[2], cents, code))
    notes = _date_note(certain, order)
    if unsure:
        notes.append("Some amounts had no plus or minus sign, so I treated them as payments.")
    said = period("\n".join(ln for ln in lines if not LINE.match(ln)), order, certain and any(re.match(NUMBERS, m[1]) for m in hits), days) if days else None
    return _finish(found, skipped, notes, days, said, certain)


def _from_ai(text, currency, ai):
    """AI proposes rows; plain code keeps only rows whose line really is in the statement."""
    squash = lambda s: re.sub(r"\s+", " ", s).strip()
    source, found, skipped = squash(mask(text)), [], 0
    for r in ai.extract_charges(mask(text)):
        day, value, line = parse_date(r["date"]), parse_amount(r["amount"]), squash(r["source_line"])
        if day and value and line in source and r["amount"].strip("-+$£€₦ ") in line:
            found.append((day, r["description"], value[0], r.get("currency") or currency))
        else:
            skipped += 1
    return _finish(found, skipped, ["This PDF was messy, so AI read it. I kept only lines I could match to the text."], sure=False)


def read_statement(name, data, currency="USD", order="DMY", ai=None):
    if len(data) > 15_000_000:
        raise StatementError("That file is over 15 MB. Please send one statement at a time.")
    if data[:5] == b"%PDF-":
        return read_pdf(data, currency, order, ai)
    if name.lower().endswith((".csv", ".tsv", ".txt")):
        return read_csv(data, currency, order)
    raise StatementError("Please send your statement as a CSV or PDF file.")


def save(store, st):
    """Returns how many charges were new. Uploading an overlapping statement is safe."""
    with store.tx():
        before = store.one("SELECT count(*) c FROM charges")["c"]
        for r in st.rows:                                 # the bank's line replaces a receipt for the same payment
            gone = store.run("DELETE FROM charges WHERE source='gmail' AND company_key=? AND currency=? AND cents=? AND abs(julianday(date)-julianday(?))<=4",
                             r.key, r.currency, r.cents, r.date).rowcount
            if not gone and store.one("SELECT 1 FROM charges WHERE substr(company_key,1,?)=? AND currency=? AND cents=? AND abs(julianday(date)-julianday(?))<=4",
                                      len(r.key) + 1, r.key + "#", r.currency, r.cents, r.date):
                continue                                  # it belongs to the same company on another Gmail, which has its receipt
            store.run("INSERT OR IGNORE INTO charges(date,company_key,company,raw,cents,currency,fingerprint) "
                      "VALUES(?,?,?,?,?,?,?)", r.date, r.key, r.company, r.raw, r.cents, r.currency, r.fingerprint)
        st.end = min(st.end, max(st.last or st.end, store.now()[:10]))        # a month that isn't over yet covers only the days so far
        store.run("INSERT INTO statements(start,end,rows,skipped,at,sure) VALUES(?,?,?,?,?,?)",
                  st.start, st.end, len(st.rows), st.skipped, store.now(), int(st.sure))
        new = store.one("SELECT count(*) c FROM charges")["c"] - before
        store.log("statement read", "ok",
                  f"{len(st.rows)} charges, {new} new, {st.skipped} unreadable lines, {st.start} to {st.end}. "
                  "Original not stored.")
    return new
