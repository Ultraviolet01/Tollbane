"""What the website looks like. Every value from a person, a statement or a company goes through e()."""
import re
from datetime import date
from html import escape as e

from urllib.parse import quote as percent

import segno

from . import asks, checker, leaks, logos, ownphone, sight, steps
from .leaks import money, totals, yearly

ICONS = {
    "mail": '<path d="m22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7"/><rect x="2" y="4" width="20" height="16" rx="2"/>',
    "phone": '<path d="M13.832 16.568a1 1 0 0 0 1.213-.303l.355-.465A2 2 0 0 1 17 15h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2A18 18 0 0 1 2 4a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v3a2 2 0 0 1-.8 1.6l-.468.351a1 1 0 0 0-.292 1.233 14 14 0 0 0 6.392 6.384"/>',
    "globe": '<circle cx="12" cy="12" r="10"/><path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/><path d="M2 12h20"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "x": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    "file": '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"/><path d="M14 2v5a1 1 0 0 0 1 1h5"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "lock": '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "arrow": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    "history": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    "send": '<path d="M10.03 15.76a3 3 0 0 0-1.8-1.8l-5.71-2.08a1 1 0 0 1 .1-1.8l17-7a1 1 0 0 1 1.3 1.3l-7 17a1 1 0 0 1-1.86-.04z"/><path d="M20.7 3.3 9.34 14.66"/>',
    "upload": '<path d="M12 3v12"/><path d="m17 8-5-5-5 5"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>',
    "download": '<path d="M12 15V3"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/>',
    "alert": '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    "stop": '<path d="m15 9-6 6"/><path d="m9 9 6 6"/><path d="M2.586 16.726A2 2 0 0 1 2 15.312V8.688a2 2 0 0 1 .586-1.414l4.688-4.688A2 2 0 0 1 8.688 2h6.624a2 2 0 0 1 1.414.586l4.688 4.688A2 2 0 0 1 22 8.688v6.624a2 2 0 0 1-.586 1.414l-4.688 4.688a2 2 0 0 1-1.414.586H8.688a2 2 0 0 1-1.414-.586z"/>',
    "home": '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "settings": '<path d="M14 17H5"/><path d="M19 7h-9"/><circle cx="17" cy="17" r="3"/><circle cx="7" cy="7" r="3"/>',
    "approve": '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    "search": '<path d="m21 21-4.34-4.34"/><circle cx="11" cy="11" r="8"/>',
    "trash": '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
}
MONTHS = "January February March April May June July August September October November December".split()


GOOGLE = ('<svg aria-hidden="true" width="20" height="20" viewBox="0 0 48 48"><path fill="#4285F4" d="M45 24.5c0-1.6-.1-2.800-.4-4H24v7.500h12c-.2 2-1.500 5-4.500 7l6.600 5.200C42.700 36.700 45 31.100 45 24.500"/>'
          '<path fill="#34A853" d="M24 46c6 0 11-2 14.600-5.400l-7-5.400c-1.800 1.300-4.300 2.200-7.600 2.200-5.900 0-10.800-3.900-12.600-9.200l-7.200 5.500C7.900 41 15.300 46 24 46"/><path fill="#FBBC05" d="M11.400 28.200c-.5-1.300-.7-2.700-.7-4.200s.3-2.900.7-4.200l-7.100-5.600C2.800 17.100 2 20.500 2 24s.8 6.900 2.300 9.800z"/>'
          '<path fill="#EB4335" d="M24 10.600c4.100 0 6.900 1.800 8.500 3.300l6.200-6C35 4.300 30 2 24 2 15.300 2 7.900 7 4.300 14.200l7.100 5.600C13.200 14.500 18.100 10.600 24 10.600"/></svg>')
READS = "Tollbane reads receipts to find what you pay for, and company replies to your requests. It writes to a company only after you approve it. It can’t change or delete anything."


# small parts -----------------------------------------------------------------------------------------

def icon(name, size=20):
    return (f'<svg aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')


def tick(size=20):
    return f'<img src="/static/icon.svg" alt="" width="{size}" height="{size}">'


def two(first, second, size="m", tag="h1"):
    return f'<{tag} class="two {size}"><span>{first}</span><span>{second}</span></{tag}>'


def google_button(label, href="/google"):
    return f'<a class="btn google big full" href="{href}">{GOOGLE}<span>{label}</span></a>'


def link(label, href, kind="", ic="", dot=False, attrs=""):
    before = '<i class="dot tg"></i>' if dot else icon(ic, 19) if ic and ic != "arrow" else ""
    return f'<a class="btn {kind}" href="{e(href)}" {attrs}>{before}{label}{icon("arrow", 19) if ic == "arrow" else ""}</a>'


def press(label, action, token, kind="", ic="", busy="", **fields):
    """A button that changes something, so it is always a form with our own token in it."""
    hidden = "".join(f'<input type="hidden" name="{k}" value="{e(str(v))}">' for k, v in fields.items())
    return (f'<form method="post" action="{action}"{f' data-busy="{busy}"' if busy else ""}><input type="hidden" name="token" value="{token}">{hidden}'
            f'<button class="btn {kind}">{icon(ic, 19) if ic else ""}<span>{label}</span></button></form>')


def pill(kind, label):
    return f'<span class="pill {kind}">{label}</span>'


def tint(name, on=False, small=False):
    return f'<span class="tint{" on" if on else ""}{" small" if small else ""}">{icon(name, 19 if small else 22)}</span>'


def tile(name):
    """The first letter, with the logo over it when there is one."""
    return f'<span class="tile" aria-hidden="true">{e(name[:1].upper())}<img data-logo src="/logo/{percent(logos.key_of(name), safe="")}" alt="" width="48" height="48"></span>'


def day(iso, year=False):
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def days(text):
    """2027-01-10 in a sentence, as 10 January."""
    return re.sub(r"\d{4}-\d\d-\d\d", lambda m: day(m[0]), text)


def qr(url, size=150, label="QR code that opens Telegram"):
    rows = [list(r) for r in segno.make(url, error="m", micro=False).matrix]
    path = "".join(f"M{x} {y}h1v1h-1z" for y, r in enumerate(rows) for x, on in enumerate(r) if on)
    n = len(rows) + 2
    return (f'<svg role="img" aria-label="{label}" viewBox="-1 -1 {n} {n}" width="{size}" height="{size}" shape-rendering="crispEdges">'
            f'<path fill="#241f12" d="{path}"/></svg>')


# frames ----------------------------------------------------------------------------------------------

def html(title, body, version, head="", description=""):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title>{f'<meta name="description" content="{e(description)}">' if description else ""}'
            f'<meta name="theme-color" content="#fdfcf8"><link rel="icon" href="/static/icon.svg" type="image/svg+xml">'
            f'<link rel="preload" href="/static/geist.woff2" as="font" type="font/woff2" crossorigin>'
            f'<link rel="stylesheet" href="/static/style.css?{version}"><script src="/static/site.js?{version}" defer></script>{head}</head><body>{body}</body></html>')


def flow(step, body, width=560):
    """Signing in and getting started."""
    names = ["Sign in", "Your charges"]
    dots = lambda i: tick() if i < step else '<i class="dot"></i>' if i == step else '<i class="dot off"></i>'
    steps = "".join(f'<li class="{"on" if i <= step else ""}"{" aria-current=step" if i == step else ""}>{dots(i)}{n}</li>'
                    for i, n in enumerate(names)) if step is not None else ""
    return (f'<div class="page flow" style="--w:{width}px"><header class="top"><a class="logo" href="/">{tick(21)}tollbane</a>'
            + (f'<ol class="steps" aria-label="Steps">{steps}</ol>' if steps else "") + f'</header><main>{body}</main></div>')


def app(here, person, practice, body, width=860, notice="", waiting=0, scan_token="", needs=0):
    """Everything after signing in: a sidebar, or a bar at the bottom on phones."""
    badge = f'<b class="count" aria-label="{waiting} waiting">{waiting}</b>' if waiting else ""
    asked = f'<b class="count" aria-label="{needs} need an answer from you">{needs}</b>' if needs else ""
    nav = "".join(f'<a href="{u}"{" aria-current=page" if n == here else ""}>{icon(ic, 21)}<span>{n}</span>{badge if n == "Approvals" else asked if n == "Overview" else ""}</a>' for n, u, ic in
                  (("Overview", "/home", "home"), ("Approvals", "/approvals", "approve"), ("Settings", "/settings", "settings")))
    scan = f'<div class="scan">{press("Scan Gmail", "/scan", scan_token, "full", "search", busy="Starting…")}</div>' if scan_token else ""
    foot = '<footer class="foot"><span class="practice"><i class="dot"></i>Practice mode. A made-up company replies, and nothing real is contacted or cancelled.</span></footer>' if practice else ""
    who = person["email"] or (f'@{person["username"]}' if person["username"] else "")
    return (f'<div class="shell"><aside class="sidebar"><a class="logo" href="/home">{tick(21)}tollbane</a><nav aria-label="App">{nav}</nav>{scan}'
            f'<a class="me" href="/settings"><span class="tile who" aria-hidden="true">{e(person["name"][:1].upper())}</span><span class="fill"><strong>{e(person["name"])}</strong><br><span class="s any">{e(who)}</span></span></a></aside>'
            f'<div class="room" style="--w:{width}px"><main>{f'<p class="bad" role="alert">{e(notice)}</p>' if notice else ""}{body}</main>{foot}</div></div>')


def back(label="Overview", href="/home"):
    return f'<a class="back" href="{href}">← {label}</a>'


def head(first, second, text=""):
    return (f'<div class="col mid g16">{two(first, f"<em>{second}</em>")}'
            + (f'<p class="lead" style="font-size:19px;max-width:38ch">{text}</p>' if text else "") + "</div>")


# signing in ------------------------------------------------------------------------------------------

WARNING = f'''<details class="heads"><summary>Google will show a warning. Here’s why</summary><div class="col g12"><p>You’ll see “Google hasn’t verified this app”. Tollbane is new, and Google hasn’t reviewed it yet. Google shows this for every app it hasn’t reviewed.</p>
<p><strong>If you’re happy to go on:</strong> press Advanced, then “Go to Tollbane” or the site’s address, and tick both boxes.</p>
<p><strong>If you’re not sure:</strong> choose “Back to safety”. <a href="/privacy">See how your data is used</a> first. You can disconnect at any time in Settings, or in your <a href="https://myaccount.google.com/connections" target="_blank" rel="noopener noreferrer">Google account</a>.</p></div></details>'''


def choose(closed, practice):
    """The front door: Google, which also connects Gmail, or Telegram."""
    note = "<p class='note center'>Tollbane is being tested, so only invited people can sign in for now.</p>" if closed else ""
    soon = " Real cancelling is coming soon. For now, a made-up company replies." if practice else ""
    return flow(0, head("Let’s find what", "you’re still paying for.", "Connect your Gmail and you’re in. There’s no account to make.")
                + f'''<div class="card pad">{google_button("Connect Gmail")}<p class="s center">{READS}</p>{WARNING}
<div class="or">or</div>{link("Continue with Telegram", "/login?with=telegram", "white big full", dot=True)}<p class="s center">You’ll connect Gmail in the next step.</p></div>{note}
<p class="p center">No password. No bank login.{soon} <a href="/privacy">How your data is used</a></p>''')


