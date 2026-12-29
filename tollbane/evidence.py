"""Builds one folder that proves what happened, ready to keep or give to a bank."""
import hashlib
import io
import json
import zipfile
from datetime import date, timedelta
from html import escape

from . import after, checker
from .leaks import GRACE, money, price

NAMES = {"call-transcript": "The phone call", "second-transcript": "The same call, written down separately to check it", "recording": "Recording of the call", "email-reply": "Their email", "forwarded-reply": "Their email, forwarded",
         "sent-copy": "The email that was sent", "pasted-text": "Their words, pasted", "own-call": "What you were told on the phone", "screenshot": "Screenshot"}

STYLE = ("body{font:16px/1.5 system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 20px;color:#1d1d1f}"
         "h1{font-size:28px}table{border-collapse:collapse;width:100%}td{border-top:1px solid #ddd;padding:8px;"
         "vertical-align:top}pre{white-space:pre-wrap;background:#f5f5f7;padding:16px;border-radius:8px}"
         ".p{background:#fff3cd;padding:12px;border-radius:8px}")


def outcome(store, sub):
    if sub["status"] == "cancelled":
        return "Cancelled" + (" (confirmed by you)" if sub["confirmed_by"] == "user" else " (proven)")
    return {"not_proven": "Not proven", "waiting": "Waiting for the company"}.get(sub["status"], "Not cancelled")


def build(store, cfg, sub_id, letter=None):
    """Returns (filename, zip bytes)."""
    sub = store.sub(sub_id)
    rows = lambda sql: [dict(r) for r in store.all(sql, sub_id)]
    proof = rows("SELECT * FROM proof WHERE sub_id=? ORDER BY id")
    approvals = rows("SELECT id,action,payload,digest,status,created_at,approved_by,approved_at,used_at "
                     "FROM approvals WHERE sub_id=? AND approved_at IS NOT NULL ORDER BY id")
    for a in approvals:
        a["payload"] = json.loads(a["payload"])
    timeline = rows("SELECT id,at,action,result,detail,prev,hash FROM activity WHERE sub_id=? ORDER BY id")
    practice = any(p["practice"] for p in proof) or cfg.practice
    ref = next((p["reference"] for p in reversed(proof) if p["reference"]), "") or "none given"
    files = {}
    for p in proof:
        name = f"proof/{p['id']:03d}-{p['kind']}"
        if p["file"]:
            path = cfg.data_dir / p["file"]
            if path.exists():
                files[name + path.suffix] = path.read_bytes()
        if p["text"]:
            files[name + ".txt"] = p["text"].encode()
    if letter:
        files["dispute-letter.txt"] = letter.encode()
    files["timeline.json"] = json.dumps(timeline, indent=2).encode()
    files["approvals.json"] = json.dumps(approvals, indent=2).encode()
    lines = "".join(f"<tr><td>{escape(t['at'][:16].replace('T', ' '))}</td><td>{escape(t['action'])}</td>"
                    f"<td>{escape(t['result'])}</td><td>{escape(t['detail'])}</td></tr>" for t in timeline)
    talk = lambda p: "".join(f"<p><b>{'Tollbane' if ours else escape(sub['company'])}:</b> {escape(words)}</p>" for ours, words in checker.turns(p["text"]))
    said = "".join(f"<h3>{escape(NAMES.get(p['kind'], p['kind']))}, {escape(p['at'][:16].replace('T', ' '))}</h3><p>{escape(p['reason'])}</p>"
                   + (talk(p) if p["kind"] == "call-transcript" else f"<pre>{escape(p['text'] or 'See the attached file.')}</pre>") for p in proof)
    asked = "".join(f"<h3>{escape(a['payload']['subject'])}, {escape((a['used_at'] or a['approved_at'])[:16].replace('T', ' '))}</h3><p>To {escape(a['payload']['to'])}</p><pre>{escape(a['payload']['body'])}</pre>"
                    for a in approvals if a["used_at"] and a["payload"].get("body"))
    files["receipt.html"] = (
        f"<!doctype html><html lang='en'><meta charset='utf-8'><title>Tollbane receipt</title><style>{STYLE}</style>"
        f"<h1>{escape(sub['company'])}: {escape(outcome(store, sub))}</h1>"
        + ("<p class='p'><b>Practice run.</b> No real company was contacted and nothing was really cancelled.</p>" if practice else "")
        + f"<table><tr><td>Price</td><td>{escape(price(sub))}</td></tr>"
          f"<tr><td>Asked to cancel</td><td>{escape(sub['requested_at'] or 'not yet')}</td></tr>"
          f"<tr><td>Confirmed</td><td>{escape(sub['confirmed_at'] or 'not confirmed')}</td></tr>"
          + (f"<tr><td>Checked since</td><td>{escape(after.state(store, sub)['text'])}</td></tr>" if sub["confirmed_at"] else "") +
          f"<tr><td>Reference</td><td>{escape(ref)}</td></tr>"
          f"<tr><td>History unchanged</td><td>{'Yes, checked' if store.log_intact() else 'NO: the history was altered'}</td></tr></table>"
          f"{'<h2>What was sent</h2>' + asked if asked else ''}<h2>What was said</h2>{said or '<p>Nothing yet.</p>'}<h2>Every step (UTC)</h2><table>{lines}</table>").encode()
    files["manifest.json"] = json.dumps({n: hashlib.sha256(c).hexdigest() for n, c in sorted(files.items())}, indent=2).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    stamp = store.now().replace(":", "").replace("-", "")
    return f"tollbane-{sub['company_key'].partition('#')[0]}-{sub_id}-{stamp}.zip", out.getvalue()


def receipt(pack):
    """The one-page receipt out of a finished pack."""
    with zipfile.ZipFile(io.BytesIO(pack)) as z:
        return z.read("receipt.html")


def dispute_letter(store, sub, name):
    # A charge already on its way when they confirmed is not worth disputing.
    limit = (date.fromisoformat(sub["confirmed_at"][:10]) + timedelta(days=GRACE)).isoformat()
    late = store.all("SELECT * FROM charges WHERE company_key=? AND currency=? AND date>? ORDER BY date",
                     sub["company_key"], sub["currency"], limit)
    ref = store.one("SELECT reference FROM proof WHERE sub_id=? AND reference!='' ORDER BY id DESC LIMIT 1", sub["id"])
    listed = "\n".join(f"- {c['date']}: {money(c['cents'], c['currency'])} ({c['raw']})" for c in late)
    asked, done = (sub["requested_at"] or "")[:10], sub["confirmed_at"][:10]
    told = f"I asked the company to cancel on {asked} and it confirmed on {done}." if sub["confirmed_by"] == "company" else f"I cancelled this subscription. It was cancelled by {done}."
    return (f"To my bank,\n\nI am disputing the following charges from {sub['company']}:\n{listed}\n\n{told}"
            + (f" Its reference is {ref['reference']}." if ref else "")
            + f" The charges above came after that.\n\nThe evidence is attached.\n\n{name}\n")
