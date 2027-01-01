"""Runs Tollbane.

  python -m tollbane            chat by asking Telegram for messages (your computer)
  python -m tollbane serve      run the website and wait for Telegram to call us (a Sprite, port 8080)
  python -m tollbane webhook U  tell Telegram to call us at the public address U
  python -m tollbane mailhook U tell AgentMail to call us at U when a reply arrives, which also wakes a sleeping Sprite
  python -m tollbane poke       wake the worker (for a schedule)
  python -m tollbane demo       play a whole cancellation in the terminal, no accounts needed
"""
import hashlib
import hmac
import json
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import ais
from .bot import Bot
from .config import Config
from .db import Store
from .services import AgentMail, ServiceError, Services, Telegram, call
from .worker import Worker, where

COMMANDS = {"scan": "Scan my Gmail", "approvals": "Waiting for my yes", "subs": "Your subscriptions", "status": "Scoreboard", "history": "Everything I've done", "trial": "Warn me before a trial bills",
            "account": "Name and email on your accounts", "proof": "Get the evidence", "delete": "Erase everything", "help": "How this works"}


class Tollbane:
    def __init__(self, cfg, telegram=None, clock=None, services=None, home=None):
        if cfg.practice:
            # Practice results must never be mistaken for real ones after switching to live.
            cfg.data_dir = cfg.data_dir / "practice"
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        cfg.data_dir.chmod(0o700)
        self.cfg, self.store = cfg, Store(cfg.data_dir / "tollbane.db", clock)
        ai = ais.build(cfg)
        services = services or Services(cfg, self.store, ai)
        self.telegram = telegram or Telegram(cfg.telegram_url, cfg.telegram_file_url)
        self.bot = Bot(self.store, cfg, self.telegram, services)
        self.worker = self.bot.worker = Worker(self.store, cfg, services, self.bot)
        self.turn = threading.Lock()                     # one thing at a time
        self.held = threading.Event()                    # set once our own open request has arrived
        self.home = home or self                         # house.py, when there is a website

    def handle(self, update):
        with self.turn:
            self._safely("message", lambda: self.bot.handle(update))

    def tick(self):
        with self.turn:
            self._safely("worker", self.worker.tick)
            self._safely("weekly scan", self._weekly)
        if getattr(self.home, "owner", None) is self:
            self.home.care()

    def _weekly(self):
        if self.bot.scanner.due():
            self.bot.scanner.start(alone=True)

    def _safely(self, what, step):
        try:
            step()
        except Exception as err:                         # one bad message must not kill the agent
            self.store.log(f"{what} crashed", "error", type(err).__name__)
            print(f"{what} crashed: {where(err)}", file=sys.stderr)
            self.bot.say("⚠️ Something went wrong on my side. I saved the details, and I won't repeat anything on my own.")

    def busy(self):
        return self.worker.busy() or self.bot.scanner.busy

    def up(self):
        """Is there a reason not to fall asleep?"""
        return self.busy() or self.worker.expecting()

    def hold(self, seconds=60):
        """Returns when there is no reason to stay awake, or when the time is up."""
        self.held.set()
        end = time.time() + seconds
        while time.time() < end and self.up():
            time.sleep(1)

    def ticker(self):
        while True:
            try:
                self.tick()
                if self.up() or getattr(self.home, "caring", False):
                    keep_awake(self.home)
            except Exception as err:                     # this loop does all the background work, so it must never end
                print(f"ticker: {where(err)}", file=sys.stderr)
            time.sleep(3)

    def start(self):
        with self.turn:
            self.worker.recover()
        self.store.log("tollbane started", self.cfg.mode)
        threading.Thread(target=self.ticker, daemon=True).start()


_awake_until = 0
_has_keep_awake = True                                   # until the Sprite says otherwise


