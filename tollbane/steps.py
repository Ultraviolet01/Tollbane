"""The history in plain words, for the website and the chat. The full log, server notes included, is in the download."""
import re

from .ai import is_forum

TITLES = {
    "weekly scan": "Changed the weekly scan", "statement read": "Read a statement", "leak found": "Found something", "approval asked": "Asked for your yes", "approval used": "Used your yes, once",
    "your email arrived": "Got the copy of your email", "own starting": "You sent the email yourself", "email starting": "Started an email", "gmail starting": "Started an email", "email sent": "Sent an email",
    "phone starting": "Started a call", "call started": "Called them", "call ended": "The call ended", "you called them": "You called them yourself", "they need something": "They need something from you",
    "second transcript made": "Wrote the call down a second time", "recording not saved": "Couldn’t save the recording", "evidence copied to Box": "Saved a copy in Box", "reply received": "Got a reply",
    "proof saved": "Saved their words", "checker decided": "Checked the answer", "evidence pack made": "Made an evidence file", "contact search": "Looked for how to cancel", "contact saved": "Saved your contact",
    "account details saved": "Saved your name and email", "stop pressed": "You pressed Stop", "signed in on the website": "You signed in on the website", "tollbane started": "Tollbane started",
    "owner cancels by hand": "You chose to cancel it yourself", "reminder sent": "Sent a reminder", "Gmail scanned": "Scanned your Gmail", "trial guard set": "Set a trial warning",
    "gmail failed": "The email wasn’t sent", "email failed": "The email wasn’t sent", "phone failed": "The call didn’t start", "gmail may have gone out": "The email may have gone out", "email may have gone out": "The email may have gone out",
    "phone may have gone out": "The call may have started", "pressed on their site": "Pressed a button on their site", "opened their site": "Opened their site with you", "web failed": "Nothing was pressed", "web may have gone out": "The button may have been pressed", "service problem": "Something didn’t answer", "reminder not sent": "A reminder email didn’t send"}

# Server notes, and steps that only repeat the one before.
HIDDEN = ("tollbane started", "backup saved to Box", "telegram message failed", "stranger ignored", "voice note heard", "inbox check failed", "approval used", "proof saved", "second transcript made",
          "second transcript failed", "evidence pack made", "evidence copied to Box", "evidence not delivered", "email starting", "gmail starting", "phone starting", "web starting", "Google codes saved")

ASKS = {"cancel": "Cancel", "followup": "Follow up", "answer": "Answer them", "dispute": "Prepare a dispute"}
WAYS = {"gmail": "by email from your Gmail", "own": "by an email you send", "email": "by email", "phone": "by phone", "web": "on their website"}
FOUND = {"email": "email", "phone": "phone number", "cancel_page": "cancel page"}


def recent(store, most):
    """The latest steps worth reading, newest first, each with the name of its company."""
    return store.all(f"SELECT a.*, s.company FROM activity a LEFT JOIN subscriptions s ON s.id=a.sub_id WHERE a.action NOT IN ({','.join('?' * len(HIDDEN))}) "
                     "AND a.action NOT LIKE '% crashed' ORDER BY a.id DESC LIMIT ?", *HIDDEN, most)


def title(r):
    if r["action"] == "approved":
        return "You said yes" if r["result"] == "yes" else "You said no"
    if r["action"] == "choice":
        return {"cancel": "You chose to cancel", "keep": "You kept it"}.get(r["result"], "You weren’t sure")
    if r["action"] in ("weekly scan", "reminders by email"):
        return f"Turned {'the ' if r['action'] == 'weekly scan' else ''}{r['action']} {r['result']}"
    return TITLES.get(r["action"]) or r["action"][:1].upper() + r["action"][1:]


def detail(r):
    action, text = r["action"], (r["detail"] or "").split(" sha256 ")[0]
    if action in ("approval asked", "approved"):
        asked, _, way = re.sub(r", by user -?\d+$", "", text).partition(" by ")
        return " ".join(filter(None, (ASKS.get(asked, asked), WAYS.get(way, way))))
    if action == "contact search":
        got = dict(p.split(": ", 1) for p in text.split(", ") if ": " in p)
        names = [name for key, name in FOUND.items() if got.get(key) and not is_forum(got[key])]
        return f"Found their {', '.join(names[:-1])}{' and ' if names[:-1] else ''}{names[-1]}" if names else "Found nothing to trust"
    if action == "owner cancels by hand":
        return ""
    return text


def line(r):
    """(title, detail), with the company named once."""
    head, more, company = title(r), detail(r), r["company"]
    if r["action"] == "choice":
        company, more = company or more, ""
    return (f"{head}: {company}" if company and company.lower() not in more.lower() else head), more
