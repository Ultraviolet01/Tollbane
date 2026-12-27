"""What the website looks like. Every value from a person, a statement or a company goes through e()."""
from datetime import date
from html import escape as e

from urllib.parse import quote as percent

import segno

from . import checker, leaks
from .leaks import money, yearly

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
    "trash": '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
}
MONTHS = "January February March April May June July August September October November December".split()


# small parts -----------------------------------------------------------------------------------------

def icon(name, size=20):
    return (f'<svg aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')


def tick(size=20):
    return f'<img src="/static/icon.svg" alt="" width="{size}" height="{size}">'


def two(first, second, size="m", tag="h1"):
    return f'<{tag} class="two {size}"><span>{first}</span><span>{second}</span></{tag}>'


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
    return f'<span class="tile" aria-hidden="true">{e(name[:1].upper())}</span>'


def day(iso, year=False):
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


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
    names = ["Telegram", "Your charges"]
    dots = lambda i: tick() if i < step else '<i class="dot"></i>' if i == step else '<i class="dot off"></i>'
    steps = "".join(f'<li class="{"on" if i <= step else ""}"{" aria-current=step" if i == step else ""}>{dots(i)}{n}</li>'
                    for i, n in enumerate(names)) if step is not None else ""
    return (f'<div class="page flow" style="--w:{width}px"><header class="top"><a class="logo" href="/">{tick(21)}tollbane</a>'
            + (f'<ol class="steps" aria-label="Steps">{steps}</ol>' if steps else "") + f'</header><main>{body}</main></div>')


def app(here, person, practice, body, width=860, notice=""):
    """Everything after signing in."""
    nav = "".join(f'<a href="{u}"{" aria-current=page" if n == here else ""}>{n}</a>' for n, u in
                  (("Home", "/home"), ("History", "/history"), ("Connections", "/connections")))
    foot = '<footer class="foot"><span class="practice"><i class="dot"></i>Practice mode. A made-up company replies, and nothing real is contacted or cancelled.</span></footer>' if practice else ""
    return (f'<div class="page" style="--w:{width}px"><header class="top"><a class="logo" href="/home">{tick(21)}tollbane</a><nav aria-label="App">{nav}</nav>'
            f'<a class="tile who" href="/connections" aria-label="{e(person["name"])}, connections" style="text-decoration:none">{e(person["name"][:1].upper())}</a></header>'
            f'<main>{f'<p class="bad" role="alert">{e(notice)}</p>' if notice else ""}{body}</main>{foot}</div>')


def back(label="Home", href="/home"):
    return f'<a class="back" href="{href}">← {label}</a>'


def head(first, second, text=""):
    return (f'<div class="col mid g16">{two(first, f"<em>{second}</em>")}'
            + (f'<p class="lead" style="font-size:19px;max-width:38ch">{text}</p>' if text else "") + "</div>")


# signing in ------------------------------------------------------------------------------------------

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
    return flow(0, head("Tollbane lives", "in your Telegram.", "Signing in connects it too. There’s no password to make.")
                + f'''<div class="card pad" data-wait="new"><div class="wrapf g24 wide" style="align-items:center">{qr(url)}<div class="fill"><h2 class="h3">On a computer?</h2>
<p class="p p17">Scan this with your phone, then tap <strong>Start</strong> in the chat.</p></div></div>
{link("Open Telegram", url, "big full", dot=True, attrs='target="_blank" rel="noopener"')}
<p role="status" class="row g8 p" style="justify-content:center"><i class="dot"></i>Waiting for you to tap Start</p></div>{note}
<p class="p center">The link works once, for 10 minutes.{" Real cancelling is coming soon. For now, a made-up company replies." if practice else ""}</p>''')


GMAIL = "Lets Tollbane send requests from your own address, only after you approve each one."


# getting started -------------------------------------------------------------------------------------

def add(token, first, gmail):
    body = head("Show it what", "you’re paying for.", "A bank statement is all it needs. No bank login.") + f'''
<div class="split"><section class="card pad gold">{tint("upload", True)}<h2 class="sm">Send a statement</h2>
<p class="p p17">A CSV or PDF from your bank. It’s read once and not kept. Three months or more works best.</p>
<form class="drop" data-upload="/statement" data-token="{token}"><input class="sr" type="file" id="file" accept=".csv,.tsv,.txt,.pdf,text/csv,application/pdf">
<label class="btn big" for="file">{icon("file", 19)}Choose a file</label><span class="s wide">or drop it here</span></form>
<p class="bad" role="alert" hidden data-error></p><p role="status" class="p center" hidden data-status>Reading your statement…</p>
{press("Try it with an example statement", "/sample", token, "white full", busy="Reading…")}</section>
<section class="card pad">{tint("mail")}<div class="row g12"><h2 class="sm">Gmail</h2>{pill("yes", "Connected") if "@" in gmail else "" if gmail else pill("idle", "Not yet")}</div>
<p class="p p17">{GMAIL if gmail else "Soon Tollbane can send requests from your own Gmail, only after you approve each one."}</p>{link("Connect Gmail", "/gmail/connect", "white full") if gmail == "ready" else ""}
<p class="s">Send-only. It can’t read, change or delete your email.</p></section></div>'''
    if first:
        return flow(1, body + '<p class="center"><a href="/home" style="display:inline-block;padding:12px;font-weight:500">Skip for now</a></p>', 960)
    return f'{back()}{body}'


