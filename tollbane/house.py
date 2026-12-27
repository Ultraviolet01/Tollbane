"""One Tollbane for each person, each with its own database, approval lock and history.

The owner's keeps its old place on disk. Guests get practice mode unless both the owner's mode
and TOLLBANE_GUESTS are live, and then they send every email from their own address.
"""
import threading
import time
from dataclasses import replace
from html import escape

from .accounts import Accounts
from .ai import AIError
from .services import Mailroom, ServiceError


class Allowance:
    """Claude for guests, with a daily limit. Out of allowance looks like AI being unavailable."""

    def __init__(self, ai, may):
        self.ai, self.may = ai, may

    def _use(self):
        if not self.may():
            raise AIError("daily limit reached")

    def extract_charges(self, text):
        self._use()
        return self.ai.extract_charges(text)

    def find_contact(self, company):
        self._use()
        return self.ai.find_contact(company)

    def agrees_cancelled(self, text):
        return self.may() and self.ai.agrees_cancelled(text)


class House:
    def __init__(self, cfg, telegram=None, clock=None):
        from .app import Tollbane
        self.base, self.clock, self.build = cfg.data_dir, clock, Tollbane
        self.base.mkdir(parents=True, exist_ok=True)
        self.base.chmod(0o700)
        self.accounts = Accounts(self.base / "site.db", clock)
        self.owner = Tollbane(replace(cfg), telegram, clock, home=self)
        self.cfg, self.telegram, self.ai = self.owner.cfg, self.owner.telegram, self.owner.bot.services.ai
        self.guests_practice = self.owner.cfg.practice or cfg.guests != "live"
        self.mail = Mailroom(cfg.agentmail_url, cfg.agentmail_inbox) if not self.owner.cfg.practice and cfg.agentmail_url and cfg.agentmail_inbox else None
        if self.mail:
            self.owner.bot.services.mail = self.mail      # everyone shares one inbox, and one look at it
        self.apps, self.lock, self.running, self._username = {cfg.owner_id: self.owner}, threading.Lock(), False, ""
        self.owner.bot.forget = lambda: self.accounts.forget(cfg.owner_id)
        self.held = threading.Event()

    # people -------------------------------------------------------------------

    def app(self, person_id):
        """The Tollbane that belongs to this person."""
        with self.lock:
            if person_id not in self.apps:
                cfg = replace(self.cfg, data_dir=self.base / "people" / str(int(person_id)), owner_id=person_id, mode="practice" if self.guests_practice else "live",
                              may_send=False, claude_url="", agentmail_url="", vapi_url="", box_upload_url="")      # the owner's accounts are not for guests
                app = self.build(cfg, self.telegram, self.clock, home=self)
                if self.mail and not self.guests_practice:
                    app.bot.services.mail = self.mail     # only to read replies: may_send is off
                if self.ai:
                    app.bot.services.ai = Allowance(self.ai, lambda: self.accounts.use_ai(person_id, self.cfg.guest_ai, self.cfg.guests_ai))
                app.bot.forget = lambda: self.accounts.forget(person_id)
                self.apps[person_id] = app
                if self.running:
                    app.start()
            return self.apps[person_id]

    def welcome(self, person_id):
        """May this person have an account?"""
        if not self.cfg.owner_id:
            return False
        return (person_id == self.cfg.owner_id or bool(self.accounts.person(person_id))
                or (self.cfg.signups == "open" and len(self.accounts.everyone()) < self.cfg.max_people))

    def username(self):
        if not self._username:
            self._username = self.telegram.api("getMe")["username"]
        return self._username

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
                if who != self.cfg.owner_id and not self.accounts.person(who):
                    if words[:1] != ["/start"]:
                        return
                    if not self.welcome(who):
                        return self.telegram.send(who, "👋 Tollbane isn't open to new people yet.")
                    self._join(sender)
            except ServiceError:
                return                                    # they can tap the link again
            if who != self.cfg.owner_id:
                return self.app(who).handle(update)
        self.owner.handle(update)

    def _join(self, sender):
        self.accounts.join(sender["id"], str(sender.get("first_name") or "You"), str(sender.get("username") or ""))

    def _signin(self, sender, code):
        who = sender["id"]
        if not self.welcome(who):
            self.accounts.refuse(code)
            return self.telegram.send(who, "👋 Tollbane isn't open to new people yet.")
        claimed = self.accounts.claim(code, who, str(sender.get("first_name") or "You"), str(sender.get("username") or ""))
        if not claimed:
            return self.telegram.send(who, "That sign-in link has expired or was already used. Open the website and try again.")
        row, numbers = claimed
        self.telegram.send(who, "🔑 <b>Signing in to the Tollbane website?</b>\nTap the number your browser is showing.\n\n"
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
        if row:
            self.accounts.join(who, row["name"], row["username"])
            self.app(who).store.log("signed in on the website")
        self.telegram.edit(who, message["message_id"], f"✅ You're signed in, {escape(row['name'])}. Go back to your browser." if row
                           else "✖️ Not signed in. If you were trying to, open the website and start again.")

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

    def mail_arrived(self):
        """AgentMail says there is a new message. We don't take its word for what it says: we go and look."""
        if self.mail:
            self.mail.refresh()
            self.tick()

    def busy(self):
        return any(app.busy() for app in list(self.apps.values()))

    def hold(self, seconds=60):
        """Returns when nobody's job is running, or when the time is up."""
        self.held.set()
        end = time.time() + seconds
        while time.time() < end and self.busy():
            time.sleep(1)
