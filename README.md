# Tollbane

[![Tests](https://github.com/Ultraviolet01/Tollbane/actions/workflows/tests.yml/badge.svg)](https://github.com/Ultraviolet01/Tollbane/actions/workflows/tests.yml)

**Other agents tell you it's cancelled. Tollbane proves it.**

An agent on Telegram, with a website, that finds subscriptions wasting your money, asks for your yes, cancels them, and keeps the evidence. It runs on your own Fly.io Sprite.

## See it now

**Live site:** https://tollbane-b7rha.sprites.app. Please read [the note about Google's warning](#googles-warning-when-you-sign-in) before you sign in.

**On your own computer, without any account** (Python 3.12 or newer):

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m tollbane demo

The demo plays a whole practice cancellation in the terminal. It needs no accounts and contacts nobody.

## Google's warning when you sign in

**A note for the judges.** When you connect Gmail on the live site, Google first shows this page:

![Google's page: "Google hasn't verified this app"](docs/google-warning.png)

*(The developer's email address is covered in this picture.)*

**Why it appears.** Tollbane reads receipts and sends the emails you approve, so it asks for access to Gmail. Google wants to review every app that does this, and that includes a security assessment. Tollbane is a few days old and hasn't been through that review. The page means "not reviewed yet". It doesn't mean Google found a problem.

**If you're happy to go on:** press **Advanced**, then **Go to tollbane-b7rha.sprites.app (unsafe)**, and tick both boxes.

**What you allow, and what you don't:**

- Tollbane can read your mail and send mail. It keeps the company, price and date of what you pay for, and the company replies that are your proof.
- It can't change or delete your mail. It never asks Google for that.
- To find what you pay for, the text of your receipts is read by an AI service, on plans where it isn't used to train AI.
- It writes to a company only after you approve the exact email.
- You can disconnect in Settings, or in your [Google account](https://myaccount.google.com/connections). "Erase everything" deletes your data and cancels the permission.

**If you'd rather not connect your Gmail**, that's fine. Run the demo above, which needs no accounts, or read [the test with real email](#tested-with-real-email).

Until the review is done, Google also limits Tollbane to 100 people.

## What it does

1. You connect Gmail and it looks through your Gmail for receipts, free trials, renewals, price rises and plans. It keeps only the company, price and date, and says so when an email doesn't show one. You can add a bank statement (CSV or PDF), which is read in memory and not stored.
2. It finds repeat charges, trials about to charge you, trials that became paid, price rises, double charges, and charges after cancelling.
3. It looks up how to cancel on the company's own website, and shows you where it found it. If it can't find a contact, it asks you. If Apple, Google Play or Amazon takes the payments, it sends you there instead of emailing the wrong company. It warns you when leaving may cost a fee, and shows the company's own cancel link if an email has one.
4. You can add your account or member number once. It goes in the first email, so the company has less reason to write back. You press **Approve** on the exact email or call. One yes allows one action, once.
5. It emails the company. It can also phone it, if you add a number that can call out to Vapi. Without one, it helps you make the call from your own phone: what to say, what to refuse, and a place to keep the result. **Stop** works until the email leaves, and during a call.
6. A separate checker reads the answer. "You're all set!" is **Not proven**. It needs a clear yes from the company's own address, or a call with a clear yes, a reference number, and two transcripts that agree.
7. You get an evidence pack, and the owner's is copied to Box. Later it reminds you to check that billing stopped, and prepares a dispute letter if it didn't.

## How it fits together

![Tollbane's architecture, from a statement and Gmail to a proven cancellation](docs/architecture.png)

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

While your Google app is in testing, only people on its test list can use it, up to 100. Once you publish it, anyone can sign in past [Google's warning](#googles-warning-when-you-sign-in), still up to 100 people. Removing the warning and the limit needs Google's review, and because Tollbane reads mail that includes a yearly security assessment.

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
8. Weekly scans, reminders and replies need the Sprite awake too. It stays up for 15 minutes after each email, and then sleeps when nobody is using it. Have a timer open `https://your-sprite-url/wake` every 5 minutes. [cron-job.org](https://cron-job.org) does this for free. `.github/workflows/wake.yml` is a spare: put your own address in it, but GitHub can run it hours late, and pauses it after 60 days without a change. On Sprites 2 you can use a Sprite automation instead.

To run on your own computer instead: set the same values and use `python -m tollbane`.

## Known limits

- It can't tell that you forgot a subscription. It asks "Are you still using it?"
- It doesn't automate websites or app stores. It guides you and keeps your screenshot, which you can add on the website or in Telegram. It reads the words in it on its own server and tells you what they mean, then asks you. A picture can be edited, so it is always labelled "Confirmed by you".
- It only knows about payments that sent a receipt to Gmail, or that are on a statement you sent.
- To find subscriptions, the text of receipts is sent to an AI: Gemini, OkeyMeta or Groq, whichever is set up and available, with card and account numbers, codes, links and the name part of email addresses hidden. Your own name is hidden too, when Tollbane knows it. Other people's names in an email are not. Tollbane can't delete what a service received: how long it is kept is up to that service. Gemini only gets it if your key is on a paid plan, because Google learns from free ones. Plain code then keeps only a price and company that are really in the email.
- Many companies only accept email from your own address. That is why live mode uses yours.
- Call recording laws differ by place. Tollbane says the call is recorded, but check the rules where you and the company are.
- To look up how to cancel, the company's name is sent to Anthropic, which searches the web, or to one of the others if it is not available.
- A statement you send passes through Telegram. PDFs that need AI are also sent to an AI, with long card numbers hidden.

## Tested with real email

On 28 December 2026 the live site was tested with two real Gmail accounts. One was the customer. The other played the company, "Testgym", which is made up, so no real subscription was touched. Names and addresses are left out here.

| Time (UTC) | What happened |
| --- | --- |
| 09:39:11 | Read a made-up bank statement and found Testgym, up from $19.99 to $24.99 a month |
| 09:40:55 | The customer pressed **Cancel it** |
| 09:41:08 | Searched the web for a contact, found none it could trust, and asked instead of guessing |
| 09:42:33 | Showed the exact email and asked for a yes |
| 09:42:37 | The customer approved it |
| 09:42:52 | Sent the email once, from the customer's own Gmail, after the 15 seconds in which it can be stopped |
| 14:11:32 | Found the company's reply and saved it word for word |
| 14:11:38 | Decided: **not proven**, and the customer needs to answer |
| 15:42:23 | The customer wrote an account number, saw the exact email and approved it |
| 15:42:38 | Sent that answer once, in the same conversation |
| 15:46:28 | Found the company's second reply and marked it **Proven**, with the reference TG48213 |
| 15:46:29 | Made the evidence file and a locked backup in Box |

What it sent:

> Please cancel my Testgym subscription and stop all future charges. […] Please reply with: 1. A clear statement that it has been cancelled 2. A reference number 3. The date it ends. I don't want a pause, a discount or a different plan. If there is a fee, please tell me before doing anything.

What came back first:

> Hello, thanks for writing. Please send us your account number so we can find you.

A reply is not a cancellation, so Tollbane didn't call it one. It told the customer: "They need more details."

What came back after the answer:

> Your membership has been cancelled. Your reference number is TG48213.

Only this one counted: a clear yes, with a reference, from the address the request was sent to.

**What was kept:** both approvals with the exact emails, both replies with a SHA-256 fingerprint, and every step with its time. After the first reply, the history was checked and was unchanged, and the locked backup in Box was opened and held the same records.

**What it found wrong**

- The first reply was noticed late. While the server slept, Tollbane's Gmail pass ran out, and it went on using the old one. It now gets a new pass by itself, and `tests/test_alerts.py` repeats that failure.
- The server was asleep again when the second reply came, and was woken by hand. The GitHub timer that should wake it had not run for hours. Tollbane now stays awake for 15 minutes after each email, and a better timer, which was then checked and woke it every 5 minutes, is described in step 8 of "Run it on a Sprite".

## A real trial it found

This one was not made up. On 28 December 2026 Tollbane scanned a real Gmail and found a free trial of an app called Lucie. It was due to become ₦149,900 a year on 24 December.

| Time (UTC) | What happened |
| --- | --- |
| 28 December, 05:40 | The first scan ended: 201 emails checked. It found the Lucie trial, its price, its end date, and that Apple takes the payment |
| 28 December, 09:36 | The person pressed **Cancel it** |
| 29 December, 09:40 | Sent a reminder: "You chose to cancel Lucie, but it isn't done yet" |
| 29 December, 22:52 | The person took the Apple route. Only Apple can stop this one, so Tollbane sends no email |
| 29 December, 23:00 | They added this screenshot from Apple |
| 29 December, 23:11 | Tollbane read "Your subscription ended on 24 December" in it, the person confirmed it, and the evidence file was made |

![Apple's page for Lucie: "You have cancelled your subscription. Your subscription ended on 24 December."](docs/lucie-apple.jpg)

**What this proves:** Tollbane found a real trial and its real price, knew Apple had to stop it, kept asking until it was settled, and read the proof itself.

**What it doesn't prove:** that Tollbane saved the ₦149,900. The subscription had already ended on 24 December, four days before Tollbane's first scan. It is marked "Confirmed by you", not "Proven", because the proof is a screenshot. Tollbane will ask for a bank statement on 2 January to check that no charge came.

**Fingerprints (SHA-256)**, to show later that nothing was changed:

- Screenshot, as it was added: `5bb97193a929d9c9bb3cb106e78e9c4364f514fb5582f3fbd979bf8c7fc6fa7b`. The picture above is a smaller, cut version of it.
- Evidence file: `5b398c4c041e116ba43fb038b40afdb74c4a856eaa02a9b681a24ddd70232544`

The evidence file itself is private, so it isn't linked here.

## A real warning before a charge

Tollbane tells you two days before a free trial ends, a plan renews or a price goes up, so you can decide before the money goes. This is a real message it sent in Telegram on 1 January 2027:

![A Telegram message from Tollbane: "Anthropic PBC will charge you on 2027-01-03. Cancel before then if you don't want it."](docs/warning.jpg)

It found the renewal date in Anthropic's own email from 3 December. On its first scan, on 27 December, it set the warning by itself, and it sent it at 00:00 UTC on 1 January. Nobody asked it to.

## Other checks we ran

All on 27 and 28 December 2026.

| What | How | Result |
| --- | --- | --- |
| Reading Gmail | Two real accounts | 311 emails checked in the first. 201 in the second, with 11 charges and 6 trials or plans found |
| Reading receipts and replies | 12 made-up emails and 12 made-up company replies | OkeyMeta 12/12 and 12/12, twice. Gemini 12/12 and 11/12. Groq 9/12 and 9/12, where its speed limit caused the 3 missed replies |
| Phone call | A practice call on Vapi, with an AI playing the company. No company was phoned | The company offered a 3-month pause. Tollbane's caller refused it, asked again and got the reference FG48213 |
| Judging that call | The saved recording, turned into text a second time by Deepgram | Two separate transcripts agree on FG48213: **cancelled**. The first try wrongly said "not proven" because of the refused offer, which is now fixed |
| Backup | The locked copy was brought back from Box into an empty folder | It matched the live data |
| Private pages | `/setup`, `/home`, `/sub/1`, `/export` and `/history` opened on the live site without signing in | Every one sent the visitor to the sign-in page |

**Mistakes the checks found, now fixed**

- A stranger's post on a company's own forum was offered as its cancel page. Forums are now ignored, because scammers leave fake support numbers there.
- An AI service could bring up something from an earlier, separate request. Tollbane now gives every request its own random user name, so nothing ties two of them together. Before this, plain code already threw away any company or price that wasn't in the email being read.
- The yearly total left out charges in a second currency.
- A sentence that a mail program cut over two lines, like "has been / cancelled", could be missed.

**Not done yet**

- No real company has been phoned. That needs a paid phone number, so people get the call helper for their own phone.
- No real company has been asked to cancel by email. The live test used a made-up one.

**What a review of the code found, fixed on 31 December 2026**

- A statement that began up to 14 days after the day a payment was due still counted as a check. Now it has to cover that day, by the dates printed in it or by its own first and last lines. Lines that couldn't be read, dates that can be read two ways, and PDFs that an AI had to read are never an all-clear.
- A receipt from another company for the same amount could hide a charge from Apple. Now it is only shown as a hint, and you decide.
- An unexpected answer from a mail or phone service could leave a request "sending" until the next restart. Now it is marked "may have gone out", you are told once, and it is never repeated.
- Anybody could open `/wake` again and again to start work. Now it works at most once a minute.
- Only the lowest version of each library was given. Now `requirements.txt` fixes every version with its fingerprint, and GitHub looks for known security holes every week.

**What it also asked for, and is still open:** Google's own security review, a key kept outside this server, and a test by somebody outside the project.

## The safety promises, and what tries to break them

`tests/test_safety.py` attacks the whole website and every email that leaves for an AI. Each promise below was also checked the other way round: the code that keeps it was broken on purpose, and a test failed.

| Promise | How it is attacked |
| --- | --- |
| Every page needs you to be signed in | Every address the website knows is opened without a session, and with a made-up one |
| Nobody can see or change another person's things | A second person opens every page and presses every button with the first person's numbers. The first person's database is identical afterwards |
| Another website can't press your buttons | Every form is sent without a token, with a wrong one, and with somebody else's |
| Only you can say yes, once | The right request and code with another person's ID, including the server owner's |
| AI can't approve or send | The AI files are read to prove they have no way to reach the lock, the worker or a mailbox. An AI that lies about everything sends nothing and proves nothing |
| Card numbers, codes, links, your name and the name part of email addresses are hidden from every AI | Two AI services that write down all they get. The first one fails, so the second gets it too, and your history names both |
| The server's log never quotes an email | A crash with a card number in its message |
| Long silences are caught up | Nine days asleep: one wake finds the reply, renews the Gmail pass, runs the weekly scan and sends one message, not nine |
| Google's keys can't be read from a file | Every file on the server is searched for them, also after an older database is upgraded. A key put in another person's place doesn't open |
| A stopped timer is noticed | The owner is told once if nothing has woken the server for three hours |
| Signing out ends it | A cookie copied before signing out, and "Sign out everywhere" for a lost phone |
| Erasing leaves nothing | The person's files are searched for their data, and Google was told to cancel the permission |

On the live server, the night of 28 to 29 December 2026 passed with nobody using it. It was woken by its timer, finished the daily backup at 00:15 UTC (Box had answered the first try with an error), and sent a reminder at 05:30.

**What this doesn't prove:** the tests use a pretend Google and pretend companies. Google's permission keys are encrypted, but the key that opens them is on the same server, so this protects copies of the files, not a server that was taken over. Nobody outside the project has audited the code.

## Tests

There are 474 automated tests. They need no accounts and contact nobody. GitHub runs all of them, and the demo, after every change.

    .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q

| Promise | Checked in |
| --- | --- |
| One yes allows one action, once, and Stop works | `test_flow.py`, `test_real.py` |
| "You're all set!" is never proof | `test_checker.py` |
| Contacts come only from the company's own pages | `test_contact.py` |
| A screenshot is seen only by you, and never counts as the company's word | `test_picture.py` |
| Tollbane reads the words in a screenshot itself, then still asks you | `test_sight.py`, `test_picture.py` |
| A charge under another name, like "Apple", is asked about after you cancel, never passed over | `test_after.py` |
| "Checked: no new charge" only when your statement really covers the day it was due, and every line could be read | `test_after.py` |
| An unexpected mistake never leaves a request hanging, and never sends it twice | `test_crash.py` |
| What a company asks for reaches you, and you answer it | `test_asks.py`, `test_number.py` |
| People never see each other's data | `test_safety.py`, `test_web.py`, `test_asks.py` |
| Calls: transcripts, recording, offers and fees refused | `test_phone.py`, `test_talk.py` |
| Backups are locked and bring everything back | `test_box.py` |
| Reminders go only to you, and stop | `test_alerts.py` |

To use newer libraries, change `requirements.in` or `requirements-dev.in`, then run the command at the top of the `.txt` file with the same name.

## License

[MIT](LICENSE). The fonts have [their own license](tollbane/static/FONTS-LICENSE.txt). Company names and logos belong to their owners.
