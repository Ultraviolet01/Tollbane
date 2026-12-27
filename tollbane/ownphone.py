"""Helps a person make the call themselves, from their own phone, and writes down how it went.

It costs Tollbane nothing and works in any country. Tollbane didn't hear the company, so a yes is "Confirmed by you", never "Proven".
"""
import re

from . import asks, checker

OUTCOMES = {                                              # what they pick: (on the button, what is written down)
    "cancelled": ("They said it’s cancelled", "They said it is cancelled."),
    "later": ("They’ll do it later, or email me", "They said they will do it later or send an email."),
    "wants": ("They want something, or offered something", "They didn't cancel it. They want something, or offered something."),
    "refused": ("They said no", "They said they won't cancel it."),
    "nobody": ("Nobody answered", "Nobody answered.")}

ANSWERS = [                                               # (if they say, you say)
    ("Can we offer you a discount, or a pause?", "No, thank you. Please just cancel it."),
    ("There’s a fee to cancel.", "I haven’t agreed to a fee. Where does my contract say that? Please send it to me by email."),
    ("You can only do that online.", "Please tell me the exact page, and write down that I asked to cancel today."),
    ("Why do you want to leave?", "I don’t need it any more. Please cancel it."),
    ("I need to check it’s you.", "You can give your name, address or date of birth if you called their official number. Never read out a password, a code sent to your phone or your full card number."),
    ("I can’t do that. Someone will call you back.", "Please write down that I asked today, give me a reference number, and tell me who will call and when.")]

BEFORE = ["“Is it cancelled now, or only requested?”", "“What is the reference number?”", "“When does it end, and will I be charged again?”", "“Please confirm it by email.” Then write down the person’s name."]


def opening(company, name, email):
    return f"Hello, my name is {name}. I want to cancel my {company} subscription, please. The email on my account is {email}."


def outcome(kind, words, reference):
    """(what to keep as the record, the verdict, what they want)."""
    kept = "\n".join(x for x in (OUTCOMES[kind][1], words, f"Reference number: {reference}" if reference else "") if x)
    if kind == "cancelled":
        return kept, checker.Verdict(checker.CANCELLED, "You called them, and they told you it is cancelled.", reference), []
    if kind == "later":
        return kept, checker.Verdict(checker.PENDING, "They told you they will do it, but it isn't done yet.", reference), []
    found = {}
    for said in checker._sentences(words):                # "They need my account number" is the same as "We need your account number"
        for want, _ in asks.find(re.sub(r"\b(?:they|he|she)(?: also| still)? (?:needs?|needed|wants?|wanted|asked (?:me )?for|requires?)\b", "we need", said.replace("’", "'"), flags=re.I)):
            found.setdefault(want, said[:400])
    wants = [(k, found[k]) for k in asks.TITLES if k in found and (k != "refused" or kind == "refused")] or [("refused" if kind == "refused" else "question", (words or OUTCOMES[kind][1])[:400])]
    return kept, checker.Verdict(checker.NOT_PROVEN, "You called them, and it isn't cancelled yet.", reference), wants
