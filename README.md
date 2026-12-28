# Tollbane

**Other agents tell you it's cancelled. Tollbane proves it.**

An agent on Telegram, with a website, that finds subscriptions wasting your money, asks for your yes, cancels them, and keeps the evidence. It runs on your own Fly.io Sprite.

## See it now

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m tollbane demo

The demo plays a whole practice cancellation in the terminal. It needs no accounts and contacts nobody.

## What it does

1. You connect Gmail and it looks through your Gmail for receipts, free trials, renewals, price rises and plans. It keeps only the company, price and date, and says so when an email doesn't show one. You can add a bank statement (CSV or PDF), which is read in memory and not stored.
2. It finds repeat charges, trials about to charge you, trials that became paid, price rises, double charges, and charges after cancelling.
3. It looks up how to cancel on the company's own website, and shows you where it found it. If it can't find a contact, it asks you. If Apple, Google Play or Amazon takes the payments, it sends you there instead of emailing the wrong company. It warns you when leaving may cost a fee, and shows the company's own cancel link if an email has one.
4. You press **Approve** on the exact email or call. One yes allows one action, once.
5. It emails the company. It can also phone it, if you add a number that can call out to Vapi. Without one, it helps you make the call from your own phone: what to say, what to refuse, and a place to keep the result. **Stop** works until the email leaves, and during a call.
6. A separate checker reads the answer. "You're all set!" is **Not proven**. It needs a clear yes from the company's own address, or a call with a clear yes, a reference number, and two transcripts that agree.
7. You get an evidence pack, and the owner's is copied to Box. Later it reminds you to check that billing stopped, and prepares a dispute letter if it didn't.

## The website

It runs in the same program as the bot, so both show the same thing and use the same approval lock.

- **Signing in:** by connecting Gmail, or with Telegram and then Gmail. There are no passwords. For Telegram you tap the number your browser shows.
- **Gmail is needed, Telegram is optional.** Both can be changed in Settings.
- **Box** does three jobs. **Proof:** the owner's receipts and evidence, one folder for each company. **Memory:** how each company behaved (which way worked, how long it took, what tricks it tried), shared between everybody without names, emails or prices. **Backup:** a locked copy of every account, once a day. Box can't read it, and only the owner's recovery code (in Settings) opens it.
- **A new server:** set `BOX_URL`, run `python -m tollbane restore` and type the recovery code.
- **Voice notes:** in Telegram you can say “cancel my Netflix”. Deepgram turns it into words, and plain code matches the company. A voice note can start a request, but never approve one.
- **More than one Gmail:** each person can connect up to 3 (`TOLLBANE_GMAILS`). The same company on two of them stays two subscriptions, and each request leaves from the Gmail that's on that account.
- **The first scan** starts by itself, and then once a week. It also looks right after a cancelled subscription would have charged you. "Scan Gmail" on the website or `/scan` in Telegram looks at once, and the weekly scan can be turned off in Settings.
- **Overview, Approvals and Settings** are in the sidebar. Approvals shows what is waiting for you, approved and rejected.
- **Who can sign in:** only you, until you set `TOLLBANE_SIGNUPS=open`. Then anyone can join, up to 50 people.
- **Guests:** each has a separate database, approvals and history. They get practice mode until you set both `TOLLBANE_MODE` and `TOLLBANE_GUESTS` to `live`, and have a daily limit on AI use.
- **Leaving:** "Erase everything" deletes an account straight away and cancels the Gmail permission.

## Real requests

In live mode the owner of the account sends the email, because companies trust the address on the account and often refuse any other.

1. You approve the exact email and Tollbane sends it from your Gmail. You have 15 seconds to press Stop. You can also open it in your own email app and press send yourself.
2. It looks in your Gmail for the company's answer. Only an answer from the company's own address counts.
3. It keeps listening for 60 days, so "we got your email" is never taken as the final answer.

Tollbane asks Google for two Gmail permissions, `gmail.readonly` and `gmail.send`. It can't change or delete mail. To switch Google on:

1. In [Google Cloud](https://console.cloud.google.com), make a project and enable the **Gmail API**.
2. Set up the consent screen as **External**. Use `/privacy` on your site as the privacy policy.
3. Make an OAuth client of type **Web application**, with the redirect address `https://your-site/gmail/back`.
4. Sign in on your website and paste the two codes on `/setup`, which only the owner can open. Or put them in `.env` with `TOLLBANE_SITE`, and restart.

While the Google app is in testing, only people on its test list can use it, up to 100. Opening it to everyone needs Google's review, and because Tollbane reads mail that includes a yearly security assessment.

Only the owner can also let Tollbane write from its own address or phone. Guests never can.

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
3. Optional connectors: Gemini, Custom API for OkeyMeta (`https://api.okeymeta.com.ng`) and Groq (`https://api.groq.com`), Anthropic, AgentMail, Deepgram, Box, and Custom API for Vapi (`https://api.vapi.ai`).
4. Copy this folder to the Sprite, then:

       cp .env.example .env      # fill in the connector addresses
       bash deploy/setup.sh

5. Make the Sprite's URL public (`fly sprites config update --url-auth public`), then:

       bash deploy/run.sh webhook https://your-sprite-url

   Requests without your webhook secret are refused.
6. Send your bot `/start`. If `TOLLBANE_OWNER_ID` is empty it replies with your ID. Add that to `.env` and restart the service.
7. If you use AgentMail, run `bash deploy/run.sh mailhook https://your-sprite-url`, so a reply wakes the Sprite.
8. Weekly scans, reminders and replies need the Sprite awake too. `.github/workflows/wake.yml` opens `/wake` about once an hour: put your own address in it. GitHub pauses this after 60 days without a change to the repository. On Sprites 2 you can use a Sprite automation instead.

To run on your own computer instead: set the same values and use `python -m tollbane`.

## Known limits

- It can't tell that you forgot a subscription. It asks "Are you still using it?"
- It doesn't automate websites or app stores. It guides you and keeps your screenshot, labelled "Confirmed by you".
- It only knows about payments that sent a receipt to Gmail, or that are on a statement you sent.
- To find subscriptions, the text of receipts is sent to an AI: Gemini, OkeyMeta or Groq, whichever is set up and available. Gemini only gets it if your key is on a paid plan, because Google learns from free ones. Plain code then keeps only a price and company that are really in the email.
- Many companies only accept email from your own address. That is why live mode uses yours.
- Call recording laws differ by place. Tollbane says the call is recorded, but check the rules where you and the company are.
- To look up how to cancel, the company's name is sent to Anthropic, which searches the web, or to one of the others if it is not available.
- A statement you send passes through Telegram. PDFs that need AI are also sent to an AI, with long card numbers hidden.

## Tests

    .venv/bin/pip install pytest reportlab && .venv/bin/python -m pytest -q
