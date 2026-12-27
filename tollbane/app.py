"""Runs Tollbane.

  python -m tollbane            chat by asking Telegram for messages (your computer)
  python -m tollbane serve      wait for Telegram to call us (a Sprite, port 8080)
  python -m tollbane webhook U  tell Telegram to call us at the public address U
  python -m tollbane poke       wake the worker (for a schedule)
  python -m tollbane demo       play a whole cancellation in the terminal, no accounts needed
"""
import hmac
import json
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .bot import Bot
from .config import Config
from .db import Store
from .services import ServiceError, Services, Telegram, call
from .worker import Worker

COMMANDS = {"subs": "Your subscriptions", "status": "Scoreboard", "history": "Everything I've done", "trial": "Warn me before a trial bills",
            "account": "Name and email on your accounts", "proof": "Get the evidence", "delete": "Erase everything", "help": "How this works"}


class Tollbane:
    def __init__(self, cfg, telegram=None, clock=None, services=None):
        if cfg.practice:
            # Practice results must never be mistaken for real ones after switching to live.
            cfg.data_dir = cfg.data_dir / "practice"
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        cfg.data_dir.chmod(0o700)
        self.cfg, self.store = cfg, Store(cfg.data_dir / "tollbane.db", clock)
        ai = None
        if cfg.claude_url:
            from .ai import Claude
            ai = Claude(cfg.claude_url, cfg.claude_model)
        services = services or Services(cfg, self.store, ai)
        self.telegram = telegram or Telegram(cfg.telegram_url, cfg.telegram_file_url)
        self.bot = Bot(self.store, cfg, self.telegram, services)
        self.worker = self.bot.worker = Worker(self.store, cfg, services, self.bot)
        self.turn = threading.Lock()                     # one thing at a time
        self.held = threading.Event()                    # set once our own open request has arrived

    def handle(self, update):
        with self.turn:
            self._safely("message", lambda: self.bot.handle(update))

    def tick(self):
        with self.turn:
            self._safely("worker", self.worker.tick)

    def _safely(self, what, step):
        try:
            step()
        except Exception as err:                         # one bad message must not kill the agent
            self.store.log(f"{what} crashed", "error", type(err).__name__)
            print(f"{what} crashed: {type(err).__name__}: {err}", file=sys.stderr)
            self.bot.say("⚠️ Something went wrong on my side. I saved the details, and I won't repeat anything on my own.")

    def hold(self, seconds=60):
        """Returns when no job is running, or when the time is up."""
        self.held.set()
        end = time.time() + seconds
        while time.time() < end:
            with self.turn:
                if not self.worker.busy():
                    return
            time.sleep(1)

    def ticker(self):
        while True:
            self.tick()
            if self.worker.busy():
                keep_awake(self)
            time.sleep(3)

    def start(self):
        with self.turn:
            self.worker.recover()
        self.store.log("tollbane started", self.cfg.mode)
        threading.Thread(target=self.ticker, daemon=True).start()


_awake_until = 0


def keep_awake(app):
    """A Sprite sleeps when idle; ask it to stay up while an approved job is running."""
    global _awake_until
    if time.time() < _awake_until or not shutil.which("sprite-env"):
        return
    _awake_until = time.time() + 40                      # renewed before the 60 second request below ends
    if subprocess.run(["sprite-env", "keep-awake", "--for", "5m"], capture_output=True, timeout=10).returncode == 0:
        _awake_until = time.time() + 240
        return
    # Older Sprites have no keep-awake, but they stay up while a request is open. So we open one to ourselves.
    try:
        address = json.loads(subprocess.run(["sprite-env", "info"], capture_output=True, timeout=10).stdout)["sprite_url"]
    except (ValueError, KeyError):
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


def server(app, port=8080):
    secret = app.cfg.webhook_secret

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code, text="ok"):
            self.send_response(code)
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text.encode())

        def do_GET(self):
            self._reply(200 if self.path == "/health" else 404, "ok" if self.path == "/health" else "")

        def do_POST(self):
            given = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            size = int(self.headers.get("Content-Length") or 0)
            if not hmac.compare_digest(given.encode(), secret.encode()):
                return self._reply(403, "")
            if size > 1_000_000:
                return self._reply(413, "")
            body = self.rfile.read(size)
            if self.path == "/tick":
                app.tick()
            elif self.path == "/hold":
                app.hold()
            elif self.path == "/telegram":
                try:
                    app.handle(json.loads(body))
                except (ValueError, KeyError, TypeError):
                    return self._reply(400, "")
                if app.worker.busy():                    # before we answer, or the Sprite may sleep first
                    keep_awake(app)
            else:
                return self._reply(404, "")
            self._reply(200)

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


def problems(cfg, command):
    if not cfg.telegram_url:
        yield "TELEGRAM_URL is missing."
    if not cfg.owner_id:
        yield "TOLLBANE_OWNER_ID is missing. Until you set it, I will only tell people their ID."
    if command in ("serve", "webhook", "poke") and len(cfg.webhook_secret) < 16:
        yield "TOLLBANE_WEBHOOK_SECRET must be at least 16 letters or digits."
    if cfg.mode not in ("practice", "live"):
        yield "TOLLBANE_MODE must be practice or live."


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "poll"
    if command == "demo":
        from .demo import run
        return run()
    if command not in ("poll", "serve", "webhook", "poke"):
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
    app = Tollbane(cfg)
    app.start()
    try:
        app.telegram.api("setMyCommands", commands=[{"command": k, "description": v} for k, v in COMMANDS.items()])
    except ServiceError as err:
        print(err, file=sys.stderr)
    print(f"Tollbane is running in {cfg.mode} mode.")
    server(app).serve_forever() if command == "serve" else poll(app)
