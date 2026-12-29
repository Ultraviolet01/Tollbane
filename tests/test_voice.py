"""Voice notes: they start things, and never approve anything."""
import pytest

from tollbane import spots
from tollbane.services import ServiceError
from tollbane.voice import named, understand


class Ear:
    def __init__(self):
        self.says, self.names, self.heard = "", (), 0

    def hear(self, audio, kind, names):
        assert audio == b"sound" and kind == "audio/ogg"
        self.names, self.heard = names, self.heard + 1
        if self.says is None:
            raise ServiceError("Deepgram answered with error 500")
        return self.says


@pytest.fixture
def ear(ready):
    ready.app.bot.services.listen = Ear()
    ready.screen.uploads["v"] = b"sound"

    def talk(text, **more):
        ready.app.bot.services.listen.says = text
        n = len(ready.screen.sent)
        ready._message(voice={"file_id": "v", "duration": 3, "mime_type": "audio/ogg", **more})
        return "\n".join(m["text"] for m in ready.screen.sent[n:])
    ready.talk = talk
    return ready


def test_what_people_say():
    names = ["Eleven Labs", "Netflix", "Apple", "Apple Music", "Musicly Premium"]
    for text, want in (("Please cancel my Eleven Labs subscription.", ("cancel", ["Eleven Labs"])), ("Stop paying for netflicks", ("cancel", ["Netflix"])), ("cancel ElevenLabs", ("cancel", ["Eleven Labs"])),
                       ("Don't cancel Netflix", ("keep", ["Netflix"])), ("Keep Netflix please", ("keep", ["Netflix"])), ("Cancel Apple Music", ("cancel", ["Apple Music"])),
                       ("Yes, approve it.", ("yes", [])), ("Scan my Gmail", ("scan", [])), ("What am I paying for?", ("list", [])), ("How is the weather?", ("", [])), ("Cancel Spotify", ("cancel", []))):
        assert understand(text, names) == want, text
    assert named("cancel my gym", ["Gymshark"]) == []


def test_a_voice_note_starts_a_cancellation_and_waits_for_the_tap(ear):
    said = ear.talk("Please cancel my Fitgym.")
    assert "I heard: “Please cancel my Fitgym.”" in said and "How does <b>Fitgym</b>" in said
    assert "Fitgym" in ear.app.bot.services.listen.names
    ear.press("Email")
    for words in ("Yes", "Approve it", "Okay, send it"):
        said = ear.talk(words)
        assert "don't take a spoken yes" in said and "Your yes is needed" in said
    assert not ear.store.one("SELECT 1 FROM jobs") and ear.store.one("SELECT status FROM approvals ORDER BY id DESC")["status"] == "pending"


def test_other_things_to_say(ear):
    assert "Keeping <b>Streambox</b>" in ear.talk("Keep Streambox")
    assert "don't have a subscription with that name" in ear.talk("Cancel Spotify") and not ear.store.one("SELECT 1 FROM approvals")
    assert "Fitgym" in ear.talk("What am I paying for?")
    assert "Which one do you mean?" in ear.talk("Cancel Fitgym and Cloudnote")
    assert "Try “cancel my Netflix”" in ear.talk("Hello there")
    assert "couldn't hear" in ear.talk("")
    assert "Please try again" in ear.talk(None)
    assert "<script>" not in ear.talk("<script>")


def test_only_a_name_asks_about_that_one(ear):
    said = ear.talk("Fitgym.")
    assert "Fitgym" in said and "What should I do?" in said and "Streambox" not in said
    assert [x["text"] for x in ear.screen.sent[-1]["buttons"]] == ["✂️ Cancel it", "👍 Keep"]
    ear.press("Keep")
    assert ear.store.one("SELECT status FROM subscriptions WHERE company='Fitgym'")["status"] == "keep"
    assert "Streambox" in ear.talk("Fitgym and Streambox")                    # two names: the whole list


def test_a_company_with_a_trial_is_shown_once(ear):
    today = ear.clock().date()
    spots.add(ear.store, "trial", "Paperkit", today, today, None, "USD")
    said = ear.talk("Paperkit")                                                # nothing chosen yet
    assert said.count("Paperkit") == 2 and "Free trial end" in said            # what it heard, and the one card
    ear.talk("Cancel Paperkit")
    for words in ("Paperkit", "What am I paying for?"):
        said = ear.talk(words).replace("I heard: “Paperkit”", "")
        assert said.count("Paperkit") == 1 and "Free trial end" in said
    assert "Which one do you mean" not in ear.talk("Cancel Paperkit")


def test_limits(ear):
    heard = ear.app.bot.services.listen.heard
    assert "under a minute" in ear.talk("Cancel Fitgym", duration=61)
    ear.app.bot.may_listen = lambda: False
    assert "for today" in ear.talk("Cancel Fitgym")
    ear.app.bot.services.listen, ears = None, ear.app.bot.services.listen
    ear._message(voice={"file_id": "v", "duration": 3})
    assert "can't listen" in ear.last() and ears.heard == heard


def test_a_voice_note_is_never_proof(ear):
    ear.talk("Cancel my Fitgym")
    ear.press("Website")
    ear.talk("Your membership has been cancelled.")
    assert ear.store.sub(1)["status"] == "waiting" and not ear.store.one("SELECT 1 FROM proof")
    assert "cancelled" not in " ".join(r["detail"] for r in ear.store.all("SELECT detail FROM activity WHERE action='voice note heard'"))