def found(info, subs, currency, others):
    note = "".join(f'<p class="note">{e(n)}</p>' for n in info["notes"])
    read = f'Read {info["rows"]} payments, {day(info["start"])} to {day(info["end"], True)}. The file wasn’t kept.'
    if not subs:
        return flow(1, head("Nothing looks", "wrong.", read) + note + f'<p class="center">{link("Go to home", "/home", "big", "arrow")}</p>')
    total = sum(yearly(s) for s, _ in subs if s["currency"] == currency)
    rows = "".join(f'<li class="row g16" style="{"border-top:0;padding-top:0" if not i else ""}">{tile(s["company"])}<span class="fill"><strong class="p17">{e(s["company"])}</strong><br>'
                   f'<span class="p">{e(why)}</span></span><strong class="p17">{money(s["cents"], s["currency"])}</strong></li>' for i, (s, why) in enumerate(subs))
    more = f'<p class="p center">{others} other repeat charge{"s look" if others != 1 else " looks"} normal.</p>' if others else ""
    n = len(subs)
    return flow(1, f'<div class="col mid g30"><h1 class="xl"><span class="sum">{money(total, currency)}</span></h1><p class="lead" style="font-size:20px;max-width:32ch">a year, on '
                   f'{n} charge{"s" if n != 1 else ""} that need{"" if n != 1 else "s"} a decision from you.</p></div><section class="card pad"><ul class="lines">{rows}</ul>'
                   f'{link("Decide one by one", "/home", "big full", "arrow")}</section>{note}<p class="p center">{read}</p>{more}')


# home ------------------------------------------------------------------------------------------------

def home(data, token):
    if not data["any"]:
        return f'''<div class="card mid col g24" style="padding:clamp(36px,6vw,80px) clamp(22px,4vw,56px);background:radial-gradient(ellipse 70% 90% at 50% 108%,#ffe980 0%,rgba(255,250,225,0) 72%),#fff">
{tick(56)}{two("Nothing to look at", "<em>just yet.</em>", "l")}<p class="lead" style="font-size:19px;max-width:36ch">Show Tollbane what you’re paying for and it will tell you what looks wrong.</p>
{link("Send a statement", "/add", "big", "upload")}</div><p class="p center">You can also send a statement straight to the bot.</p>'''
    decide, n = data["decide"], len(data["decide"])
    top = two(f'{n} charge{"s need" if n != 1 else " needs"} you.', f'<em>{money(data["total"], data["currency"])} a year.</em>', "l") if n else two("All caught up.", "<em>Nothing needs you.</em>", "l")
    saved = f'<p class="lead" style="font-size:19px">Already cancelled: <mark>{money(data["saved"], data["currency"])} a year</mark></p>' if data["saved"] else ""
    cards = "".join(f'''<li class="item sub">{tile(s["company"])}<div style="flex:1 1 220px;min-width:0"><h2 class="h3">{e(s["company"])}</h2><p>{e(why)}</p><p class="s">{e(data["next"](s))}</p></div>
<p class="price"><b>{money(s["cents"], s["currency"])}</b><br> a {leaks.NAMES[s["period_days"]]}</p>
<div class="acts">{press("Cancel it", f"/sub/{s['id']}/cancel", token, busy="Looking up…")}{press("Keep", f"/sub/{s['id']}/keep", token, "white")}</div></li>''' for s, why in decide)
    rest = "".join(f'''<li><a class="row g16" href="/sub/{s["id"]}" style="flex-wrap:wrap;text-decoration:none">{tile(s["company"])}<span style="flex:1 1 180px;min-width:0"><strong class="p17">{e(s["company"])}</strong><br>
<span class="p">{e(line)}</span></span>{pill(kind, label)}</a></li>''' for s, line, kind, label in data["rest"])
    return (f'<div class="col mid g16">{top}{saved}</div><ul class="col g12">{cards}</ul>'
            + (f'<section class="col g16"><h2 class="sm">Under way and done</h2><ul class="lines">{rest}</ul></section>' if rest else "")
            + f'<p class="center">{link("Send another statement", "/add", "white", "upload")}</p>')


# cancelling ------------------------------------------------------------------------------------------

