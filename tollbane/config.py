import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name, default=""):
    return os.environ.get(name, default).strip()


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: Path(_env("TOLLBANE_DATA", "./data")))
    # "practice" never contacts a real company. Going live is a deliberate choice.
    mode: str = field(default_factory=lambda: _env("TOLLBANE_MODE", "practice"))
    owner_id: int = field(default_factory=lambda: int(_env("TOLLBANE_OWNER_ID", "0") or 0))
    currency: str = field(default_factory=lambda: _env("TOLLBANE_CURRENCY", "USD"))
    date_order: str = field(default_factory=lambda: _env("TOLLBANE_DATE_ORDER", "DMY"))

    # Each URL is normally a Sprites connector address, so no key is stored here.
    telegram_url: str = field(default_factory=lambda: _env("TELEGRAM_URL"))
    telegram_file_url: str = field(default_factory=lambda: _env("TELEGRAM_FILE_URL"))
    webhook_secret: str = field(default_factory=lambda: _env("TOLLBANE_WEBHOOK_SECRET"))
    agentmail_url: str = field(default_factory=lambda: _env("AGENTMAIL_URL"))
    agentmail_inbox: str = field(default_factory=lambda: _env("AGENTMAIL_INBOX"))
    vapi_url: str = field(default_factory=lambda: _env("VAPI_URL"))
    vapi_phone_id: str = field(default_factory=lambda: _env("VAPI_PHONE_ID"))
    deepgram_url: str = field(default_factory=lambda: _env("DEEPGRAM_URL"))
    box_upload_url: str = field(default_factory=lambda: _env("BOX_UPLOAD_URL"))
    box_folder: str = field(default_factory=lambda: _env("BOX_FOLDER_ID", "0"))
    claude_url: str = field(default_factory=lambda: _env("CLAUDE_URL"))
    claude_model: str = field(default_factory=lambda: _env("CLAUDE_MODEL", "claude-opus-5-6"))

    # The website. "closed" means only the owner can sign in; "open" lets anyone with Telegram join, in practice mode.
    signups: str = field(default_factory=lambda: _env("TOLLBANE_SIGNUPS", "closed"))
    max_people: int = 50
    guest_ai: int = 15             # times a guest can use AI in a day
    guests_ai: int = 200           # times all guests together can

    stop_window: int = 15          # seconds to press Stop before an email leaves
    approval_hours: int = 24       # an unused approval request dies after this
    max_call_seconds: int = 300
    max_call_attempts: int = 3     # first try plus two retries
    nudge_days: int = 3

    @property
    def practice(self):
        return self.mode != "live"
