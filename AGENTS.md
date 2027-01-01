# For AI tools and bots that run, check or change Tollbane

Tollbane finds subscriptions that waste money, cancels them after a person says yes, and keeps the proof. It is a Python program: a website, a Telegram bot and a worker in one process, on one Fly.io Sprite.

## Check everything with one command

    python3 start.py check

- It needs Python 3.12 or newer. It asks nothing, and needs no account and no key.
- It installs into `.venv` in this folder, runs all 474 tests, plays the demo, and opens three public pages of the live site.
- It takes about a minute, prints `OK`, `FAILED` or `NOT CHECKED` for each part, and ends with code 0 or 1.
- The tests and the demo use pretend companies and contact nobody. Settings such as `TELEGRAM_URL` on your computer are ignored.

Only the tests: `python3 start.py test`. Only the demo: `python3 start.py`. One file: `.venv/bin/python -m pytest -q tests/test_safety.py`.

## Where to check each claim

| Claim | Code | Tests |
| --- | --- | --- |
| One yes allows one exact action, once | `tollbane/lock.py` | `test_flow.py`, `test_real.py` |
| AI can't approve or send | `tollbane/lock.py`, `tollbane/ai.py`, `tollbane/ais.py` | `test_safety.py` |
| "You're all set!" is never proof, and AI can only lower a result | `tollbane/checker.py` | `test_checker.py` |
| A contact must be on the company's own website | `tollbane/ai.py` | `test_contact.py` |
| A send that may have gone out is never repeated | `tollbane/worker.py` | `test_crash.py`, `test_flow.py` |
| Changes to the history show | `tollbane/db.py` | `test_flow.py` |
| No all-clear unless the statement covers the day | `tollbane/after.py` | `test_after.py` |
| People never see each other's data | `tollbane/web.py`, `tollbane/house.py` | `test_safety.py`, `test_web.py` |
| Google's keys are encrypted in the database | `tollbane/vault.py` | `test_safety.py` |
| Box: locked backup, restore, proof, memory | `tollbane/backup.py`, `tollbane/memory.py` | `test_box.py` |
| Deepgram: voice notes, second transcript of a call | `tollbane/services.py`, `tollbane/voice.py` | `test_voice.py`, `test_phone.py` |
| Keys stay in the Sprites connectors | `.env.example` asks for addresses, not keys. `tollbane/services.py` and `tollbane/ais.py` send none, and `tollbane/ai.py` sends the word `held-by-connector` | No test. Read the code |

What happened on the live server, with times, is in [docs/tests.md](docs/tests.md). How to run your own is in [the README](README.md#run-your-own-on-a-sprite), and how each part works is in [docs/setup.md](docs/setup.md).

## What is not proven

- No real company has been emailed or phoned. The full test used two real Gmail accounts and a made-up company.
- The Lucie subscription in `docs/tests.md` had ended before Tollbane's first scan, so Tollbane did not save that money.
- The tests use a pretend Google. Google hasn't reviewed the app, and nobody outside the project has audited the code.
- The key that opens the encrypted Google keys is on the same server.

## On the live site

https://tollbane-b7rha.sprites.app is real, and people's accounts are on it.

- You can open `/`, `/login`, `/privacy` and `/health` without signing in. Every other page sends you to the sign-in page.
- Don't connect somebody's Gmail, approve a request or erase an account unless that person asked you to. An approval sends a real email to a real address.

## If you change the code

- Run `python3 start.py check` before and after.
- `lock.py` and `checker.py` decide what may be sent and what counts as proof. No AI answer may widen either.
- Never put a real name, email address, key or subscription in the code, the tests or a message.
- New libraries go in `requirements.in`. The command that makes the locked list is at the top of `requirements.txt`.
