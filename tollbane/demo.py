"""Plays a whole practice cancellation in the terminal. Nothing leaves this computer."""
import re
import tempfile
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

from .app import Tollbane
from .config import Config

SAMPLE = Path(__file__).parent.parent / "samples" / "statement.csv"


class Screen:
    """Stands in for Telegram and prints the chat."""

    def __init__(self, quiet=False):
        self.quiet, self.sent, self.files, self.n, self.uploads = quiet, [], [], 100, {}

    def _show(self, text, buttons):
        self.sent.append({"id": self.n, "text": text, "buttons": [x for row in buttons or [] for x in row]})
        if not self.quiet:
            print("\n🤖 " + unescape(re.sub(r"</?\w+>", "", text)).replace("\n", "\n   "))
            if buttons:
                print("   " + "  ".join(f"[{x['text']}]" for row in buttons for x in row))

    def send(self, chat, text, buttons=None):
        self.n += 1
        self._show(text, buttons)
        return self.n

    def edit(self, chat, message_id, text, buttons=None):
        self._show(text, buttons)

    def answer(self, *_):
        pass

    def delete(self, *_):
        pass

    def document(self, chat, filename, content, caption=""):
        self.files.append((filename, content))
        self._show(caption + "\n📎 " + filename, None)

    def download(self, file_id):
        return self.uploads[file_id]


class Player:
    """Presses buttons and types, as the owner would."""

    def __init__(self, cfg, screen, clock):
        self.app = Tollbane(cfg, screen, clock)
        self.cfg, self.screen, self.update = cfg, screen, 0

    def _send(self, **body):
        self.update += 1
        self.app.handle({"update_id": self.update, **body})

    def _message(self, **extra):
        self._send(message={"message_id": 1, "from": {"id": self.cfg.owner_id}, "chat": {"id": self.cfg.owner_id, "type": "private"}, **extra})

    def _me(self, text):
        if not self.screen.quiet:
            print(f"\n🧑 {text}")

    def type(self, text):
        self._me(text)
        self._message(text=text)

    def upload(self, name, data):
        self._me(f"📄 {name}")
        self.screen.uploads["f"] = data
        self._message(document={"file_id": "f", "file_name": name, "file_size": len(data)})

    def button(self, label, about=""):
        for m in reversed(self.screen.sent):
            for x in m["buttons"]:
                if label in x["text"] and about in m["text"]:
                    return m, x
        raise LookupError(f"no button {label!r}")

    def press(self, label, about="", data=None):
        m, x = self.button(label, about) if data is None else (self.screen.sent[-1], {"text": label, "callback_data": data})
        self._me(f"[{x['text']}]")
        self._send(callback_query={"id": "q", "from": {"id": self.cfg.owner_id}, "data": x["callback_data"],
                                   "message": {"message_id": m["id"], "chat": {"id": self.cfg.owner_id, "type": "private"}}})


class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at

    def forward(self, **by):
        self.at += timedelta(**by)


def run():
    with tempfile.TemporaryDirectory() as folder:
        clock = Clock(datetime(2026, 12, 27, 10, 2, tzinfo=timezone.utc))
        screen = Screen()
        me = Player(Config(data_dir=Path(folder), mode="practice", owner_id=7), screen, clock)
        me.type("/start")
        me.upload("statement.csv", SAMPLE.read_bytes())
        me.press("Cancel it", "Fitgym")
        me.type("Ada Obi, ada@example.com")
        me.press("Phone")
        me.press("Approve")
        clock.forward(seconds=20)
        me.app.tick()
        clock.forward(seconds=60)
        me.app.tick()
        me.press("Ask for written proof")
        me.press("Approve")
        clock.forward(seconds=20)
        me.app.tick()
        print("\n   ⏩ one month later: the gym bills again")
        clock.forward(days=35)
        me.app.tick()
        late = b"Date,Description,Amount,Currency\n2027-01-28,SQ *FITGYM 0423,-40.00,USD\n2027-01-30,GREEN GROCER 118,-50.00,USD\n"
        me.upload("january.csv", late)
        me.press("Prepare a dispute")
        me.press("Approve")
        me.app.tick()
        me.type("/status")
        me.type("/history")