def connect(token, before=False):
    """Someone who came in with Telegram still needs Gmail. So does someone who disconnected theirs."""
    return flow(None if before else 0, (head("Gmail is", "disconnected.", "Tollbane can’t read or send anything now. What it already found is kept, and waits here until you connect again or erase it.") if before else
                                        head("One more step:", "your Gmail.", "It’s how Tollbane finds what you pay for, and how it writes to companies as you."))
                + f'''<div class="card pad">{google_button("Connect Gmail")}{WARNING}<ul class="col g12"><li class="row g12">{icon("check", 21)}<span>Reads receipts and company replies</span></li>
<li class="row g12">{icon("check", 21)}<span>Writes to a company only after your yes</span></li><li class="row g12">{icon("check", 21)}<span>Can’t change or delete your email</span></li></ul></div>
<div class="wrapf g12" style="justify-content:center">{press("Sign out", "/logout", token, "text")}{link("Erase my account", "/erase", "text")}</div>''')


def google_problem(how, signed_in):
    text = {"full": ("That’s the most", "you can connect.", "Remove one of your Gmails in Settings first, then add this one."), "boxes": ("Both boxes", "are needed.", "Google showed two boxes, for reading and for sending. Tollbane needs both to work."),
            "taken": ("That Gmail is", "already used.", "It belongs to another Tollbane account. Choose a different one, or sign in with it instead."),
            "closed": ("Not open", "just yet.", "Tollbane is being tested, so only invited people can sign in.")}.get(
                how, ("Nothing was", "connected.", "Google’s page was closed, or it took too long."))
    again = "" if how == "closed" else google_button("Try again")
    return flow(None, head(*text) + f'<div class="card pad">{again}{link("Back to Settings" if signed_in else "Go back", "/settings" if signed_in else "/", "white big full")}</div>')


def telegram(state, number, url, change):
    """Adding Telegram to an account that is already signed in."""
    leave = f'<p class="center">{link("Back to Settings", "/settings", "text")}</p>'
    if state in ("no", "taken"):
        why = "That Telegram already has its own Tollbane account with its own Gmail." if state == "taken" else "You tapped a different number, or said it wasn’t you."
        return flow(None, head("Not", "connected.", why) + f'<p class="center">{link("Try again", "/telegram?again=1", "big")}</p>{leave}')
    if state == "asked":
        return flow(None, head("Tap this number", "in Telegram.", "It proves the chat is yours.") + f'<div class="card pad mid" data-wait="asked" data-back="/telegram"><span class="number">{number}</span><p role="status" class="row g8 p"><i class="dot"></i>Waiting for your tap</p></div>{leave}')
    return flow(None, head("Change your" if change else "Add your", "Telegram.", "Get asked for your yes, and get your proof, right in the chat. This is optional.")
                + f'''<div class="card pad" data-wait="new" data-back="/telegram"><div class="wrapf g24 wide" style="align-items:center">{qr(url)}<div class="fill"><h2 class="h3">On a computer?</h2><p class="p p17">Scan this with your phone, then tap <strong>Start</strong> in the chat.</p></div></div>
{link("Open Telegram", url, "big full", dot=True, attrs='target="_blank" rel="noopener"')}<p role="status" class="row g8 p" style="justify-content:center"><i class="dot"></i>Waiting for you to tap Start</p></div>{leave}''')


def scanning(state, token, telegram):
    if state["state"] in ("failed", "stopped"):
        why = state.get("note") or "Tollbane restarted before it finished."
        return flow(1, head("The scan", "stopped early.", e(why)) + f'<div class="card pad">{press("Scan again", "/scan", token, "big full", "search", busy="Starting…")}{link("Send a bank statement instead", "/add", "white big full")}{link("Go to overview", "/home", "text full")}</div>')
    read, total = state.get("read", 0), state.get("total", 0)
    return flow(1, head("Reading", "the small print.", "Looking for subscriptions, trials and price rises in your Gmail.")
                + f'''<div class="card pad" data-watch="/scan/state" data-mark="running" data-progress><div class="meter" role="progressbar" aria-label="Emails checked" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{100 * read // total if total else 0}"><i style="width:{max(4, 100 * read // total) if total else 4}%"></i></div>
<p class="row p17" style="justify-content:space-between"><span>Emails checked</span><strong data-count>{f"{read} of {total}" if total else "Searching…"}</strong></p><p class="s">Only the company, price and date of your subscriptions and trials are kept.</p></div>
<p class="p center">You can leave this page.{" The results will come to Telegram too." if telegram else " Come back to Overview in a minute."}</p>''')


def login(state, number, url, closed, practice=False):
    if state == "closed":
        return flow(None, head("Not open", "just yet.", "Tollbane is being tested, so only invited people can sign in.")
                    + f'<p class="center">{link("Back to the website", "/", "white")}</p>')
    if state == "no":
        return flow(0, head("That didn’t", "match.", "You tapped a different number, or said it wasn’t you. Nobody was signed in.")
                    + f'<p class="center">{link("Try again", "/login?again=1", "big")}</p>')
    if state == "asked":
        return flow(0, head("Tap this number", "in Telegram.", "It proves the person in the chat is you.")
                    + f'<div class="card pad mid" data-wait="asked"><span class="number">{number}</span>'
                      f'<p role="status" class="row g8 p"><i class="dot"></i>Waiting for your tap</p></div>'
                    + '<p class="p center"><a href="/login?again=1">Start again</a></p>')
    note = "<p class='note center'>Tollbane is being tested, so only invited people can sign in for now.</p>" if closed else ""
    return flow(0, head("Sign in", "with Telegram.", "There’s no password to make.")
                + f'''<div class="card pad" data-wait="new"><div class="wrapf g24 wide" style="align-items:center">{qr(url)}<div class="fill"><h2 class="h3">On a computer?</h2>
<p class="p p17">Scan this with your phone, then tap <strong>Start</strong> in the chat.</p></div></div>
{link("Open Telegram", url, "big full", dot=True, attrs='target="_blank" rel="noopener"')}
<p role="status" class="row g8 p" style="justify-content:center"><i class="dot"></i>Waiting for you to tap Start</p></div>{note}
<p class="p center">The link works once, for 10 minutes.{" Real cancelling is coming soon. For now, a made-up company replies." if practice else ""}</p>''')


# getting started -------------------------------------------------------------------------------------

def add(token, first):
    body = head("Send a", "statement.", "A good way to catch payments that never sent you a receipt. No bank login.") + f'''
<section class="card pad gold">{tint("upload", True)}<p class="p p17">A CSV or PDF from your bank. It’s read once and not kept. Three months or more works best.</p>
<form class="drop" data-upload="/statement" data-token="{token}"><input class="sr" type="file" id="file" accept=".csv,.tsv,.txt,.pdf,text/csv,application/pdf">
<label class="btn big" for="file">{icon("file", 19)}Choose a file</label><span class="s wide">or drop it here</span></form>
<p class="bad" role="alert" hidden data-error></p><p role="status" class="p center" hidden data-status>Reading your statement…</p></section>'''
    if first:
        return flow(1, body + '<p class="center"><a href="/home" style="display:inline-block;padding:12px;font-weight:500">Skip for now</a></p>')
    return f'{back()}{body}'


def found(info, subs, currency, others, token, spotted=(), more_mail=False):
    def row(i, s, where, line, price=""):
        return (f'<li class="row g16 choice" style="{"border-top:0;padding-top:0" if not i else ""}">{tile(s["company"])}<span class="fill"><strong class="p17">{e(s["company"])}</strong><br><span class="p">{f"<strong>{price}</strong><br>" if price else ""}{e(line)}</span></span>'
                f'<div class="acts">{press("Cancel it", f"/{where}/{s['id']}/cancel", token, busy="Looking up…")}{press("Keep", f"/{where}/{s['id']}/keep", token, "white", back="found")}</div></li>')
    note = "".join(f'<p class="note">{e(n)}</p>' for n in info["notes"])
    read = (f'Checked {info["emails"]} emails. Only the company, price and date are kept.' if "emails" in info
            else f'Read {info["rows"]} payments, {day(info["start"])} to {day(info["end"], True)}. The file wasn’t kept.')
    read += ' <a href="/google?next=/settings">Add another Gmail</a>' if more_mail else ""
    more = ""
    if spotted:
        rows = "".join(row(i, s, "spot", line) for i, (s, line, _, _) in enumerate(spotted))
        more = f'<section class="card pad"><h2 class="sm">Trials and plans</h2><ul class="lines">{rows}</ul></section>'
    if not subs and spotted:
        return flow(1, head("Trials and plans", "to check.", read) + more + note + f'<p class="center">{link("Go to overview", "/home", "big", "arrow")}</p>')
    if not subs:
        return flow(1, head("Nothing looks", "wrong.", read) + note + f'<p class="center">{link("Go to overview", "/home", "big", "arrow")}</p>')
    sums = "<br>".join(f'<span class="sum">{money(*x)}</span>' for x in totals([s for s, _ in subs], currency)) or f'<span class="sum">{money(0, currency)}</span>'
    rows = "".join(row(i, s, "sub", why, f'{money(s["cents"], s["currency"])} a {leaks.NAMES[s["period_days"]]}') for i, (s, why) in enumerate(subs))
    normal = f'<p class="p center">{others} other repeat charge{"s look" if others != 1 else " looks"} normal.</p>' if others else ""
    n = len(subs)
    return flow(1, f'<div class="col mid g30"><h1 class="xl{" many" if "<br>" in sums else ""}">{sums}</h1><p class="lead" style="font-size:20px;max-width:32ch">a year, on '
                   f'{n} charge{"s" if n != 1 else ""} that need{"" if n != 1 else "s"} a decision from you.</p></div><section class="card pad"><ul class="lines">{rows}</ul>'
                   f'</section>{more}{note}<p class="center">{link("Go to overview", "/home", "big", "arrow")}</p><p class="p center">{read}</p>{normal}')


# home ------------------------------------------------------------------------------------------------