def _sprite_env(*words):
    """The command can hang if the Sprite falls asleep in the middle of it."""
    try:
        return subprocess.run(["sprite-env", *words], capture_output=True, timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        return None


def keep_awake(app):
    """A Sprite sleeps when idle; ask it to stay up while an approved job is running."""
    global _awake_until, _has_keep_awake
    if time.time() < _awake_until or not shutil.which("sprite-env"):
        return
    _awake_until = time.time() + 40                      # renewed before the 60 second request below ends
    if _has_keep_awake:
        done = _sprite_env("keep-awake", "--for", "5m")
        if done and done.returncode == 0:
            _awake_until = time.time() + 240
            return
        _has_keep_awake = done is None                   # it hung, so ask again next time; or it doesn't know the command
    # Older Sprites have no keep-awake, but they stay up while a request is open. So we open one to ourselves.
    try:
        address = json.loads(_sprite_env("info").stdout)["sprite_url"]
    except (ValueError, KeyError, AttributeError):
        _awake_until = 0                                 # try again in a moment
        return
    app.held.clear()
    threading.Thread(target=_hold, args=(address, app.cfg.webhook_secret), daemon=True).start()
    app.held.wait(5)


def _hold(address, secret):
    global _awake_until
    try:
        call("Tollbane", "POST", address + "/hold", {}, {"X-Telegram-Bot-Api-Secret-Token": secret}, raw=True, timeout=300)
    except ServiceError as err:
        print("Could not stay awake:", err, file=sys.stderr)
        return
    _awake_until = 0                                     # the next job needs a new request


def poll(app):
    offset = 0
    while True:
        try:
            for update in app.telegram.api("getUpdates", timeout=40, offset=offset, allowed_updates=["message", "callback_query"]):
                offset = update["update_id"] + 1
                app.handle(update)
        except ServiceError as err:
            print(err, file=sys.stderr)
            time.sleep(5)
        time.sleep(1)


WAKE_GAP = 60                                            # seconds. The timer calls every 5 minutes
MACHINE = ("/telegram", "/tick", "/hold")                # everything else belongs to the website


def mail_path(secret):
    """Where AgentMail calls. It can't send our secret in a header, so the address itself is hard to guess."""
    return "/mail/" + hashlib.sha256(b"mail:" + secret.encode()).hexdigest()[:40]


def server(app, port=8080):
    from . import web
    secret, site = app.cfg.webhook_secret, hasattr(app, "accounts")
    waking, woke = threading.Lock(), [-WAKE_GAP]

    class Handler(BaseHTTPRequestHandler):
        timeout = 60                                     # a stuck visitor doesn't hold a thread for ever
        server_version, sys_version = "Tollbane", ""

        def _reply(self, code, text="ok"):
            self.send_response(code)
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text.encode())

        def _site(self, method, body=b"", show=True):
            try:
                r = web.respond(app, method, self.path, self.headers, body)
            except Exception as err:                     # one bad page must not take the rest down
                print(f"website crashed: {where(err)}", file=sys.stderr)
                r = web.page("Something went wrong", web.pages.message("Something", "went wrong.", "Nothing was sent or repeated. Please try again."), 500)
            if app.up():                                 # before we answer, or the Sprite may sleep first
                keep_awake(app)
            self.send_response(r.code)
            for name, value in r.headers.items():
                self.send_header(name, value)
            for value in r.cookies:
                self.send_header("Set-Cookie", value)
            self.send_header("Content-Length", str(len(r.body)))
            self.end_headers()
            if show:
                self.wfile.write(r.body)

        def do_GET(self):
            if self.path == "/health":
                return self._reply(200)
            if self.path == "/wake":                     # a timer elsewhere calls this: see docs/setup.md
                return self._wake()
            self._site("GET") if site else self._reply(404, "")

        def _wake(self):
            """Stays open while there is work, so the Sprite stays up. Anybody can call this, so it works once in a while, one at a time."""
            now = time.time()                            # not a stopwatch: those stand still while the Sprite sleeps
            if not 0 <= now - woke[0] < WAKE_GAP and waking.acquire(blocking=False):
                try:
                    woke[0] = now
                    if site:
                        app.woken()
                    app.tick()                           # everyone's turn, to the end: we would fall asleep halfway through a new reply
                    time.sleep(1)                        # a scan or a copy to Box may just have started
                    app.hold(20)                         # the services that call this give up after 30 seconds
                finally:
                    waking.release()
            if app.up():
                keep_awake(app)
            self._reply(200)

        def do_HEAD(self):
            self._site("GET", show=False) if site else self._reply(404, "")

        def do_POST(self):
            size = self.headers.get("Content-Length") or "0"
            size = int(size) if size.isdigit() else -1
            path = self.path.split("?")[0]
            if site and hmac.compare_digest(path.encode(), mail_path(secret).encode()):
                app.mail_arrived()
                return self._reply(200)
            if path not in MACHINE:
                if not site:
                    return self._reply(403, "")
                if not 0 <= size <= web.limit(path):
                    return self._reply(413, "")
                return self._site("POST", self.rfile.read(size))
            given = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if not hmac.compare_digest(given.encode(), secret.encode()):
                return self._reply(403, "")
            if not 0 <= size <= 1_000_000:
                return self._reply(413, "")
            body = self.rfile.read(size)
            if path == "/tick":
                app.tick()
            elif path == "/hold":
                app.hold()
            else:
                try:
                    app.handle(json.loads(body))
                except (ValueError, KeyError, TypeError):
                    return self._reply(400, "")
                if app.up():                             # before we answer, or the Sprite may sleep first
                    keep_awake(app)
            self._reply(200)

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


