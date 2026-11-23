"""Live logs 2026-11-19 (SES-2c52b930, English voice on Vosk small):

- turn 9 spoke the model's own note, "The caller wants a human agent. Escalating now.", as the reply: it narrates
  the caller in the third person and announces a hand-off nobody recorded;
- "talk with your human asian" and "i need some ryu asian to have me" are how the recognizer heard a request for a
  human agent / representative; the second was not routed to a human follow-up;
- "i went to know" and "i won more information" are "i want ..." as heard.
"""

from __future__ import annotations

import pytest

from voxcare.session.compose import check_small_talk
from voxcare.session.intents import HUMAN
from voxcare.session.tools import normalize_spoken_terms


@pytest.mark.parametrize(
    "reply",
    [
        "The caller wants a human agent. Escalating now.",
        "The customer is asking about the LG TV.",
        "Escalating this to our team.",
        "Connecting you with a representative.",
    ],
)
def test_model_notes_are_not_spoken_as_small_talk(reply):
    assert check_small_talk(reply) == "narrates the call instead of answering"


@pytest.mark.parametrize(
    "reply",
    ["Hello! How can I help you today?", "Sure, what would you like to know about our TVs?"],
)
def test_ordinary_small_talk_still_passes(reply):
    assert check_small_talk(reply) is None


@pytest.mark.parametrize(
    ("heard", "fixed"),
    [
        ("i want to talk with your human asian", "i want to talk with your human agent"),
        (
            "yes i need some ryu asian to have me with this problem",
            "yes i need some representative to have me with this problem",
        ),
        (
            "no i went to know some information about the new television",
            "no i want to know some information about the new television",
        ),
        ("huh i won more information about the lg television", "huh i want more information about the lg television"),
    ],
)
def test_misheard_requests_are_rewritten(heard, fixed):
    text, notes = normalize_spoken_terms(heard)
    assert text == fixed and notes


@pytest.mark.parametrize("text", ["i went to the store yesterday", "i won a voucher", "the asian market"])
def test_ordinary_words_are_left_alone(text):
    assert normalize_spoken_terms(text) == (text, ())


@pytest.mark.parametrize(
    "text",
    [
        normalize_spoken_terms("yes i need some ryu asian to have me with this problem")[0],
        "i want a human",
        "i need a real person",
    ],
)
def test_needing_a_representative_asks_for_a_human(text):
    assert HUMAN.search(text)