def home(data, token):
    scan = data["scan"]
    if scan is None:
        look = f'''<div class="item">{tint("upload")}<div class="fill"><h2 class="h3">Bank statement</h2><p class="s">Read once and not kept</p></div>{link("Send one", "/add", "white")}</div>'''
    else:
        when = {"running": "Scanning now…", "done": f'Last scan {day(scan.get("done_at") or "2000-01-01")}, {scan.get("read", 0)} new emails checked' + (f". Next one {day(scan["next"].isoformat())}" if scan.get("next") else "")}.get(scan.get("state"), "The last scan stopped early" if scan else "Not scanned yet")
        go = link("See progress", "/scan", "white") if scan.get("state") == "running" else press("Scan now", "/scan", token, "white", "search", busy="Starting…")
        look = f'''<div class="item">{tint("mail")}<div class="fill"><h2 class="h3">Your {f"{data["gmails"]} Gmails" if data["gmails"] > 1 else "Gmail"}</h2><p class="s">{when}</p></div><div class="acts">{go}{link("Add a statement", "/add", "text")}</div></div>'''
    if not data["any"]:
        return f'''{two("Nothing to look at", "<em>just yet.</em>", "l")}<p class="lead" style="font-size:19px;max-width:44ch">Tollbane hasn’t found anything you pay for regularly. Scan again after your next receipt, or send a bank statement.</p>{look}'''
    decide, n = data["decide"], len(data["decide"])
    urgent = [x for x in data["spotted"] if x[0]["kind"] in ("trial", "renewal", "price_up")]
    others = [x for x in data["spotted"] if x not in urgent]
    t = sum(x[0]["kind"] == "trial" for x in urgent)

    def noticed(title, text, rows):
        items = "".join(f'''<li class="item sub">{tile(s["company"])}<div style="flex:1 1 220px;min-width:0"><div class="wrapf" style="gap:6px 12px;align-items:center"><h3 class="h3">{e(s["company"])}</h3>{pill("no" if near else "idle", soon) if soon else ""}</div><p>{e(line)}</p></div>
<div class="acts">{press("Cancel it", f"/spot/{s['id']}/cancel", token, busy="Looking up…")}{press("Keep", f"/spot/{s['id']}/keep", token, "white")}</div></li>''' for s, line, soon, near in rows)
        return f'<section class="col g16"><div class="col g8"><h2 class="sm">{title}</h2><p class="p">{text}</p></div><ul class="col g12">{items}</ul></section>' if rows else ""
    m = len(data["needs"])
    top = two(f"{e(data['needs'][0][0]['company'])} needs" if m == 1 else f"{m} companies need", "<em>something from you.</em>", "l") if m else two(f'{t} free trial{"s" if t != 1 else ""}', "<em>to check.</em>", "l") if t and not n else two("Worth a look.", "<em>Nothing urgent.</em>", "l") if data["spotted"] and not n else two(f'{n} charge{"s need" if n != 1 else " needs"} you.', f'<em>{data["total"] or money(0, data["currency"])} a year.</em>', "l") if n else two("All caught up.", "<em>Nothing needs you.</em>", "l")
    saved = f'<p class="lead" style="font-size:19px">Already cancelled: <mark>{data["saved"]} a year</mark></p>' if data["saved"] else ""
    cards = "".join(f'''<li class="item sub">{tile(s["company"])}<div style="flex:1 1 220px;min-width:0"><h2 class="h3">{e(s["company"])}</h2><p>{e(why)}</p><p class="s">{e(data["next"](s))}</p></div>
<p class="price"><b>{money(s["cents"], s["currency"])}</b><br> a {leaks.NAMES[s["period_days"]]}</p>
<div class="acts">{press("Cancel it", f"/sub/{s['id']}/cancel", token, busy="Looking up…")}{press("Keep", f"/sub/{s['id']}/keep", token, "white")}{press("Not sure", f"/sub/{s['id']}/unsure", token, "text")}</div></li>''' for s, why in decide)
    rest = "".join(f'''<li><a class="row g16" href="/sub/{s["id"]}" style="flex-wrap:wrap;text-decoration:none">{tile(s["company"])}<span style="flex:1 1 180px;min-width:0"><strong class="p17">{e(s["company"])}</strong><br>
<span class="p">{e(line)}</span></span>{pill(kind, label)}</a></li>''' for s, line, kind, label in data["rest"])
    ask = f'<a class="note row g12" href="/approvals" style="text-decoration:none">{icon("approve", 21)}<span class="fill"><strong>{data["waiting"]} waiting for your yes.</strong> Nothing is sent until you approve it.</span>{icon("arrow", 19)}</a>' if data["waiting"] else ""
    asked = "".join(f'''<li class="item gold">{tile(s["company"])}<div style="flex:1 1 220px;min-width:0"><h2 class="h3">{e(s["company"])}</h2><p>{asks.TITLES[n[0]["kind"]]}</p><p class="s any">“{e(n[0]["quote"][:160])}”</p></div>{link("See it", f"/sub/{s['id']}", "")}</li>''' for s, n in data["needs"])
    asked += "".join(f'''<li class="item gold">{tile(s["company"])}<div style="flex:1 1 220px;min-width:0"><h2 class="h3">{e(s["company"])}</h2><p>Is this charge from them?</p><p class="s any">{money(c["cents"], c["currency"])} to “{e(c["company"])}” on {day(c["date"])}</p></div>{link("Answer", f"/sub/{s['id']}", "")}</li>''' for s, c in data["maybe"])
    asked = f'<ul class="col g12" aria-label="Needs something from you">{asked}</ul>' if asked else ""
    return (f'<div class="col g16">{top}{saved}</div>{asked}{ask}{look}{noticed("Trials and renewals" if t else "Coming up", "Cancel before the date if you don’t want to pay.", urgent)}'
            + (f'<section class="col g16">{'<h2 class="sm">Needs a decision</h2>' if data["spotted"] or m else ""}<ul class="col g12">{cards}</ul></section>' if cards else "")
            + noticed("You may also have these", "Tollbane saw an email about them, but no receipt.", others)
            + (f'<section class="col g16"><h2 class="sm">Under way and done</h2><ul class="lines">{rest}</ul></section>' if rest else "")
            )


# cancelling ------------------------------------------------------------------------------------------

def account(token, profile, next_url, name):
    return f'''<div class="col mid g16">{two("What do they", "<em>know you as?</em>")}<p class="lead" style="font-size:19px;max-width:38ch">Companies need the name and email on your account. It only goes in requests you approve.</p></div>
<form class="card pad" method="post" action="/account"><input type="hidden" name="token" value="{token}"><input type="hidden" name="next" value="{e(next_url)}">
<label class="field"><span>Name</span><input name="name" required maxlength="80" autocomplete="name" value="{e(profile.get("name", name))}"></label>
<label class="field"><span>Email on your accounts</span><input name="email" type="email" required maxlength="200" autocomplete="email" placeholder="you@example.com" value="{e(profile.get("email", ""))}"></label>
<button class="btn big full">Save</button></form>'''


def careful(note):
    return f'<p class="note row g12">{icon("alert", 21)}<span class="fill">{e(note)}</span></p>' if note else ""


def store(sub, shop, note, token):
    """Apple, Google Play or Amazon takes the money, so nobody else can stop it."""
    i, name, (who, page, steps) = sub["id"], e(sub["company"]), shop
    return f'''{back()}<div class="col g16">{two(f"Cancel {name}", f"<em>with {who}.</em>")}<p class="p p17">{who} takes the payments for this one, so only {who} can stop them. An email to {name} won’t work.</p></div>{careful(note)}
<ol class="col g12"><li class="item gold">{tint("globe", True)}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">1. Cancel it with {who}</h2><p>{steps}</p></div>{link(f"Open {who}", page, attrs='target="_blank" rel="noopener noreferrer"')}</li>
<li class="item">{tint("check")}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">2. Show Tollbane</h2><p>{who} usually confirms by email. Paste it, and it’s kept as your proof.</p></div>{press("I’ve cancelled it", f"/sub/{i}/self", token, "white")}</li></ol>
<div>{press(f"It’s not through {who}", f"/sub/{i}/direct", token, "text", busy="Looking up…")}</div>'''


def reach(sub, known, token, practice, searched, routes, connect=False, note="", paypal=None, place=None, senders=(), many=False, about="", number=""):
    i, name = sub["id"], e(sub["company"])
    known = dict(known) if known else {}
    web = known.get("added_by") == "web"
    if web:
        text = f"Found on {name}’s own website. Nothing is sent until you approve it."
    elif known.get("email") or known.get("phone"):
        text = "Nothing is sent until you approve it."
    elif practice:
        text = "In practice mode a made-up company answers. Nothing is sent until you approve it."
    else:
        text = ("Their own site didn’t show a contact Tollbane can trust. " if searched else "") + "Tollbane won’t guess an address."

    can = dict(routes)

    def option(ic, route, label, value, small, main, **more):
        if route not in can or not (value or practice):
            return ""
        if route == "gmail" or "gmail" not in can and route in ("own", "email") and (main or route == "own"):
            hidden = "".join(f'<input type="hidden" name="{k}" value="{e(str(v))}">' for k, v in more.items())
            return (f'<li class="item{" gold" if main else ""}">{tint(ic, main)}<form method="post" action="/sub/{i}/route" class="wrapf g12" style="flex:1 1 240px;align-items:center"><input type="hidden" name="token" value="{token}"><input type="hidden" name="route" value="{route}">{hidden}'
                    f'<div style="flex:1 1 220px;min-width:0"><h2 class="h3">{label}</h2><p class="any">{e(value or "Practice company")}</p><p class="s">{small}</p>'
                    f'<label class="field" style="padding-top:10px"><span class="s">Account or member number, if you have one. Then they have less reason to write back</span><input name="account" maxlength="40" autocomplete="off" value="{e(number)}"></label></div>'
                    f'<button class="btn{"" if main else " white"}">Choose</button></form></li>')
        button = press("Choose", f"/sub/{i}/route", token, "" if main else "white", route=route, **more)
        return (f'<li class="item{" gold" if main else ""}">{tint(ic, main)}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">{label}</h2>'
                f'<p class="any">{e(value or "Practice company")}</p><p class="s">{small}</p></div>{button}</li>')
    page = known.get("cancel_url") or ""
    seen = f'From {e(known["url"].split("//")[-1][:60])}. ' if web and known.get("url") else ""
    offer = (f'<li class="item gold">{tint("mail", True)}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">Send from your Gmail</h2><p>One tap after you approve</p>'
             f'<p class="s">Companies trust the email on your account</p></div>{link("Connect", f"/google?next=/sub/{i}/reach")}</li>') if connect and known.get("email") else ""
    if place:
        theirs, called, when = place
        offer += (f'<li class="item">{tint("globe" if called else "mail")}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">{"Their own page" if called else "Their own link"}</h2>'
                  + (f'<p class="any">{e(called)}</p><p class="s">From their email of {day(when)}. Often the fastest way</p>' if called else f'<p>Their email of {day(when)} has a link to manage or cancel it</p><p class="s">Opens the email in your Gmail</p>')
                  + f'</div>{link("Open page" if called else "Open email", theirs, "white", attrs='target="_blank" rel="noopener noreferrer"')}</li>')
    after = (f'<li class="item">{tint("lock")}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">Then stop it in PayPal too</h2><p>{paypal[2]}</p><p class="s">PayPal takes these payments. Ask {name} to cancel first</p></div>'
             + link("Open PayPal", paypal[1], "white", attrs='target="_blank" rel="noopener noreferrer"') + "</li>") if paypal else ""
    if len(senders) > 1:                                  # nobody knows which one is on the account
        mine = "".join(option("mail", "gmail", f"Send from {e(a)}", known.get("email"), seen + "Choose the address that’s on your account", n == 0, sender=a) for n, a in enumerate(senders))
    else:
        mine = option("mail", "gmail", f"Send from {e(senders[0])}" if many and senders else "Send from your Gmail", known.get("email"), seen + "Best. Companies trust the email on your account", True)
    items = (offer + mine
             + option("mail", "own", "Send it yourself", known.get("email"), "Opens in your email app, already written", not offer and "gmail" not in can)
             + option("mail" if practice else "send", "email", "By email" if practice else "Let Tollbane’s address write", known.get("email"),
                      seen + ("Best for proof" if practice else "Some companies will refuse this"), practice)
             + (f'''<li class="item">{tint("phone")}<form method="post" action="/sub/{i}/route" class="wrapf g12" style="flex:1 1 240px;align-items:center"><input type="hidden" name="token" value="{token}"><input type="hidden" name="route" value="phone"><div style="flex:1 1 220px;min-width:0"><h2 class="h3">Tollbane calls them</h2>
<p class="any">{e(known.get("phone") or "Practice company")}</p><p class="s">It says it’s an AI and that the call is recorded</p><label class="field" style="padding-top:10px"><span class="s">Account or member number, if you have one</span><input name="account" maxlength="40" autocomplete="off" value="{e(number)}"></label></div><button class="btn white">Choose</button></form></li>''' if "phone" in can and (known.get("phone") or practice) else "")
             + f'<li class="item{" gold" if known.get("phone") and not known.get("email") else ""}">{tint("phone", bool(known.get("phone") and not known.get("email")))}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">Call them yourself</h2><p>Tollbane shows you what to say</p><p class="s">From your own phone. It’s marked “Confirmed by you”</p></div>{link("Get ready", f"/sub/{i}/call", "" if known.get("phone") and not known.get("email") else "white")}</li>'
             + f'<li class="item">{tint("globe")}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">I’ll do it myself</h2>'
             + (f'<p class="any"><a href="{e(page)}" target="_blank" rel="noopener noreferrer">{e(page.split("//")[-1][:70])}</a></p>' if page.startswith("https://") else "<p>On their website or app</p>")
             + f'<p class="s">Then paste what they say. It’s marked “Confirmed by you”</p></div>{press("Choose", f"/sub/{i}/self", token, "white")}</li>' + after)
    check = f'<strong>Is this your {name}?</strong> Other companies may share the name. ' if web else ""
    return f'''{back()}<div class="col g16">{two(f"Cancel {name}.", "<em>Here’s how to reach them.</em>")}<p class="p p17">{text}</p></div>{f'<p class="band row g12 p17">{icon("history", 21)}<span class="fill">{e(about)}</span></p>' if about else ""}{careful(note)}<ul class="col g12">{items}</ul>
<details class="note"{"" if practice or known.get("email") else " open"}><summary style="cursor:pointer">{check}<u>{"Use a different contact" if practice or known.get("email") else "Add their support email"}</u></summary><form class="wrapf g12" style="padding-top:14px" method="post" action="/sub/{i}/contact"><input type="hidden" name="token" value="{token}">
<label class="field" style="flex:1 1 260px"><span class="sr">Email address, or phone number starting with +</span><input name="contact" required maxlength="200" placeholder="Email, or phone starting with +"></label><button class="btn">Use this</button></form></details>'''