def account(token, profile, next_url, name):
    return f'''<div class="col mid g16">{two("What do they", "<em>know you as?</em>")}<p class="lead" style="font-size:19px;max-width:38ch">Companies need the name and email on your account. It only goes in requests you approve.</p></div>
<form class="card pad" method="post" action="/account"><input type="hidden" name="token" value="{token}"><input type="hidden" name="next" value="{e(next_url)}">
<label class="field"><span>Name</span><input name="name" required maxlength="80" autocomplete="name" value="{e(profile.get("name", name))}"></label>
<label class="field"><span>Email on your accounts</span><input name="email" type="email" required maxlength="200" autocomplete="email" placeholder="you@example.com" value="{e(profile.get("email", ""))}"></label>
<button class="btn big full">Save</button></form>'''


def reach(sub, known, token, practice, searched, routes, connect=False):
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

    def option(ic, route, label, value, small, main):
        if route not in can or not (value or practice):
            return ""
        button = press("Choose", f"/sub/{i}/route", token, "" if main else "white", route=route)
        return (f'<li class="item{" gold" if main else ""}">{tint(ic, main)}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">{label}</h2>'
                f'<p class="any">{e(value or "Practice company")}</p><p class="s">{small}</p></div>{button}</li>')
    page = known.get("cancel_url") or ""
    seen = f'From {e(known["url"].split("//")[-1][:60])}. ' if web and known.get("url") else ""
    offer = (f'<li class="item gold">{tint("mail", True)}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">Send from your Gmail</h2><p>One tap after you approve</p>'
             f'<p class="s">Send-only. It can’t read your email</p></div>{link("Connect", f"/gmail/connect?next=/sub/{i}/reach")}</li>') if connect and known.get("email") else ""
    items = (offer + option("mail", "gmail", "Send from your Gmail", known.get("email"), seen + "Best. Companies trust the email on your account", True)
             + option("mail", "own", "Send it yourself", known.get("email"), "Opens in your email app, already written", not offer and "gmail" not in can)
             + option("mail" if practice else "send", "email", "By email" if practice else "Let Tollbane’s address write", known.get("email"),
                      seen + ("Best for proof" if practice else "Some companies will refuse this"), practice)
             + option("phone", "phone", "By phone", known.get("phone"), "It says it’s an AI and that the call is recorded", False)
             + f'<li class="item">{tint("globe")}<div style="flex:1 1 240px;min-width:0"><h2 class="h3">I’ll do it myself</h2>'
             + (f'<p class="any"><a href="{e(page)}" target="_blank" rel="noopener noreferrer">{e(page.split("//")[-1][:70])}</a></p>' if page.startswith("https://") else "<p>On their website or app</p>")
             + f'<p class="s">Then paste what they say. It’s marked “Confirmed by you”</p></div>{press("Choose", f"/sub/{i}/self", token, "white")}</li>')
    check = f'<strong>Is this your {name}?</strong> Other companies may share the name. ' if web else ""
    return f'''{back()}<div class="col g16">{two(f"Cancel {name}.", "<em>Here’s how to reach them.</em>")}<p class="p p17">{text}</p></div><ul class="col g12">{items}</ul>
<details class="note"{"" if practice or known.get("email") else " open"}><summary style="cursor:pointer">{check}<u>{"Use a different contact" if practice or known.get("email") else "Add their support email"}</u></summary><form class="wrapf g12" style="padding-top:14px" method="post" action="/sub/{i}/contact"><input type="hidden" name="token" value="{token}">
<label class="field" style="flex:1 1 260px"><span class="sr">Email address, or phone number starting with +</span><input name="contact" required maxlength="200" placeholder="Email, or phone starting with +"></label><button class="btn">Use this</button></form></details>'''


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


def approve(sub, a, payload, token, cfg):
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
        covers = "This one email, once, exactly as you see it. No fees, pauses or offers."
    else:
        first, second, act = "Call", f"<em>{name}?</em>", "Approve the call"
        what = f'''<div class="card"><dl class="mailto" style="margin:0"><dt>Call</dt><dd>{e(payload["to"])}</dd></dl><div class="letter" style="padding:24px 26px">It says it’s an AI and that the call is recorded. It gives your name and account email, and asks them to cancel.

It hangs up after {cfg.max_call_seconds // 60} minutes. If nobody answers, it tries up to {cfg.max_call_attempts} times.</div></div>'''
        covers = "This one call, to this number. No fees, pauses or offers."
    return f'''{back("How to reach them", f"/sub/{i}/reach")}{two(first, second)}{warn}<div class="split"><div>{what}</div><div class="col g12">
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
<button class="btn">Check it</button><p class="s">For a screenshot, send it to the bot in Telegram.</p></form>'''


