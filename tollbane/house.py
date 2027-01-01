"""One Tollbane for each person, each with its own database, approval lock and history.

The owner's keeps its old place on disk. Guests get practice mode unless both the owner's mode
and TOLLBANE_GUESTS are live, and then they send every email from their own address.
"""
import hashlib
import json
import os
import threading
import time
from dataclasses import replace
from datetime import timedelta
from html import escape

from .accounts import Accounts
from .ai import AIError
from .backup import Backup, code_of
from .db import iso
from .gmail import Google, Mailboxes
from .leaks import brand
from .logos import Logos
from .memory import Memory
from .reader import hide_names
from .services import Mailroom, ServiceError
from .vault import Vault, locked

TIMER_HOURS, TIMER_GRACE = timedelta(hours=3), timedelta(minutes=20)


class Allowance:
    """The AIs for one person. Guests have a daily limit: out of allowance looks like AI being unavailable.
    The person's own name is hidden here, because only here is it known whose email it is."""

    def __init__(self, ai, may, names=lambda: ()):
        self.ai, self.may, self.names = ai, may, names

    def _use(self):
        if not self.may():
            raise AIError("daily limit reached")

    def extract_charges(self, text):
        self._use()
        return self.ai.extract_charges(text)

    def find_contact(self, company):
        self._use()
        return self.ai.find_contact(company)

    def read_receipts(self, emails):
        self._use()
        names = self.names()
        return self.ai.read_receipts([{**m, "subject": hide_names(m["subject"], names, m["from"]), "text": hide_names(m["text"], names, m["from"])} for m in emails])

    def wants(self, text):
        self._use()
        return self.ai.wants(hide_names(text, self.names()))

    def agrees_cancelled(self, text):
        return self.ai.agrees_cancelled(hide_names(text, self.names())) if self.may() else None