def call_them(sub, known, who, token, about="", note="", form=None, problem="", mic=False):
    """Everything a person needs in front of them while they make the call, and where to say how it went."""
    i, name, known, form = sub["id"], e(sub["company"]), dict(known) if known else {}, form or {}
    number = known.get("phone") or ""
    where = "From their own website." if known.get("added_by") == "web" else "The number you added."
    page = known.get("cancel_url") or ""
    look = (f'<p class="p p17">Tollbane doesn’t know their number and won’t guess one. Look on their own website, the back of your card or an old bill.</p>'
            + (link("Open their website", page, "white", "globe", attrs='target="_blank" rel="noopener noreferrer"') if page.startswith("https://") else ""))
    dial = (f'<p class="p p17">{where} Your phone company may charge you, most of all for another country.</p>{link(f"Call {e(number)}", f"tel:{e(number)}", "big", "phone")}' if number else
            f'''{look}<form class="wrapf g12" method="post" action="/sub/{i}/contact"><input type="hidden" name="token" value="{token}"><input type="hidden" name="next" value="call">
<label class="field" style="flex:1 1 240px"><span class="sr">Their phone number, starting with +</span><input name="contact" type="tel" required maxlength="40" placeholder="Their number, like +15555550100"></label><button class="btn white">Save it</button></form>''')
    facts = "".join(f"<dt>{k}</dt><dd>{e(v)}</dd>" for k, v in (("Name", who["name"]), ("Email", who["email"]), ("Price", leaks.price(sub) if sub["cents"] else ""), ("Last paid", day(sub["last_charge"], True) if sub["cents"] else "")) if v)
    says = "".join(f'<li class="col g8" style="padding:16px 0"><strong>“{e(a)}”</strong><span class="p p17">{e(b)}</span></li>' for a, b in ownphone.ANSWERS)
    asks_ = "".join(f"<li>{e(x)}</li>" for x in ownphone.BEFORE)
    pick = "".join(f'<label class="row g12 pick"><input type="radio" name="how" value="{k}" required{" checked" if form.get("how") == k else ""}><span>{e(label)}</span></label>' for k, (label, _) in ownphone.OUTCOMES.items())
    speak = f'<div class="col g8" data-mic data-token="{token}" hidden><button type="button" class="btn white"><span>Say it instead</span></button><p class="s" role="status">Up to a minute. You can fix the words before saving. The recording isn’t kept.</p></div>' if mic else ""
    return f'''{back("How to reach them", f"/sub/{i}/reach")}<div class="col g16">{two(f"Call {name}", "<em>yourself.</em>")}<p class="p p17">You make the call from your own phone. Tollbane shows you what to say, then keeps the result.</p></div>
{f'<p class="band row g12 p17">{icon("history", 21)}<span class="fill">{e(about)}</span></p>' if about else ""}{careful(note)}<section class="card pad"><h2 class="h3">1. Call them</h2>{dial}</section>
<section class="card" style="overflow:hidden"><div class="pad col g12"><h2 class="h3">2. Say this first</h2><blockquote class="p17">“{e(ownphone.opening(sub["company"], who["name"], who["email"]))}”</blockquote></div><dl class="mailto" style="margin:0;border-top:1px solid var(--line);border-bottom:0">{facts}</dl></section>
<section class="card pad"><h2 class="h3">3. If they say…</h2><ul class="lines">{says}</ul></section>
<section class="card pad"><h2 class="h3">4. Before you hang up, ask</h2><ul class="prose" style="display:block;list-style:disc;padding-left:22px">{asks_}</ul></section>
<form class="card pad" method="post" action="/sub/{i}/call"><input type="hidden" name="token" value="{token}"><h2 class="h3">5. How did it go?</h2>{f'<p class="bad" role="alert">{e(problem)}</p>' if problem else ""}
<fieldset class="col g8"><legend class="sr">How the call went</legend>{pick}</fieldset>
<label class="field"><span>What did they say?</span><textarea name="words" maxlength="2000" placeholder="For example: Sam said it ends on 31 January and I won’t be charged again">{e(form.get("words", ""))}</textarea></label>{speak}
<label class="field"><span>Reference number, if they gave one</span><input name="reference" maxlength="40" autocomplete="off" value="{e(form.get("reference", ""))}"></label>
<button class="btn big full">Save it</button><p class="s">Tollbane didn’t hear the call, so it’s marked “Confirmed by you”. Never write a password, a code or a full card number.</p></form>'''


def own_email(sub, a, p, token):
    """The owner sends it themselves, so we fill in their email app and wait for them to say it's gone."""
    i, name, cc = sub["id"], e(sub["company"]), p.get("cc", "")
    q = lambda pairs: "&".join(f"{k}={percent(v, safe='@')}" for k, v in pairs if v)
    mailto = f"mailto:{percent(p['to'], safe='@+')}?" + q((("cc", cc), ("subject", p["subject"]), ("body", p["body"].replace("\n", "\r\n"))))
    gmail = "https://mail.google.com/mail/?view=cm&fs=1&" + q((("to", p["to"]), ("cc", cc), ("su", p["subject"]), ("body", p["body"])))
    copy = f"<dt>Cc</dt><dd>{e(cc)}</dd>" if cc else ""
    why = "Keep the Cc. It lets Tollbane see what you sent, and their reply." if cc else "When they reply, paste it into Tollbane."
    return f'''{back("How to reach them", f"/sub/{i}/reach")}<div class="col g16">{two("Send this to", f"<em>{name}.</em>")}<p class="p p17">Send it from <strong>{e(p["email"])}</strong>, the email on your account. {why}</p></div>
<div class="split"><div><div class="card" style="overflow:hidden"><dl class="mailto" style="margin:0"><dt>To</dt><dd>{e(p["to"])}</dd>{copy}<dt>Subject</dt><dd>{e(p["subject"])}</dd></dl><div class="letter" style="padding:24px 26px">{e(p["body"])}</div></div></div>
<div class="col g12"><p class="s">Step 1</p>{link("Open my email app", mailto, "big full", "mail")}{link("Open in Gmail", gmail, "white full", attrs='target="_blank" rel="noopener noreferrer"')}
<p class="s" style="padding-top:10px">Step 2, after you press send</p>{press("I’ve sent it", f"/approve/{a['id']}", token, "white big full", "check", nonce=a["nonce"], answer="yes")}{press("Not now", f"/approve/{a['id']}", token, "text full", nonce=a["nonce"], answer="no")}</div></div>'''


def approve(sub, a, payload, token, cfg, note="", awake=True):
    if payload["route"] == "own":
        return own_email(sub, a, payload, token)
    i, name, warn = sub["id"], e(sub["company"]), ""
    if payload["route"] in ("email", "gmail"):
        first, second, act = "Send this", f"to <em>{name}?</em>", "Approve and send"
        sender = f"<dt>From</dt><dd>{e(payload['from'])}</dd>" if payload.get("from") else ""
        copy = f"<dt>Cc</dt><dd>{e(payload['cc'])}</dd>" if payload.get("cc") else ""
        if payload.get("from") and payload["from"] != payload["email"].lower():
            warn = f'<p class="bad">This leaves from {e(payload["from"])}, but your account email is {e(payload["email"])}. They may refuse.</p>'
        what = f'''<div class="card" style="overflow:hidden"><dl class="mailto" style="margin:0">{sender}<dt>To</dt><dd>{e(payload["to"])}</dd>{copy}<dt>Subject</dt><dd>{e(payload["subject"])}</dd></dl>
<div class="letter" style="padding:24px 26px">{e(payload["body"])}</div></div>'''
        covers = "This one email, once, exactly as you see it." + ("" if a["action"] == "answer" else " No fees, pauses or offers.")
    else:
        first, second, act = "Call", f"<em>{name}?</em>", "Approve the call"
        what = f'''<div class="card"><dl class="mailto" style="margin:0"><dt>Call</dt><dd>{e(payload["to"])}</dd></dl><div class="letter" style="padding:24px 26px">It says it’s an AI and that the call is recorded. It gives your name and account email{f", and your account number {e(payload["account"])}" if payload.get("account") else ""}, and asks them to cancel.{"" if awake else " It’s outside office hours there now, so nobody may answer."}

It hangs up after {cfg.max_call_seconds // 60} minutes. If nobody answers, it tries up to {cfg.max_call_attempts} times.</div></div>'''
        covers = "This one call, to this number. No fees, pauses or offers."
    return f'''{back("How to reach them", f"/sub/{i}/reach")}{two(first, second)}{warn}{careful(note)}<div class="split"><div>{what}</div><div class="col g12">
{press(act, f"/approve/{a['id']}", token, "big full", "check", nonce=a["nonce"], answer="yes")}{press("No, don’t send" if payload["route"] != "phone" else "No, don’t call", f"/approve/{a['id']}", token, "white big full", nonce=a["nonce"], answer="no")}
{press("I’ll do it myself", f"/sub/{i}/self", token, "text full")}<div class="band col g8"><h2 class="h3">What your yes covers</h2><p class="p p17">{covers}</p></div></div></div>'''