def waiting(sub, known, token, note, inbox=""):
    name, i = e(sub["company"]), sub["id"]
    if sub["route"] == "self":
        page = (known["cancel_url"] if known else "") or ""
        go = link("Open their cancel page", page, "big", "globe", attrs='target="_blank" rel="noopener noreferrer"') if page.startswith("https://") else ""
        return f'''{back()}<div class="col g16 start">{pill("idle", "Waiting for you")}{two(f"Cancel {name}", "<em>your way.</em>")}<p class="p p17">Cancel on their website or app, or in your App Store or Google Play subscriptions. Then show Tollbane what they said.</p>{go}</div>
{paste_box(sub, token)}<div>{press("Let Tollbane do it instead", f"/sub/{i}/cancel", token, "white", busy="Looking up…")}</div>'''
    if inbox:
        note += f" If they reply only to you, forward it to {inbox}."
    return f'''{back()}<div class="col g16 start">{pill("idle", "Waiting")}{two(f"Waiting for {name}.", "<em>Sent isn’t cancelled.</em>")}
<p class="p p17">{e(note)}{" You’ll get a message in Telegram when they answer." if inbox or sub["route"] not in ("own", "gmail") else ""}</p></div>{paste_box(sub, token, "Did they reply to you instead? Paste it here")}
<div>{press("Ask again in writing", f"/sub/{i}/followup", token, "white", "mail")}</div>'''


def _marked(sentence, words):
    """Escapes the sentence and highlights the given words in it."""
    spots = sorted({(at, at + len(w)) for w in words if (at := sentence.lower().find(w.lower())) >= 0})
    out, end = "", 0
    for a, b in spots:
        if a >= end:
            out, end = out + e(sentence[end:a]) + f'<mark{" class=nb" if b - a < 22 else ""}>{e(sentence[a:b])}</mark>', b
    return out + e(sentence[end:])


def quote(proof):
    words = checker.company_side(proof["text"]) if proof["kind"] == "call-transcript" else proof["text"]
    parts = checker.key_words(words, proof["reference"] or "")[:3]
    text = " ".join(_marked(s[:300], m) for s, m in parts) or "No clear words."
    return f'''<div><figure class="card quote"><blockquote>“{text}”</blockquote><figcaption><span class="any">{e(proof["source"])}</span><span>{day(proof["at"], True)}, {proof["at"][11:16]} UTC</span></figcaption></figure>
<details class="whole"><summary>Read all of it</summary><pre class="band">{e(proof["text"])}</pre></details></div>'''


def not_proven(sub, proof, why, checks, token):
    name, i = e(sub["company"]), sub["id"]
    said = f'{quote(proof)}' if proof and proof["text"] else ""
    cross = f'<span style="color:var(--stop);display:flex">{icon("x", 22)}</span>'
    rows = "".join(f'<li class="row g12 p17" style="padding:13px 0">{tick(22) if ok else cross}<span>{e(label)}'
                   f'<span class="sr">: {"yes" if ok else "no"}</span></span></li>' for ok, label in checks)
    title = two(f"{name} replied,", "but never said <em>cancelled.</em>") if said and not checks_yes(checks) else two(f"{name} isn’t", "<em>proven cancelled.</em>")
    return f'''{back()}<div class="col g16 start">{pill("no", "Not proof")}{title}</div>{said}<div class="split"><div>{f'<ul class="lines" aria-label="What Tollbane checked">{rows}</ul>' if rows else ""}<p class="p p17" style="padding-top:12px">{e(why)}</p></div>
<div class="col g12">{press("Ask for written proof", f"/sub/{i}/followup", token, "big full", "mail")}{press("I’ll handle it", f"/sub/{i}/self", token, "white big full")}<p class="p center">You’ll see the email before it’s sent.</p></div></div>'''


def checks_yes(checks):
    return any(ok for ok, label in checks if label.startswith("Says clearly"))


def proven(sub, proof, watch):
    name, i, company = e(sub["company"]), sub["id"], sub["confirmed_by"] == "company"
    doc = lambda ic, t, s: f'<li class="row g12">{tint(ic)}<span><strong>{t}</strong><br><span class="s">{s}</span></span></li>'
    by = "" if company else '<p class="p p17">You confirmed this one. Tollbane didn’t hear it from the company itself.</p>'
    return f'''{back()}<div class="col g16 start">{pill("yes", "Proven" if company else "Confirmed by you")}{two(f"{name} is", "<em>cancelled.</em>", "l")}{by}</div>{quote(proof) if proof and proof["text"] else ""}
<ul class="wrapf" style="gap:18px 32px">{doc("file", "Receipt", "One page to show anyone")}{doc("mail", "Their reply", "Exactly as it arrived")}{doc("history", "Every step", "From your yes to theirs")}</ul>
<div class="wrapf g12">{link("Download the evidence", f"/sub/{i}/evidence", "big", "download")}{link("Back to home", "/home", "white big")}</div>
<div class="band p17"><strong>That’s {money(yearly(sub), sub["currency"])} a year.</strong> {e(watch)}.</div>'''


