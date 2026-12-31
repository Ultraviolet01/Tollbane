"""The Telegram side: alerts, choices, approvals, Stop and receipts. Only the owner is ever answered."""
import hashlib
import json
import re
import secrets
import shutil
import time
from datetime import date, datetime, timedelta
from html import escape as e, unescape

from . import after, asks, billing, checker, evidence, leaks, lock, ownphone, phone, reader, sight, spots, steps, voice
from .ai import AIError
from .leaks import money
from .scanner import Scanner
from .services import ServiceError

MARKS = {"cancelled": "✅", "needs": "🙋", "not_proven": "⚠️", "error": "⚠️", "blocked": "⚠️", "failed": "⚠️", "unknown": "⚠️"}
ICONS = {"after_cancel": "🚨", "maybe_late": "❓", "price_rise": "📈", "trial": "🎁", "duplicate": "👯", "still_using": "💤"}
SPOTS = {"trial": "🎁", "renewal": "🗓", "price_up": "📈", "plan": "📦", "failed": "💳"}
HELP = ("<b>What I can do</b>\n"
        "📄 Send me a bank statement (CSV or PDF) and I'll look for leaks.\n\n"
        "/scan  look through your Gmail for subscriptions and trials\n/subs  your subscriptions\n/approvals  what is waiting for your yes\n/status  the scoreboard\n/history  everything I've done\n"
        "/trial <i>name date price</i>  warn me before a trial bills\n/account  the name and email companies know you by\n"
        "/proof <i>number</i>  get the evidence for one subscription\n/delete  erase everything\n\n"
        "🎙 You can also send a voice note, like “cancel my Netflix”.\n\n"
        "I never cancel, send or call without your yes.")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def b(text, data):
    return {"text": text, "callback_data": data}


def other_address(payload):
    if payload["route"] != "gmail" or payload["from"] == payload["email"].lower():
        return ""
    return f"\n\n⚠️ This leaves from {e(payload['from'])}, but your account email is {e(payload['email'])}. They may refuse."


