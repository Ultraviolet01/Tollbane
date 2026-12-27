import pytest

from tollbane.checker import CANCELLED, NOT_PROVEN, PENDING, find_reference, judge_call, judge_email, judge_text, same_company


@pytest.mark.parametrize("text", [
    "Your membership has been cancelled and you will not be charged again.",
    "We've cancelled your subscription. Reference: AB-12345",
    "Your subscription is now canceled.",
    "This email confirms your cancellation. Confirmation number 99812.",
    "As you requested, your plan was cancelled today.",
    "Your cancellation is complete.",
    "Your account has been successfully cancelled. Please keep this email for your records.",
    "Hi Ada,\n\nYour membership has been cancelled.\n\nOn Mon, 28 Dec 2026, Ada wrote:\n> Please cancel, I can't cancel online",
])
def test_clear_yes(text):
    assert judge_text(text).status == CANCELLED


@pytest.mark.parametrize("text", [
    "You're all set!",
    "Thanks for reaching out.",
    "Your subscription has not been cancelled.",
    "We were unable to cancel your subscription.",
    "We cannot process your cancellation.",
    "I don't see that your account was cancelled.",
    "Your cancellation failed.",
    "Your subscription has been cancelled once you click the link below.",
    "Your plan is cancelled if you confirm by Friday.",
    "Has your subscription been cancelled?",
    "To confirm that your subscription has been cancelled, reply YES.",
    "Your subscription will be cancelled after you pay the balance.",
    "Your membership has been cancelled. An early termination fee of $99 was added.",
    "Your membership has been paused for three months.",
    "Your plan has been cancelled and you were moved to our Basic plan. We changed your plan to Basic.",
    "Your subscription has been cancelled. Come back and get 3 months free!",
    "Your gym plan has been cancelled. However, we could not cancel your locker contract.",
    "> Your membership has been cancelled",
    "",
])
def test_anything_else_is_not_a_yes(text):
    assert judge_text(text).status != CANCELLED


def test_received_is_pending():
    assert judge_text("We received your request and will get back to you.").status == PENDING


def test_reference_numbers():
    assert find_reference("Reference number: FG-48213.") == "FG-48213"
    assert find_reference("your confirmation number is four eight two one three") == "48213"
    assert find_reference("Please see the reference email below") == ""


def test_email_must_come_from_the_company():
    text = "Your membership has been cancelled."
    assert judge_email(text, "Help <help@mail.fitgym.com>", "support@fitgym.com").status == CANCELLED
    for fake in ("x@fitgym.com.evil.io", "x@evilfitgym.com", "fitgym.com <x@evil.io>", ""):
        assert not same_company(fake, "support@fitgym.com")
        assert judge_email(text, fake, "support@fitgym.com").status == NOT_PROVEN


GOOD = "AI: Please cancel.\nUser: Your membership has been cancelled. The reference is FG48213."


def test_call_needs_yes_reference_and_matching_second_transcript():
    second = "please cancel your membership has been cancelled the reference is FG four eight two one three"
    assert judge_call(GOOD, second).status == CANCELLED
    assert "no reference" in judge_call("User: Your membership has been cancelled.", second).reason
    assert "disagree" in judge_call(GOOD, second.replace("three", "nine")).reason
    assert "clear yes" in judge_call(GOOD, "reference FG48213 thanks").reason
    assert judge_call(GOOD, None).status == NOT_PROVEN


def test_our_own_voice_is_not_evidence():
    ours = "AI: So your membership has been cancelled, reference FG48213.\nUser: Hmm, hold on."
    assert judge_call(ours, "your membership has been cancelled reference FG48213").status == NOT_PROVEN
    assert judge_call("Your membership has been cancelled. Ref FG48213", "x").status == NOT_PROVEN   # nobody labelled


class AI:
    def __init__(self, answer):
        self.answer = answer

    def agrees_cancelled(self, text):
        return self.answer


def test_ai_can_only_lower_a_verdict():
    yes, vague = "Your membership has been cancelled.", "You're all set!"
    assert judge_email(yes, "a@g.com", "b@g.com", AI(False)).status == NOT_PROVEN
    assert judge_email(vague, "a@g.com", "b@g.com", AI(True)).status == NOT_PROVEN
