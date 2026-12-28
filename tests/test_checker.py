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


def test_a_reference_that_is_spelled_out():
    from tollbane.checker import find_reference
    for text, want in (("Your reference number is f g 4 8 2 1 3.", "FG48213"), ("Your reference number is F, G, four, eight, two, one, three.", "FG48213"), ("Reference F. G. 4 8 2 1 3. I will email you.", "FG48213"),
                       ("The reference is F G 48213. A copy is on its way.", "FG48213"), ("Your reference number is 4 8 2 1 3", "48213"), ("My reference is a b c", ""), ("Case 1 2", "")):
        assert find_reference(text) == want, text


def test_a_real_rehearsal_call():
    """What two real voice assistants said to each other, and what a second listener heard of the company's side."""
    from tollbane.checker import CANCELLED, NOT_PROVEN, judge_call
    talk = ("AI: Hello. I'm an AI assistant calling for Ada Obi. This call is recorded. I'd like to cancel their subscription, please.\n"
            "User: I can help with that. Before we proceed, I'd like to offer you an alternative. We can pause your membership for 3 months instead. There would be no charges during the pause. Would you like to do that instead?\n"
            "AI: I can't accept that. I'll check with the customer. The account email is Ada at example dot com. Can you please cancel it?\n"
            "User: Okay. Your membership has been canceled. Your reference number is f g 4 8 2 1 3.\n"
            "AI: Thank you. Let me confirm the reference number. F g 4 8 2 1 3. Could you also please say clearly that the subscription is canceled?\nUser: Yes. Goodbye.")
    heard = "I can help with that. We can pause your membership for three months instead. Okay. Your membership has been canceled. Your reference number is FG48213. Yes. Goodbye."
    v = judge_call(talk, heard)
    assert v.status == CANCELLED and v.reference == "FG48213"
    assert judge_call(talk, heard.replace("48213", "48219")).status == NOT_PROVEN and judge_call(talk, None).status == NOT_PROVEN


def test_no_second_look_is_not_proof_and_says_why():
    from tollbane.checker import NOT_PROVEN, judge_email

    class Away:
        def agrees_cancelled(self, text):
            return None
    v = judge_email("Your membership has been cancelled. Your reference is FG48213.", "a@fitgym.com", "help@fitgym.com", Away())
    assert v.status == NOT_PROVEN and "isn't available right now" in v.reason


def test_a_public_mail_address_must_match_whole():
    from tollbane.checker import same_company
    assert same_company("Gym <My.Gym@gmail.com>", "my.gym@gmail.com") and not same_company("Eve <eve@gmail.com>", "my.gym@gmail.com")
    assert same_company("Help <help@mail.fitgym.com>", "support@fitgym.com") and not same_company("Eve <eve@fitgym.com.evil.example>", "support@fitgym.com")


R = " Your reference number is FG48213."


@pytest.mark.parametrize("words, spoken, status", [
    ("I can offer half price for six months. Okay. Your membership has been cancelled." + R, True, "cancelled"),
    ("How about 50% off? Alright, I've cancelled it for you." + R, False, "cancelled"),
    ("It's paused for now. Oh, you want it ended. Your membership has now been cancelled." + R, True, "cancelled"),
    ("I can't cancel that without the member number. Thank you. Your membership has been cancelled." + R, True, "cancelled"),
    ("We can't cancel that without the member number. Your membership has been cancelled." + R, False, "not_proven"),          # in an email nothing comes "later"
    ("Your membership has been cancelled. Actually, I have only paused it." + R, True, "not_proven"),
    ("Your membership has been cancelled. Would you take 50% off to come back?" + R, True, "not_proven"),
    ("Your membership has been cancelled. Sorry, I can't cancel it today after all." + R, True, "not_proven"),
    ("Your membership has been cancelled and ends in January 2027." + R, True, "cancelled"),
    ("There is a cancellation fee of $50. Your membership has been cancelled." + R, True, "not_proven"),
    ("I've switched you to our free plan. Your membership has been cancelled." + R, True, "not_proven"),
    ("I can't cancel that by phone. Your previous membership was cancelled in 2024." + R, True, "not_proven"),
    ("Your membership was cancelled in 2023." + R, True, "not_proven"),
    ("Your old account has been cancelled." + R, True, "not_proven")])
def test_what_comes_last_counts(words, spoken, status):
    from tollbane.checker import judge_call, judge_text
    assert judge_text(words, spoken).status == status, judge_text(words, spoken)
    if spoken:
        assert judge_call("AI: hi\nUser: " + words, words).status == status


def test_a_sentence_cut_over_two_lines_is_one_sentence():
    from tollbane import asks
    from tollbane.checker import _sentences
    ask = "Hello, thanks for writing. Please send us your account number so we can\r\nfind you.\r\n\r\nOn Mon, Dec 28, 2026 at 3:05 PM Ada Obi with a long name <\r\nada@gmail.com> wrote:\r\n\r\n> Please cancel my plan\r\n"
    assert asks.find(ask) == [("details", "Please send us your account number so we can find you.")]
    assert _sentences(ask)[-1].endswith("find you.")
    yes = "Hi Ada, thank you for being with us. We confirm that your membership has been\r\ncancelled. Your reference number is TG48213."
    assert judge_text(yes).status == "cancelled"
    trap = "Hi Ada, thank you for being with us. We confirm your membership is cancelled\r\nonly if you pay the early termination fee of $50."
    assert judge_text(trap).status != "cancelled"
    lines = "Thank you\nYour plan: Gold\nWe wish you well"
    assert _sentences(lines) == lines.split("\n")
    talk = "User: I can see the account here and I am going to look at what I can do for\nAI: Please cancel it."
    assert len(_sentences(talk)) == 2