def dispute(sub, late, letter):
    name, i = e(sub["company"]), sub["id"]
    return f'''{back()}<div class="col g16 start">{pill("no", "New charge")}{two(f"{name} charged you", f"{money(late['cents'], late['currency'])} <em>again.</em>")}
<p class="p p17">{day(late["date"], True)}, after it confirmed your cancellation. Your letter is ready.</p></div><div class="split"><div class="card letter" style="padding:28px 30px">{e(letter)}</div>
<div class="col g12">{link("Download letter and proof", f"/sub/{i}/evidence", "big full", "download")}{link("Back to home", "/home", "white big full")}<div class="band p p17">Tollbane never contacts your bank. Send this in your bank’s app or give it to them in a branch.</div></div></div>'''


def kept(sub, watch, token):
    return f'''{back()}<div class="col g16 start">{pill("idle", "Keeping")}{two("You’re keeping", f"<em>{e(sub['company'])}.</em>")}<p class="p p17">{money(sub["cents"], sub["currency"])} a {leaks.NAMES[sub["period_days"]]}. Tollbane will still tell you if the price goes up.</p></div>
<div>{press("Cancel it after all", f"/sub/{sub['id']}/cancel", token, busy="Looking up…")}</div>'''


# history and connections -----------------------------------------------------------------------------

STEPS = {"statement read": "Read a statement", "leak found": "Found something", "approval asked": "Asked for your yes", "approval used": "Used your yes, once", "your email arrived": "Got the copy of your email", "own starting": "You sent the email yourself",
         "email starting": "Started an email", "email sent": "Sent an email", "phone starting": "Started a call", "call started": "Called them", "call ended": "The call ended",
         "reply received": "Got a reply", "proof saved": "Saved their words", "checker decided": "Checked the answer", "evidence pack made": "Made an evidence file",
         "contact search": "Looked for a contact", "contact saved": "Saved your contact", "account details saved": "Saved your name and email", "stop pressed": "You pressed Stop",
         "signed in on the website": "You signed in here", "tollbane started": "Tollbane started", "owner cancels by hand": "You chose to cancel it yourself", "reminder sent": "Sent a reminder"}


def history(days, intact):
    def row(r):
        title = STEPS.get(r["action"], r["action"].capitalize())
        if r["action"] == "approved":
            title = "You said yes" if r["result"] == "yes" else "You said no"
        elif r["action"] == "choice":
            title = {"cancel": "You chose to cancel", "keep": "You kept it"}.get(r["result"], "You weren’t sure")
        badge = {"cancelled": pill("yes", "Proven"), "not_proven": pill("no", "Not proof"), "error": pill("no", "Problem"), "blocked": pill("no", "Blocked")}.get(r["result"], "")
        return (f'<li class="event"><time>{r["at"][11:16]}</time><div class="wrapf" style="gap:8px 16px;align-items:center;justify-content:space-between"><span style="flex:1 1 220px;min-width:0"><strong class="p17">{e(title)}</strong>'
                + (f'<br><span class="p any">{e(r["detail"].split(" sha256 ")[0][:200])}</span>' if r["detail"] else "") + f"</span>{badge}</div></li>")
    note = (f'<p role="status" class="note row g12">{icon("lock", 21)}<span><strong>Checked just now.</strong> No entry has been changed or removed.</span></p>' if intact
            else '<p role="alert" class="bad"><strong>The history was altered.</strong> Some entries no longer match.</p>')
    body = "".join(f'<section class="col g12"><h2 class="sm">{label}</h2><ul class="lines">{"".join(map(row, rows))}</ul></section>' for label, rows in days)
    return f'''<div class="wrapf" style="gap:20px;align-items:flex-end;justify-content:space-between">{two("Everything it did,", "<em>in order.</em>")}{link("Download", "/export", "white", "download")}</div>{note}{body}
<p class="s center">Times are in UTC. The latest 200 steps are shown, and the download has them all.</p>'''


