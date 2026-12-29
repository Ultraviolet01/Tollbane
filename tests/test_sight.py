"""What the words in a screenshot mean, and the real reader on real pictures."""
import shutil
from pathlib import Path

import pytest

from tollbane import sight

PICTURES = Path(__file__).parent / "pictures"


@pytest.mark.parametrize("text", [
    "Lucie Yearly\nExpires on 24 January 2027\nResubscribe", "Streambox Premium\nCanceled\nYour subscription ends on Jan 14, 2027", "Expired 24 Dec 2026", "Status: Cancelled",
    "Auto-renew: off", "Your cancellation is complete. You can keep\nwatching until January 9, 2027.", "Your membership has been\ncancelled. Reference: FG48213", "Your plan won’t renew"])
def test_it_says_cancelled(text):
    assert sight.meaning(text)["kind"] == "yes"


@pytest.mark.parametrize("text", [
    "Lucie Yearly\nRenews 24 December 2027\nCancel Subscription", "Next payment: 14 January", "Status: Active", "Your free trial ends on Jan 5, then $12.99 a month", "Cancel your plan?\nIf you cancel, your subscription will be\ncancelled at the end of the month.",
    "Your subscription has been paused for 3\nmonths.", "We received your request to cancel.", "A cancellation fee of $50 applies", "Your subscription has not been cancelled", "Are you sure you want to cancel?"])
def test_it_says_something_else(text):
    assert sight.meaning(text)["kind"] == "no"


@pytest.mark.parametrize("text", ["", "You're all set!", "Card ending 4242 expires 12/27", "Netflix\nExpires on 3 January\nSpotify\nRenews 9 January 2027"])
def test_it_is_not_clear(text):
    assert sight.meaning(text)["kind"] == ""


def test_the_name_has_to_be_there():
    assert sight.meaning("Lucie: Your Personal AI\nExpired 24 Dec 2026", "Lucie")["named"] and not sight.meaning("Expired 24 Dec 2026", "Lucie")["named"]


def test_without_the_reader(monkeypatch):
    monkeypatch.setattr(sight.shutil, "which", lambda _: None)
    assert sight.look(b"x", "Fitgym") is None and "look carefully" in sight.told(None, "Fitgym")


@pytest.mark.skipif(not shutil.which("tesseract"), reason="this computer can't read pictures")
def test_real_pictures():
    kinds = {n: sight.look((PICTURES / f"{n}.png").read_bytes(), "Lucie") for n in ("apple_off", "apple_dark", "apple_on")}
    assert {n: k["kind"] for n, k in kinds.items()} == {"apple_off": "yes", "apple_dark": "yes", "apple_on": "no"} and all(k["named"] for k in kinds.values())
    assert sight.look(b"\x89PNG\r\n\x1a\nnot a picture", "Lucie")["kind"] == ""              # and nothing breaks
