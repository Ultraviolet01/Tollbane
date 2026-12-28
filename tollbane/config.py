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
    chat_id: int = -1              # their Telegram chat. -1: the same as owner_id. 0: no Telegram connected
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
    call_countries: str = field(default_factory=lambda: _env("TOLLBANE_CALLS", "+1"))      # a free Vapi number can only ring the US
    deepgram_url: str = field(default_factory=lambda: _env("DEEPGRAM_URL"))
    browser: str = field(default_factory=lambda: _env("TOLLBANE_BROWSER"))      # cancelling on their website: owner, everyone, or empty for nobody
    box_url: str = field(default_factory=lambda: _env("BOX_URL"))
    ai_order: str = field(default_factory=lambda: _env("AI_ORDER", "gemini,okeymeta,groq"))      # who reads. The next one takes over when one can't answer
    ai_search: str = field(default_factory=lambda: _env("AI_SEARCH", "claude,gemini,okeymeta,groq"))      # who looks up how to cancel, on the web
    gemini_url: str = field(default_factory=lambda: _env("GEMINI_URL"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    okey_url: str = field(default_factory=lambda: _env("OKEY_URL"))
    okey_model: str = field(default_factory=lambda: _env("OKEY_MODEL", "julian-origin"))      # its only model, and the cheapest of all
    groq_url: str = field(default_factory=lambda: _env("GROQ_URL"))
    groq_model: str = field(default_factory=lambda: _env("GROQ_MODEL", "openai/gpt-oss-120b"))
    claude_url: str = field(default_factory=lambda: _env("CLAUDE_URL"))
    claude_model: str = field(default_factory=lambda: _env("CLAUDE_MODEL", "claude-opus-5-6"))

    # Sending from people's own Gmail. Off until there is a client ID.
    site_url: str = field(default_factory=lambda: _env("TOLLBANE_SITE"))
    google_client_id: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_ID"))
    google_client_secret: str = field(default_factory=lambda: _env("GOOGLE_CLIENT_SECRET"))
    google_token_url: str = field(default_factory=lambda: _env("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token"))
    google_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    gmail_url: str = "https://gmail.googleapis.com"

    # Whether guests get real cancelling. Only counts when TOLLBANE_MODE is live too.
    guests: str = field(default_factory=lambda: _env("TOLLBANE_GUESTS", "practice"))
    # The website. "closed" means only the owner can sign in; "open" lets anyone with Telegram join.
    signups: str = field(default_factory=lambda: _env("TOLLBANE_SIGNUPS", "closed"))
    max_people: int = 50
    max_gmails: int = field(default_factory=lambda: int(_env("TOLLBANE_GMAILS", "3") or 3))     # each one counts towards Google's limit of 100
    guest_ai: int = 120            # times a guest can use AI in a day
    guests_ai: int = 600           # times all guests together can

    may_send: bool = True          # may real emails leave from Tollbane's own address? Never for guests.
    daily_requests: int = 10       # real emails and calls Tollbane itself sends in a day

    stop_window: int = 15          # seconds to press Stop before an email leaves
    approval_hours: int = 24       # an unused approval request dies after this
    max_call_seconds: int = field(default_factory=lambda: 60 * min(15, max(1, int(_env("TOLLBANE_CALL_MINUTES", "5") or 5))))
    max_call_attempts: int = 3     # first try plus two retries
    nudge_days: int = 3

    @property
    def chat(self):
        return self.owner_id if self.chat_id == -1 else self.chat_id

    @property
    def practice(self):
        return self.mode != "live"
