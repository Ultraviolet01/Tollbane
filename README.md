# Tollbane

[![Tests](https://github.com/Ultraviolet01/Tollbane/actions/workflows/tests.yml/badge.svg)](https://github.com/Ultraviolet01/Tollbane/actions/workflows/tests.yml)

**You sign up. You forget. It keeps charging.**

In the UK alone, [almost 10 million subscriptions are unwanted](https://www.gov.uk/government/news/consumers-to-save-around-400-million-every-year-from-government-crackdown-on-costly-subscription-traps). The average American has [three they don't use, costing about $350 a year](https://talkerresearch.com/silent-subscriptions-cost-americans-hundreds-each-year/). And when you do cancel, "You're all set!" proves nothing. Next month, they can charge you again.

**Tollbane finds those subscriptions, cancels them with your yes, and keeps the proof.** It works on a website and in Telegram, and runs on one Fly.io Sprite.

*Other agents tell you it's cancelled. Tollbane proves it.*

## See it now

**Watch the demo** (3 minutes, with subtitles):

[![Watch the demo on YouTube: "Cancelled? Prove it."](docs/demo.jpg)](https://www.youtube.com/watch?v=VLoagESHUsU)

**Live site:** https://tollbane-b7rha.sprites.app. Google shows a warning first: [here is why](#googles-warning-when-you-sign-in).

## Run it and check it yourself

You need Python 3.12 or newer, and no account, no key and no settings. First, get the code:

    git clone https://github.com/Ultraviolet01/Tollbane && cd Tollbane

Then run any of these. The first one you run installs what it needs, in this folder only.

| What you want | Command |
| --- | --- |
| **Play the demo**, a whole practice cancellation | `python3 start.py` |
| **Check everything:** all 474 tests, the demo and the live site | `python3 start.py check` |
| Run only the tests | `python3 start.py test` |
| Run one test file, after any of the above | `.venv/bin/python -m pytest -q tests/test_safety.py` |
| Start your own Tollbane | [The steps are below](#run-your-own-on-a-sprite) |

The check takes about a minute and ends like this:

    Tests...
      OK: 474 passed
    Demo...
      OK: a whole practice cancellation, and its history is unchanged
    Live site...
      OK: https://tollbane-b7rha.sprites.app answers

    All good. It took 34 seconds.

The tests and the demo use pretend companies and contact none. Checked on Linux. On Windows, use WSL.

**Using an AI tool to look at this?** [AGENTS.md](AGENTS.md) tells it how to run everything, where to check each claim, and what isn't proven.

## What it does

![Six real screens: it finds the charges, finds how to cancel, asks for your yes, sends the email, reads the reply, and shows the proof](docs/cancelling.png)

1. **Finds what you pay for.** It reads your Gmail for receipts, free trials, renewals and price rises, and a bank statement if you add one. It also spots trials that turned paid and double charges. It keeps only the company, price and date.
2. **Warns you in time.** Two days before a trial ends, a plan renews or a price goes up.
3. **Finds how to cancel.** You press **Cancel it**. It looks for a contact on the company's own website, and asks you if it can't find one it trusts. It never guesses. If leaving may cost a fee, it says so first.
4. **Asks for your yes.** You see the exact email. One yes sends it once, and you have 15 seconds to stop it.
5. **Cancels it.**

   | How the company takes cancellations | What Tollbane does |
   | --- | --- |
   | By email | Sends the request from your own Gmail, because companies trust that address |
   | By phone | Tells you what to say, what to refuse and what to write down. With a paid phone number it can make the call itself |
   | Through Apple, Google Play or Amazon | Takes you to the right page, because only they can stop it |
   | On its own website | Shows you their cancel page if it found one, and you press the button |

6. **Deals with the reply.** If they ask for your account number, it shows you, and sends your answer after another yes. If they go quiet, it tells you after 3, 7 and 14 days and offers a follow-up. It listens for 60 days.
7. **Checks the answer.** Clear words from the company's own address are **Proven**. "You're all set!" is **Not proven**. A screenshot from you is read, then marked "Confirmed by you", because a picture can be edited.
8. **Keeps the proof.** One file with the request, your yes, their reply and every step with its time.
9. **Watches your money afterwards.** It checks your next statement. If they charged you again, even under a name like "Apple", it asks you, and can write the letter to your bank.

Everything works on the website and in Telegram, where you can also start with a voice note, like "cancel my Netflix". A voice note can never approve anything.

This is a real warning it sent, two days before a charge:

![A Telegram message from Tollbane: "Anthropic PBC will charge you on 2027-01-03. Cancel before then if you don't want it."](docs/warning.jpg)

## How it runs on Fly.io

![Tollbane's architecture, from a statement and Gmail to a proven cancellation](docs/architecture.png)

- **One Sprite** holds the website, the bot, the worker and a private database for each person. It sleeps when nobody needs it, and a timer wakes it to check for replies.
- **[8 Sprites connectors](#the-sprites-connectors-it-uses)** link it to Telegram, Box, Deepgram and the AI services, so those keys never sit in the app.
- **Plain code holds the approval lock.** AI reads and suggests. It can't approve, send or cancel, and it can only lower a result to "Not proven", never raise one.
- **The history can't be edited** without it showing, and a send that may have gone out is never repeated.

## The Sprites connectors it uses

Tollbane uses **8 Sprites connectors**, for 7 services. It calls them at `api.sprites.dev`, and the connector adds the key, so no key for these services is in the code or on the Sprite.

| Connector | What it does in Tollbane | Evidence |
| --- | --- | --- |
| **Telegram** (two: messages and files) | Sends warnings, asks for your yes, receives statements, screenshots and voice notes | The [warning above](docs/warning.jpg), sent on 1 January 2027 at 00:00:10 UTC |
| **Box** | Keeps a locked backup of every account, and the owner's proof | [See below](#the-partner-products-it-uses-box-and-deepgram) |
| **Deepgram** | Turns voice notes into words, and writes a call down a second time to check it | [See below](#the-partner-products-it-uses-box-and-deepgram) |
| **Anthropic** | Searches the web for how to cancel | On 28 December at 09:41:08 UTC it found no contact it could trust for Testgym, so Tollbane asked instead of guessing |
| **Gemini** | Reads receipts and replies first | 12 of 12 test receipts and 11 of 12 test replies |
| **OkeyMeta** | Takes over when Gemini can't answer | 12 of 12 receipts and 12 of 12 replies, twice |
| **Groq** | Takes over after that | 9 of 12 and 9 of 12. Its speed limit caused the 3 it missed |

**Checked again on the live Sprite on 1 January 2027, 08:11 UTC.** One real call through each service:

| Connector | What came back | Time |
| --- | --- | --- |
| Telegram | The bot's own name, `Tollbane_bot` | 0.9 s |
| Box | 3 locked backup files, the newest from 00:00:17 UTC that day | |
| Deepgram | The words of a sample recording | 1.1 s |
| Anthropic | "Testgym, $24.99", read from a made-up receipt | 2.0 s |
| Gemini | The same | 0.7 s |
| OkeyMeta | The same | 5.5 s |
| Groq | The same | 0.5 s |

Box sometimes answers with an error. Tollbane tries again by itself, and every day's backup got through. You can see the connector addresses it expects in [`.env.example`](.env.example), and how to add them in [the steps below](#run-your-own-on-a-sprite). Gmail is not a connector: each person signs in with Google.

## The partner products it uses: Box and Deepgram

**Box is Tollbane's safe and its memory.** [`backup.py`](tollbane/backup.py), [`memory.py`](tollbane/memory.py), [`worker.py`](tollbane/worker.py)

| What Box is used for | Evidence |
| --- | --- |
| **Backup.** Once a day, a locked copy of every account goes to Box. Box can't read it, and only the owner's recovery code opens it | Saved on all 6 days from 27 December to 1 January. Box holds 3 locked files, the newest from 1 January, 00:00:17 UTC |
| **Coming back from a lost server.** `python -m tollbane restore` brings everything back from Box | The locked copy was brought back into an empty folder, and matched the live data |
| **Proof.** The owner's receipt and evidence, one folder for each company | Tested in [`test_box.py`](tests/test_box.py). Not used for real yet: the owner's account has no finished cancellation |
| **Memory.** What worked with each company, without names, emails or prices, so the next person is helped faster | Tested in [`test_box.py`](tests/test_box.py). Empty so far, because no real company has been emailed |

**Deepgram gives Tollbane ears, and a second opinion.** [`services.py`](tollbane/services.py), [`voice.py`](tollbane/voice.py), [`checker.py`](tollbane/checker.py)

| What Deepgram is used for | Evidence |
| --- | --- |
| **Voice notes.** You say "cancel my Netflix" in Telegram. Nova-3 turns it into words, and is told the names of your subscriptions so it hears them right | A real voice note was heard on 29 December at 08:47:53 UTC, and Deepgram got the company's name right. Tested in [`test_voice.py`](tests/test_voice.py) |
| **Checking calls.** A call only counts as proof if a second transcript, made by Deepgram from the recording, agrees with the first | In a practice call on 27 December, both transcripts had the same reference, FG48213. The company was played by an AI. Tested in [`test_phone.py`](tests/test_phone.py) |

A voice note can start a request but never approve one, because anybody could say "yes". Deepgram is asked not to learn from your recordings.

Tollbane doesn't use the other two partners, Pinecone and WorkOS.

## Is it real?

On 28 December 2026 it was tested between two real Gmail accounts, with a made-up company:

| Time (UTC) | What happened |
| --- | --- |
| 09:42 | Request sent, after a yes |
| 14:11 | "Please send us your account number." **Not proven** |
| 15:42 | Answer sent, after a second yes |
| 15:46 | "Your membership has been cancelled." **Proven**, reference TG48213 |

There are also 474 automated tests. [Run them yourself](#run-it-and-check-it-yourself) with one command, `python3 start.py check`. GitHub runs them after every change. Everything that was tested, what went wrong and what isn't proven yet is in **[docs/tests.md](docs/tests.md)**.

## Google's warning when you sign in

**A note for the judges.** When you connect Gmail on the live site, Google first shows this page:

![Google's page: "Google hasn't verified this app"](docs/google-warning.png)

*(The developer's email address is covered in this picture.)*

**Why it appears.** Tollbane reads receipts and sends the emails you approve, so it asks for access to Gmail. Google wants to review every app that does this, and that includes a security assessment. Tollbane is a few days old and hasn't been through that review. The page means "not reviewed yet". It doesn't mean Google found a problem.

**If you're happy to go on:** press **Advanced**, then **Go to tollbane-b7rha.sprites.app (unsafe)**, and tick both boxes.

<details>
<summary><b>What you allow, and what you don't</b></summary>


- Tollbane can read your mail and send mail. It keeps the company, price and date of what you pay for, and the company replies that are your proof.
- It can't change or delete your mail. It never asks Google for that.
- To find what you pay for, the text of your receipts is read by an AI service, on plans where it isn't used to train AI.
- It writes to a company only after you approve the exact email.
- You can disconnect in Settings, or in your [Google account](https://myaccount.google.com/connections). "Erase everything" deletes your data and cancels the permission.

**If you'd rather not connect your Gmail**, that's fine. Run the demo above, which needs no accounts, or read [the test with real email](docs/tests.md#tested-with-real-email).

Until the review is done, Google also limits Tollbane to 100 people.

</details>

## Run your own on a Sprite

You need a Fly.io account and Telegram. To start, only the two Telegram connectors are needed. Everything else can be added later.

1. In Telegram, message **@BotFather**, send `/newbot`, and keep the token private.
2. In the Fly.io dashboard, open **Sprites, Connectors** and add **Custom API** connectors for Telegram: `https://api.telegram.org/bot<token>` and, for file downloads, `https://api.telegram.org/file/bot<token>`. Give only this Sprite access.
3. Optional connectors: Gemini, Custom API for OkeyMeta (`https://api.okeymeta.com.ng`) and Groq (`https://api.groq.com`), Anthropic, AgentMail, Deepgram, Box, and Custom API for Vapi (`https://api.vapi.ai`).
4. Open a terminal on the Sprite, then:

       git clone https://github.com/Ultraviolet01/Tollbane && cd Tollbane
       cp .env.example .env      # fill in the connector addresses and a webhook secret
       bash deploy/setup.sh

5. Make the Sprite's URL public (`fly sprites config update --url-auth public`), then:

       bash deploy/run.sh webhook https://your-sprite-url

   Requests without your webhook secret are refused.
6. Send your bot `/start`. If `TOLLBANE_OWNER_ID` is empty it replies with your ID. Add that to `.env` and restart the service.
7. If you use AgentMail, run `bash deploy/run.sh mailhook https://your-sprite-url`, so a reply wakes the Sprite.
8. Weekly scans, reminders and replies need the Sprite awake too. It stays up for 15 minutes after each email, and then sleeps when nobody is using it. Have a timer open `https://your-sprite-url/wake` every 5 minutes. [cron-job.org](https://cron-job.org) does this for free. `.github/workflows/wake.yml` is a spare: put your own address in it, but GitHub can run it hours late, and pauses it after 60 days without a change. On Sprites 2 you can use a Sprite automation instead.

It starts in practice mode, so no real company is contacted until you set `TOLLBANE_MODE=live`.

**On your own computer instead:** fill in `.env` the same way, run `python3 start.py` once so everything is installed, then `bash deploy/run.sh poll`.

### Connect Gmail

Tollbane asks Google for two Gmail permissions, `gmail.readonly` and `gmail.send`. It can't change or delete mail. To switch Google on:

1. In [Google Cloud](https://console.cloud.google.com), make a project and enable the **Gmail API**.
2. Set up the consent screen as **External**. Use `/privacy` on your site as the privacy policy.
3. Make an OAuth client of type **Web application**, with the redirect address `https://your-site/gmail/back`.
4. Sign in on your website and paste the two codes on `/setup`, which only the owner can open. Or put them in `.env` with `TOLLBANE_SITE`, and restart.

## Known limits

- No real company has been phoned or emailed yet. The full test used a made-up one.
- It only sees payments that sent a receipt to Gmail or are on a statement you add.
- It doesn't press buttons on websites or in app stores. It guides you there.
- The text of your receipts is read by an AI service, with card numbers, codes, links and your own name hidden first.

[All of them](docs/setup.md#every-known-limit)

## More

- **[How each part works](docs/setup.md)**
- **[What was tested](docs/tests.md)**, and the safety promises

[MIT license](LICENSE). The fonts have [their own license](tollbane/static/FONTS-LICENSE.txt). Company names and logos belong to their owners.