class Bot:
    def __init__(self, store, cfg, telegram, services):
        self.store, self.cfg, self.tg, self.services = store, cfg, telegram, services
        self.worker = None                                # set by app.py
        self.scanner = Scanner(store, cfg, services, self.scanned)
        self.about = lambda sub: ""                       # set by house.py: what is known about this company
        self.may_listen = lambda: True                    # set by house.py for guests: voice notes cost money too
        self.forget = lambda: None                        # set by house.py: signs the owner out everywhere
        self.seen = float("-inf")                         # when they last had the website open. Set by web.py

    # sending ------------------------------------------------------------------

    def say(self, text, buttons=None):
        if not self.cfg.chat:
            return None                                   # no Telegram connected: the website shows it all
        while len(text) > 4000 and "\n" in text[:4000]:   # Telegram's limit is 4096
            cut = text.rfind("\n", 0, 4000)
            self.say(text[:cut])
            text = text[cut + 1:]
        try:
            return self.tg.send(self.cfg.chat, text, buttons)
        except ServiceError as err:                       # Telegram being down must not stop the work
            self.store.log("telegram message failed", "error", str(err))

    @property
    def tells(self):
        """Where news reaches them when they aren't looking: telegram, email, or nowhere."""
        return "telegram" if self.cfg.chat else "email" if not self.cfg.practice and self.gmails and self.store.get("mail_alerts", True) else ""

    def alert(self, subject, text, buttons=None, path="/home", mail=""):
        """News they should get even when they aren't looking: in Telegram, or else in an email from their own Gmail to itself."""
        if self.tells != "email" or time.time() - self.seen < 10:      # the page they have open shows it already
            return self.say(text, buttons)
        body = mail or unescape(re.sub(r"<[^>]+>", "", text)).replace("paste it here", "paste it in Tollbane") + f"\n\nOpen it: {self.cfg.site_url.rstrip('/')}{path}"
        try:
            self.services.gmail.remind(subject, body + "\n\nTollbane sent this from your Gmail to yourself. You can turn it off in Settings.")
        except ServiceError as err:
            self.store.log("reminder not sent", "error", str(err))

    def _edit(self, message_id, text, buttons=None):
        try:
            self.tg.edit(self.cfg.chat, message_id, text, buttons)
        except ServiceError:
            self.say(text, buttons)

    @property
    def tag(self):
        return "🧪 <i>Practice mode: nothing real is contacted or cancelled.</i>\n" if self.cfg.practice else ""

    # receiving ----------------------------------------------------------------

    def handle(self, update):
        if not self.store.run("INSERT OR IGNORE INTO updates VALUES(?)", update["update_id"]).rowcount:
            return                                        # Telegram resent something we already handled
        query = update.get("callback_query")
        message = query.get("message") if query else update.get("message")
        sender = (query or message or {}).get("from", {}).get("id")
        if not message or not sender:
            return
        chat = message["chat"]
        if sender != self.cfg.chat or chat.get("type") != "private":
            self.store.log("stranger ignored", "blocked", f"user {sender}")
            if chat.get("type") == "private" and not query and not self.cfg.owner_id:
                self.tg.send(chat["id"], f"Your Telegram ID is <code>{sender}</code>. Set TOLLBANE_OWNER_ID to it and restart me.")
            return
        try:
            if query:
                self._button(query, message)
            elif "document" in message:
                self._statement(message)
            elif "photo" in message:
                self._photo(message)
            elif "voice" in message:
                self._voice(message["voice"])
            elif "text" in message:
                self._text(message["text"].strip())
        except lock.Locked as err:
            self.say(f"🔒 {e(str(err))}")
        except reader.StatementError as err:
            self.store.log("statement not read", "error", str(err))
            self.say(f"😕 {e(str(err))}")
        except ServiceError as err:
            self.store.log("service problem", "error", str(err))
            self.say(f"⚠️ {e(str(err))}. Please try again.")
        except AIError:
            self.store.log("AI could not read the statement", "error")
            self.say("⚠️ I couldn't read that PDF with AI. A CSV export from your bank works best.")

    # statements ---------------------------------------------------------------

    def take_statement(self, name, data):
        """Reads a statement and looks for leaks. Used by the chat and the website."""
        st = reader.read_statement(name, data, self.cfg.currency, self.cfg.date_order, self.services.ai)
        reader.save(self.store, st)
        found = after.scan(self.store)
        for r in self.store.all("SELECT * FROM reminders WHERE kind='statement' AND done=0 AND due<=?", st.end):
            now = after.state(self.store, self.store.sub(r["sub_id"]))
            if not now or now["kind"] not in ("unknown", "part", "mail"):     # otherwise it was not really checked
                self.store.run("UPDATE reminders SET done=1 WHERE id=?", r["id"])
        return st, found

    def _statement(self, message):
        doc = message["document"]
        if doc.get("file_size", 0) > 15_000_000:
            raise reader.StatementError("That file is over 15 MB. Please send one statement at a time.")
        self.say("🔎 Reading your statement…")
        data = self.tg.download(doc["file_id"])
        st, found = self.take_statement(doc.get("file_name", ""), data)
        try:
            self.tg.delete(self.cfg.chat, message["message_id"])
            self.store.log("statement removed from chat")
            gone = "I didn't keep the file, and I removed it from this chat."
        except ServiceError:
            gone = "I didn't keep the file. Please delete it from this chat too."
        notes = "".join(f"\n⚠️ {e(n)}" for n in st.notes)
        if st.skipped:
            notes += f"\n⚠️ I couldn't read {st.skipped} line(s), so I may have missed something there."
        self.say(f"✅ Read {len(st.rows)} payments, {st.start} to {st.end}.{notes}\n{gone}")
        self._report(found)
        for sub in self.store.all("SELECT * FROM subscriptions WHERE status='cancelled'"):
            if not any(f["sub_id"] == sub["id"] for f in found):
                self.say(f"👀 <b>{e(sub['company'])}</b>: {e(after.state(self.store, sub)["text"])}.")

    def _report(self, found):
        if not found:
            return self.say("I found nothing new to worry about.")
        groups = {}
        for f in found:
            groups.setdefault(f["sub_id"], []).append(f)
        yearly = leaks.total([s for s in map(self.store.sub, groups) if s["status"] != "cancelled"], self.cfg.currency)
        if yearly:
            self.say(f"💸 <b>{len(groups)} to look at</b>, worth about {yearly} a year.")
        for f in [f for f in found if f["kind"] == "maybe_late"][:5]:
            self._maybe(self.store.sub(f["sub_id"]), self.store.one("SELECT * FROM charges WHERE id=?", f["charge"]))
        order = list(ICONS)
        for sub_id, items in groups.items():
            items = [f for f in items if f["kind"] != "maybe_late"]
            if not items:
                continue
            sub = self.store.sub(sub_id)
            items.sort(key=lambda f: order.index(f["kind"]))
            text = f"<b>{e(sub['company'])}</b>{f' · {e(self.on(sub))}' if self.on(sub) else ''}\n" + "\n".join(f"{ICONS[f['kind']]} It {e(f['text'])}" for f in items)
            if items[0]["kind"] == "after_cancel":
                self.say(text, [[b("📁 Prepare a dispute", f"dispute:{sub_id}")], [b("It's fine", f"keep:{sub_id}")]])
            else:
                self.say(text, [[b("✂️ Cancel it", f"cancel:{sub_id}"), b("👍 Keep", f"keep:{sub_id}")], [b("🤔 Not sure", f"unsure:{sub_id}")]])

    def _maybe(self, sub, c):
        """A charge that might be from something they cancelled. Only they can tell."""
        by = after.taker(c)
        self.say(f"❓ <b>Is this {e(sub['company'])}?</b>\nYou cancelled it on {sub['confirmed_at'][:10]}, but {money(c['cents'], c['currency'])} was taken on {c['date']}. "
                 f"It says “{e(c['company'])}”.{' ' + e(after.hint(self.store, c)) if after.hint(self.store, c) else ''}{' ' + after.LOOK_UP[by] if by else ''}",
                 [[b("Yes, that's them", f"theirs:{sub['id']}:{c['id']}:yes"), b("No, something else", f"theirs:{sub['id']}:{c['id']}:no")]])

    def theirs(self, sub, charge, yes):
        """Their answer. Returns what is new, or None if there is no such question."""
        c = after.question(self.store, sub, charge)
        if not c:
            return None
        after.answer(self.store, sub, c, yes)
        return after.scan(self.store)

    def _theirs(self, sub, charge="", word=""):
        found = self.theirs(sub, int(charge), word == "yes") if charge.isdigit() and word in ("yes", "no") else None
        if found is None:
            return self.say("You already answered that one.")
        if found:
            return self._report(found)
        self.say(f"👍 Noted. <b>{e(sub['company'])}</b>: {e(after.state(self.store, self.store.sub(sub['id']))['text'])}.")

    # voice --------------------------------------------------------------------

    def _voice(self, note):
        """Turns a voice note into the same thing as pressing a button. The recording isn't kept."""
        if not self.services.listen:
            return self.say("I can't listen to voice notes yet. Please type it, or use /help.")
        if note.get("duration", 0) > 60 or note.get("file_size", 0) > 2_000_000:
            return self.say("That one is long. Please keep voice notes under a minute.")
        if not self.may_listen():
            return self.say("You've used all your voice notes for today. Please type it instead.")
        known = {}
        for s in spots.visible(self.store):
            known.setdefault(s["company"], []).append(("spot", s))
        for s in self.store.all("SELECT * FROM subscriptions WHERE status!='cancelled'"):
            known.setdefault(s["company"], []).append(("sub", s))
        text = self.services.listen.hear(self.tg.download(note["file_id"]), note.get("mime_type") or "audio/ogg", list(known))
        self.store.log("voice note heard", "ok" if text else "nothing")
        if not text:
            return self.say("🎙 I couldn't hear any words in that. Please try again, or type it.")
        self.say(f"🎙 I heard: “{e(text[:300])}”")
        if (self.store.get("pending") or {}).get("kind") == "called":
            return self._text(text)                       # they are telling us how their call went
        want, names = voice.understand(text, list(known))
        found = [x for n in names for x in known[n]]
        subs = {leaks.brand(s["company_key"]) for kind, s in found if kind == "sub"}
        found = [(kind, s) for kind, s in found if kind == "sub" or s["company_key"] not in subs]       # not the same one twice
        if want == "yes":
            self.say("🔒 I don't take a spoken yes, because anybody could say it. Please tap <b>Approve</b> yourself.")
            return self._approvals("")
        if want in ("cancel", "keep") and len(found) == 1:
            kind, s = found[0]
            if want == "cancel":
                return self._cancel(s if kind == "sub" else spots.subscription(self.store, s, self.cfg.currency))
            if kind == "sub":
                return self._keep(s)
            spots.dismiss(self.store, s)
            return self.say(f"👍 Keeping <b>{e(s['company'])}</b>. I won't mention it again.")
        if want in ("cancel", "keep") and found:
            mark = "✂️" if want == "cancel" else "👍"
            return self.say("Which one do you mean?", [[b(f"{mark} {s['company']}{f' · {self.on(s)}' if self.on(s) else ''}"[:60], f"{'spot' if kind == 'spot' else ''}{want}:{s['id']}")] for kind, s in found[:10]])
        if want in ("cancel", "keep"):
            self.say("I don't have a subscription with that name. These are the ones I know:")
            return self._subs("")
        if want == "scan":
            return self._scan("")
        if not want and len(found) == 1:                  # only the name: ask about that one
            return self._this_one(*found[0])
        if want == "list" or found:
            return self._subs("")
        self.say("I can cancel something, keep it, scan your Gmail or list your subscriptions. Try “cancel my Netflix”.")

    def _this_one(self, kind, s):
        """They said a company and nothing else."""
        if kind == "spot":
            return self._noticed([s])
        ask = s["status"] in ("active", "keep", "unsure", "not_proven")
        self.say(self._row(s, spots.visible(self.store)) + ("\n\nWhat should I do?" if ask else ""),
                 [[b("✂️ Cancel it", f"cancel:{s['id']}"), b("👍 Keep", f"keep:{s['id']}")]] if ask else None)

    # buttons ------------------------------------------------------------------

    def _button(self, query, message):
        kind, _, rest = query.get("data", "").partition(":")
        try:
            self.tg.answer(query["id"])
        except ServiceError:
            pass                                          # only clears the spinner
        args = rest.split(":")
        if not args[0].isdigit():
            return
        number, mid = int(args[0]), message["message_id"]
        if kind in ("ok", "no") and len(args) == 2:
            return self._decide(kind, number, args[1], mid)
        if kind == "stop":
            return self._edit(mid, f"🛑 {e(self.worker.stop(number))}")
        if kind == "erase":
            return self._erase(args)
        if kind in ("spotcancel", "spotkeep"):
            row = self.store.one("SELECT * FROM spotted WHERE id=?", number)
            if row and kind == "spotkeep":
                spots.dismiss(self.store, row)
                self.say(f"👍 Keeping <b>{e(row['company'])}</b>. I won't mention it again.")
            elif row:
                self._cancel(spots.subscription(self.store, row, self.cfg.currency))
            return
        sub = self.store.sub(number)
        action = {"cancel": self._cancel, "keep": self._keep, "unsure": self._unsure, "route": self._route,
                  "self": self._by_hand, "follow": self._follow, "dispute": self._dispute, "photo": self._photo_answer,
                  "paste": self._paste, "other": self._other, "direct": self._direct, "answer": self._answer, "number": self._number, "theirs": self._theirs, "ring": self._ring, "rang": self._rang}.get(kind)
        if sub and action:
            action(sub, *args[1:])

    def keep(self, sub):
        if sub["status"] in ("active", "unsure"):
            self.store.run("UPDATE subscriptions SET status='keep' WHERE id=?", sub["id"])
        self.store.log("choice", "keep", sub["company"], sub["id"])

    def _keep(self, sub):
        self.keep(sub)
        self.say(f"👍 Keeping <b>{e(sub['company'])}</b>. I'll still tell you if the price goes up.")

    def unsure(self, sub):
        """Asks again in a week."""
        due = (self.store.clock().date() + timedelta(days=7)).isoformat()
        self.store.run("UPDATE subscriptions SET status='unsure' WHERE id=? AND status='active'", sub["id"])
        self.store.run("DELETE FROM reminders WHERE sub_id=? AND kind='decide' AND done=0", sub["id"])
        self.store.run("INSERT INTO reminders(sub_id,kind,due,text) VALUES(?,?,?,?)", sub["id"], "decide", due,
                       f"Did you use {sub['company']} this week?")
        self.store.log("choice", "not sure", sub["company"], sub["id"])
        return due

    def _unsure(self, sub):
        due = self.unsure(sub)
        self.say(f"No problem. I'll ask about <b>{e(sub['company'])}</b> again on {due}.")

    def _cancel(self, sub):
        if sub["status"] == "cancelled":
            return self.say("That one is already cancelled.")
        self.store.log("choice", "cancel", sub["company"], sub["id"])
        if not self.store.get("profile"):
            return self._ask("profile", sub["id"], "What name and email are on your accounts?\nFor example: <code>Your Name, you@example.com</code>")
        store = billing.only(self.store, sub)
        if store:
            name, page, steps = billing.STORES[store]
            note = billing.warning(self.store, sub)
            return self.say(f"💳 <b>{name} takes the payments for {e(sub['company'])}</b>, so only {name} can stop them. An email to {e(sub['company'])} won't work.\n\n{steps}\n{page}" + (f"\n\n⚠️ {e(note)}" if note else ""),
                            [[b("✅ I've cancelled it", f"self:{sub['id']}")], [b(f"It's not through {name}", f"direct:{sub['id']}")]])
        known = self.company(sub)
        if not known and self.services.ai:
            self.say(f"🔎 Looking for how to cancel <b>{e(sub['company'])}</b>…")
            known = self.look_up(sub)
        by_hand = [b("🌐 Website, app or I'll do it", f"self:{sub['id']}"), b("📞 I'll call them", f"ring:{sub['id']}")]
        for tip in self.tips(sub):
            self.say(tip)
        if not known:
            return self.say(f"How does <b>{e(sub['company'])}</b> take cancellations?\n"
                            + ("I looked, but their own site didn't show me a contact I can trust." if self.services.ai
                               else "Their help page usually says.") + " I won't guess an address.",
                            [[b(label, f"route:{sub['id']}:{k}")] for k, label in self.routes()] + [by_hand])
        lines = [f"{icon} {e(known[k])}" for icon, k in (("✉️", "email"), ("📞", "phone"), ("🌐 Cancel page:", "cancel_url")) if known[k]]
        if known["added_by"] == "web":
            lines += ([f"From {e(known['url'])}"] if known["url"] else []) + ["\n<b>Please check it's the right company.</b>"]
        routes = [b(label, f"route:{sub['id']}:{k}") for k, label in self.routes() if known["email" if k in ("own", "gmail") else k]]
        self.say(f"Here's how to reach <b>{e(sub['company'])}</b>:\n" + "\n".join(lines),
                 ([routes] if routes else []) + [by_hand, [b("✏️ Use a different contact", f"other:{sub['id']}")]])

    def tips(self, sub):
        """What to know before asking: fees, PayPal, and where the company itself says to cancel."""
        note, page = billing.warning(self.store, sub), billing.where(self.store, sub, self.services.gmail.address if self.services.gmail else "")
        if self.about(sub):
            yield f"🧠 {e(self.about(sub))}"
        if note:
            yield f"⚠️ {e(note)}"
        if billing.who(self.store, sub) == "paypal":
            yield f"💳 PayPal takes these payments. Ask {e(sub['company'])} to cancel first, then stop the automatic payment too: {billing.STORES['paypal'][1]}"
        if page:
            yield (f"🔗 {e(sub['company'])} says you can do it here: {e(page[0])}" if page[1] else f"🔗 Their email of {page[2]} has a link for managing it. Open that email: {e(page[0])}")

    def _direct(self, sub):
        billing.not_store(self.store, sub)
        self._cancel(sub)

    @property
    def gmails(self):
        return self.services.gmail.addresses if self.services.gmail else []

    def senders(self, sub):
        """The Gmails a request could come from: the one the subscription belongs to, or all of them if nobody knows."""
        box = billing.box(self.store, sub)
        return [box] if box in self.gmails else self.gmails

    def on(self, sub):
        """Which Gmail it belongs to, for people with more than one."""
        return billing.box(self.store, sub) if len(self.gmails) > 1 else ""

    def routes(self):
        """The ways to ask that work right now, best first."""
        if self.cfg.practice:
            return [("email", "✉️ Email"), ("phone", "📞 Phone")]
        send = self.cfg.may_send
        return (([("gmail", "✉️ Send from my Gmail")] if self.services.gmail and self.services.gmail.address else []) + [("own", "✉️ Email from my address")] + ([("email", "✉️ Email from Tollbane's address")] if send and self.services.mail else [])
                + ([("phone", "📞 Phone")] if send and self.services.phone else []))

    def by_email(self):
        """The best way to email a company from the owner's side."""
        return self.routes()[0][0]

    def company(self, sub):
        return self.store.one("SELECT * FROM companies WHERE company_key=?", sub["company_key"].partition("#")[0])

    def look_up(self, sub):
        """Searches the company's own site. Only a suggestion: nothing is sent without the owner's yes."""
        if not self.services.ai:
            return None
        try:
            found = self.services.ai.find_contact(sub["company"])
        except AIError as err:
            self.store.log("contact search failed", "error", str(err), sub["id"])
            return None
        self.store.log("contact search", "found" if found else "nothing", ", ".join(f"{k}: {v}" for k, v in found.items()), sub["id"])
        if not found:
            return None
        self.store.run("INSERT INTO companies(company_key,email,phone,url,cancel_url,added_by) VALUES(?,?,?,?,?,'web')", sub["company_key"].partition("#")[0],
                       found.get("email"), found.get("phone"), found.get("page"), found.get("cancel_page"))
        return self.company(sub)

    def _other(self, sub):
        self._ask("contact_any", sub["id"], f"Send me the email address, or the phone number starting with + and the country code, "
                  f"from {e(sub['company'])}'s official site.")

    def _route(self, sub, route, number=""):
        if route not in dict(self.routes()):
            return
        if route == "gmail" and len(self.senders(sub)) > 1:
            if not number.isdigit() or int(number) >= len(self.gmails):
                return self.say(f"Which of your addresses is on the <b>{e(sub['company'])}</b> account?", [[b(a[:40], f"route:{sub['id']}:gmail:{i}")] for i, a in enumerate(self.gmails)])
            self.belongs(sub, self.gmails[int(number)])
        known, field = self.company(sub), "email" if route in ("own", "gmail") else route
        if known and known[field]:
            return self._propose(sub, "cancel", route, known[field])
        if self.cfg.practice:
            return self._propose(sub, "cancel", route, self.remember(sub, route, "support@practice-company.example" if route == "email" else "+15555550100"))
        self._ask(f"contact_{route}", sub["id"], f"Send me the {'email address' if field == 'email' else 'phone number, starting with + and the country code'} "
                  f"from {e(sub['company'])}'s official site.")

    def belongs(self, sub, address):
        """The person says which Gmail is on the account."""
        if address in self.gmails and not billing.box(self.store, sub):
            billing.owner_key(self.store, sub["company_key"], address, self.store.clock().date())

    def remember(self, sub, route, value):
        self.store.run(f"INSERT INTO companies(company_key,{route},added_by) VALUES(?,?,'owner') "
                       f"ON CONFLICT(company_key) DO UPDATE SET {route}=excluded.{route}, added_by='owner'", sub["company_key"].partition("#")[0], value)
        self.store.log("contact saved", "ok", f"{sub['company']} {route}: {value}", sub["id"])
        return value

    def number(self, sub):
        """The account or member number they gave for this subscription, so nobody has to ask for it twice."""
        return (self.store.get("numbers") or {}).get(sub["company_key"], "")

    def keep_number(self, sub, text):
        """Saves it, or forgets it if it's empty. A card number or a password is refused."""
        text = " ".join(text.split())
        if len(text) > 40 or asks.unsafe(text):
            raise lock.Locked("That doesn't look like an account or member number, so nobody was contacted. Never use a card number or a password.")
        kept = {k: v for k, v in (self.store.get("numbers") or {}).items() if k != sub["company_key"]}
        self.store.put("numbers", {**kept, **({sub["company_key"]: text} if text else {})})

    def draft(self, sub, action, route, to, reply=None, account=None):
        """Writes the exact request and asks the lock for an approval. Nothing is sent. `account` is None when they weren't asked for it now."""
        if route == "phone":
            why = "" if self.cfg.practice else phone.problem(to, self.cfg.call_countries.split())
            if why:
                raise lock.Locked(why)
        if account is not None:
            self.keep_number(sub, account)
        store = billing.only(self.store, sub)
        if store:
            name = billing.STORES[store][0]
            raise lock.Locked(f"{name} takes the payments for {sub['company']}, so only {name} can stop them. Nothing was sent.")
        who = self.store.get("profile")
        box, sender = billing.box(self.store, sub), next(iter(self.senders(sub)), "")
        # Their own details come first, unless it was found in another of their Gmails: then that one is on the account.
        number, account = self.number(sub), box if box and (len(self.gmails) > 1 and who["email"].lower() in self.gmails or box != (self.gmails or [box])[0]) else who["email"]
        payload = {"route": route, "to": to, "company": sub["company"], "name": who["name"], "email": account,
                   "cents": sub["cents"], "currency": sub["currency"], **({"account": number} if number else {})}
        mine = f"Name: {who['name']}\nAccount email: {account}" + (f"\nAccount or member number: {number}" if number else "")
        if route in ("email", "own", "gmail"):
            tag = "TB-" + "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
            # With Gmail connected the reply is easy to find. Without it, a copy to Tollbane's own inbox is.
            inbox = self.cfg.agentmail_inbox if route == "own" and self.services.mail and not (self.services.gmail and self.services.gmail.address) else ""
            payload |= {"tag": tag, **({"cc": inbox} if inbox else {}), **({"from": sender} if route == "gmail" else {})}
            follow = action == "followup"
            payload["subject"] = (f"Written confirmation needed: {sub['company']} cancellation [{tag}]" if follow
                                  else f"Please cancel my {sub['company']} subscription [{tag}]")
            payload["body"] = (
                f"Hello,\n\n" + (f"I asked you to cancel my {sub['company']} subscription. The answer didn't clearly confirm it.\n\n" if follow
                                 else f"Please cancel my {sub['company']} subscription and stop all future charges.\n\n")
                + f"{mine}\n\nPlease reply with:\n1. A clear statement that it has been cancelled\n"
                "2. A reference number\n3. The date it ends\n\nI don't want a pause, a discount or a different plan. If there is a fee, "
                "please tell me before doing anything.\n\n"
                + ("This was sent by an automated assistant with my approval.\n\n" if route == "email" else "Please use “reply to all”, so my assistant gets a copy.\n\n" if inbox else "")
                + who["name"])
            if action == "answer":
                old = reply["before"]
                payload["tag"] = old.get("tag") or tag    # the same conversation keeps its code
                payload["subject"] = f"Re: {old['subject'].removeprefix('Re: ')}" if old else f"Cancelling my {sub['company']} subscription [{tag}]"
                if route == "gmail" and old.get("from") in self.gmails:
                    payload |= {"from": old["from"], **({"answers": reply["id"]} if reply["id"] else {})}
                payload["body"] = (f"Hello,\n\n{reply['words']}\n\nI still want my {sub['company']} subscription cancelled. Please reply with a clear statement that it has been cancelled, "
                                   f"a reference number and the date it ends. If there is a fee, please tell me before doing anything.\n\n{mine}\n\n"
                                   + ("This was sent by an automated assistant with my approval.\n\n" if route == "email" else "Please use “reply to all”, so my assistant gets a copy.\n\n" if inbox else "") + who["name"])
        return lock.propose(self.store, self.cfg, sub["id"], action, payload), payload

    def _propose(self, sub, action, route, to):
        self._card(*self.draft(sub, action, route, to), sub)

    def _card(self, a, payload, sub):
        """Shows the exact request with its Approve button."""
        action, route, to, price = a["action"], payload["route"], payload["to"], leaks.price(sub)
        if route == "own":
            copy = f"\n<b>Cc:</b> <code>{e(payload['cc'])}</code>" if payload.get("cc") else ""
            return self.say(f"✉️ <b>Send this from {e(payload['email'])}</b>\nCompanies trust the email that's on your account. Tap each part to copy it.\n\n"
                            f"<b>To:</b> <code>{e(to)}</code>{copy}\n<b>Subject:</b> <code>{e(payload['subject'])}</code>\n\n<pre>{e(payload['body'])}</pre>",
                            [[b("✅ I've sent it", f"ok:{a['id']}:{a['nonce']}"), b("✖️ Not now", f"no:{a['id']}:{a['nonce']}")]])
        if route in ("email", "gmail"):
            sender = f"<b>From:</b> {e(payload['from'])}\n" if route == "gmail" else ""
            cc = f"\n<b>Cc:</b> {e(payload['cc'])}" if payload.get("cc") else ""
            card = f"{sender}<b>To:</b> {e(to)}{cc}\n<b>Subject:</b> {e(payload['subject'])}\n\n<pre>{e(payload['body'])}</pre>{other_address(payload)}"
        else:
            card = (f"<b>Call:</b> {e(to)}\nI'll say I'm an AI and that the call is recorded, give your name and account email, and ask to cancel. "
                    + ("" if self.cfg.practice or phone.is_open(to, self.store.clock()) else "It's outside office hours there, so nobody may answer. ") +
                    f"I'll hang up after {self.cfg.max_call_seconds // 60} minutes. If nobody answers I'll try up to {self.cfg.max_call_attempts} times.")
        rows = [[b("✅ Approve", f"ok:{a['id']}:{a['nonce']}"), b("✖️ No", f"no:{a['id']}:{a['nonce']}")]]
        if route == "email":
            rows.append([b("I'll send it from my own email", f"self:{sub['id']}")])
        if route in ("email", "gmail") and action == "cancel":
            rows.append([b("✏️ Change account number" if payload.get("account") else "➕ Add account number", f"number:{sub['id']}")])
        self.say(f"🔒 <b>Your yes is needed</b>\n{self.tag}{ {'followup': 'Follow up with', 'answer': 'Answer'}.get(action, 'Cancel')} <b>{e(sub['company'])}</b> ({price}) by {'email' if route == 'gmail' else route}.\n\n{card}\n\n"
                 + (f"⚠️ {e(billing.warning(self.store, sub))}\n\n" if billing.warning(self.store, sub) else "") + "One yes covers only this. I can't accept fees, pauses or offers.", rows)

    def _decide(self, kind, approval_id, nonce, mid):
        if kind == "no":
            a = lock.decline(self.store, approval_id, nonce)
            return self._edit(mid, "✖️ Okay, I won't do it. Nothing was sent." if a else "This request is already closed.")
        job_id = lock.approve(self.store, self.cfg, approval_id, nonce, self.cfg.owner_id)
        job = self.store.job(job_id)
        self.store.run("UPDATE jobs SET message_id=? WHERE id=?", mid, job_id)
        if job["route"] == "pack":
            return self._edit(mid, "✅ Approved. Preparing the dispute pack…")
        if job["route"] == "own":
            return self._edit(mid, "✅ Good. I'll keep track of it.")
        what = "Sending the email" if job["route"] in ("email", "gmail") else "Calling"
        self._edit(mid, f"✅ Approved. {what} in {self.cfg.stop_window} seconds.", [[b("🛑 Stop", f"stop:{job_id}")]])

    def _follow(self, sub):
        known = self.company(sub)
        if known and known["email"]:
            return self._propose(sub, "followup", self.by_email(), known["email"])
        if self.cfg.practice:
            return self._propose(sub, "followup", "email", self.remember(sub, "email", "support@practice-company.example"))
        self._ask("follow_email", sub["id"], f"Send me {e(sub['company'])}'s support email address, from its official site.")

    def _answer(self, sub):
        self._ask("answer", sub["id"], f"Write your answer to <b>{e(sub['company'])}</b>. I'll show you the whole email before anything is sent.\n<b>Never</b> write a password, a code or a full card number here.")

    def _number(self, sub):
        self._ask("number", sub["id"], f"What's your account or member number with <b>{e(sub['company'])}</b>? It's often on a receipt or in their app. I'll put it in the email, so they have less reason to write back.\n"
                  "<b>Never</b> send a card number or a password here.")

    def _needs(self, sub):
        """Tells the owner what the company wants. Returns False if it wants nothing."""
        open_ = asks.still(self.store, sub["id"])
        if not open_:
            return False
        said = "\n\n".join(f"<b>{asks.TITLES[n['kind']]}</b>\n“{e(n['quote'])}”\n{asks.ADVICE[n['kind']].replace(' below', '')}" for n in open_)
        self.alert(f"{sub['company']} needs something from you", f"🙋 <b>{e(sub['company'])} needs something from you</b>\n{self.tag}It isn't cancelled yet.\n\n{said}",
                 [[b("✍️ Answer them", f"answer:{sub['id']}")], [b("I'll handle it", f"self:{sub['id']}")]], f"/sub/{sub['id']}")
        return True

    def _dispute(self, sub):
        if not sub["confirmed_at"]:
            return self.say("I need proof of the cancellation before I can prepare a dispute.")
        late = self.store.one("SELECT id FROM charges WHERE company_key=? AND currency=? AND date>? ORDER BY date DESC", sub["company_key"], sub["currency"], sub["confirmed_at"][:10])
        a = lock.propose(self.store, self.cfg, sub["id"], "dispute", {"route": "pack", "company": sub["company"], **({"charge": late["id"]} if late else {})})
        self.say(f"🔒 <b>Your yes is needed</b>\nPrepare a dispute pack for <b>{e(sub['company'])}</b>: a letter plus all the evidence.\n"
                 "I won't send it. You give it to your bank.",
                 [[b("✅ Approve", f"ok:{a['id']}:{a['nonce']}"), b("✖️ No", f"no:{a['id']}:{a['nonce']}")]])

    # doing it yourself --------------------------------------------------------

    def by_hand(self, sub):
        self.store.run("UPDATE approvals SET status='replaced' WHERE sub_id=? AND status='pending'", sub["id"])
        self.store.run("UPDATE subscriptions SET status='waiting', route='self', requested_at=coalesce(requested_at,?) WHERE id=?",
                       self.store.now(), sub["id"])
        asks.close(self.store, sub["id"])
        self.store.log("owner cancels by hand", "waiting", sub["company"], sub["id"])

    def called(self, sub, kind, words="", reference=""):
        """The owner phoned the company themselves and says how it went."""
        words, reference = words.strip(), " ".join(reference.split()).upper()
        if kind not in ownphone.OUTCOMES or sub["status"] == "cancelled":
            raise lock.Locked("Please pick how the call went.")
        if len(words) > 2000 or len(reference) > 40:
            raise lock.Locked("That is a bit long. Please keep it to 2,000 letters, and 40 for the reference number.")
        if asks.unsafe(words) or asks.unsafe(reference):
            raise lock.Locked("Please don't write a password, a code or a full card number here. Nothing was saved.")
        self.store.log("you called them", kind, "", sub["id"])
        if kind == "nobody":
            return
        kept, verdict, wants = ownphone.outcome(kind, words, reference)
        self.store.run("UPDATE approvals SET status='replaced' WHERE sub_id=? AND status='pending'", sub["id"])
        self.store.run("UPDATE subscriptions SET route='called', requested_at=coalesce(requested_at,?) WHERE id=?", self.store.now(), sub["id"])
        self.worker.save_proof(sub["id"], None, "called", "own-call", "On the phone, written down by you", kept, verdict)
        asks.close(self.store, sub["id"])
        asks.save(self.store, sub["id"], self.store.one("SELECT max(id) i FROM proof WHERE sub_id=?", sub["id"])["i"], wants)
        self.worker.settle(sub["id"], verdict, "user")

    def _ring(self, sub):
        """What to say, and then how it went."""
        known, who = self.company(sub), self.store.get("profile")
        if not who:
            return self._cancel(sub)
        number = known["phone"] if known and known["phone"] else ""
        self.say(f"📞 <b>Call {e(sub['company'])} yourself</b>\n" + (f"Number: <code>{e(number)}</code>" if number else "I don't know their number. Look on their website, your card or an old bill.")
                 + f"\n\n<b>Say:</b> “{e(ownphone.opening(sub['company'], who['name'], who['email']))}”\n\n" + "\n".join(f"<b>If:</b> “{e(a)}”\n<b>Say:</b> {e(x)}" for a, x in ownphone.ANSWERS)
                 + "\n\n<b>Before you hang up, ask:</b>\n" + "\n".join(f"• {e(x)}" for x in ownphone.BEFORE) + "\n\nHow did it go?",
                 [[b(label, f"rang:{sub['id']}:{k}")] for k, (label, _) in ownphone.OUTCOMES.items()])

    def _rang(self, sub, kind=""):
        if kind == "nobody":
            self.called(sub, kind)
            return self.say("Okay. Try again later, or pick another way.", [[b("📞 Show me what to say", f"ring:{sub['id']}")], [b("Another way", f"cancel:{sub['id']}")]])
        if kind in ownphone.OUTCOMES:
            self.store.put("pending", {"kind": "called", "sub": sub["id"], "how": kind})
            self.say("Type or <b>say</b> what they told you, with the reference number if they gave one. Or send “-” if there's nothing to add.\n<b>Never</b> send a password, a code or a full card number.")

    def _by_hand(self, sub):
        self.by_hand(sub)
        known, store = self.company(sub), billing.only(self.store, sub)
        if store:
            return self._ask("proof", sub["id"], f"Good. {billing.STORES[store][0]} usually confirms by email. Send me a <b>screenshot</b> of the confirmation, or <b>paste</b> it here.")
        link = f"\nTheir cancel page: {e(known['cancel_url'])}" if known and known["cancel_url"] else ""
        self._ask("proof", sub["id"], f"Cancel <b>{e(sub['company'])}</b> on its website, in its app, or in your App Store or Google Play subscriptions.{link}\n\n"
                  "Then send me a <b>screenshot</b> of the confirmation page, or <b>paste</b> the confirmation email here.")

    def _paste(self, sub):
        self._ask("proof", sub["id"], f"Paste what <b>{e(sub['company'])}</b> sent you, or send a screenshot.")

    def _photo(self, message):
        pending = self.store.get("pending") or {}
        if pending.get("kind") != "proof":
            return self.say("I'm not waiting for a picture. For statements, please send the file itself (CSV or PDF).")
        self.keep_picture(pending["sub"], self.tg.download(message["photo"][-1]["file_id"]))
        self.store.put("pending", {})
        sub = self.store.sub(pending["sub"])
        seen = self.picture(sub)["seen"] if self.picture(sub) else None
        self.say(f"🖼 Saved. {e(sight.told(seen, sub['company']))}\n\nDoes it clearly say the subscription <b>is cancelled</b>?",
                 [[b("I'm sure it's cancelled" if seen and seen["kind"] == "no" else "Yes, it's cancelled", f"photo:{pending['sub']}:yes")], [b("Not clearly", f"photo:{pending['sub']}:no")]])

    def keep_picture(self, sub_id, data, ending="jpg"):
        """Saves a screenshot, from the chat or the website, until the person says what it shows."""
        digest = hashlib.sha256(data).hexdigest()
        folder = self.cfg.data_dir / "proof"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"proof/{digest[:16]}.{ending}"
        (self.cfg.data_dir / name).write_bytes(data)
        self.worker.save_proof(sub_id, None, "self", "screenshot", "Sent by you", "",
                               checker.Verdict("supporting", "A screenshot from you."), file=name, digest=digest)
        self._look(self.store.one("SELECT * FROM proof WHERE id=(SELECT max(id) FROM proof WHERE sub_id=? AND kind='screenshot')", sub_id), data)

    def _look(self, row, data):
        seen = sight.look(data, self.store.sub(row["sub_id"])["company"])
        self.store.put("picture", {"id": row["id"], "seen": seen})
        return seen

    def picture(self, sub):
        """The screenshot that is waiting for an answer, with what Tollbane read in it as "seen", or None."""
        kept = self.store.get("picture") or {}
        old = isinstance(kept, int)                       # saved before Tollbane could read them
        row = self.store.one("SELECT * FROM proof WHERE id=? AND sub_id=?", kept if old else kept.get("id", 0), sub["id"]) if sub["status"] in ("waiting", "not_proven") else None
        path = self.cfg.data_dir / row["file"] if row else None
        if not row or not path.is_file():
            return None
        return {**dict(row), "seen": self._look(row, path.read_bytes()) if old else kept["seen"]}

    def _photo_answer(self, sub, answer):
        ok, shown = answer == "yes", self.picture(sub)
        if shown:
            self.store.run("UPDATE proof SET reason=? WHERE id=?", sight.outcome(shown["seen"], ok), shown["id"])
            self.store.put("picture", {})
        self.worker.settle(sub["id"], checker.Verdict(checker.CANCELLED, "You confirmed it from the screenshot.") if ok
                           else checker.Verdict(checker.NOT_PROVEN, "The screenshot doesn't clearly say it's cancelled."), "user")

    # typing -------------------------------------------------------------------

    def _ask(self, kind, sub_id, text):
        self.store.put("pending", {"kind": kind, "sub": sub_id})
        self.say(text)

    def _text(self, text):
        if text.startswith("/"):
            self.store.put("pending", {})
            command, _, rest = text[1:].partition(" ")
            action = {"start": self._start, "help": lambda r: self.say(HELP), "subs": self._subs, "status": self._status, "history": self._history, "scan": self._scan, "approvals": self._approvals,
                      "trial": self._trial, "account": self._account, "proof": self._proof, "delete": self._delete}.get(command.split("@")[0].lower())
            return action(rest.strip()) if action else self.say(HELP)
        pending = self.store.get("pending") or {}
        kind, sub = pending.get("kind"), self.store.sub(pending.get("sub") or 0)
        if kind == "profile":
            return self._profile(text, sub)
        if kind == "proof" and sub:
            self.store.put("pending", {})
            return self.take_reply(sub, text)
        if kind == "called" and sub:
            words = "" if text.strip() in ("-", "–", "—") else text
            try:
                self.called(sub, pending["how"], words, checker.find_reference(words))
            except lock.Locked as err:
                return self.say(f"⚠️ {e(str(err))}")
            self.store.put("pending", {})
            return
        if kind == "number" and sub:
            try:
                self.keep_number(sub, text)
            except lock.Locked as err:
                return self.say(str(err))
            last = self.store.one("SELECT * FROM approvals WHERE sub_id=? AND status='pending' ORDER BY id DESC", sub["id"])
            if not last:
                return self.say("Saved. I'll use it next time I write to them.")
            asked = json.loads(last["payload"])
            return self._propose(sub, last["action"], asked["route"], asked["to"])
        if kind == "answer" and sub:
            try:
                a, payload = self.answer(sub, text)
            except lock.Locked as err:
                return self.say(f"⚠️ {e(str(err))}")      # still waiting for an answer
            self.store.put("pending", {})
            return self._card(a, payload, sub)
        if kind == "contact_any" and sub:
            kind = ("contact_email" if self.cfg.practice else "contact_own") if "@" in text else "contact_phone"
        if kind in ("contact_email", "contact_own", "follow_email") and sub:
            m = EMAIL.fullmatch(text)
            if not m:
                return self.say("That doesn't look like one email address. Try again, or /help.")
            self.store.put("pending", {})
            self.remember(sub, "email", text.lower())
            route = "email" if kind == "contact_email" else self.by_email()
            return self._propose(sub, "followup" if kind == "follow_email" else "cancel", route, text.lower())
        if kind == "contact_phone" and sub:
            number = re.sub(r"[\s().-]", "", text)
            if not re.fullmatch(r"\+[1-9]\d{7,14}", number):
                return self.say("Please include + and the country code, like +15555550100.")
            self.store.put("pending", {})
            self.remember(sub, "phone", number)
            if "phone" not in dict(self.routes()):
                return self.say("Saved, but I can't make calls yet. An email address works best.", [[b("✏️ Add their email", f"other:{sub['id']}")]])
            return self._propose(sub, "cancel", "phone", number)
        self.say(HELP)

    def take_reply(self, sub, text):
        """The owner pasted what the company wrote."""
        verdict = checker.judge_text(text)
        self.worker.save_proof(sub["id"], None, "self", "pasted-text", "Pasted by you", text, verdict)
        self.worker.look_for_asks(sub["id"], text, verdict)
        self.worker.settle(sub["id"], verdict, "user")

    def answer(self, sub, words):
        """The owner's own answer to what a company asked, as an email that still needs their yes. Returns the approval and the email."""
        words = words.strip()
        if not words or len(words) > 2000:
            raise lock.Locked("Please write an answer of up to 2,000 letters.")
        if asks.unsafe(words):
            raise lock.Locked(asks.unsafe(words) + " Nothing was sent.")
        need = next(iter(asks.still(self.store, sub["id"])), None)
        theirs = self.store.one("SELECT * FROM proof WHERE id=?", need["proof_id"]) if need else None
        asked = self.store.one("SELECT j.route, a.payload FROM jobs j JOIN approvals a ON a.id=j.approval_id WHERE j.id=?", theirs["job_id"]) if theirs and theirs["job_id"] else None
        before, known = json.loads(asked["payload"]) if asked else {}, self.company(sub)
        wrote = checker.address(theirs["source"]) if theirs and theirs["kind"] == "email-reply" else ""
        to = wrote or (before["to"] if "@" in before.get("to", "") else "") or (known["email"] if known else "")
        if not to:
            raise lock.Locked("Tollbane has no email address for them yet. Add it first, or contact them yourself.")
        route = asked["route"] if asked and asked["route"] in dict(self.routes()) and asked["route"] != "phone" else self.by_email()
        return self.draft(sub, "answer", route, to, {"words": words, "before": before if before.get("subject") else {}, "id": theirs["external_id"] if wrote else ""})

    def save_profile(self, name, email):
        self.store.put("profile", {"name": name, "email": email})
        self.store.log("account details saved")

    def _profile(self, text, sub):
        m = EMAIL.search(text)
        name = re.sub(r"\s+", " ", EMAIL.sub("", text)).strip(" ,;<>") if m else ""
        if not m or not name or len(name) > 80:
            return self.say("I need both, like this: <code>Your Name, you@example.com</code>")
        self.save_profile(name, m[0])
        self.store.put("pending", {})
        self.say(f"Saved: {e(name)}, {e(m[0])}.")
        if sub:
            self._cancel(sub)

    # commands -----------------------------------------------------------------

    def _start(self, _):
        self.say("👋 I'm <b>Tollbane</b>. I end charges you don't want, and I keep the proof.\n"
                 + self.tag + "\n" + HELP)

    def _account(self, _):
        self._ask("profile", None, "What name and email are on your accounts?\nFor example: <code>Your Name, you@example.com</code>")

    def _scan(self, _):
        gmail = self.services.gmail
        if not gmail or not gmail.address:
            return self.say("Your Gmail isn't connected yet. " + (f"Connect it on the website: {e(self.cfg.site_url)}/settings" if gmail else "Send me a bank statement instead."))
        if self.scanner.start():
            return self.say("🔎 Looking through your Gmail for subscriptions, trials and price rises. I'll tell you when I'm done.")
        self.say("I'm already looking. I'll tell you when I'm done." if self.scanner.busy else "I can't scan right now. Please try again later.")

    def scanned(self, found, seen, emails, alone=False):
        """Called when a Gmail scan ends."""
        if alone and not found and not seen:
            return                                        # a weekly look that found nothing is not worth a message
        if alone and self.tells == "email":
            names = list(dict.fromkeys([self.store.sub(f["sub_id"])["company"] for f in found] + [s["company"] for s in seen]))
            return self.alert("Your weekly scan found something", "", mail=f"Tollbane checked {emails} new email{'s' if emails != 1 else ''} and found something to look at:\n\n" + "\n".join(f"- {n}" for n in names[:20])
                              + f"\n\nDecide here: {self.cfg.site_url.rstrip('/')}/home")
        self.say(("🗓 <b>Your weekly scan found something.</b>\n" if alone else "") + f"✅ I checked {emails} email{'s' if emails != 1 else ''} in your Gmail. I keep only the company, price and date." + ("" if alone else " I'll look again every week." if self.store.get("weekly", True) else ""))
        if found or not seen:
            self._report(found)
        self._noticed(seen)

    def spot_line(self, s):
        """What is known about a trial, plan or notice, in one sentence. Shared with the website."""
        when = lambda iso: f"{int(iso[8:10])} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(iso[5:7]) - 1]}"
        cost, past = spots.price(s), s["ends"] and s["ends"] < self.store.now()[:10]
        if cost and s["period"]:
            cost += f" a {leaks.NAMES[s['period']]}"
        if s["kind"] == "trial":
            ends = f"Free trial ended {when(s['ends'])}." if past else f"Free trial ends {when(s['ends'])}." if s["ends"] else f"Free trial. End date not shown in the email from {when(s['seen'])}."
            return ends + (f" Then {cost}." if cost else " Price not shown.")
        if s["kind"] == "renewal":
            return f"Renews {when(s['ends'])}. " + (f"{cost}." if cost else "Price not shown.")
        if s["kind"] == "price_up":
            return f"Price goes up{f' to {cost}' if cost else ''}{f' on {when(s["ends"])}' if s['ends'] else ''}." + ("" if cost else " New price not shown.")
        if s["kind"] == "failed":
            return f"A payment failed on {when(s['seen'])}, so you may still have this plan." + (f" {cost}." if cost else " Price not shown.")
        return f"An email from {when(s['seen'])} says you have a plan." + (f" {cost}." if cost else " Price not shown.")

    def _noticed(self, seen):
        for s in seen[:10]:
            self.say(f"{SPOTS[s['kind']]} <b>{e(s['company'])}</b>{f' · {e(self.on(s))}' if self.on(s) else ''}\n{e(self.spot_line(s))}", [[b("✂️ Cancel it", f"spotcancel:{s['id']}"), b("👍 Keep", f"spotkeep:{s['id']}")]])
        if len(seen) > 10:
            self.say(f"And {len(seen) - 10} more. They are all on your Overview page.")

    def _approvals(self, _):
        rows = self.store.all("SELECT * FROM approvals WHERE status='pending' AND expires_at>? ORDER BY id", self.store.now())
        if not rows:
            return self.say("Nothing is waiting for your yes.")
        for a in rows:
            sub, p = self.store.sub(a["sub_id"]), json.loads(a["payload"])
            self._card(a, p, sub) if a["action"] != "dispute" else self._dispute(sub)

    def _row(self, s, seen):
        """One subscription, with its trial or notice if it has one."""
        state = {"active": "active", "keep": "keeping", "unsure": "not sure yet", "waiting": "waiting for the company"}.get(s["status"]) or evidence.outcome(self.store, s)
        watch = (after.state(self.store, s) or {}).get("text")
        note = "" if s["status"] == "cancelled" else next((self.spot_line(x) for x in seen if x["company_key"] == leaks.brand(s["company_key"])), "").replace(" Price not shown.", "")
        return (f"<b>{s['id']}. {e(s['company'])}</b>  {leaks.price(s)}{f' · {e(self.on(s))}' if self.on(s) else ''}\n    {e(state)}" + (f". {e(watch)}" if watch else "")
                + (f"\n    {e(note)}" if note else ""))

    def _subs(self, _):
        subs, seen = self.store.all("SELECT * FROM subscriptions ORDER BY status, company"), spots.visible(self.store)
        if not subs and not seen:
            return self.say("I don't know any subscriptions yet. Use /scan to look in your Gmail, or send me a bank statement.")
        lines = [self._row(s, seen) for s in subs]
        rows = [[b(f"✂️ Cancel {s['company']}"[:40], f"cancel:{s['id']}")] for s in subs if s["status"] in ("active", "keep", "unsure", "not_proven")]
        if subs:
            self.say("\n".join(lines), rows[:20])
        shown = {leaks.brand(s["company_key"]) for s in subs if s["status"] != "cancelled"}
        self._noticed([s for s in seen if s["company_key"] not in shown])                              # those are in the list already

    def _status(self, _):
        count = {r["status"]: r["n"] for r in self.store.all("SELECT status, count(*) n FROM subscriptions GROUP BY status")}
        proven = self.store.one("SELECT count(*) n FROM subscriptions WHERE status='cancelled' AND confirmed_by='company'")["n"]
        saved = leaks.total(self.store.all("SELECT * FROM subscriptions s WHERE status='cancelled' AND NOT EXISTS (SELECT 1 FROM leaks WHERE sub_id=s.id AND kind='after_cancel')"), self.cfg.currency)
        failed = self.store.one("SELECT count(*) n FROM jobs WHERE status IN ('failed','unknown')")["n"]
        self.say(f"📊 <b>Scoreboard</b>\n{self.tag}Proven by the company: {proven}\nConfirmed by you: {count.get('cancelled', 0) - proven}\n"
                 f"Not proven: {count.get('not_proven', 0)}\nWaiting: {count.get('waiting', 0)}\nFailed attempts: {failed}\n\n"
                 f"Stopped so far: about {saved or money(0, self.cfg.currency)} a year.")

    def _history(self, _):
        rows, today, day, lines = steps.recent(self.store, 15)[::-1], self.store.clock().date(), "", []
        for r in rows:
            on = date.fromisoformat(r["at"][:10])
            name = {0: "Today", 1: "Yesterday"}.get((today - on).days, f"{on.day} {on:%B}")
            if name != day:
                lines, day = [*lines, f"\n<b>{name}</b>"], name
            head, more = steps.line(r)
            lines.append(f"{MARKS.get(r['result'], '▫️')} {r['at'][11:16]}  {e(head)}" + (f"\n      <i>{e(more[:120])}</i>" if more else ""))
        site = f"\nSee more: {e(self.cfg.site_url.rstrip('/'))}/history" if self.cfg.site_url else ""
        self.say("🧾 <b>What I've done</b>\n" + ("\n".join(lines) + "\n\nTimes are in UTC." if lines else "\nNothing yet. Send /scan or a bank statement to start.") + site
                 + ("\n✅ Checked: nobody has changed this history." if self.store.log_intact() else "\n🚨 The history was altered."))

    def _trial(self, rest):
        m = re.fullmatch(r"(.+?)\s+(\d{4}-\d{2}-\d{2})(?:\s+(\S+))?", rest)
        try:
            ends = date.fromisoformat(m[2]) if m else None
        except ValueError:
            ends = None
        if not ends or ends <= self.store.clock().date():
            return self.say("Tell me the name, the date it starts charging, and the price:\n<code>/trial Netflix 2027-01-15 15.99</code>")
        due = max(self.store.clock().date(), ends - timedelta(days=2)).isoformat()
        cost = reader.parse_amount(m[3]) if m[3] else None
        currency = next((c for s, c in reader.SYMBOLS.items() if s in (m[3] or "")), self.cfg.currency)
        self.store.run("UPDATE spotted SET done=0 WHERE company_key=? AND kind='trial'", leaks.brand(reader.company_of(m[1])[1]))
        spots.add(self.store, "trial", m[1][:60], self.store.clock().date(), ends, cost[0] if cost else None, currency)
        self.say(f"🎁 I'll warn you on {due}, before <b>{e(m[1])}</b> starts charging.")

    def _proof(self, rest):
        sub = self.store.sub(int(rest)) if rest.isdigit() else None
        if not sub:
            return self.say("Which one? For example <code>/proof 2</code>. See the numbers in /subs.")
        self.worker.pack(sub["id"])

    def _delete(self, _):
        code = self.store.one("SELECT hex(randomblob(4)) c")["c"]
        self.store.put("erase", code)
        self.say("🗑 This erases every charge, approval, proof file and the whole history from Tollbane. It can't be undone.\n"
                 "It won't cancel anything, and copies already in Box or this chat stay there.", [[b("Erase everything", f"erase:0:{code}")]])

    def _erase(self, args):
        if len(args) != 2 or self.store.get("erase") != args[1]:
            return self.say("That button has expired. Use /delete again.")
        if self.worker.busy():
            return self.say("I'm in the middle of something. Press Stop first, then use /delete again.")
        self.wipe()
        self.say("🗑 Done. I've erased everything I had saved.")

    def wipe(self):
        if self.services.gmail:
            self.services.gmail.disconnect()
        for folder in ("proof", "evidence"):
            shutil.rmtree(self.cfg.data_dir / folder, ignore_errors=True)
        self.store.erase()
        self.forget()

    # called by the worker -----------------------------------------------------

    def _name(self, job):
        return e(self._plain(job))

    def _plain(self, job):
        return self.store.sub(job["sub_id"])["company"]

    def started(self, job):
        if job["route"] in ("own", "gmail"):
            if job["route"] == "gmail" and job["message_id"]:
                self._edit(job["message_id"], f"✉️ Email sent to <b>{self._name(job)}</b> from your Gmail.\n<b>Sent doesn't mean cancelled yet.</b>")
            if self.services.gmail and self.services.gmail.address:
                return None if job["route"] == "gmail" and job["message_id"] else self.say(f"👀 I'm watching your Gmail{'s' if len(self.gmails) > 1 else ''} for an answer from <b>{self._name(job)}</b>.")
            inbox = self.services.mail and self.cfg.agentmail_inbox
            return self.say(f"👀 I'm waiting for <b>{self._name(job)}</b> to answer.\n" + (f"If they reply only to you, forward it to <code>{e(inbox)}</code>, or paste it here." if inbox
                            else "When they reply, paste it here and I'll check it."), [[b("Paste their reply", f"paste:{job['sub_id']}")]])
        text = (f"✉️ Email sent to <b>{self._name(job)}</b>. I'm waiting for the reply.\n<b>Sent doesn't mean cancelled yet.</b>" if job["route"] == "email"
                else f"📞 Calling <b>{self._name(job)}</b> now.")
        rows = [[b("🛑 Stop the call", f"stop:{job['id']}")]] if job["route"] == "phone" else None
        self._edit(job["message_id"], text, rows) if job["message_id"] else self.say(text, rows)

    def failed(self, job, why):
        self.alert(f"{self._plain(job)}: that didn't work", f"⚠️ <b>{self._name(job)}</b>: that didn't work. {e(why)}\nNothing was cancelled.",
                 ([[b("📞 I'll call them, show me what to say", f"ring:{job['sub_id']}")]] if job["route"] == "phone" else []) + [[b("Try another way", f"cancel:{job['sub_id']}")]], f"/sub/{job['sub_id']}")

    def unknown(self, job, why):
        self.alert(f"{self._plain(job)}: please check", f"❓ <b>{self._name(job)}</b>: {e(why)}. It may or may not have gone out, so I won't repeat it on my own.\n"
                 "If you hear from them, paste it here.", [[b("Paste their reply", f"paste:{job['sub_id']}")], [b("Ask me to try again", f"cancel:{job['sub_id']}")]], f"/sub/{job['sub_id']}")

    def retrying(self, job):
        at = datetime.strptime(job["run_after"], "%Y-%m-%dT%H:%M:%SZ")
        self.say(f"📵 Nobody answered at <b>{self._name(job)}</b>. I'll try again at {at:%H:%M} UTC on {at.day} {at:%B}.", [[b("🛑 Stop", f"stop:{job['id']}")]])

    def stranger(self, job, sender):
        self.say(f"🕵️ Someone at {e(sender)} replied about <b>{self._name(job)}</b>, but that isn't the company's address. I saved it and I'm not counting it.")

    def pending(self, job, verdict):
        if self._needs(self.store.sub(job["sub_id"])):
            return
        self.say(f"⏳ <b>{self._name(job)}</b>: {e(verdict.reason)} I'm still waiting.")

    def silent(self, job, days, over=False):
        name, path = self._name(job), f"/sub/{job['sub_id']}"
        rows = [[b("✉️ Follow up", f"follow:{job['sub_id']}")], [b("I'll handle it", f"self:{job['sub_id']}")]]
        if over:
            return self.alert(f"{self._plain(job)} never replied", f"🔇 <b>{name}</b> hasn't replied in {days} days, so I've stopped watching for it. It isn't cancelled. Ask again, or sort it out with them another way.", rows, path)
        self.alert(f"{self._plain(job)} hasn't replied yet", f"🔇 <b>{name}</b> hasn't replied in {days} days. Many companies take a while, and I'm still watching. A follow-up can help.", rows, path)

    def verdict(self, sub, verdict):
        if verdict.status != checker.CANCELLED and self._needs(sub):
            return
        path, name, ref = f"/sub/{sub['id']}", e(sub["company"]), f"\nReference: <code>{e(verdict.reference)}</code>" if verdict.reference else ""
        if verdict.status == checker.CANCELLED:
            by = "Proven" if sub["confirmed_by"] == "company" else "Confirmed by you, not checked by me"
            return self.alert(f"{sub['company']}: cancelled", f"🎉 <b>{name}: Cancelled</b>\n{self.tag}{by}. {e(verdict.reason)}{ref}\n\nI'll watch for new charges. {e(after.state(self.store, sub)["text"])}.", path=path)
        if verdict.status == checker.PENDING:
            return self.say(f"⏳ <b>{name}: Waiting</b>\n{e(verdict.reason)}", [[b("Paste their reply", f"paste:{sub['id']}")]])
        self.alert(f"{sub['company']}: not proven yet", f"⚠️ <b>{name}: Not proven</b>\n{self.tag}{e(verdict.reason)}{ref}\n\nI won't call this cancelled.",
                 [[b("✉️ Ask for written proof", f"follow:{sub['id']}")], [b("I'll handle it", f"self:{sub['id']}")]], path)

    def evidence(self, sub, name, content, boxed):
        if not self.cfg.chat:
            return
        where = {True: "\nA copy is in your Box.", False: "\n⚠️ The Box copy failed. I still have mine.", None: ""}[boxed]
        try:
            self.tg.document(self.cfg.chat, name, content, f"📁 Evidence for <b>{e(sub['company'])}</b>. Open receipt.html first.{where}")
        except ServiceError as err:
            self.store.log("evidence not delivered", "error", str(err), sub["id"])
            self.say("⚠️ I couldn't send the evidence file here. It's saved. Use /proof to try again.")

    def reminder(self, r):
        rows = None
        if r["kind"] == "decide":
            rows = [[b("✂️ Cancel it", f"cancel:{r['sub_id']}"), b("👍 Keep", f"keep:{r['sub_id']}")]]
        extra = "\n📄 Please send your latest statement." if r["kind"] == "statement" else ""
        self.alert("A reminder from Tollbane", f"⏰ {e(r['text'])}{extra}", rows, f"/sub/{r['sub_id']}" if r["sub_id"] else "/home")

    def remind(self, items):
        """What is still waiting for them, all in one message. Each is (kind, id, sentence)."""
        n, site = len(items), self.cfg.site_url.rstrip("/")
        press = {"needs": ("✍️ Answer {}", "answer"), "self": ("Show what {} said", "paste"), "proof": ("✉️ Ask {} again", "follow"), "choice": ("✂️ Cancel {}", "cancel")}
        rows = [[b(press[kind][0].format(self.store.sub(i)["company"])[:60], f"{press[kind][1]}:{i}")] for kind, i, _ in items if kind in press][:8]
        where = {"yes": "/approve/{}"}
        self.alert(items[0][2] if n == 1 else f"{n} things are waiting for you", f"⏰ <b>{'Still' if n == 1 else f'{n} things are'} waiting for you</b>\n\n" + "\n".join(f"• {e(text)}" for *_, text in items)
                   + ("\n\nSee /approvals" if any(kind == "yes" for kind, *_ in items) else ""), rows,
                   mail="\n\n".join(f"{text}\n{site}{where.get(kind, '/sub/{}').format(i)}" for kind, i, text in items))