class House:
    def __init__(self, cfg, telegram=None, clock=None):
        from .app import Tollbane
        self.base, self.clock, self.build = cfg.data_dir, clock, Tollbane
        self.base.mkdir(parents=True, exist_ok=True)
        self.base.chmod(0o700)
        self.accounts = Accounts(self.base / "site.db", clock)
        self.google_file = self.base / "google.json"      # codes the owner pasted on /setup, if they are not in .env
        self.vault, cfg = Vault(self.base), replace(cfg, key_dir=self.base)
        if not cfg.google_client_id and self.google_file.exists():
            kept = json.loads(self.google_file.read_text())
            if not locked(kept["google_client_secret"]):  # saved before it was locked
                self._keep_google(kept)
            cfg = replace(cfg, **{**kept, "google_client_secret": self.vault.open("client", kept["google_client_secret"])})
        self.google = Google(cfg)
        self.owner = Tollbane(replace(cfg, chat_id=self._chat(cfg.owner_id)), telegram, clock, home=self)
        self.cfg, self.telegram, self.ai = self.owner.cfg, self.owner.telegram, self.owner.bot.services.ai
        self.google.cfg = self.cfg
        if self.ai:
            self.owner.bot.services.ai = Allowance(self.ai, lambda: True, self._names(self.owner, cfg.owner_id))
        self.guests_practice = self.owner.cfg.practice or cfg.guests != "live"
        self.mail = Mailroom(cfg.agentmail_url, cfg.agentmail_inbox) if not self.owner.cfg.practice and cfg.agentmail_url and cfg.agentmail_inbox else None
        if self.mail:
            self.owner.bot.services.mail = self.mail      # everyone shares one inbox, and one look at it
        self.logos = Logos(self.base / "logos")
        self.apps, self.lock, self.running, self._username = {cfg.owner_id: self.owner}, threading.RLock(), False, ""
        self.box = self.owner.bot.services.box
        self.memory, self.backup = Memory(self.accounts, self.box), Backup(self, self.box) if self.box else None
        self.carer, self.next_care = None, 0
        self._share(self.owner, cfg.owner_id)
        self.owner.bot.forget = lambda: self.forget(cfg.owner_id)
        self.held = threading.Event()

    # people -------------------------------------------------------------------

    def _names(self, app, person_id):
        """What this person is called, as far as Tollbane knows."""
        def names():
            row, own = self.accounts.person(person_id), app.store.get("profile") or {}
            return f'{row["name"] if row else ""} {own.get("name", "")}'.split()
        return names

    def _chat(self, person_id):
        """The Telegram chat this person uses, or 0."""
        row = self.accounts.person(person_id)
        return (row["telegram_id"] or 0) if row else max(person_id, 0)

    def app(self, person_id):
        """The Tollbane that belongs to this person."""
        with self.lock:
            if person_id not in self.apps:
                cfg = replace(self.cfg, data_dir=self.base / "people" / str(int(person_id)), owner_id=person_id, chat_id=self._chat(person_id),
                              mode="practice" if self.guests_practice else "live",
                              may_send=False, claude_url="", gemini_url="", okey_url="", groq_url="", agentmail_url="", vapi_url="", box_url="")      # the owner's accounts are not for guests
                app = self.build(cfg, self.telegram, self.clock, home=self)
                if self.mail and not self.guests_practice:
                    app.bot.services.mail = self.mail     # only to read replies: may_send is off
                if self.ai:
                    app.bot.services.ai = Allowance(self.ai, lambda: self.accounts.use_ai(person_id, self.cfg.guest_ai, self.cfg.guests_ai), self._names(app, person_id))
                app.bot.may_listen = lambda: self.accounts.use_ai(person_id, self.cfg.guest_ai, self.cfg.guests_ai)
                app.bot.forget = lambda: self.forget(person_id)
                self._share(app, person_id)
                self.apps[person_id] = app
                if self.running:
                    app.start()
            return self.apps[person_id]

    @property
    def room_for_more(self):
        return self.cfg.signups == "open" and len(self.accounts.everyone()) < self.cfg.max_people

    def _who(self, telegram_id):
        """The person who uses this Telegram, or None."""
        row = self.accounts.by_telegram(telegram_id)
        if row:
            return row["id"]
        return self.cfg.owner_id if telegram_id == self.cfg.owner_id and not self.accounts.person(self.cfg.owner_id) else None

    # Google -------------------------------------------------------------------

    def google_back(self, start, code, person):
        """Google sent somebody back. Returns (person id or None, what happened)."""
        got = self.google.exchange(code, start["verifier"])
        if not got["id"] or not got["email"]:
            return None, "failed"
        if not got["allowed"]:
            self.google.revoke(got["token"])              # they left a box unticked
            return None, "boxes"
        owner = self.accounts.by_google(got["id"])
        if person:
            if owner and owner["id"] != person["id"]:
                return None, "taken"
            person_id = person["id"]
        elif owner:
            person_id = owner["id"]
        elif not self.room_for_more:
            self.google.revoke(got["token"])
            return None, "closed"
        else:
            person_id = None
        have = self.app(person_id).bot.services.gmail.addresses if person_id else []
        if len(have) >= self.cfg.max_gmails and got["email"] not in have:
            self.google.revoke(got["token"])
            return None, "full"
        if not got["refresh"] and got["email"] not in have:
            return None, "again"                          # Google only gives the lasting permission when asked to
        if person_id is None:
            person_id = self.accounts.join_google(got["id"], got["email"], got["name"])
        self.accounts.set_google(person_id, got["id"], got["email"])
        app = self.app(person_id)
        if got["refresh"]:
            with app.turn:
                app.bot.services.gmail.connect(got["email"], got["refresh"])
            if got["email"] not in have:
                app.bot.scanner.start()                   # first look, straight away. A scan that is already running gets to it by itself
        return person_id, "ok"

    def drop_gmail(self, person_id, email):
        """Takes one Gmail away and tells Google. After the last one, Tollbane only remembers whose account it is, so they can come back."""
        app = self.app(person_id)
        if email not in app.bot.services.gmail.addresses:
            return False
        last = len(app.bot.services.gmail.addresses) == 1
        app.bot.services.gmail.disconnect(email)
        if not last:
            self.accounts.drop_google(person_id, email)
        return True

    def drop_telegram(self, person_id):
        self.accounts.set_telegram(person_id, None)
        self.app(person_id).cfg.chat_id = 0

    def _link(self, person_id, telegram_id, username):
        """Adds a Telegram to an account. Returns False if that Telegram has its own account with its own Gmail."""
        other = self._who(telegram_id)
        if other is None or other == person_id:
            self.accounts.set_telegram(person_id, telegram_id, username)
            self.app(person_id).cfg.chat_id = telegram_id
            return True
        row = self.accounts.person(other)
        if row and row["google_id"]:
            return False
        # The Telegram account came first, so it stays, and this Google sign-in moves into it.
        gone, stays = self.app(person_id), self.app(other)
        if not row:
            self.accounts.join(telegram_id, self.accounts.person(person_id)["name"], username)
        with gone.turn:
            kept = gone.bot.services.gmail.saved
            gone.bot.services.gmail.disconnect(tell_google=False)
            self.accounts.move(person_id, other)
            gone.bot.forget = lambda: self.accounts.note(f"erase:{person_id}", "yes") if self.backup else None
            gone.bot.wipe()
        for k in kept:
            stays.bot.services.gmail.connect(k["email"], k["refresh"])
        if kept:
            stays.bot.scanner.start()
        return True

    def username(self):
        if not self._username:
            self._username = self.telegram.api("getMe")["username"]
        return self._username

    def _keep_google(self, new):
        with os.fdopen(os.open(self.google_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({**new, "google_client_secret": self.vault.close("client", new["google_client_secret"])}, f)

    def set_google(self, client_id, secret, site):
        """Saves the codes for Google sign-in and Gmail, and switches both on."""
        new = {"google_client_id": client_id, "google_client_secret": secret, "site_url": site}
        self._keep_google(new)
        for cfg in [self.cfg, *(a.cfg for a in self.apps.values())]:
            for name, value in new.items():
                setattr(cfg, name, value)
        for app in self.apps.values():
            app.bot.services.gmail = Mailboxes(app.cfg, app.store)

    # messages from Telegram ---------------------------------------------------

    def handle(self, update):
        query = update.get("callback_query")
        message = query.get("message") if query else update.get("message")
        sender = (query or message or {}).get("from") or {}
        who, private = sender.get("id"), ((message or {}).get("chat") or {}).get("type") == "private"
        words = (message or {}).get("text", "").split() if not query else []
        if who and private and self.cfg.owner_id:
            try:
                if len(words) == 2 and words[0] == "/start" and words[1].startswith("w") and len(words[1]) == 41:
                    return self._signin(sender, words[1])
                if query and query.get("data", "").startswith("web:"):
                    return self._number(query, message, who)
                person_id = self._who(who)
                if person_id is None:
                    if words[:1] != ["/start"]:
                        return
                    if self.accounts.person(who):         # they took this Telegram off their account
                        return self.telegram.send(who, "This Telegram isn't connected. Sign in on the website and add it in Settings.")
                    if not self.room_for_more:
                        return self.telegram.send(who, "👋 Tollbane isn't open to new people yet.")
                    self._join(sender)
                    person_id = who
            except ServiceError:
                return                                    # they can tap the link again
            return self.app(person_id).handle(update)
        self.owner.handle(update)

    def _join(self, sender):
        self.accounts.join(sender["id"], str(sender.get("first_name") or "You"), str(sender.get("username") or ""))

    def _signin(self, sender, code):
        who, asked = sender["id"], self.accounts.by_code(code)
        if not (asked and asked["link_to"]) and self._who(who) is None and (self.accounts.person(who) or not self.room_for_more):
            self.accounts.refuse(code)
            return self.telegram.send(who, "👋 Tollbane isn't open to new people yet.")
        claimed = self.accounts.claim(code, who, str(sender.get("first_name") or "You"), str(sender.get("username") or ""))
        if not claimed:
            return self.telegram.send(who, "That sign-in link has expired or was already used. Open the website and try again.")
        row, numbers = claimed
        what = "Connecting this Telegram to a Tollbane account?" if row["link_to"] else "Signing in to the Tollbane website?"
        self.telegram.send(who, f"🔑 <b>{what}</b>\nTap the number your browser is showing.\n\n"
                           "If you didn't open the website yourself, tap “It wasn't me”.",
                           [[{"text": str(n), "callback_data": f"web:{row['id']}:{n}"} for n in numbers],
                            [{"text": "It wasn't me", "callback_data": f"web:{row['id']}:0"}]])

    def _number(self, query, message, who):
        try:
            self.telegram.answer(query["id"])
        except ServiceError:
            pass                                          # only clears the spinner
        signin, _, number = query["data"][4:].partition(":")
        row = self.accounts.answer(int(signin), who, int(number)) if signin.isdigit() and number.isdigit() else None
        text = "✖️ Not signed in. If you were trying to, open the website and start again."
        if row and row["link_to"]:
            if self.accounts.person(row["link_to"]) and self._link(row["link_to"], who, row["username"]):
                text = "✅ This Telegram is connected. I'll ask for your yes and send your proof here."
            else:
                self.accounts.set_state(row["id"], "taken")
                text = "✖️ This Telegram already has its own Tollbane account with its own Gmail, so I didn't change anything."
        elif row:
            person_id = self._who(who)
            if person_id is None or person_id == who:
                self.accounts.join(who, row["name"], row["username"])
                person_id = who
            else:
                self.accounts.set_owner(row["id"], person_id)
            self.app(person_id).store.log("signed in on the website")
            text = f"✅ You're signed in, {escape(row['name'])}. Go back to your browser."
        self.telegram.edit(who, message["message_id"], text)

    # running ------------------------------------------------------------------

    def start(self):
        self.running = True
        for person_id in {self.cfg.owner_id, *self.accounts.everyone()}:
            known = person_id in self.apps
            app = self.app(person_id)
            if known:
                app.start()

    def tick(self):
        for app in list(self.apps.values()):
            app.tick()
        self._timer()

    def woken(self):
        """The timer called. See docs/setup.md, "Run it on a Sprite"."""
        self.accounts.note("woken", iso(self.accounts.clock()))
        if self.accounts.note("timer quiet"):
            self.accounts.note("timer quiet", "")

    def _timer(self):
        """If the timer stops, replies are noticed late, and nobody would know. So the owner is told, once."""
        now, last, quiet = self.accounts.clock(), self.accounts.note("woken"), self.accounts.note("timer quiet")
        if not last or quiet == "told" or last > iso(now - TIMER_HOURS):
            return
        if not quiet:                                     # maybe we only just started, so it gets some time first
            self.accounts.note("timer quiet", iso(now))
        elif quiet <= iso(now - TIMER_GRACE):
            self.accounts.note("timer quiet", "told")
            self.owner.bot.alert("Tollbane's timer has stopped", "⏰ <b>My wake-up timer has stopped.</b>\nNothing is lost, but I may notice replies late.\n\n"
                                 "<b>What to do</b>\n1. Open cron-job.org, or whichever timer you use, and sign in.\n2. Find the job for this website. If it's switched off, switch it on.\n"
                                 f"3. Check that it opens {escape(self.cfg.site_url.rstrip('/'))}/wake every 5 minutes.\n\nI'll notice by myself when it works again.", path="/settings")

    def mail_arrived(self):
        """AgentMail says there is a new message. We don't take its word for what it says: we go and look."""
        if self.mail:
            self.mail.refresh()
            self.tick()

    def busy(self):
        return any(app.busy() for app in list(self.apps.values())) or self.caring

    def up(self):
        """Is there a reason not to fall asleep?"""
        return self.busy() or any(app.worker.expecting() for app in list(self.apps.values()))

    # Box ----------------------------------------------------------------------

    def _share(self, app, person_id):
        """Lets this person's requests add to what everybody knows about companies, without saying whose they were."""
        app.bot.about = lambda sub: self.memory.about(brand(sub["company_key"].partition("#")[0]))

        def lesson(job, sub, end, days, trick):
            once = hashlib.sha256(f"{self.accounts.secret()}|{person_id}|{job['id']}".encode()).hexdigest()[:20]
            self.memory.learn(once, brand(sub["company_key"].partition("#")[0]), sub["company"], job["route"], end, days, trick)
        app.worker.lesson = lesson
        app.worker.saved = self._changed

    def _changed(self):
        """Something was said or decided, so everybody's locked copy in Box is brought up to date now, not tomorrow."""
        if self.backup:
            self.accounts.note("backup soon", "yes")
            self.next_care = 0

    @property
    def caring(self):
        return bool(self.carer and self.carer.is_alive())

    def forget(self, person_id):
        self.accounts.forget(person_id)
        if self.backup:
            self.accounts.note(f"erase:{person_id}", "yes")
            self.next_care = 0

    def care(self, background=True):
        """Keeps Box up to date: what was erased, what was learned, and the daily backup. Called every few seconds."""
        if not self.box or self.busy() or time.time() < self.next_care:
            return
        self.next_care = time.time() + 600           # also how long to wait after trouble
        self.carer = threading.Thread(target=self._care, daemon=True)
        self.carer.start()
        if not background:
            self.carer.join()

    def _care(self):
        now = iso(self.accounts.clock())
        try:
            for name in self.accounts.notes("erase:"):
                self.backup.forget(int(name[6:]))
                self.accounts.note(name, "")
            self.memory.fetch()
            self.memory.send()
            last = json.loads(self.accounts.note("backup") or "{}")
            daily, soon = last.get("at", "")[:10] != now[:10], self.accounts.note("backup soon")
            if daily or soon:
                self.accounts.note("backup soon", "")     # first, so a change during the copy is not missed
                try:
                    sent = self.backup.run()
                except Exception:
                    self.accounts.note("backup soon", "yes")
                    raise
                self.accounts.note("backup", json.dumps({"at": now}))
                if daily:
                    self.owner.store.log("backup saved to Box", "ok", f"{sent} locked file{'s' if sent != 1 else ''}")
            self.accounts.note("backup trouble", "")
        except Exception as err:                          # Box being away must not stop anything else
            if not self.accounts.note("backup trouble"):
                self.owner.store.log("backup saved to Box", "error", str(err) if isinstance(err, ServiceError) else type(err).__name__)
            self.accounts.note("backup trouble", now)

    def backup_state(self):
        """(day of the last backup, whether something is wrong), for the owner's settings. None without Box."""
        return (json.loads(self.accounts.note("backup") or "{}").get("at", ""), bool(self.accounts.note("backup trouble"))) if self.backup else None

    def recovery_code(self):
        return code_of(self.backup.key) if self.backup else ""

    def hold(self, seconds=60):
        """Returns when there is no reason to stay awake, or when the time is up."""
        self.held.set()
        end = time.time() + seconds
        while time.time() < end and self.up():
            time.sleep(1)
