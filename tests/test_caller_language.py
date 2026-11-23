"""The caller's number and mixed-language calls (call review 2026-11-22).

A phone call arrives with the caller's number before anyone speaks: a Vietnamese number (+84) hears the Vietnamese
opening, another country's number the English one. The number is only a hint, the caller's words still decide the
call language. Callers also mix languages: English words in a Vietnamese call ("check order", "warranty") and
Vietnamese words in an English one ("hủy", "bảo hành", "dạ đồng ý") are understood without changing the call
language; a whole request typed in the other language moves the call to it, as the voice path already does.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from support import boundary_for, make_runtime
from test_telephony import (  # noqa: F401  (phone_line is a fixture)
    AUTH_TOKEN,
    FakeCarrier,
    ToneVoice,
    _boundary,
    _pump,
    _signed_post,
    phone_line,
)

import voxcare.app as api
from voxcare.domain import copy
from voxcare.locales import EN, VI, caller_number_locale, should_switch_typed
from voxcare.providers.keyword import KeywordPlanner
from voxcare.telephony.bridge import CallBridge
from voxcare.telephony.twilio import connect_stream_twiml


@pytest.fixture
def auto_language(monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", VI)
    monkeypatch.delenv("VOXCARE_CALLER_LANGUAGE", raising=False)


# --- the number ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("+84901234567", VI),
        ("+84 90 123 4567", VI),
        ("0084901234567", VI),
        ("0901234567", VI),  # the national form some trunks send
        ("+14155550100", EN),
        ("+447700900123", EN),
        ("+6591234567", EN),
        ("+266696687", None),  # Twilio's withheld number
        ("anonymous", None),
        ("", None),
        (None, None),
        ("client:alice", None),
        ("12345", None),
    ],
)
def test_the_callers_number_suggests_the_opening_language(auto_language, number, expected):
    assert caller_number_locale(number) == expected


def test_the_number_hint_can_be_turned_off(auto_language, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALLER_LANGUAGE", "off")
    assert caller_number_locale("+84901234567") is None


def test_the_opening_follows_the_hint_until_the_language_is_decided():
    assert copy.greeting_lines(None, VI) == [(VI, copy.GREETING_VI)]
    assert copy.greeting_lines(None, EN) == [(EN, copy.GREETING)]
    assert copy.greeting_lines(None, None) == [(EN, copy.GREETING)]
    assert copy.greeting_lines(EN, VI) == [(EN, copy.GREETING)]  # a decided language wins over the number


# --- typed language switches ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current", "text", "expected"),
    [
        (VI, "Where is my order ORD-1002?", True),
        (VI, "I want to cancel my order please", True),
        (EN, "Đơn hàng ORD-1002 của tôi đang ở đâu?", True),
        (EN, "tôi muốn hủy đơn hàng", True),
        # mixed lines keep the call language
        (VI, "Tôi muốn check order ORD-1002", False),
        (VI, "cho mình hỏi warranty của tủ lạnh Samsung", False),
        (VI, "delivery date đổi sang thứ hai được không", False),
        (EN, "I want to hủy order ORD-1001", False),
        (EN, "what is the bảo hành for the Samsung fridge", False),
        (EN, "check order ORD-1002 giúp tôi", False),
        # short answers never switch
        (VI, "thanks, bye", False),
        (VI, "yes please", False),
        (EN, "cảm ơn, tạm biệt", False),
        (EN, "dạ đồng ý", False),
        (VI, "where is ORD-1002?", False),  # no content word: the call language holds
    ],
)
def test_a_whole_typed_request_in_the_other_language_switches(current, text, expected):
    assert should_switch_typed(current, text) is expected


async def _call(turns: list[str], *, locale_hint: str | None = None):  # type: ignore[no-untyped-def]
    boundary = boundary_for(await make_runtime("memory"), KeywordPlanner())
    session = await boundary.create_session(verified=True, locale_hint=locale_hint)
    results = [await boundary.handle_turn(session.session_id, text) for text in turns]
    return boundary, session, results


# --- the hint on a call --------------------------------------------------------------------------------------------
async def test_a_vietnamese_number_hears_the_vietnamese_opening(auto_language):
    boundary, session, results = await _call(["uh"], locale_hint=VI)
    assert session.greeting == copy.GREETING_VI
    assert await boundary.get_locale_hint(session.session_id) == VI
    assert await boundary.get_locale(session.session_id) is None  # still undecided: a filler shows no language
    assert results[0].outcome == "CLARIFICATION"
    assert not results[0].assistant_text.isascii()  # answered in the opening's language


async def test_an_english_speaker_on_a_vietnamese_number_is_answered_in_english(auto_language):
    boundary, session, results = await _call(["Hello, where is my order ORD-1002?"], locale_hint=VI)
    assert session.greeting == copy.GREETING_VI
    assert await boundary.get_locale(session.session_id) == EN
    assert results[0].assistant_text.startswith("Order ORD-1002 is in transit")


async def test_a_foreign_number_hears_the_english_opening_and_a_vietnamese_caller_is_followed(auto_language):
    boundary, session, results = await _call(["Đơn hàng ORD-1002 của tôi đang ở đâu?"], locale_hint=EN)
    assert session.greeting == copy.GREETING
    assert await boundary.get_locale(session.session_id) == VI
    assert results[0].assistant_text.startswith("Đơn hàng ORD-1002")


async def test_an_opening_that_never_shows_a_language_takes_the_numbers(auto_language):
    boundary, session, _ = await _call(["uh", "hmm", "ORD-1002"], locale_hint=EN)
    assert await boundary.get_locale(session.session_id) == EN  # not the Vietnamese default


async def test_a_reset_call_keeps_the_hint(auto_language):
    boundary, session, _ = await _call([], locale_hint=VI)
    again = await boundary.reset_session(session.session_id)
    assert again is not None and again.greeting == copy.GREETING_VI


async def test_an_unknown_hint_is_ignored(auto_language):
    _, session, _ = await _call([], locale_hint="fr-FR")
    assert session.greeting == copy.GREETING


# --- mixed-language calls ------------------------------------------------------------------------------------------
async def test_english_words_in_a_vietnamese_call_are_answered_in_vietnamese(auto_language):
    boundary, session, results = await _call(["Xin chào", "Mình muốn cancel đơn ORD-1001", "Ok"])
    assert results[1].outcome == "CONFIRMATION_REQUESTED" and "ORD-1001" in results[1].assistant_text
    assert results[2].outcome == "WRITE_REQUEST_RECORDED"
    assert all(not result.assistant_text.isascii() for result in results)
    assert await boundary.get_locale(session.session_id) == VI


async def test_vietnamese_words_in_an_english_call_are_understood(auto_language):
    boundary, session, results = await _call(["Hello", "I want to hủy order ORD-1001", "dạ đồng ý"])
    assert results[1].outcome == "CONFIRMATION_REQUESTED"
    assert results[1].assistant_text.startswith("I can submit a cancellation for ORD-1001")
    assert results[2].outcome == "WRITE_REQUEST_RECORDED"
    assert await boundary.get_locale(session.session_id) == EN


@pytest.mark.parametrize(
    ("line", "outcome", "start"),
    [
        ("what is the bảo hành for the Samsung fridge", "ANSWERED", "According to VoxCom Warranty Policy"),
        ("any khuyến mãi right now?", "CAPABILITY_ANSWER", "I cannot list every current promotion"),
        ("cảm ơn, tạm biệt", "CONVERSATION_CLOSED", "Thank you for calling VoxCom"),
    ],
)
async def test_a_vietnamese_word_in_an_english_call_keeps_its_meaning(auto_language, line, outcome, start):
    _, _, results = await _call(["Hello", line])
    assert results[1].outcome == outcome
    assert results[1].assistant_text.startswith(start)


async def test_an_english_call_keeps_a_vietnamese_street_name(auto_language):
    boundary, session, results = await _call(
        ["Hello", "please change the delivery address of ORD-1001 to 12 Nguyễn Huệ, Quận 1"]
    )
    assert results[1].outcome == "CONFIRMATION_REQUESTED"
    assert "12 1" not in results[1].assistant_text  # the gloss would drop the street name
    assert await boundary.get_locale(session.session_id) == EN


async def test_a_whole_english_request_moves_a_vietnamese_call_to_english(auto_language):
    boundary, session, results = await _call(["Xin chào", "Where is my order ORD-1002?", "thanks, bye"])
    assert await boundary.get_locale(session.session_id) == EN
    assert results[1].assistant_text.startswith("Order ORD-1002 is in transit")
    assert results[2].assistant_text.startswith("Thank you for calling VoxCom")


async def test_a_fixed_call_language_never_switches(auto_language, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", VI)
    boundary, session, results = await _call(["Xin chào", "Where is my order ORD-1002?"])
    assert await boundary.get_locale(session.session_id) == VI
    assert results[1].assistant_text.startswith("Đơn hàng ORD-1002")


# --- web sessions and phone calls ----------------------------------------------------------------------------------
def test_a_web_session_with_a_vietnamese_number_opens_in_vietnamese(auto_language):
    with TestClient(api.app) as client:
        vietnamese = client.post("/api/sessions", json={"caller_number": "+84901234567"}).json()
        english = client.post("/api/sessions", json={"caller_number": "+14155550100"}).json()
        plain = client.post("/api/sessions").json()
    assert vietnamese["greeting"] == copy.GREETING_VI
    assert english["greeting"] == plain["greeting"] == copy.GREETING
    assert "+8490" not in str(vietnamese)  # the number is not echoed


def test_a_web_chat_opens_in_its_pages_language(auto_language):
    with TestClient(api.app) as client:
        shop = client.post("/api/sessions", json={"verified": False, "locale_hint": VI}).json()
        page_wins = client.post("/api/sessions", json={"locale_hint": EN, "caller_number": "+84901234567"}).json()
        refused = client.post("/api/sessions", json={"locale_hint": "fr-FR"})
    assert shop["greeting"] == copy.GREETING_VI and shop["verified"] is False
    assert page_wins["greeting"] == copy.GREETING
    assert refused.status_code == 422


def test_the_twiml_carries_only_a_valid_hint():
    assert '<Parameter name="locale_hint" value="vi-VN"/>' in connect_stream_twiml("wss://x/m", "1.a", locale_hint=VI)
    assert "locale_hint" not in connect_stream_twiml("wss://x/m", "1.a", locale_hint="fr-FR")
    assert "locale_hint" not in connect_stream_twiml("wss://x/m", "1.a")


@pytest.mark.parametrize(
    ("number", "hint"),
    [("+84900000000", "vi-VN"), ("+14158675309", "en-US"), ("+266696687", None)],
)
def test_the_incoming_call_webhook_passes_the_numbers_language(auto_language, monkeypatch, number, hint):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    with TestClient(api.app) as client:
        response = _signed_post(client, {"CallSid": "CA42", "From": number, "CallStatus": "ringing"})
    assert response.status_code == 200
    if hint:
        assert f'<Parameter name="locale_hint" value="{hint}"/>' in response.text
    else:
        assert "locale_hint" not in response.text
    assert number not in response.text


async def test_a_phone_call_from_a_vietnamese_number_is_greeted_in_the_vietnamese_voice(phone_line, auto_language):  # noqa: F811
    phone_line[EN] = []
    phone_line[VI] = []
    boundary = await _boundary()
    carrier = FakeCarrier()
    bridge = await CallBridge.answer(boundary, carrier, carrier_name="fake", call_id="CA-vn", locale_hint=VI)
    await _pump(bridge, carrier, lambda: carrier.count("mark") >= 2)
    assert ToneVoice.spoken and ToneVoice.spoken[0][0] == VI
    assert ToneVoice.spoken[0][1].startswith("Xin chào")
    await bridge.close()