def sending(sub, job, seconds, window, token):
    left = max(0, min(window, seconds))
    what = "Calling" if job["route"] == "phone" else "Emailing"
    if job["status"] == "calling":
        return f'<div class="col mid g30">{two("On the phone with", f"<em>{e(sub["company"])}.</em>")}<p class="lead" style="max-width:32ch">You can end the call at any time.</p>{press("End the call", f"/job/{job['id']}/stop", token, "dark", "stop")}</div>'
    return f'''<div class="col mid g30">{two(f"{what} {e(sub['company'])}", "<em>in a moment.</em>")}
<div class="ring" role="timer" aria-label="{left} seconds left" data-left="{left}" data-of="{window}"><svg aria-hidden="true" viewBox="0 0 260 260"><circle cx="130" cy="130" r="118" fill="#fff" stroke="#e8e5da" stroke-width="10"/>
<circle data-arc cx="130" cy="130" r="118" fill="none" stroke="#ffd52e" stroke-width="10" stroke-linecap="round" pathLength="100" stroke-dasharray="{100 * left / window:.1f} 100" transform="rotate(-90 130 130)"/></svg><span>{left}</span></div>
<p class="lead" style="max-width:32ch">Changed your mind? Stop works right up until it leaves.</p>{press("Stop", f"/job/{job['id']}/stop", token, "dark", "stop")}</div>'''


def paste_box(sub, token, label="Paste what they wrote"):
    return f'''<form class="card pad" method="post" action="/sub/{sub["id"]}/paste"><input type="hidden" name="token" value="{token}">
<label class="field"><span>{label}</span><textarea name="text" required maxlength="20000" placeholder="Paste their email or the confirmation page here"></textarea></label>
<button class="btn">Check it</button></form>
<div class="card pad"><h2 class="h3">Or show a screenshot</h2><form class="drop" data-upload="/sub/{sub["id"]}/picture" data-most="8" data-token="{token}"><input class="sr" type="file" id="picture" accept="image/png,image/jpeg,image/webp">
<label class="btn white" for="picture">{icon("file", 19)}Choose a picture</label><span class="s wide">or drop it here</span></form>
<p class="bad" role="alert" hidden data-error></p><p role="status" class="p center" hidden data-status>Saving your screenshot…</p></div>'''


def picture_question(sub, shown, token):
    """Tollbane reads it first and says what it found. Then the person decides, because anybody can make a picture."""
    i, seen = sub["id"], shown["seen"]
    against = bool(seen and seen["kind"] == "no")
    yes, no = press("I’m sure it’s cancelled" if against else "Yes, it’s cancelled", f"/sub/{i}/pictured", token, "white" if against else "", answer="yes"), press("Not clearly", f"/sub/{i}/pictured", token, "" if against else "white", answer="no")
    return f'''{back()}<section class="card pad gold"><h2 class="h3">Does it clearly say your {e(sub["company"])} subscription is cancelled?</h2>{_shot(i, shown)}
<p class="{"bad" if against else "note"}">{e(sight.told(seen, sub["company"]))}</p>
<div class="wrapf g12">{no + yes if against else yes + no}</div>
<p class="s">This is marked “Confirmed by you”, because a picture can be edited. The company’s own email is stronger proof.</p></section>'''


def _shot(i, x):
    return f'<a class="shot" href="/sub/{i}/picture/{x["id"]}"><img src="/sub/{i}/picture/{x["id"]}" alt="Your screenshot of what they said"></a>'


def needs(sub, items, known, token, words="", problem="", number=""):
    """What the company wants, in its own words, and what the person can do about it."""
    name, i, kinds, known = e(sub["company"]), sub["id"], [n["kind"] for n in items], dict(known) if known else {}
    cards = "".join(f'''<li class="card pad"><h2 class="h3">{asks.TITLES[n["kind"]]}</h2><blockquote class="any p17">“{e(n["quote"])}”</blockquote><p class="p p17">{asks.ADVICE[n["kind"]]}</p></li>''' for n in items)
    page = known.get("cancel_url") or ""
    reach = ((link("Open their website", page, "white", "globe", attrs='target="_blank" rel="noopener noreferrer"') if page.startswith("https://") else "")
             + (link(f"Call {e(known['phone'])}", f"tel:{e(known['phone'])}", "white", "phone") if known.get("phone") else ""))
    reach += link("Help me call them", f"/sub/{i}/call", "white", "phone")
    ready = "" if {"details", "question"} & set(kinds) else next((asks.READY[k] for k in kinds if k in asks.READY), "")
    if number and any(n["kind"] == "details" and re.search(r"\b(?:account|member(?:ship)?|customer|client|policy|contract)\b.{0,12}\b(?:number|no|id)\b", n["quote"], re.I) for n in items):
        ready = f"My account or member number is {number}."
    only_them = set(kinds) <= {"secret", "owner", "page"}
    write = f'''<form class="card pad" method="post" action="/sub/{i}/answer"><input type="hidden" name="token" value="{token}">{f'<p class="bad" role="alert">{e(problem)}</p>' if problem else ""}
<label class="field"><span>Your answer to {name}</span><textarea name="words" required maxlength="2000" placeholder="For example: My account number is 12345">{e(words or ready)}</textarea></label>
<button class="btn{" white" if only_them else ""}">See the email first</button><p class="s">Nothing is sent until you approve it. Never write a password, a code or a full card number.</p></form>'''
    own = f'''<div class="card pad"><h2 class="h3">Sort it out yourself</h2><p class="p p17">Contact them, then show Tollbane what they said. It keeps that as your proof.</p><div class="wrapf g12">{reach}{press("I’m handling it", f"/sub/{i}/self", token, "" if only_them else "white")}</div></div>'''
    return f'''{back()}<div class="col g16 start">{pill("no", "Needs you")}{two(f"{name} needs something", "<em>from you.</em>")}<p class="p p17">It isn’t cancelled yet. This is what they wrote or said.</p></div>
<ul class="col g12">{cards}</ul>{own + write if only_them else write + own}{paste_box(sub, token, "Did they write again? Paste it here")}'''


TELLS = {"telegram": " You’ll get a message in Telegram when they answer.", "email": " You’ll get an email when they answer."}


def waiting(sub, known, token, note, inbox="", shop=None, watched=False, tells=""):
    name, i = e(sub["company"]), sub["id"]
    if sub["route"] == "self" and shop:
        return f'''{back()}<div class="col g16 start">{pill("idle", "Waiting for you")}{two(f"Cancel {name}", f"<em>with {shop[0]}.</em>")}<p class="p p17">{shop[2]} Then show Tollbane what they said.</p>{link(f"Open {shop[0]}", shop[1], "big", "globe", attrs='target="_blank" rel="noopener noreferrer"')}</div>
{paste_box(sub, token)}'''
    if sub["route"] == "self":
        page = (known["cancel_url"] if known else "") or ""
        go = link("Open their cancel page", page, "big", "globe", attrs='target="_blank" rel="noopener noreferrer"') if page.startswith("https://") else ""
        return f'''{back()}<div class="col g16 start">{pill("idle", "Waiting for you")}{two(f"Cancel {name}", "<em>your way.</em>")}<p class="p p17">Cancel on their website or app, or in your App Store or Google Play subscriptions. Then show Tollbane what they said.</p>{go}</div>
{paste_box(sub, token)}<div>{press("Let Tollbane do it instead", f"/sub/{i}/cancel", token, "white", busy="Looking up…")}</div>'''
    paste = paste_box(sub, token, "Paste what they wrote" if watched else "Did they reply to you instead? Paste it here")
    if inbox:
        note += f" If they reply only to you, forward it to {inbox}."
    return f'''{back()}<div class="col g16 start">{pill("idle", "Waiting")}{two(f"Waiting for {name}.", "<em>Sent isn’t cancelled.</em>")}
<p class="p p17">{e(note)}{TELLS.get(tells, "") if watched or inbox or sub["route"] not in ("own", "gmail", "called") else ""}</p></div>{f'<details class="whole"><summary>Did they answer somewhere else?</summary>{paste}</details>' if watched else paste}
<div>{press("Ask again in writing", f"/sub/{i}/followup", token, "white", "mail")}</div>'''


def _marked(sentence, words):
    """Escapes the sentence and highlights the given words in it."""
    spots = sorted({(at, at + len(w)) for w in words if (at := sentence.lower().find(w.lower())) >= 0})
    out, end = "", 0
    for a, b in spots:
        if a >= end:
            out, end = out + e(sentence[end:a]) + f'<mark{" class=nb" if b - a < 22 else ""}>{e(sentence[a:b])}</mark>', b
    return out + e(sentence[end:])


def approvals(show, counts, rows, token):
    """Every yes that was asked for."""
    tabs = "".join(f'<a href="/approvals?show={k}"{" aria-current=page" if k == show else ""}>{label}<b class="count">{counts[k]}</b></a>' for k, label in (("waiting", "Waiting"), ("approved", "Approved"), ("rejected", "Rejected")))

    def line(a):
        what = {"cancel": "Cancel", "followup": "Ask again for proof", "answer": "Answer them", "dispute": "Prepare a dispute"}[a["action"]]
        if show == "waiting":
            return pill("idle", "Needs you"), "Nothing has been sent", link("Review", f"/approve/{a['id']}", "")
        if show == "rejected":
            return pill("no", "Rejected" if a["status"] == "declined" else "Ran out"), "You said no. Nothing was sent" if a["status"] == "declined" else "No answer in 24 hours. Nothing was sent", link("Ask again", f"/sub/{a['sub_id']}", "white")
        state = {"queued": ("idle", "Sending soon"), "sending": ("idle", "Sending"), "calling": ("idle", "On the phone"), "waiting": ("idle", "Waiting for a reply"), "stopped": ("no", "You stopped it"),
                 "failed": ("no", "Didn’t go out"), "unknown": ("no", "Not sure it went out")}.get(a["job"], ("idle", "Done"))
        if a["job"] == "done" and a["action"] != "dispute":
            state = ("yes", "Proven") if a["sub_status"] == "cancelled" else ("no", "Not proof")
        return pill(*state), f"You approved it on {day(a['approved_at'])}" if a["approved_at"] else what, link("Open", f"/sub/{a['sub_id']}", "white")
    items = ""
    for a in rows:
        badge, note, button = line(a)
        what = {"cancel": "Cancel", "followup": "Ask again:", "answer": "Answer", "dispute": "Dispute"}[a["action"]]
        items += f'''<li class="item">{tile(a["company"])}<div style="flex:1 1 220px;min-width:0"><div class="wrapf" style="gap:6px 12px;align-items:center"><h2 class="h3">{what} {e(a["company"])}</h2>{badge}</div>
<p class="p">{leaks.price(a)}</p><p class="s">{note}</p></div>{button}</li>'''
    empty = {"waiting": "Nothing is waiting for you. When you choose to cancel something, the exact email shows up here first.", "approved": "You haven’t approved anything yet.", "rejected": "You haven’t rejected anything."}[show]
    return f'''{two("Nothing leaves", "<em>without your yes.</em>")}<nav class="tabs" aria-label="Approvals">{tabs}</nav>{f'<ul class="col g12">{items}</ul>' if items else f'<p class="band p17">{empty}</p>'}'''


