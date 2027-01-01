# Tollbane

[![Tests](https://github.com/Ultraviolet01/Tollbane/actions/workflows/tests.yml/badge.svg)](https://github.com/Ultraviolet01/Tollbane/actions/workflows/tests.yml)

**You sign up. You forget. It keeps charging.**

In the UK alone, [almost 10 million subscriptions are unwanted](https://www.gov.uk/government/news/consumers-to-save-around-400-million-every-year-from-government-crackdown-on-costly-subscription-traps). The average American has [three they don't use, costing about $350 a year](https://talkerresearch.com/silent-subscriptions-cost-americans-hundreds-each-year/). And when you do cancel, "You're all set!" proves nothing. Next month, they can charge you again.

**Tollbane finds those subscriptions, cancels them with your yes, and keeps the proof.** It works on a website and in Telegram, and runs on one Fly.io Sprite.

*Other agents tell you it's cancelled. Tollbane proves it.*

## See it now

**Live site:** https://tollbane-b7rha.sprites.app. Google shows a warning first: [here is why](#googles-warning-when-you-sign-in).

**On your own computer, without any account** (Python 3.12 or newer):

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m tollbane demo

This plays a whole practice cancellation in the terminal and contacts nobody.

## What it does

1. **Finds.** It reads your Gmail for receipts, free trials and price rises, and a bank statement if you add one. It keeps only the company, price and date.
2. **Warns.** It tells you two days before a trial ends, a plan renews or a price goes up.
3. **Asks.** You see the exact email. One yes sends it once, and you have 15 seconds to stop it.
4. **Checks the answer.** Only clear words from the company's own address are **Proven**. Anything vague is **Not proven**, and it keeps watching for 60 days.
5. **Keeps watching your money.** After the next billing date it checks your new statement. If they charged you again, it writes the letter to your bank.

This is a real message it sent, two days before the charge:

![A Telegram message from Tollbane: "Anthropic PBC will charge you on 2027-01-03. Cancel before then if you don't want it."](docs/warning.jpg)

If Apple, Google Play or Amazon takes the payment, only they can stop it. Tollbane takes you there, reads your screenshot, and marks it "Confirmed by you", because a picture can be edited.

## How it runs on Fly.io

![Tollbane's architecture, from a statement and Gmail to a proven cancellation](docs/architecture.png)

- **One Sprite** holds the website, the bot, the worker and a private database for each person. It sleeps when nobody needs it, and a timer wakes it to check for replies.
- **Sprites connectors** link it to Telegram, Box, Deepgram and the AI services, so those keys never sit in the app.
- **Plain code holds the approval lock.** AI reads and suggests. It can't approve, send or cancel, and it can only lower a result to "Not proven", never raise one.
- **The history can't be edited** without it showing, and a send that may have gone out is never repeated.

## Is it real?

On 28 December 2026 it was tested between two real Gmail accounts, with a made-up company:

| Time (UTC) | What happened |
| --- | --- |
| 09:42 | Request sent, after a yes |
| 14:11 | "Please send us your account number." **Not proven** |
| 15:42 | Answer sent, after a second yes |
| 15:46 | "Your membership has been cancelled." **Proven**, reference TG48213 |

There are also 474 automated tests, which GitHub runs after every change. Everything that was tested, what went wrong and what isn't proven yet is in **[docs/tests.md](docs/tests.md)**.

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

## Known limits

- No real company has been phoned or emailed yet. The full test used a made-up one.
- It only sees payments that sent a receipt to Gmail or are on a statement you add.
- It doesn't press buttons on websites or in app stores. It guides you there.
- The text of your receipts is read by an AI service, with card numbers, codes, links and your own name hidden first.

[All of them](docs/setup.md#every-known-limit)

## More

- **[Run your own](docs/setup.md)**, and how each part works
- **[What was tested](docs/tests.md)**, and the safety promises

[MIT license](LICENSE). The fonts have [their own license](tollbane/static/FONTS-LICENSE.txt). Company names and logos belong to their owners.
