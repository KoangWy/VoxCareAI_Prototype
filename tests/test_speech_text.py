"""Voice rendering rewrites and spoken order-code normalisation."""

from __future__ import annotations

import pytest

from voxcare.session.speech import first_sentence, speakable
from voxcare.session.tools import normalize_spoken_order_codes


def test_speakable_rewrites_codes_dates_and_currency():
    spoken = speakable(
        "Order ORD-1002 is in transit with GHN. Estimated delivery date: 2026-10-15. Total 18,990,000 VND."
    )
    assert "O R D one zero zero two" in spoken and "October 15, 2026" in spoken and "18,990,000 dong" in spoken
    assert speakable("10,000 VND/km") == "10,000 dong per km"
    assert speakable("Clause (POL-WAR-001) applies") == "Clause applies"
    assert "T I C K, C S, eight eight two one" in speakable("ticket TICK-CS-8821")
    assert speakable("VOXCOM_500K") == "VOXCOM 500K"


def test_first_sentence():
    assert first_sentence("One. Two.") == "One."


@pytest.mark.parametrize(
    ("heard", "code"),
    [
        ("where is o r d one zero zero two", "ORD-1002"),
        ("check or rd one zero zero three", "ORD-1003"),
        ("order number ten oh two", "ORD-1002"),
        ("ord forty five sixty seven", "ORD-4567"),
    ],
)
def test_spoken_order_codes(heard, code):
    text, codes = normalize_spoken_order_codes(heard)
    assert codes == (code,) and code in text


def test_non_codes_are_left_alone():
    assert normalize_spoken_order_codes("order two TVs") == ("order two TVs", ())
    assert normalize_spoken_order_codes("order one two three four five")[1] == ()


def test_misheard_voxcom_terms_are_corrected():
    from voxcare.session.tools import normalize_spoken_terms

    heard = "compare the samson and the l g fifty five inch tv and check if voucher vox com five hundred k applies"
    text, notes = normalize_spoken_terms(heard)
    assert text == "compare the Samsung and the LG 55-inch tv and check if voucher VOXCOM_500K applies"
    assert len(notes) == 4
    assert normalize_spoken_terms("does box com tet five hundred k still work")[0] == "does VOXCOM_TET_500K still work"
    assert normalize_spoken_terms("my washer displays error e four")[0] == "my washer displays error E4"
    # ordinary words stay
    assert normalize_spoken_terms("he left for work and the box came") == ("he left for work and the box came", ())


def test_vosk_small_mishearings_measured_on_piper_speech():
    from voxcare.session.tools import normalize_spoken_order_codes, normalize_spoken_terms

    def fix(text):
        text, _ = normalize_spoken_terms(text)
        return normalize_spoken_order_codes(text)[0]

    assert fix("check fl true box calm five hundred k applies") == "check fl true VOXCOM_500K applies"
    assert fix("those folks come to at five hundred k still work") == "those VOXCOM_TET_500K still work"
    assert fix("my washer displays eerie for") == "my washer displays E4"
    assert fix("i want to buy the sampson tv") == "i want to buy the Samsung tv"
    # a later benchmark run (Vosk small, Piper speech with added noise)
    assert fix("the xbox compact five hundred k still work") == "the VOXCOM_TET_500K still work"
    assert fix("check his cell two bucks come five hundred k applies") == "check his cell two VOXCOM_500K applies"
    assert fix("i want to buy the sense and fifty five inch tv") == "i want to buy the Samsung 55-inch tv"
    assert fix("that makes sense and thanks") == "that makes sense and thanks"
    assert fix("the warranty for a send some refrigerator") == "the warranty for a Samsung refrigerator"
    assert fix("move the delivery of order one zero zero one two monday") == (
        "move the delivery of order ORD-1001 to monday"
    )
    # unchanged: a real number, and "send some" outside a product phrase
    assert normalize_spoken_order_codes("order one two three four five")[1] == ()
    assert fix("please send some photos") == "please send some photos"


def test_vosk_n_best_prefers_the_alternative_that_reads_as_a_voxcom_request():
    from voxcare.providers.asr import choose_alternative

    result = {
        "alternatives": [
            {"text": "my washer displays every four", "confidence": 210.0},
            {"text": "my washer displays error e four", "confidence": 205.0},
        ]
    }
    assert choose_alternative(result) == "my washer displays error e four"
    # equal scores keep the recognizer's first choice; plain results still work
    assert choose_alternative({"alternatives": [{"text": "hello there"}, {"text": "hollow there"}]}) == "hello there"
    assert choose_alternative({"text": " where is my order "}) == "where is my order"
