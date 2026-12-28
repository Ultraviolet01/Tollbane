"""The history people read: what Tollbane did for them, not what the server did."""
from test_web import ADA, house, sign_in  # noqa: F401


def fill(app):
    log = app.store.log
    app.bot.take_statement("s.csv", b"Date,Description,Amount\n" + b"".join(f"2026-{m}-03,FITGYM,-40.00\n".encode() for m in (10, 11, 12)))
    sub = app.store.one("SELECT * FROM subscriptions")["id"]
    for _ in range(30):
        log("tollbane started", "live")
        log("backup saved to Box", "error", "Box answered with error 500")
    log("scan crashed", "error", "KeyError")
    log("choice", "cancel", "Fitgym", sub)
    log("contact search", "found", "email: help@fitgym.com, phone: +15555550100, cancel_page: https://fitgym.com/cancel", sub)
    log("approval asked", "pending", "cancel by gmail", sub)
    log("approved", "yes", "cancel by gmail, by user 1234567890", sub)
    log("email sent", "ok", "From a@b.com to help@fitgym.com: Please cancel", sub)
    log("checker decided", "cancelled", "They said <it> is cancelled", sub)
    log("choice", "keep", "Netflix")


def check(text):
    for bad in ("tollbane started", "Tollbane started", "backup saved", "error 500", "crashed", "KeyError", "1234567890", "cancel_page"):
        assert bad not in text
    for good in ("You chose to cancel: Fitgym", "You kept it: Netflix", "Found their email, phone number and cancel page", "You said yes: Fitgym", "Cancel by email from your Gmail", "Sent an email"):
        assert good in text


def test_the_chat_tells_it_in_plain_words(house):  # noqa: F811
    sign_in(house, ADA)
    house.type(ADA, "/history")
    assert "history" in house.telegram.sent[-1]["text"]
    fill(house.app(ADA))
    house.type(ADA, "/history")
    text = house.telegram.sent[-1]["text"]
    check(text)
    assert "<b>Today</b>" in text and "nobody has changed" in text and "&lt;it&gt;" in text and len(text) < 4096
    assert text.index("You chose to cancel") < text.index("Checked the answer")


def test_the_website_tells_the_same_and_the_download_has_it_all(house):  # noqa: F811
    b = sign_in(house, ADA)
    fill(house.app(ADA))
    page = b.get("/history").text
    check(page.split("<h1")[1])
    assert "tollbane started" in b.get("/export").text


def test_a_strangers_post_is_never_called_a_cancel_page(house):  # noqa: F811
    sign_in(house, ADA)
    house.app(ADA).store.log("contact search", "found", "cancel_page: https://station.railway.com/questions/please-cancell-my-s")
    house.type(ADA, "/history")
    assert "Found nothing to trust" in house.telegram.sent[-1]["text"]