def connections(person, last, box, profile, token, gmail):
    def row(ic, title, badge, text, button):
        return f'<li class="item">{tint(ic)}<div style="flex:1 1 240px;min-width:0"><div class="wrapf" style="gap:6px 12px;align-items:center"><h2 class="h3">{title}</h2>{badge}</div><p class="p any">{text}</p></div>{button}</li>'
    who = f'@{e(person["username"])}' if person["username"] else e(person["name"])
    rows = (row("send", "Telegram", pill("yes", "Connected"), f"{who}. Your chat answers only you", press("Sign out", "/logout", token, "white"))
            + row("file", "Bank statement", pill("yes", "Read") if last else pill("idle", "None yet"), f"Covers up to {day(last['end'], True)}. The file wasn’t kept" if last else "CSV or PDF, read once and not kept",
                  link("Send one", "/add", "white"))
            + (row("mail", "Gmail", pill("yes", "Connected"), f"{e(gmail)}. Send-only, after your yes", press("Disconnect", "/gmail/disconnect", token, "white")) if "@" in gmail
               else row("mail", "Gmail", "", "Send approved requests from your own address. It can’t read your email", link("Connect", "/gmail/connect", "white")) if gmail
               else row("mail", "Gmail", pill("idle", "Not yet"), "Soon: send approved requests from your own address", ""))
            + (row("lock", "Evidence copies", pill("yes", "On"), "Every receipt is also saved to your Box", "") if box else "")
            + row("check", "Your details", "", f'{e(profile["name"])}, {e(profile["email"])}' if profile else "The name and email companies know you by", link("Change" if profile else "Add", "/account", "white")))
    return f'''{two("What Tollbane", "<em>can reach.</em>")}<ul class="col g12">{rows}</ul><section class="band col g16 start" style="padding:clamp(24px,3.4vw,38px)">{two("Leaving?", "<em>One button.</em>", "sm", "h2")}
<p class="p p17">No call, no survey, no offers. Your account, history and evidence are erased straight away, so download anything you want to keep first.</p>
<div class="wrapf g12">{link("Erase everything", "/erase", "danger", "trash")}{link("Download my data", "/export", "white", "download")}</div></section>'''


def gmail_declined(where):
    return f'''{head("No problem.", "Nothing was connected.", "Tollbane can’t send from your Gmail.")}<div class="card pad"><p class="p p17">You closed Google’s page, waited too long, or left the “send email” box unticked. Tollbane needs that box to send what you approve.</p>
{link("Try Gmail again", "/gmail/connect" + (f"?next={where}" if where else ""), "big full")}{link("Send it myself instead", where or "/home", "white big full")}</div>'''


def erase(token, waiting_for):
    warn = f'<p class="note"><strong>{e(waiting_for)} hasn’t confirmed yet.</strong> If you leave now, Tollbane stops watching for the reply.</p>' if waiting_for else ""
    return f'''{back("Connections", "/connections")}<div class="card mid col" style="padding:clamp(28px,5vw,56px);gap:20px">{two("Erase", "<em>everything?</em>", "l")}
<p class="lead" style="font-size:19px;max-width:42ch">This deletes your account, your charges, your evidence and your full history here. It can’t be undone. It doesn’t cancel anything, and messages stay in your Telegram chat.</p>{warn}
<div class="wrapf g12" style="justify-content:center">{press("Yes, erase it all", "/erase", token, "danger big")}{link("Keep my account", "/connections", "white big")}</div></div>'''


def message(first, second, text, button="Go home", href="/"):
    return flow(None, head(first, second, text) + f'<p class="center">{link(button, href, "big")}</p>')


def privacy(practice, gmail):
    google = """<h2>If you connect Gmail</h2><ul><li>Tollbane asks Google for one Gmail permission: sending. It can’t read, change or delete your email.</li>
<li>It only sends an email you have approved, exactly as you saw it.</li><li>It keeps your Gmail address and Google’s permission key, and nothing else from Google. Disconnecting or erasing deletes both and tells Google to cancel the permission.</li>
<li>Tollbane’s use of information received from Google APIs follows the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including the Limited Use requirements. It is never sold, used for ads or used to train AI.</li></ul>""" if gmail else ""
    mode = "<p>Tollbane is in <strong>practice mode</strong>. A made-up company answers, so nothing real is contacted or cancelled.</p>" if practice else ""
    return flow(None, f'''{head("Your data,", "in plain words.")}<div class="card pad prose">{mode}
<h2>What is saved</h2><ul><li>Your Telegram ID, first name and username, so you can sign in.</li><li>The payments read from your statement: date, company and amount. The file itself isn’t kept.</li>
<li>The name and email you give for cancelling, what you approve, what companies reply, and every step taken.</li></ul>
<h2>Where it goes</h2><ul><li>It’s stored on a private server at Fly.io. Each person has a separate database.</li><li>Messages go through Telegram.</li>
<li>To look up how to cancel, the company’s name goes to Anthropic’s AI, which searches the web. Company replies may go there for a second check.</li>
<li>A PDF that can’t be read the simple way also goes to Anthropic, with long card numbers hidden.</li><li>Requests you approve go to the company you chose.</li></ul>{google}
<h2>What it never does</h2><ul><li>Ask for a bank login, a card number or a password.</li><li>Sell your data or show ads. This website has no trackers.</li></ul>
<h2>Leaving</h2><p>“Erase everything” in Connections deletes it all straight away. You can download it first.</p></div><p class="center">{link("Back to the website", "/", "white")}</p>''', 720)


# the front page --------------------------------------------------------------------------------------