def problems(cfg, command):
    if not cfg.telegram_url:
        yield "TELEGRAM_URL is missing."
    if not cfg.owner_id:
        yield "TOLLBANE_OWNER_ID is missing. Until you set it, I will only tell people their ID."
    if command in ("serve", "webhook", "mailhook", "poke") and len(cfg.webhook_secret) < 16:
        yield "TOLLBANE_WEBHOOK_SECRET must be at least 16 letters or digits."
    if cfg.mode not in ("practice", "live"):
        yield "TOLLBANE_MODE must be practice or live."
    if cfg.signups not in ("closed", "open"):
        yield "TOLLBANE_SIGNUPS must be closed or open."
    if cfg.guests not in ("practice", "live"):
        yield "TOLLBANE_GUESTS must be practice or live."


def _restore():
    """Brings everything back from Box on a new server. Asks for the recovery code, so it never ends up in a list of commands."""
    from getpass import getpass
    from .backup import BackupError, restore
    from .services import Box
    cfg = Config()
    if not cfg.box_url:
        sys.exit("BOX_URL is missing.")
    try:
        print("Restored", restore(Box(cfg.box_url), cfg.data_dir, getpass("Recovery code: ")), "account(s). Start Tollbane as usual.")
    except (BackupError, ServiceError) as err:
        sys.exit(str(err))


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "poll"
    if command == "demo":
        from .demo import run
        return run()
    if command == "restore":
        return _restore()
    if command not in ("poll", "serve", "webhook", "mailhook", "poke"):
        return print(__doc__)
    cfg = Config()
    found = list(problems(cfg, command))
    print("\n".join(found), file=sys.stderr)
    if [p for p in found if "OWNER_ID" not in p]:
        sys.exit(1)
    if command == "poke":
        call("Tollbane", "POST", "http://127.0.0.1:8080/tick", {}, {"X-Telegram-Bot-Api-Secret-Token": cfg.webhook_secret}, raw=True, timeout=120)
        return
    if command == "webhook":
        telegram = Telegram(cfg.telegram_url)
        telegram.api("setWebhook", url=sys.argv[2].rstrip("/") + "/telegram", secret_token=cfg.webhook_secret,
                     allowed_updates=["message", "callback_query"], max_connections=1)
        return print("Telegram will now call", sys.argv[2])
    if command == "mailhook":
        AgentMail(cfg.agentmail_url, cfg.agentmail_inbox).watch(sys.argv[2].rstrip("/") + mail_path(cfg.webhook_secret))
        return print("AgentMail will now call", sys.argv[2])
    from .house import House
    app = House(cfg)
    app.start()
    try:
        app.telegram.api("setMyCommands", commands=[{"command": k, "description": v} for k, v in COMMANDS.items()])
    except ServiceError as err:
        print(err, file=sys.stderr)
    print(f"Tollbane is running in {cfg.mode} mode.")
    server(app).serve_forever() if command == "serve" else poll(app)