def quote(proof):
    words = checker.company_side(proof["text"]) if proof["kind"] == "call-transcript" else proof["text"]
    parts = checker.key_words(words, proof["reference"] or "")[:3]
    text = " ".join(_marked(s[:300], m) for s, m in parts) or "No clear words."
    return f'''<div><figure class="card quote"><blockquote>“{text}”</blockquote><figcaption><span class="any">{e(proof["source"])}</span><span>{day(proof["at"], True)}, {proof["at"][11:16]} UTC</span></figcaption></figure></div>'''


def talk(sub, items, steps):
    """The whole conversation, as it happened, and every step under it."""
    name, out = e(sub["company"]), ""

    def bubble(ours, who, text):
        text, more = text.strip(), ""
        if len(text) > 900:
            text, more = text[:900].rsplit(" ", 1)[0] + "…", f'<details class="whole"><summary>Read all of it</summary><pre class="band">{e(text)}</pre></details>'
        return f'<div class="said{" ours" if ours else ""}"><span class="s">{who}</span><div class="msg any{" me" if ours else ""}">{e(text)}</div>{more}</div>'
    for x in items:
        when = f'{day(x["at"], True)}, {x["at"][11:16]} UTC'
        if x["kind"] == "sent":
            out += bubble(True, f'{e(x["who"])}, {when}<br>To {e(x["to"])}', f'{x["subject"]}\n\n{x["body"]}')
        elif x["kind"] == "call-transcript":
            sound = f'<audio controls preload="none" src="/sub/{sub["id"]}/recording/{x["recording"]["id"]}" aria-label="Recording of the call"></audio>' if x["recording"] else ""
            second = f'<details class="whole"><summary>The second transcript, used to check this one</summary><pre class="band">{e(x["second"]["text"])}</pre></details>' if x["second"] else ""
            lines = "".join(bubble(ours, "Tollbane" if ours else name, words) for ours, words in checker.turns(x["text"]) if words.strip())
            out += f'<div class="card pad call"><div class="row g12">{tint("phone")}<div><h3 class="h3">Phone call</h3><span class="s">{when}</span></div></div>{sound}<div class="talk">{lines}</div>{second}</div>'
        elif x["kind"] == "screenshot":
            out += f'<div class="said"><span class="s">Your screenshot, {when}</span>{_shot(sub["id"], x)}</div>'
        else:
            ours = x["kind"] == "sent-copy"
            out += bubble(ours, f'{"You sent" if ours else e(x["source"])}, {when}', x["text"] or "")
        if x.get("reason") and x["kind"] != "sent-copy":
            out += f'<p class="s verdict">{tick(18) if x["verdict"] == "cancelled" and sub["confirmed_by"] == "company" else ""}{e(x["reason"])}</p>'
    done = "".join(_step(r, "Proven" if sub["confirmed_by"] == "company" else "Confirmed by you") for r in steps)
    return (f'<section class="col g16"><h2 class="h3">The whole conversation</h2><div class="talk">{out}</div></section>' if out else "") + (
        f'<details class="whole"><summary>Every step Tollbane took</summary><ul class="lines">{done}</ul><p class="s">Times are in UTC.</p></details>' if done and out else "")


def not_proven(sub, proof, why, checks, token):
    name, i = e(sub["company"]), sub["id"]
    said = f'{quote(proof)}' if proof and proof["text"] else ""
    cross = f'<span style="color:var(--stop);display:flex">{icon("x", 22)}</span>'
    rows = "".join(f'<li class="row g12 p17" style="padding:13px 0">{tick(22) if ok else cross}<span>{e(label)}'
                   f'<span class="sr">: {"yes" if ok else "no"}</span></span></li>' for ok, label in checks)
    title = two(f"{name} replied,", "but never said <em>cancelled.</em>") if said and not checks_yes(checks) else two(f"{name} isn’t", "<em>proven cancelled.</em>")
    return f'''{back()}<div class="col g16 start">{pill("no", "Not proof")}{title}</div>{said}<div class="split"><div>{f'<ul class="lines" aria-label="What Tollbane checked">{rows}</ul>' if rows else ""}<p class="p p17" style="padding-top:12px">{e(why)}</p></div>
<div class="col g12">{press("Ask for written proof", f"/sub/{i}/followup", token, "big full", "mail")}{press("I’ll handle it", f"/sub/{i}/self", token, "white big full")}<p class="p center">You’ll see the email before it’s sent.</p></div></div>
<details class="whole"><summary>Did they write again, or do you have a screenshot?</summary><div class="col" style="gap:26px;padding-top:12px">{paste_box(sub, token)}</div></details>'''


def checks_yes(checks):
    return any(ok for ok, label in checks if label.startswith("Says clearly"))


def proven(sub, proof, watch):
    name, i, company = e(sub["company"]), sub["id"], sub["confirmed_by"] == "company"
    doc = lambda ic, t, s: f'<li class="row g12">{tint(ic)}<span><strong>{t}</strong><br><span class="s">{s}</span></span></li>'
    by = "" if company else '<p class="p p17">You confirmed this one. Tollbane didn’t hear it from the company itself.</p>'
    return f'''{back()}<div class="col g16 start"><div class="wrapf g8">{pill("yes", "Proven" if company else "Confirmed by you")}{pill("yes", "Checked: no new charge") if watch["kind"] == "clean" else ""}</div>{two(f"{name} is", "<em>cancelled.</em>", "l")}{by}</div>{quote(proof) if proof and proof["text"] else ""}
<ul class="wrapf" style="gap:18px 32px">{doc("file", "Receipt", "One page to show anyone")}{doc("mail", "Their reply", "Exactly as it arrived")}{doc("history", "Every step", "From your yes to theirs")}</ul>
<div class="wrapf g12">{link("Download the evidence", f"/sub/{i}/evidence", "big", "download")}{link("Back to overview", "/home", "white big")}</div>
<div class="band p17">{f'<strong>That’s {money(yearly(sub), sub["currency"])} a year.</strong> ' if sub["cents"] else ""}{e(days(watch["text"]).replace("'", "’"))}.</div>'''


def theirs(sub, c, tip, token):
    """A charge that may come from something they cancelled. The bank doesn't say, so only they can."""
    name, i = e(sub["company"]), sub["id"]
    ask = lambda label, word, kind: press(label, f"/sub/{i}/theirs", token, kind, busy="Checking…", charge=c["id"], answer=word)
    return f'''{back()}<section class="card pad gold"><h2 class="h3">Is this charge from {name}?</h2>
<p class="p17"><strong>{money(c["cents"], c["currency"])}</strong> on {day(c["date"], True)}. {"The receipt" if c["source"] == "gmail" else "Your statement"} says “{e(c["company"])}”.</p>
<p class="note">You cancelled {name} on {day(sub["confirmed_at"])}. This might be {name} under another name, and Tollbane can’t tell by itself.{f" {e(tip)}" if tip else ""}</p>
<div class="wrapf g12">{ask(f"Yes, it’s {name}", "yes", "")}{ask("No, something else", "no", "white")}</div></section>'''


def dispute(sub, late, letter, token):
    name, i = e(sub["company"]), sub["id"]
    if not letter:
        return f'''{back()}<div class="col g16 start">{pill("no", "New charge")}{two(f"{name} charged you", f"{money(late['cents'], late['currency'])} <em>again.</em>")}
<p class="p p17">{day(late["date"], True)}, after it was cancelled. Tollbane can write a letter to your bank, with all the proof attached.</p></div>
<div class="wrapf g12">{press("Yes, prepare the letter", f"/sub/{i}/dispute", token, "big", "file", busy="Writing…")}{link("Not now", "/home", "white big")}</div><p class="band p17">Nothing is sent to anyone. You read it first, and you give it to your bank yourself.</p>'''
    return f'''{back()}<div class="col g16 start">{pill("no", "New charge")}{two(f"{name} charged you", f"{money(late['cents'], late['currency'])} <em>again.</em>")}
<p class="p p17">{day(late["date"], True)}, after it confirmed your cancellation. Your letter is ready.</p></div><div class="split"><div class="card letter" style="padding:28px 30px">{e(letter)}</div>
<div class="col g12">{link("Download letter and proof", f"/sub/{i}/evidence", "big full", "download")}{link("Back to overview", "/home", "white big full")}<div class="band p p17">Tollbane never contacts your bank. Send this in your bank’s app or give it to them in a branch.</div></div></div>'''


def kept(sub, watch, token):
    return f'''{back()}<div class="col g16 start">{pill("idle", "Keeping")}{two("You’re keeping", f"<em>{e(sub['company'])}.</em>")}<p class="p p17">{leaks.price(sub)}. Tollbane will still tell you if the price goes up.</p></div>
<div>{press("Cancel it after all", f"/sub/{sub['id']}/cancel", token, busy="Looking up…")}</div>'''


# history and connections -----------------------------------------------------------------------------

def _step(r, yes="Proven", here=True):
    title, more = (steps.title(r), steps.detail(r)) if here else steps.line(r)
    badge = {"cancelled": pill("yes", yes), "needs": pill("no", "Needs you"), "not_proven": pill("no", "Not proof"), "error": pill("no", "Problem"), "blocked": pill("no", "Blocked")}.get(r["result"], "")
    return (f'<li class="event"><time>{r["at"][11:16]}</time><div class="wrapf" style="gap:8px 16px;align-items:center;justify-content:space-between"><span style="flex:1 1 220px;min-width:0"><strong class="p17">{e(title)}</strong>'
            + (f'<br><span class="p any">{e(more[:200])}</span>' if more else "") + f"</span>{badge}</div></li>")


def history(days, intact):
    note = (f'<p role="status" class="note row g12">{icon("lock", 21)}<span><strong>Checked just now.</strong> No entry has been changed or removed.</span></p>' if intact
            else '<p role="alert" class="bad"><strong>The history was altered.</strong> Some entries no longer match.</p>')
    body = "".join(f'<section class="col g12"><h2 class="sm">{label}</h2><ul class="lines">{"".join(_step(r, here=False) for r in rows)}</ul></section>' for label, rows in days)
    return f'''<div class="wrapf" style="gap:20px;align-items:flex-end;justify-content:space-between">{two("Everything it did,", "<em>in order.</em>")}{link("Download", "/export", "white", "download")}</div>{note}{body}
<p class="s center">Times are in UTC. The latest 200 steps are shown. The download has every one, server notes included.</p>'''


