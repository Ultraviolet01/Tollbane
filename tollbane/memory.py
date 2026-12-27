"""What Tollbane learns about how companies behave, shared between everybody.

Only the company, the way it was asked, how it ended, how long it took and the tricks it tried. Never who asked, what
they paid or what was written. It only learns from contacts found on the company's own website, so nobody can teach it lies
about a made-up one. Box keeps a readable page for each company, and a new server starts from those.
"""
import json
import re

FOLDER = ("Tollbane", "Companies")
WAYS = {"gmail": "email", "own": "email", "email": "email", "phone": "phone"}
ENDS = ("cancelled", "unclear", "silent", "asked")
TRICKS = ("a fee", "a pause instead of a cancellation", "a new offer", "a plan change")


class Memory:
    def __init__(self, accounts, box=None):
        self.accounts, self.box = accounts, box

    def learn(self, once, key, company, way, end, days=None, trick=""):
        """`once` is a scrambled job number, so one request counts once however many replies it gets."""
        if way not in WAYS or end not in ENDS or not re.fullmatch(r"[a-z0-9+]{2,60}", key):
            return
        self.accounts.lesson(once, key, company[:60], WAYS[way], end, days, trick if trick in TRICKS else "")

    def about(self, key):
        """One or two sentences for the person about to cancel, or nothing."""
        rows = self.accounts.lessons(key)
        if not rows:
            return ""
        done, days = [r for r in rows if r["end"] == "cancelled"], sorted(r["days"] for r in rows if r["days"] is not None)
        n = len(rows)
        said = [f"Tollbane has asked them {n} time{'s' if n != 1 else ''}, and {len(done)} ended in a clear yes."]
        if days:
            middle = days[len(days) // 2]
            said.append("They usually answer " + ("the same day." if middle < 1 else f"in about {round(middle)} day{'s' if round(middle) != 1 else ''}."))
        elif all(r["end"] == "silent" for r in rows):
            said.append("They haven't answered yet.")
        tricks = {t for r in rows for t in r["tricks"].split("|") if t}
        if tricks:
            said.append("Watch out for " + " and ".join(sorted(tricks)) + ".")
        return " ".join(said)

    def send(self):
        """Writes what is new to Box."""
        for key in self.accounts.unsent():
            rows = self.accounts.lessons(key)
            page = {"company": rows[0]["company"], "in short": self.about(key),
                    "requests": [{"id": r["once"], "way": r["way"], "ended": r["end"], "days to answer": r["days"], "tricks": [t for t in r["tricks"].split("|") if t]} for r in rows]}
            self.box.put(FOLDER, f"{key}.json", json.dumps(page, indent=2, ensure_ascii=False).encode())
            self.accounts.sent(key)

    def fetch(self):
        """A server with no memory yet reads the pages in Box."""
        if self.accounts.lessons():
            return
        for item in self.box.items(FOLDER):
            key = item["name"].removesuffix(".json")
            if key == item["name"]:
                continue
            try:
                page = json.loads(self.box.get(item["id"]))
                for r in page["requests"]:
                    for trick in r["tricks"] or [""]:
                        self.learn(str(r["id"]), key, str(page["company"]), r["way"], r["ended"], r["days to answer"], trick)
                self.accounts.sent(key)
            except (ValueError, KeyError, TypeError):
                continue                                  # somebody edited it by hand