def landing(signed_in, bot_url, practice, closed, gmail=False):
    go = "/home" if signed_in else "/login"
    start = "Open Tollbane" if signed_in else "Start with Telegram"
    cta = f'<div class="wrapf g12" style="justify-content:center">{link(start, go, "big", dot=True)}{link("See what counts as proof", "#proof", "white big")}</div>'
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
             ("“Your membership has been cancelled. Reference FG‑48213.”", "“Your membership <mark>has been cancelled</mark>. Reference <mark>FG‑48213</mark>.”", "yes", "Proof", "Clear, with nothing left open.", "It came from the company’s own address and has a reference number. Tollbane keeps it for you.")]
    buttons = "".join(f'<button type="button" aria-pressed="{"true" if i == 3 else "false"}" data-try="{i}">{t[0]}</button>' for i, t in enumerate(tries))
    answers = "".join(f'<div class="ans" data-ans="{i}"{"" if i == 3 else " hidden"}><p class="m">{t[1]}</p><div class="col g8 start">{pill(t[2], t[3])}<h3 class="h3" style="font-size:21px">{t[4]}</h3><p class="p p17">{t[5]}</p></div></div>'
                      for i, t in enumerate(tries))
    return f'''<header class="hero"><div class="wrap"><nav class="bar" aria-label="Main"><a class="logo" href="/">{tick(21)}tollbane</a><a class="nl" href="#how">How it works</a><a class="nl" href="#proof">What counts</a><a class="nl" href="#faq">Questions</a>
<a class="go" href="{go}"><i class="dot"></i>{"Open" if signed_in else "Sign in"}</a></nav>
<div class="col mid" style="gap:26px;padding-top:clamp(28px,3.4vw,46px)">{two("Cancel for good.", "<em>Get it in writing.</em>", "xl")}<p class="lead" style="max-width:31ch;font-size:clamp(19px,1.75vw,24px)">Tollbane finds what you forgot you pay for, cancels it when you say yes, and gets the company to confirm.</p>{cta}{code("On a laptop? Scan to chat") if not closed else ""}</div>
<div class="stage"><div class="side"><p class="p center">What companies say</p><div class="card"><h2 class="h3">Their reply</h2><p class="p">“You’re all set!”</p><p class="p">“We’ve paused your account.”</p><p class="p">“We got your request.”</p></div></div>
<div class="cut"><div style="max-width:340px;margin:0 auto">{phone(msg("statement.csv", "me") + msg("4 charges need a look. They cost you $1,163.76 a year.") + msg("<strong>Fitgym</strong><br>$40.00 a month. Still using it?") + keys("Cancel it", "Keep") + msg("Cancel it", "me") + msg("Here’s the email I’ll send. Is it okay?"))}</div></div>
<div class="side"><p class="p center">What Tollbane accepts</p><div class="card"><h2 class="h3">Real proof</h2><p>“Your membership has been <mark>cancelled</mark>.”</p><p>Reference <mark>FG‑48213</mark></p><p>From their own address</p></div></div></div></div></header>
<main><section class="sec" style="background:radial-gradient(ellipse 52% 74% at 50% 62%,#ffec94 0%,rgba(255,250,225,0) 72%)"><div class="wrap col mid" style="gap:36px"><h2 class="become xl"><s>“All set!”</s><i role="img" aria-label="becomes">{icon("arrow", 26)}</i><em>Cancelled</em></h2>
<p class="lead" style="max-width:42ch">A friendly reply isn’t a cancellation. Tollbane keeps asking until the company says it clearly.</p><div class="chips wrapf g12" style="justify-content:center"><span>{icon("file", 18)}Finds the charges</span><span>{icon("mail", 18)}Writes the email</span><span>{icon("phone", 18)}Makes the call</span><span>{icon("check", 18)}Keeps the proof</span></div></div></section>
<section id="how" class="sec alt"><div class="wrap duo"><div class="words"><span class="chip">How it works</span>{two("You say yes.", "<em>Tollbane does the rest.</em>", "l", "h2")}<ol class="how col g8" style="margin-left:-8px">
<li>{tint("file")}<div><h3 class="h3">Show it your charges</h3><p class="p">Send a bank statement here or in Telegram. No bank login.</p></div></li><li class="on">{tint("check", True)}<div><h3 class="h3">Approve the exact words</h3><p class="p">You see the whole email or call first. One yes covers that one action, once.</p></div></li>
<li>{tint("mail")}<div><h3 class="h3">Get the proof</h3><p class="p">It checks the reply, asks again if it’s vague, and keeps the evidence for you.</p></div></li></ol></div>
<div class="halo">{phone(msg("I found an email address on Fitgym’s own site: <strong>help@fitgym.example</strong>") + msg("Please cancel my Fitgym subscription and stop all future charges. Please reply with a clear statement and a reference number.", "ring2") + keys("Approve", "No") + msg("Approve", "me") + msg("Sending in 15 seconds. You can still stop it."))}<div class="card float" style="left:-64px;bottom:-62px"><span class="chip">Approved once</span><p class="s">This yes can’t be used for anything else.</p></div></div></div></section>
<section id="proof" class="sec"><div class="wrap col mid g44"><div class="col mid g24"><span class="chip">What counts as proof</span>{two("Tap a reply.", "<em>See if it counts.</em>", "l", "h2")}</div><div class="try"><div>{buttons}</div><div class="card" aria-live="polite">{answers}</div></div></div></section>
<section class="sec alt"><div class="wrap col mid" style="gap:52px"><div class="col mid g24"><span class="chip">Every step of the way</span>{two("Before, during and", "<em>after you cancel.</em>", "l", "h2")}</div><div class="three">
{num(1, 0, "Before", "See what you pay", fact("file", "Trials that turned paid", "The $1 trial that became $29 a month.", "h4") + fact("clock", "Price rises", "It went up and nobody told you.", "h4"))}
{num(2, 1, "During", "Cancel with a yes", fact("mail", "Finds how to reach them", "Only from the company’s own website.", "h4") + fact("stop", "Stop at any moment", "Right up until the email leaves.", "h4"))}
{num(3, 0, "After", "Know it’s over", fact("check", "Proof you can keep", "Their words, a reference and every step.", "h4") + fact("alert", "It checks again", "Send your next statement and it looks for them.", "h4"))}</div></div></section>
<section class="sec"><div class="wrap duo"><div class="halo"><div class="phone lock"><div class="chat"><div class="time">Thursday, 28 January<b>8:00</b></div>{push("Fitgym charged you $40.00 after it confirmed cancelling.")}{push("Your letter to the bank is ready, with the proof attached.")}</div></div>
<div class="card float" style="right:-34px;bottom:58px"><h3 class="sm">Letter ready</h3><p class="s">Fitgym, $40.00<br>Reference <mark>FG‑48213</mark></p></div></div><div class="words"><span class="chip">After the goodbye</span>{two("If they charge you again,", "<em>you’ll be ready.</em>", "l", "h2")}
<p class="lead" style="max-width:40ch">After the next billing date, Tollbane asks for your new statement and checks that the charges really stopped.</p><div class="col" style="gap:22px">{fact("clock", "It remembers the date", "You don’t have to.")}{fact("file", "It writes the dispute letter", "With their own words as evidence.")}{fact("lock", "You stay in charge", "It never contacts your bank. You send it.")}</div></div></div></section>
<section class="trust" aria-label="Promises"><div class="wrap"><div class="row">{tint("check", small=True)}Nothing without your yes</div><div class="row">{tint("lock", small=True)}No bank login</div><div class="row">{tint("file", small=True)}Statements aren’t kept</div><div class="row">{tint("trash", small=True)}Erase everything any time</div></div></section>
<section id="faq" class="sec alt faq"><div class="wrap col g44" style="max-width:860px"><div class="col mid g24"><span class="chip">Questions</span>{two("Good", "<em>questions.</em>", "l", "h2")}</div><div class="col g12">
{faq("Is it cancelling real subscriptions?", "Very soon. For now a made-up company replies, so you can try every step safely.") if practice else ""}
{faq("Can it do anything without asking me?", "No. The approval lock is ordinary code. The AI can’t approve, send or cancel anything, and fees or offers can’t be approved at all.")}
{faq("Do I have to connect my bank?", "No. You send a statement as a CSV or PDF. Tollbane never asks for a bank login.")}
{faq("Can it see my email?", "No. You can connect Gmail so it can send a request from your own address after you approve it. That permission is send-only." if gmail else "No. Soon you can connect Gmail so it can send a request from your own address after you approve it. That will be send-only.")}
{faq("What if a company only takes calls?", "It can call for you. It says it’s an AI and that the call is recorded, then asks for a cancellation and a reference number.")}
{faq("How do I leave Tollbane?", "One button in Connections. No call, no survey, no offers.")}</div></div></section>
<section class="end"><div class="wrap col mid g30">{two("Stop paying for things", "you <em>don’t use.</em>", "xl", "h2")}<p class="lead">No password. No bank login. Just your Telegram.</p>{cta}</div></section></main>
<footer class="footer"><div class="wrap wrapf" style="gap:8px 28px;align-items:center;justify-content:space-between"><div class="wrapf row g16"><a class="logo" href="/">{tick(21)}tollbane</a><span class="p">Built by Ultraviolet</span></div>
<div class="wrapf" style="gap:0 24px"><a href="/privacy">Privacy</a><a href="https://github.com/Ultraviolet01/Tollbane">GitHub</a><a href="{e(bot_url)}">Telegram</a></div><p class="s" style="flex-basis:100%">The companies, people and amounts on this page are examples.</p></div></footer>'''