def settings(person, last, box, profile, token, gmails, most, google, telegram, owner, weekly=None, alerts=True, backup=None):
    def row(ic, title, badge, text, *buttons):
        return f'<li class="item">{tint(ic)}<div style="flex:1 1 240px;min-width:0"><div class="wrapf" style="gap:6px 12px;align-items:center"><h2 class="h3">{title}</h2>{badge}</div><p class="p any">{text}</p></div><div class="acts">{"".join(buttons)}</div></li>'
    on = pill("yes", "Connected")
    who = f'@{e(person["username"])}' if person["username"] else "Your chat with the bot"
    if gmails:
        mail = "".join(row("mail", e(a), on, "Reads receipts and replies, and writes to a company only after your yes", press("Remove" if len(gmails) > 1 else "Disconnect", "/gmail/remove", token, "text", email=a)) for a in gmails)
        mail += (row("mail", "Another Gmail?", "", f"You can connect up to {most}, if some of your subscriptions use a different address", link("Add", "/google?next=/settings", "white")) if len(gmails) < most
                 else f'<li class="p">You’ve connected {most} Gmails, which is the most. Remove one to add another. What it found stays.</li>')
    elif google:
        mail = row("mail", "Gmail", "", "Finds what you pay for, and sends what you approve", link("Connect", "/google", ""))
    else:
        mail = row("mail", "Gmail", pill("idle", "Not yet"), "Soon: find subscriptions, and send approved requests from your own address", link("Set up", "/setup", "white") if owner else "")
    chat = (row("send", "Telegram", on, f"{who}. Your chat answers only you", link("Change", "/telegram?again=1", "white"), press("Remove", "/telegram/off", token, "text") if person["google_id"] else "") if telegram
            else row("send", "Telegram", pill("idle", "Optional"), "Approve requests and get your proof in a chat", link("Connect", "/telegram", "white")))
    look = ""
    if weekly:
        on_, when = weekly
        look = row("clock", "Weekly scan", pill("yes", "On") if on_ else pill("idle", "Off"), (f"Looks for new subscriptions and price rises. Next one {day(when.isoformat())}" if when else "Looks for new subscriptions and price rises every week")
                   if on_ else "Tollbane only looks when you press Scan Gmail", press("Turn off" if on_ else "Turn on", "/weekly", token, "white", on="no" if on_ else "yes"))
    if telegram or gmails:
        look += (row("clock", "Reminders", pill("yes", "On"), "In your Telegram chat, when a company answers or something waits for you") if telegram else
                 row("clock", "Reminders", pill("yes", "On") if alerts else pill("idle", "Off"), "An email from your Gmail to yourself, when a company answers or something waits for you", press("Turn off" if alerts else "Turn on", "/alerts", token, "white", on="no" if alerts else "yes")))
    more = (look + row("check", "Your details", "", f'{e(profile["name"])}, {e(profile["email"])}' if profile else "The name and email companies know you by", link("Change" if profile else "Add", "/account", "white"))
            + row("file", "Bank statement", "", f"Covers up to {day(last['end'], True)}. The file wasn’t kept" if last else "Catches payments that never sent a receipt", link("Send one", "/add", "white"))
            + (row("lock", "Evidence copies", pill("yes", "On"), "Every receipt is also saved to your Box") if box else "")
            + (row("file", "Backup", pill("no", "Needs a look") if backup[1] else pill("yes", "On"), (f"Last copy {day(backup[0])}, " if backup[0] else "The first copy is on its way, ") + "locked, in your Box. Keep the recovery code somewhere safe",
                   press("Show code", "/recovery", token, "white")) if backup else "")
            + row("history", "History", "", "Everything Tollbane did, in order", link("Open", "/history", "white")))
    setup = f'<p class="s">You own this Tollbane. <a href="/setup">Gmail set-up</a></p>' if owner and google else ""
    return f'''{two("Your", "<em>settings.</em>")}<section class="col g12"><h2 class="sm">Connected</h2><ul class="col g12">{mail}{chat}</ul></section><section class="col g12"><h2 class="sm">Everything else</h2><ul class="col g12">{more}</ul></section>
<div class="wrapf g12">{press("Sign out", "/logout", token, "white")}{press("Sign out everywhere", "/logout", token, "text", all="yes")}</div>{setup}<section class="band col g16 start" style="padding:clamp(24px,3.4vw,38px)">{two("Leaving?", "<em>One button.</em>", "sm", "h2")}
<p class="p p17">No call, no survey, no offers. Your account, history and evidence are erased straight away, so download anything you want to keep first.</p>
<div class="wrapf g12">{link("Erase everything", "/erase", "danger", "trash")}{link("Download my data", "/export", "white", "download")}</div></section>'''


def recovery(code):
    return f'''{back("Settings", "/settings")}<div class="col g16">{two("Your recovery", "<em>code.</em>")}<p class="p p17">If this server is ever lost, this code opens the backups in your Box. Without it nobody can, not even you.</p></div>
<div class="card pad"><p class="any" style="font:500 19px/1.7 ui-monospace,monospace;user-select:all">{e(code)}</p></div>
<p class="note">Write it down or keep it in a password manager. Don’t send it to anyone, and don’t save it in Box.</p>'''


def setup(token, site, saved):
    """Only the owner sees this."""
    to = lambda label, address: f'<a href="https://console.cloud.google.com/{address}" target="_blank" rel="noopener noreferrer">{label}</a>'
    steps = [(to("Make a project", "projectcreate"), "Name it Tollbane and press Create. Check it’s the project selected at the top of the page."),
             (to("Switch on the Gmail API", "apis/library/gmail.googleapis.com"), "Press Enable."),
             (to("Fill in the app’s details", "auth/overview"), "Press Get started. App name: Tollbane. Choose your email, then <strong>External</strong>, then your email again. Agree and press Create."),
             (to("Add yourself as a tester", "auth/audience"), "Under Test users, press Add users, type your Gmail address and save. While you are testing, only people on this list can connect, up to 100."),
             (to("Make the codes", "auth/clients"), f"Press Create client and choose <strong>Web application</strong>. Under <strong>Authorized redirect URIs</strong>, add exactly this, then press Create:<br><code class='any'>{e(site)}/gmail/back</code>"),
             ("Paste the two codes below", "Google shows the secret only once, so copy it before you close that box.")]
    rows = "".join(f'<li class="row g16" style="align-items:flex-start"><span class="tile">{n}</span><div class="fill"><h2 class="h3">{title}</h2><p class="p p17">{text}</p></div></li>' for n, (title, text) in enumerate(steps, 1))
    done = '<p class="note" role="status"><strong>The codes are saved.</strong> People can connect Gmail now. <a href="/google">Connect your Gmail</a>.</p>' if saved else ""
    return f'''{back("Settings", "/settings")}{two("Set up Gmail,", "<em>step by step.</em>")}{done}<ol class="lines">{rows}</ol>
<form class="card pad" method="post" action="/setup" autocomplete="off"><input type="hidden" name="token" value="{token}"><label class="field"><span>Client ID</span><input name="client_id" required maxlength="200" placeholder="….apps.googleusercontent.com"></label>
<label class="field"><span>Client secret</span><input name="secret" type="password" required maxlength="200" autocomplete="off"></label><button class="btn big full">Save the codes</button><p class="s">Only you can open this page. The codes are kept on your own server and never shown again.</p></form>'''


def erase(token, waiting_for):
    warn = f'<p class="note"><strong>{e(waiting_for)} hasn’t confirmed yet.</strong> If you leave now, Tollbane stops watching for the reply.</p>' if waiting_for else ""
    return f'''{back("Settings", "/settings")}<div class="card mid col" style="padding:clamp(28px,5vw,56px);gap:20px">{two("Erase", "<em>everything?</em>", "l")}
<p class="lead" style="font-size:19px;max-width:42ch">This deletes your account, your charges, your evidence and your full history here. It also cancels Tollbane’s permission for your Gmail. It can’t be undone. It doesn’t cancel any subscription.</p>{warn}
<div class="wrapf g12" style="justify-content:center">{press("Yes, erase it all", "/erase", token, "danger big")}{link("Keep my account", "/settings", "white big")}</div></div>'''


def message(first, second, text, button="Go home", href="/"):
    return flow(None, head(first, second, text) + f'<p class="center">{link(button, href, "big")}</p>')


def privacy(practice, gmail):
    google = f"""<h2>Your Gmail</h2><ul><li>{READS}</li>
<li>It looks when you connect, when you ask, and once a week. You can turn the weekly look off in Settings. It searches for words like “receipt”, “subscription” and “trial”. It keeps the company, price and date of your subscriptions, trials and plans, not the emails. It also notes who takes the payment, whether an email mentions a fee, and where the company says to cancel. A link with a private code in it isn’t saved.</li><li>If a company answers a request you approved, that reply is saved as your proof.</li>
<li>To read receipts, their text goes to an AI service: Google Gemini, OkeyMeta or Groq. Before it leaves, Tollbane hides card and account numbers, codes, links, your name and the name part of email addresses. It’s only sent on plans where it isn’t used to train AI. Your History shows which of them read your mail.</li><li>Tollbane keeps your Gmail address, and Google’s permission key in encrypted form. You can connect more than one Gmail. Removing one, or erasing your account, deletes them and tells Google to cancel the permission.</li>
<li>Tollbane’s use and transfer of information received from Google APIs follows the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including the Limited Use requirements. It is never sold or used for ads.</li></ul>""" if gmail else ""
    mode = "<p>Tollbane is in <strong>practice mode</strong>. A made-up company answers, so nothing real is contacted or cancelled.</p>" if practice else ""
    return flow(None, f'''{head("Your data,", "in plain words.")}<div class="card pad prose">{mode}
<h2>What is saved</h2><ul><li>Your name and email from Google, or your Telegram ID, first name and username, so you can sign in.</li><li>The payments you make: date, company and amount. If you send a bank statement, the file itself isn’t kept.</li>
<li>The name and email you give for cancelling, an account number if you add one, what you approve, what companies reply, screenshots you add, and every step taken. Tollbane reads the words in a screenshot on its own server, so the picture isn’t sent to an AI service.</li></ul>
<h2>Where it goes</h2><ul><li>It’s stored on a private server at Fly.io. Each person has a separate database.</li><li>If you connect Telegram, messages go through it. A voice note, or anything you say on the site instead of typing, goes to Deepgram to be turned into text. The recording isn’t kept or used for training.</li>
<li>To look up how to cancel, the company’s name goes to Anthropic’s AI, which searches the web, or to one of the others if it isn’t available. Company replies may go to one of the three services above, for a second check and to spot what the company needs from you.</li>
<li>Company logos are fetched by Tollbane’s own server from Google and the App Store, by company only. Neither learns who you are.</li><li>A PDF that can’t be read the simple way also goes to an AI service, with long card numbers hidden.</li><li>Requests you approve go to the company you chose.</li><li>When a company answers, or something waits for you, you get a message in Telegram. Without Telegram, Tollbane sends an email from your Gmail to yourself. You can turn that off in Settings.</li><li>After every answer, and once a day, a locked copy of everything is saved in Box, so nothing is lost if the server breaks. Box can’t read it.</li></ul><h2>What helps other people</h2><ul><li>Tollbane remembers how a company answered: by email or phone, how long it took, and whether it tried a fee, pause or offer. It never keeps who asked, what they paid or what was written.</li></ul>{google}
<h2>What it never does</h2><ul><li>Ask for a bank login, a card number or a password.</li><li>Sell your data or show ads. This website has no trackers.</li></ul>
<h2>Leaving</h2><p>“Erase everything” in Settings deletes it all straight away, and your locked copy is overwritten. You can download it first.</p></div><p class="center">{link("Back to the website", "/", "white")}</p>''', 720)


# the front page --------------------------------------------------------------------------------------

