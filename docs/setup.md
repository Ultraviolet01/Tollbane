# Running Tollbane, and how each part works

[Back to the README](../README.md)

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
8. Weekly scans, reminders and replies need the Sprite awake too. It stays up for 15 minutes after each email, and then sleeps when nobody is using it. Have a timer open `https://your-sprite-url/wake` every 5 minutes. [cron-job.org](https://cron-job.org) does this for free. `.github/workflows/wake.yml` is a spare: put your own address in it, but GitHub can run it hours late, and pauses it after 60 days without a change. On Sprites 2 you can use a Sprite automation instead.

To run on your own computer instead: set the same values and use `python -m tollbane`.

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

While your Google app is in testing, only people on its test list can use it, up to 100. Once you publish it, anyone can sign in past [Google's warning](../README.md#googles-warning-when-you-sign-in), still up to 100 people. Removing the warning and the limit needs Google's review, and because Tollbane reads mail that includes a yearly security assessment.

Only the owner can also let Tollbane write from its own address or phone. Guests never can.

## The website

It runs in the same program as the bot, so both show the same thing and use the same approval lock.

- **Signing in:** by connecting Gmail, or with Telegram and then Gmail. There are no passwords. For Telegram you tap the number your browser shows.
- **Gmail is needed, Telegram is optional.** Both can be changed in Settings.
- **Box** does three jobs. **Proof:** the owner's receipts and evidence, one folder for each company. **Memory:** how each company behaved (which way worked, how long it took, what tricks it tried), shared between everybody without names, emails or prices. **Backup:** a locked copy of every account, once a day. Box can't read it, and only the owner's recovery code (in Settings) opens it.
- **A new server:** set `BOX_URL`, run `python -m tollbane restore` and type the recovery code.
- **When a company takes days:** Tollbane listens for 60 days. It tells you after 3, 7 and 14 days without an answer and offers a follow-up, and says so when it stops.
- **Voice notes:** in Telegram you can say “cancel my Netflix”. Deepgram turns it into words, and plain code matches the company. A voice note can start a request, but never approve one.
- **More than one Gmail:** each person can connect up to 3 (`TOLLBANE_GMAILS`). The same company on two of them stays two subscriptions, and each request leaves from the Gmail that's on that account.
- **The first scan** starts by itself, and then once a week. It also looks right after a cancelled subscription would have charged you. "Scan Gmail" on the website or `/scan` in Telegram looks at once, and the weekly scan can be turned off in Settings.
- **Overview, Approvals and Settings** are in the sidebar. Approvals shows what is waiting for you, approved and rejected.
- **Who can sign in:** only you, until you set `TOLLBANE_SIGNUPS=open`. Then anyone can join, up to 50 people.
- **Guests:** each has a separate database, approvals and history. They get practice mode until you set both `TOLLBANE_MODE` and `TOLLBANE_GUESTS` to `live`, and have a daily limit on AI use.
- **Reminders:** when a company answers or something waits for you, you get a message in Telegram. Without Telegram, Tollbane emails you from your own Gmail to yourself, which is the only email it sends without a yes. It can be turned off in Settings.
- **Leaving:** "Erase everything" deletes an account straight away and cancels the Gmail permission.

## What it does, step by step

1. You connect Gmail and it looks through your Gmail for receipts, free trials, renewals, price rises and plans. It keeps only the company, price and date, and says so when an email doesn't show one. You can add a bank statement (CSV or PDF), which is read in memory and not stored.
2. It finds repeat charges, trials about to charge you, trials that became paid, price rises, double charges, and charges after cancelling.
3. It looks up how to cancel on the company's own website, and shows you where it found it. If it can't find a contact, it asks you. If Apple, Google Play or Amazon takes the payments, it sends you there instead of emailing the wrong company. It warns you when leaving may cost a fee, and shows the company's own cancel link if an email has one.
4. You can add your account or member number once. It goes in the first email, so the company has less reason to write back. You press **Approve** on the exact email or call. One yes allows one action, once.
5. It emails the company. It can also phone it, if you add a number that can call out to Vapi. Without one, it helps you make the call from your own phone: what to say, what to refuse, and a place to keep the result. **Stop** works until the email leaves, and during a call.
6. A separate checker reads the answer. "You're all set!" is **Not proven**. It needs a clear yes from the company's own address, or a call with a clear yes, a reference number, and two transcripts that agree.
7. You get an evidence pack, and the owner's is copied to Box. Later it reminds you to check that billing stopped, and prepares a dispute letter if it didn't.

## Every known limit

- It can't tell that you forgot a subscription. It asks "Are you still using it?"
- It doesn't automate websites or app stores. It guides you and keeps your screenshot, which you can add on the website or in Telegram. It reads the words in it on its own server and tells you what they mean, then asks you. A picture can be edited, so it is always labelled "Confirmed by you".
- It only knows about payments that sent a receipt to Gmail, or that are on a statement you sent.
- To find subscriptions, the text of receipts is sent to an AI: Gemini, OkeyMeta or Groq, whichever is set up and available, with card and account numbers, codes, links and the name part of email addresses hidden. Your own name is hidden too, when Tollbane knows it. Other people's names in an email are not. Tollbane can't delete what a service received: how long it is kept is up to that service. Gemini only gets it if your key is on a paid plan, because Google learns from free ones. Plain code then keeps only a price and company that are really in the email.
- Many companies only accept email from your own address. That is why live mode uses yours.
- Call recording laws differ by place. Tollbane says the call is recorded, but check the rules where you and the company are.
- To look up how to cancel, the company's name is sent to Anthropic, which searches the web, or to one of the others if it is not available.
- A statement you send passes through Telegram. PDFs that need AI are also sent to an AI, with long card numbers hidden.
