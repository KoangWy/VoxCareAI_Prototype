"""Realistic-call review (2026-11-17): what callers actually say on the line, in both languages.

Each case below was a wrong or unnatural answer found by running ~70 realistic calls (information, buying,
look-ups, policy questions, small talk, complaints) through the session boundary with the offline keyword
planner. The calls run on the memory runtime; the policy cases that depend on MiniLM's ranking run only when
its model is already cached (no download inside tests).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from support import boundary_for, make_runtime

from voxcare.domain import copy, copy_vi
from voxcare.domain.services.policy import PolicyService, _installation_wording, _without_products
from voxcare.locales import VI, use_locale
from voxcare.providers.keyword import KeywordPlanner
from voxcare.session import intents
from voxcare.session.render import _clause_sentence
from voxcare.storage.embeddings import CALIBRATED_THRESHOLDS, create_embedder
from voxcare.storage.vector_store import PolicyVectorStore, embedding_text, load_corpus

MINILM_CACHED = (Path.home() / ".cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx/model.onnx").exists()
needs_minilm = pytest.mark.skipif(not MINILM_CACHED, reason="MiniLM model not cached")


@pytest.fixture
def auto_language(monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", "vi-VN")


async def _call(turns: list[str]):  # type: ignore[no-untyped-def]
    runtime = await make_runtime("memory")
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session()
    try:
        return [await boundary.handle_turn(session.session_id, text) for text in turns]
    finally:
        await runtime.aclose()


def _tools(result):  # type: ignore[no-untyped-def]
    return [step["name"] for step in result.activity["steps"] if step["kind"] == "tool"]


# --- intent patterns ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "pattern", "expected"),
    [
        ("Hello", intents.GREETING_ONLY, True),
        ("Hi there!", intents.GREETING_ONLY, True),
        ("Hello, where is my order?", intents.GREETING_ONLY, False),
        ("ok", intents.BARE_ACK, True),
        ("alright, got it", intents.BARE_ACK, True),
        ("ok, cancel ORD-1001", intents.BARE_ACK, False),
        ("my TV arrived broken, this is terrible", intents.COMPLAINT, True),
        ("I'm really upset", intents.COMPLAINT, True),
        ("what's the weather like today?", intents.OUT_OF_DOMAIN, True),
        ("what time do you open?", intents.OPENING_HOURS, True),
        ("do you sell iPhones?", intents.UNSUPPORTED_PRODUCT, True),
        ("do you sell TVs?", intents.UNSUPPORTED_PRODUCT, False),
    ],
)
def test_small_talk_and_off_topic_patterns(text, pattern, expected):
    assert bool(pattern.search(text)) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("are you a robot?", True),
        ("am I talking to a real person?", True),
        ("can I talk to a real person?", False),  # a handoff request, not a question about the assistant
        ("is the TV real 4K?", False),
    ],
)
def test_are_you_a_bot(text, expected):
    assert intents.are_you_a_bot(text) is expected


@pytest.mark.parametrize(
    ("text", "bare", "expected"),
    [
        ("đổi địa chỉ giao hàng sang 12 Nguyễn Huệ, Quận 1", False, "12 Nguyễn Huệ, Quận 1"),
        ("Dạ, địa chỉ mới là 45 Lê Lợi, Phường Bến Nghé, Quận 1", True, "45 Lê Lợi, Phường Bến Nghé, Quận 1"),
        ("12 Nguyễn Huệ, Quận 1", True, "12 Nguyễn Huệ, Quận 1"),
        ("tôi muốn đổi địa chỉ", False, None),
    ],
)
def test_vietnamese_addresses_are_read_from_the_callers_words(text, bare, expected):
    assert intents.vi_address_in(text, bare=bare) == expected


# --- policy query wording ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("is washing machine installation free?", "is washing machine installation complimentary?"),
        ("is there a fee for installation?", "complimentary for installation?"),
        ("is delivery free?", "is delivery free?"),  # only installation is reworded
    ],
)
def test_installation_fee_questions_use_the_corpus_wording(query, expected):
    assert _installation_wording(query) == expected


def test_product_names_are_dropped_for_the_topic_only_retry():
    assert _without_products("is Samsung TV installation complimentary?") == "is installation complimentary?"


def test_a_return_question_about_a_bought_item_asks_the_policy_not_the_history():
    import asyncio

    planner = KeywordPlanner()
    calls = asyncio.run(planner.plan_turn(user_text="can I return a TV I bought?", history=[], available_tools=[]))
    assert [call.name for call in calls] == ["retrieve_policy_clauses"]
    calls = asyncio.run(planner.plan_turn(user_text="what did I buy before?", history=[], available_tools=[]))
    assert [call.name for call in calls] == ["list_customer_orders"]


def test_a_late_order_is_tracked():
    import asyncio

    calls = asyncio.run(
        KeywordPlanner().plan_turn(user_text="my order ORD-1002 is so late", history=[], available_tools=[])
    )
    assert [call.name for call in calls] == ["lookup_order_details", "track_shipment_status"]


@needs_minilm
@pytest.mark.parametrize(
    ("query", "clause"),
    [
        ("is washing machine installation free?", "2.1"),
        ("can I return a TV I bought?", "4."),
    ],
)
async def test_realistic_policy_questions_find_their_clause(query, clause):
    corpus = load_corpus()
    store = PolicyVectorStore(create_embedder("minilm", [embedding_text(c) for c in corpus["clauses"]])).build()
    result = await PolicyService(store, threshold=CALIBRATED_THRESHOLDS["minilm"]).retrieve(query, "ALL")
    assert result["outcome"] == "SUCCESS", result
    assert clause in str(result["clauses"][0]["clause_ref"])


# --- the Vietnamese voice of a clause ----------------------------------------------------------------------------
def test_the_vietnamese_voice_reads_the_sentence_that_answers_the_question():
    english = "Bulky items go by a two-person team. Cash on delivery is accepted up to 20,000,000 dong per order."
    vietnamese = "Hàng cồng kềnh được giao bởi đội hai người. Thanh toán khi nhận hàng (COD) tối đa 20 triệu đồng."
    with use_locale(VI):
        sentence = _clause_sentence(vietnamese, "do you accept cash on delivery?", english=english)
    assert sentence.lower().startswith("thanh toán khi nhận hàng")


# --- whole calls -------------------------------------------------------------------------------------------------
async def test_a_bare_greeting_is_greeted_back(auto_language):
    vietnamese, english = (await _call(["Xin chào"]))[0], (await _call(["Hello"]))[0]
    assert vietnamese.assistant_text == copy_vi.HELLO_BACK
    assert english.assistant_text == copy.HELLO_BACK


async def test_a_bare_acknowledgement_is_not_sent_to_the_planner(auto_language):
    _, ack = await _call(["Hello, where is my order ORD-1002?", "ok"])
    assert ack.assistant_text == copy.ACKNOWLEDGED
    assert _tools(ack) == []


async def test_thanks_and_goodbye_close_the_call(auto_language):
    (english,) = await _call(["Hello, thanks, bye"])
    _, vietnamese = await _call(["Xin chào", "không, tạm biệt"])
    assert english.assistant_text == copy.GOODBYE
    assert vietnamese.assistant_text == copy_vi.GOODBYE


async def test_are_you_a_bot_is_answered_honestly_and_yes_records_a_handoff(auto_language):
    question, yes = await _call(["Hello, are you a robot?", "yes"])
    assert question.assistant_text == copy.ARE_YOU_A_BOT
    assert yes.outcome == "HANDOFF_REQUEST_RECORDED"


async def test_off_topic_questions_get_an_honest_scope_answer(auto_language):
    weather, hours, iphone = [
        (await _call([text]))[0]
        for text in (
            "Hello, what's the weather like today?",
            "Hello, what time do you open?",
            "Hello, do you sell iPhones?",
        )
    ]
    assert weather.assistant_text == copy.OUT_OF_DOMAIN
    assert hours.assistant_text == copy.CONTACT_HOURS
    assert iphone.assistant_text == copy.UNSUPPORTED_PRODUCT


async def test_a_complaint_without_an_order_apologises_and_offers_a_person(auto_language):
    (english,) = await _call(["Hello, your service is terrible, I'm really upset"])
    assert english.assistant_text == copy.COMPLAINT_SORRY


async def test_a_complaint_about_an_order_apologises_then_tracks_it(auto_language):
    (english,) = await _call(["Hello, my order ORD-1002 is so late, I'm really upset"])
    assert english.assistant_text.startswith(copy.COMPLAINT_SORRY_PREFIX)
    assert "ORD-1002 is in transit with GHN" in english.assistant_text
    assert english.spoken_text.startswith(copy.COMPLAINT_SORRY_PREFIX)


async def test_when_will_it_arrive_follows_the_order_under_discussion(auto_language):
    _, follow_up = await _call(["Hello, what is in order ORD-1002?", "when will it arrive?"])
    assert "track_shipment_status" in _tools(follow_up)
    assert "ORD-1002" in follow_up.assistant_text


async def test_what_about_another_brand_follows_the_product_under_discussion(auto_language):
    _, english = await _call(["Hello, I want to buy a Samsung TV", "What about LG?"])
    _, vietnamese = await _call(["Xin chào, tôi muốn mua tivi Samsung", "Còn LG thì sao?"])
    for result in (english, vietnamese):
        assert _tools(result) == ["search_catalog"]
        assert "LG" in result.assistant_text


async def test_a_vietnamese_delivery_address_survives_the_gloss(auto_language):
    asked, confirmed = await _call(["Xin chào, đổi địa chỉ giao hàng đơn ORD-1001 sang 12 Nguyễn Huệ, Quận 1", "có"])
    assert asked.outcome == "CONFIRMATION_REQUESTED", asked.assistant_text
    assert asked.assistant_text == copy_vi.address_preview("ORD-1001")
    assert confirmed.outcome == "WRITE_REQUEST_RECORDED"


async def test_a_refused_write_is_spoken_in_the_language_of_the_call(auto_language):
    (vietnamese,) = await _call(["Xin chào, đổi địa chỉ giao hàng đơn ORD-1002 sang 12 Nguyễn Huệ, Quận 1"])
    (english,) = await _call(["Hello, change the delivery address of ORD-1002 to 12 Le Loi Street, District 1"])
    assert vietnamese.outcome == english.outcome == "REFUSED"
    assert vietnamese.assistant_text == copy_vi.ADDRESS_REFUSED
    assert english.assistant_text == copy.ADDRESS_REFUSED
