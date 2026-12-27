# Tollbane

**Other agents tell you it's cancelled. Tollbane proves it.**

An agent on Telegram, with a website, that finds subscriptions wasting your money, asks for your yes, cancels them, and keeps the evidence. It runs on your own Fly.io Sprite.

## See it now

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m tollbane demo

The demo plays a whole practice cancellation in the terminal. It needs no accounts and contacts nobody.

## What it does

1. You send a bank statement (CSV or PDF) in Telegram or on the website. It is read in memory and not stored.
2. It finds repeat charges, trials that became paid, price rises, double charges, and charges after cancelling.
3. It looks up how to cancel on the company's own website, and shows you where it found it. If it can't find a contact, it asks you.
4. You press **Approve** on the exact email or call. One yes allows one action, once.
5. It emails or phones the company. **Stop** works until the email leaves, and during a call.
6. A separate checker reads the answer. "You're all set!" is **Not proven**. It needs a clear yes from the company's own address, or a call with a clear yes, a reference number, and two transcripts that agree.
7. You get an evidence pack, with a copy in Box. Later it reminds you to check that billing stopped, and prepares a dispute letter if it didn't.

## The website

It runs in the same program as the bot, so both show the same thing and use the same approval lock.

- **Signing in:** there are no passwords. You open a link in Telegram and tap the number your browser shows, which also connects your Telegram.
- **Who can sign in:** only you, until you set `TOLLBANE_SIGNUPS=open`. Then anyone with Telegram can join, up to 50 people.
- **Guests:** each has a separate database, approvals and history. They always get practice mode, even if yours is live, and have a daily limit on AI use.
- **Leaving:** "Erase everything" deletes an account straight away.

## Safety rules

- Plain code holds the approval lock. AI cannot approve, send or cancel.
- AI can suggest a contact, but plain code only accepts one that is written on the company's own website, and you see it before you approve.
- AI can only lower a result to "Not proven". It can never raise one.
- Fees, pauses, upgrades and offers cannot be approved at all.
- If a send might have gone out, it asks you. It never repeats it by itself.
- Every step is saved in a history the database refuses to edit, and changes to it are detectable.
- Strangers get no answers. When sign-ups are open, each person only ever sees their own room.
- Practice and live data are kept apart.

## Run it on a Sprite

1. In Telegram, message **@BotFather**, send `/newbot`, and keep the token private.
2. In the Fly.io dashboard, open **Sprites, Connectors** and add **Custom API** connectors for Telegram: `https://api.telegram.org/bot<token>` and, for file downloads, `https://api.telegram.org/file/bot<token>`. Give only this Sprite access.
3. Optional connectors: Anthropic, AgentMail, Deepgram, Box, and Custom API for Vapi (`https://api.vapi.ai`).
4. Copy this folder to the Sprite, then:

       cp .env.example .env      # fill in the connector addresses
       bash deploy/setup.sh

5. Make the Sprite's URL public (`fly sprites config update --url-auth public`), then:

       bash deploy/run.sh webhook https://your-sprite-url

   Requests without your webhook secret are refused.
6. Send your bot `/start`. If `TOLLBANE_OWNER_ID` is empty it replies with your ID. Add that to `.env` and restart the service.
7. Add a Sprites automation that runs `bash deploy/run.sh poke` every hour, so replies and reminders are handled while the Sprite sleeps.

To run on your own computer instead: set the same values and use `python -m tollbane`.

## Known limits

- It can't tell that you forgot a subscription. It asks "Are you still using it?"
- It doesn't automate websites or app stores. It guides you and keeps your screenshot, labelled "Confirmed by you".
- There is no Gmail connection yet, so it only sees new charges when you send a statement.
- Many companies only accept email from your own address. Use "I'll send it from my own email" for those.
- Call recording laws differ by place. Tollbane says the call is recorded, but check the rules where you and the company are.
- To look up how to cancel, the company's name is sent to Anthropic, which searches the web.
- A statement you send passes through Telegram. PDFs that need AI are also sent to Anthropic, with long card numbers hidden.

## Tests

    .venv/bin/pip install pytest reportlab && .venv/bin/python -m pytest -q
