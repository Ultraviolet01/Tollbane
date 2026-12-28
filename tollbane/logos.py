"""Company logos. The server fetches them and keeps them, so the company never learns who is looking.

A logo is shown only when we know whose it is: a well-known name, the address their email really came from, their own
contact page, or the exact name of an app in the App Store. Otherwise the page keeps the first letter.
"""
import hashlib
import json
import re
import threading
import time
import urllib.request
from urllib.parse import quote, urlsplit

from .ai import site_name, site_names
from .billing import base
from .leaks import brand

SITES = {key: site for site, keys in {
    "apple.com": "apple", "music.apple.com": "applemusic", "tv.apple.com": "appletv", "icloud.com": "icloud", "play.google.com": "googleplay googlecommerce", "one.google.com": "googleone", "gemini.google.com": "googleai gemini",
    "cloud.google.com": "googlecloud", "workspace.google.com": "googleworkspace", "youtube.com": "youtube", "music.youtube.com": "youtubemusic", "netflix.com": "netflix", "spotify.com": "spotify", "anthropic.com": "anthropic",
    "claude.ai": "claude claudeai", "openai.com": "openai", "chatgpt.com": "chatgpt", "perplexity.ai": "perplexity", "midjourney.com": "midjourney", "elevenlabs.io": "elevenlabs", "higgsfield.ai": "higgsfield", "cursor.com": "cursor",
    "replit.com": "replit", "railway.com": "railway", "vercel.com": "vercel", "netlify.com": "netlify", "fly.io": "flyio", "github.com": "github", "heroku.com": "heroku", "render.com": "render", "digitalocean.com": "digitalocean",
    "aws.amazon.com": "aws amazonweb", "oracle.com": "oracle oraclecloud", "quicknode.com": "quicknode", "supabase.com": "supabase", "adobe.com": "adobe adobepodcast adobecreative", "canva.com": "canva", "figma.com": "figma",
    "notion.so": "notion", "slack.com": "slack", "zoom.us": "zoom", "dropbox.com": "dropbox", "microsoft.com": "microsoft microsoft365", "linkedin.com": "linkedin", "linktr.ee": "linktree", "coursera.org": "coursera", "udemy.com": "udemy",
    "duolingo.com": "duolingo", "grammarly.com": "grammarly", "amazon.com": "amazon", "primevideo.com": "amazonprime primevideo", "disneyplus.com": "disney disneyplus disney+", "hulu.com": "hulu", "max.com": "hbomax", "paramountplus.com": "paramount paramount+",
    "audible.com": "audible", "paypal.com": "paypal", "x.com": "x xpremium", "discord.com": "discord", "twitch.tv": "twitch", "patreon.com": "patreon", "substack.com": "substack", "medium.com": "medium", "nytimes.com": "nytimes newyork",
    "playstation.com": "playstation", "xbox.com": "xbox", "nintendo.com": "nintendo", "nordvpn.com": "nordvpn", "expressvpn.com": "expressvpn", "1password.com": "1password", "shopify.com": "shopify", "squarespace.com": "squarespace", "wix.com": "wix",
    "godaddy.com": "godaddy", "namecheap.com": "namecheap", "hostinger.com": "hostinger", "mailchimp.com": "mailchimp", "dstv.com": "dstv", "gotvafrica.com": "gotv", "showmax.com": "showmax", "strava.com": "strava", "headspace.com": "headspace",
    "calm.com": "calm", "tinder.com": "tinder", "bumble.com": "bumble", "deezer.com": "deezer", "tidal.com": "tidal", "planetfitness.com": "planetfitness", "uber.com": "uber uberone", "doordash.com": "doordash", "bolt.eu": "bolt"}.items() for key in keys.split()}
KEEP, AGAIN, MOST = 90 * 86400, 7 * 86400, 300_000        # seconds a logo is kept, seconds before asking again for a missing one, bytes


def key_of(name):
    return re.sub(r"[^a-z0-9+]", "", name.lower())


def whose(store, key):
    """("site", domain) or ("app", its full name) for something in this person's own list, or None."""
    rows = store.all("SELECT company, company_key FROM subscriptions UNION SELECT company, company_key FROM spotted")
    row = next((r for r in rows if key_of(r["company"]) == key), None)
    if not row:
        return None
    plain = row["company_key"].partition("#")[0]
    for k in (key, brand(key), plain, brand(plain)):
        if k in SITES:
            return "site", SITES[k]
    clue = {r["kind"]: r["value"] for r in store.all("SELECT kind, value FROM clues WHERE company_key=? AND kind IN ('site','app')", brand(row["company_key"]))}
    for kind in ("site", "app"):
        if kind in clue:
            return kind, clue[kind]
    known = store.one("SELECT url, cancel_url FROM companies WHERE company_key=? AND added_by='web'", plain)
    url = known and (known["url"] or known["cancel_url"])
    return ("site", base(urlsplit(url).hostname or "")) if url and site_name(url) in site_names(row["company"]) else None


def kind_of(content):
    return "image/png" if content.startswith(b"\x89PNG\r\n") else "image/jpeg" if content.startswith(b"\xff\xd8\xff") else ""


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Tollbane/1.0"}), timeout=6) as r:
        return r.read(MOST + 1)


def _fetch(kind, name):
    if kind == "site":
        return _get(f"https://www.google.com/s2/favicons?domain={quote(name, safe='')}&sz=128")
    same = lambda a: re.sub(r"\W+", " ", a.lower()).strip()
    apps = json.loads(_get(f"https://itunes.apple.com/search?entity=software&limit=15&term={quote(name, safe='')}"))["results"]
    art = {a["artworkUrl100"] for a in apps if same(a["trackName"]) == same(name)}
    url = art.pop() if len(art) == 1 else ""              # two apps with one name: we can't tell which it is
    return _get(url.replace("100x100", "192x192")) if (urlsplit(url).hostname or "").endswith(".mzstatic.com") else b""


class Logos:
    def __init__(self, folder):
        self.folder, self.few = folder, threading.Semaphore(6)

    def get(self, kind, name):
        """The picture, or nothing. What was missing is remembered too, so a page never waits for it twice."""
        file = self.folder / hashlib.sha256(f"{kind}|{name.lower()}".encode()).hexdigest()[:32]
        try:
            old = file.read_bytes()
            if time.time() - file.stat().st_mtime < (KEEP if old else AGAIN):
                return old
        except OSError:
            old = b""
        with self.few:
            try:
                new = _fetch(kind, name)
            except (OSError, ValueError, KeyError, TypeError):
                new = b""
        new = new if len(new) <= MOST and kind_of(new) else old
        self.folder.mkdir(parents=True, exist_ok=True)
        part = file.with_name(f"{file.name}.{threading.get_ident()}")
        part.write_bytes(new)
        part.replace(file)
        return new