def landing(signed_in, bot_url, practice, closed, google=False):
    go = "/home" if signed_in else "/login"
    start = "Open Tollbane" if signed_in else "Get started" if google else "Start with Telegram"
    cta = f'<div class="wrapf g12" style="justify-content:center">{link(start, go, "big", dot=not google)}{link("See what counts as proof", "#proof", "white big")}</div>'
    code = lambda text: f'<div class="card row g16 wide" style="padding:16px 26px 16px 18px;text-align:left">{qr(bot_url, 84)}<div><strong>{text}</strong><p class="p">Opens the Tollbane chat in Telegram</p></div></div>'
    fact = lambda ic, t, s, h="h3": f'<div class="fact">{tint(ic, small=True)}<div><{h}>{t}</{h}><p class="s">{s}</p></div></div>'
    phone = lambda inner: f'<div class="phone"><div class="id">{tick(44)}Tollbane</div><div class="chat">{inner}</div></div>'
    msg = lambda t, c="": f'<div class="msg {c}">{t}</div>'
    keys = lambda a, b: f'<div class="keys"><span>{a}</span><span>{b}</span></div>'
    num = lambda n, on, when, title, inner: f'<div class="{"on" if on else ""}"><span class="num">{n}</span><div class="center"><p class="p">{when}</p><h3 class="sm">{title}</h3></div><div class="card{" gold" if on else ""}">{inner}</div></div>'
    push = lambda t: f'<div class="push">{tick(30)}<div><p class="row"><strong>Tollbane</strong><span class="p">now</span></p><p>{t}</p></div></div>'
    faq = lambda q, a, o="": f"<details {o}><summary>{q}</summary><p>{a}</p></details>"
    tries = [("“You’re all set! Thanks for reaching out.”", "“You’re all set! Thanks for reaching out.”", "no", "Not proof", "It never says cancelled.", "There’s nothing here to highlight. Tollbane writes back and asks for a clear answer."),
             ("“We’ve paused your account for 3 months.”", "“We’ve paused your account for 3 months.”", "no", "Not proof", "A pause isn’t a cancellation.", "The charges would start again. Tollbane asks them to cancel instead."),
             ("“We’ll process your request within 5 days.”", "“We’ll process your request within 5 days.”", "idle", "Waiting", "A promise, not a result.", "Tollbane keeps watching and tells you when the real answer comes."),
             ("“Your membership has been cancelled.”", "“Your membership <mark>has been cancelled</mark>.”", "yes", "Proof", "Clear, with nothing left open.", "It came from the company’s own address. Tollbane keeps it for you, with any reference number.")]
    buttons = "".join(f'<button type="button" aria-pressed="{"true" if i == 3 else "false"}" data-try="{i}">{t[0]}</button>' for i, t in enumerate(tries))
    answers = "".join(f'<div class="ans" data-ans="{i}"{"" if i == 3 else " hidden"}><p class="m">{t[1]}</p><div class="col g8 start">{pill(t[2], t[3])}<h3 class="h3" style="font-size:21px">{t[4]}</h3><p class="p p17">{t[5]}</p></div></div>'
                      for i, t in enumerate(tries))
    return f'''<header class="hero"><div class="wrap"><nav class="bar" aria-label="Main"><a class="logo" href="/">{tick(21)}tollbane</a><a class="nl" href="#how">How it works</a><a class="nl" href="#proof">What counts</a><a class="nl" href="#faq">Questions</a>
<a class="go" href="{go}"><i class="dot"></i>{"Open" if signed_in else "Sign in"}</a></nav>
<div class="col mid" style="gap:26px;padding-top:clamp(28px,3.4vw,46px)">{two("Cancel for good.", "<em>Get it in writing.</em>", "xl")}<p class="lead" style="max-width:31ch;font-size:clamp(19px,1.75vw,24px)">Tollbane finds what you forgot you pay for, cancels it when you say yes, and gets the company to confirm.</p>{cta}{code("On a laptop? Scan to chat") if not closed else ""}</div>
<div class="stage"><div class="side"><p class="p center">What companies say</p><div class="card"><h2 class="h3">Their reply</h2><p class="p">“You’re all set!”</p><p class="p">“We’ve paused your account.”</p><p class="p">“We got your request.”</p></div></div>
<div class="cut"><div style="max-width:340px;margin:0 auto">{phone(msg("/scan", "me") + msg("I looked through your Gmail. Some charges need a decision from you.") + msg("<strong>Your old gym</strong><br>Still charging every month. Are you using it?") + keys("Cancel it", "Keep") + msg("Cancel it", "me") + msg("Here’s the email I’ll send. Is it okay?"))}</div></div>
<div class="side"><p class="p center">What Tollbane accepts</p><div class="card"><h2 class="h3">Real proof</h2><p>“Your membership has been <mark>cancelled</mark>.”</p><p>With a reference number</p><p>From their own address</p></div></div></div></div></header>
<main><section class="sec" style="background:radial-gradient(ellipse 52% 74% at 50% 62%,#ffec94 0%,rgba(255,250,225,0) 72%)"><div class="wrap col mid" style="gap:36px"><h2 class="become xl"><s>“All set!”</s><i role="img" aria-label="becomes">{icon("arrow", 26)}</i><em>Cancelled</em></h2>
<p class="lead" style="max-width:42ch">A friendly reply isn’t a cancellation. Tollbane keeps asking until the company says it clearly.</p><div class="chips wrapf g12" style="justify-content:center"><span>{icon("file", 18)}Finds the charges</span><span>{icon("mail", 18)}Writes the email</span><span>{icon("phone", 18)}Makes the call</span><span>{icon("check", 18)}Keeps the proof</span></div></div></section>
<section id="how" class="sec alt"><div class="wrap duo"><div class="words"><span class="chip">How it works</span>{two("You say yes.", "<em>Tollbane does the rest.</em>", "l", "h2")}<ol class="how col g8" style="margin-left:-8px">
<li>{tint("file")}<div><h3 class="h3">Show it your charges</h3><p class="p">{"Connect Gmail and it finds your receipts. Or send a bank statement. No bank login." if google else "Send a bank statement here or in Telegram. No bank login."}</p></div></li><li class="on">{tint("check", True)}<div><h3 class="h3">Approve the exact words</h3><p class="p">You see the whole email or call first. One yes covers that one action, once.</p></div></li>
<li>{tint("mail")}<div><h3 class="h3">Get the proof</h3><p class="p">It checks the reply, asks again if it’s vague, and keeps the evidence for you.</p></div></li></ol></div>
<div class="halo">{phone(msg("I found an email address on the gym’s own website.") + msg("Please cancel my subscription and stop all future charges. Please reply with a clear statement and a reference number.", "ring2") + keys("Approve", "No") + msg("Approve", "me") + msg("Sending in 15 seconds. You can still stop it."))}<div class="card float" style="left:-64px;bottom:-62px"><span class="chip">Approved once</span><p class="s">This yes can’t be used for anything else.</p></div></div></div></section>
<section id="proof" class="sec"><div class="wrap col mid g44"><div class="col mid g24"><span class="chip">What counts as proof</span>{two("Tap a reply.", "<em>See if it counts.</em>", "l", "h2")}</div><div class="try"><div>{buttons}</div><div class="card" aria-live="polite">{answers}</div></div></div></section>
<section class="sec alt"><div class="wrap col mid" style="gap:52px"><div class="col mid g24"><span class="chip">Every step of the way</span>{two("Before, during and", "<em>after you cancel.</em>", "l", "h2")}</div><div class="three">
{num(1, 0, "Before", "See what you pay", fact("file", "Trials that turned paid", "The cheap trial that became a monthly bill.", "h4") + fact("clock", "Price rises", "It went up and nobody told you.", "h4"))}
{num(2, 1, "During", "Cancel with a yes", fact("mail", "Finds how to reach them", "Only from the company’s own website.", "h4") + fact("stop", "Stop at any moment", "Right up until the email leaves.", "h4"))}
{num(3, 0, "After", "Know it’s over", fact("check", "Proof you can keep", "Their words, a reference and every step.", "h4") + fact("alert", "It checks again", "Send your next statement and it looks for them.", "h4"))}</div></div></section>
<section class="sec"><div class="wrap duo"><div class="halo"><div class="phone lock"><div class="chat"><div class="time">After the next billing date<b>8:00</b></div>{push("Your old gym charged you after it confirmed cancelling.")}{push("Your letter to the bank is ready, with the proof attached.")}</div></div>
<div class="card float" style="right:-34px;bottom:58px"><h3 class="sm">Letter ready</h3><p class="s">With the date they confirmed, <mark>in their own words</mark></p></div></div><div class="words"><span class="chip">After the goodbye</span>{two("If they charge you again,", "<em>you’ll be ready.</em>", "l", "h2")}
<p class="lead" style="max-width:40ch">After the next billing date, Tollbane asks for your new statement and checks that the charges really stopped.</p><div class="col" style="gap:22px">{fact("clock", "It remembers the date", "You don’t have to.")}{fact("file", "It writes the dispute letter", "With their own words as evidence.")}{fact("lock", "You stay in charge", "It never contacts your bank. You send it.")}</div></div></div></section>
<section class="trust" aria-label="Promises"><div class="wrap"><div class="row">{tint("check", small=True)}Nothing without your yes</div><div class="row">{tint("lock", small=True)}No bank login</div><div class="row">{tint("file", small=True)}Statements aren’t kept</div><div class="row">{tint("trash", small=True)}Erase everything any time</div></div></section>
<section id="faq" class="sec alt faq"><div class="wrap col g44" style="max-width:860px"><div class="col mid g24"><span class="chip">Questions</span>{two("Good", "<em>questions.</em>", "l", "h2")}</div><div class="col g12">
{faq("Is it cancelling real subscriptions?", "Very soon. For now a made-up company replies, so you can try every step safely.") if practice else ""}
{faq("Can it do anything without asking me?", "No. The approval lock is ordinary code. The AI can’t approve, send or cancel anything, and fees or offers can’t be approved at all.")}
{faq("Do I have to connect my bank?", "No. You send a statement as a CSV or PDF. Tollbane never asks for a bank login.")}
{faq("What does it do in my Gmail?", "It reads receipts to find what you pay for, reads company replies to your requests, and writes to a company only after you approve it. It can’t change or delete anything, and you can disconnect it at any time." if google else "Nothing yet. Soon you can connect Gmail so it can find receipts for you, and send a request from your own address after you approve it.")}
{faq("What if a company only takes calls?", "You call from your own phone, and Tollbane tells you what to say, what to refuse and what to ask for. Then it keeps the result with everything else.")}
{faq("How do I leave Tollbane?", "One button in Settings. No call, no survey, no offers.")}</div></div></section>
<section class="end"><div class="wrap col mid g30">{two("Stop paying for things", "you <em>don’t use.</em>", "xl", "h2")}<p class="lead">{"No password. No bank login. Just connect your Gmail." if google else "No password. No bank login. Just your Telegram."}</p>{cta}</div></section></main>
<footer class="footer"><div class="wrap wrapf" style="gap:8px 28px;align-items:center;justify-content:space-between"><div class="wrapf row g16"><a class="logo" href="/">{tick(21)}tollbane</a><span class="p">Built by Ultraviolet</span></div>
<div class="wrapf" style="gap:0 24px"><a href="/privacy">Privacy</a><a href="https://github.com/Ultraviolet01/Tollbane">GitHub</a><a href="{e(bot_url)}">Telegram</a></div><p class="s" style="flex-basis:100%">The chats and replies on this page are examples.</p></div></footer>'''
