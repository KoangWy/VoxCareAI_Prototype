"""Scenario reviews (2026-11-18, 2026-11-20): caller scenarios run one by one in English, then in Vietnamese.

Each case below was a wrong, incomplete or unnatural answer in that run: an English call that missed what the
caller asked (payment, stock, "never got it", "Okay, goodbye"), or a Vietnamese call whose gloss lost the topic
the English twin names (wall mounting, copper pipe, stairs, carriers, rice cookers, "where is my warranty claim").
"""

from __future__ import annotations

import pytest
from support import boundary_for, make_runtime

from voxcare.domain import copy, copy_vi
from voxcare.locales import detect_text_locale
from voxcare.providers.keyword import KeywordPlanner, _catalog_keyword
from voxcare.security import pii
from voxcare.session import intents
from voxcare.session.render import inquiry_topic
from voxcare.session.vi_gloss import gloss_vietnamese


@pytest.fixture
def auto_language(monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", "vi-VN")


async def _call(turns: list[str]):  # type: ignore[no-untyped-def]
    runtime = await make_runtime("memory")
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session()
    return [await boundary.handle_turn(session.session_id, text) for text in turns]


async def _planned(text: str, *, vietnamese: bool = False) -> list[tuple[str, dict[str, object]]]:
    said = gloss_vietnamese(text)[0] if vietnamese else text
    calls = await KeywordPlanner().plan_turn(user_text=pii.mask(said), history=[], available_tools=[])
    return [(call.name, call.arguments) for call in calls]


# --- Vietnamese gloss: the topic the English twin names ------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("Yêu cầu bảo hành của tôi tới đâu rồi?", "warranty claim my where is?"),
        ("Treo tivi lên tường có tính phí không?", "wall mounting the TV is there a fee?"),
        ("Ống đồng điều hòa dài thêm có tính tiền không?", "copper pipe air conditioner extra is it charged?"),
        ("Đặt lịch lắp đặt thế nào?", "book an installation appointment how?"),
        (
            "Chung cư không có thang máy thì có khiêng tủ lạnh lên lầu không?",
            "apartment no elevator carry fridge up the stairs?",
        ),
        ("Bên mình giao qua đơn vị vận chuyển nào?", "you deliver via which carriers?"),
        ("Nếu tôi không có nhà lúc giao thì sao?", "if i not home for the delivery what about?"),
        ("Đặt rồi giá có thay đổi không?", "after i order will the price change?"),
        ("Sao phải cung cấp số điện thoại?", "why do you need phone number?"),
        ("Có bán nồi cơm điện không?", "do you sell rice cooker?"),
        ("Có xuất hóa đơn VAT không?", "issue an invoice VAT?"),
        # the caller addressing the assistant at the end is not "I"
        ("Đơn ORD-1001 đã thanh toán chưa em?", "ORD-1001 has it been paid?"),
        ("Có lò vi sóng không em?", "microwave?"),
        ("Lấy cho tôi cái đầu tiên", "i'll take the first"),
        # "đổi lịch" stays a reschedule next to the new exchange phrases
        ("Tôi muốn đổi lịch giao đơn ORD-1002", "i want to reschedule deliver ORD-1002"),
        (
            "Máy giặt đơn ORD-1003 bị lỗi, tôi muốn đổi cái mới",
            "washing machine ORD-1003 faulty i want to exchange it for a new one",
        ),
    ],
)
def test_the_gloss_keeps_the_topic(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


@pytest.mark.parametrize(
    ("text", "tool", "category"),
    [
        ("Treo tivi lên tường có tính phí không?", "retrieve_policy_clauses", "INSTALLATION"),
        ("Ống đồng điều hòa dài thêm có tính tiền không?", "retrieve_policy_clauses", "INSTALLATION"),
        ("Đặt lịch lắp đặt thế nào?", "retrieve_policy_clauses", "INSTALLATION"),
        ("Chung cư không có thang máy thì có khiêng tủ lạnh lên lầu không?", "retrieve_policy_clauses", "SHIPPING"),
        ("Bên mình giao qua đơn vị vận chuyển nào?", "retrieve_policy_clauses", "SHIPPING"),
        ("Nếu tôi không có nhà lúc giao thì sao?", "retrieve_policy_clauses", "SHIPPING"),
        ("Đặt rồi giá có thay đổi không?", "retrieve_policy_clauses", "ORDERS"),
        ("Đặt hàng như thế nào?", "retrieve_policy_clauses", "ORDERS"),
        ("Có bán nồi cơm điện không?", "search_catalog", "KITCHEN"),
    ],
)
async def test_the_vietnamese_question_plans_the_english_tool(text, tool, category):
    (name, arguments), *_ = await _planned(text, vietnamese=True)
    assert (name, arguments["category"]) == (tool, category)


async def test_asking_what_is_in_a_short_order_question_reads_the_items_not_the_shipment():
    assert [name for name, _ in await _planned("Đơn ORD-1002 có những sản phẩm gì?", vietnamese=True)] == [
        "lookup_order_details"
    ]
    assert [name for name, _ in await _planned("ORD-1002")] == ["lookup_order_details", "track_shipment_status"]


# --- keyword planner -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "keyword"),
    [
        ("Do you have 65 inch TVs?", "65 inch"),
        ('Any 55" Samsung TV?', "55 inch"),
        ("Do you sell microwaves?", "microwave"),
        ("Do you sell rice cookers?", "rice cooker"),
        ("Show me an induction cooker", "hob"),
        ("Do you have Samsung TVs?", None),
    ],
)
def test_the_catalog_search_is_narrowed_by_size_and_kind(text, keyword):
    assert _catalog_keyword(text) == keyword


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("I want to return the washer from ORD-1003", "What is your return policy?"),
        (
            "I want to exchange the washer from ORD-1003, it's defective",
            "My product is defective, can I get a replacement?",
        ),
    ],
)
async def test_a_return_with_an_order_code_reads_the_order_and_the_return_terms(text, query):
    planned = await _planned(text)
    assert planned[0] == ("lookup_order_details", {"order_code": "ORD-1003"})
    assert planned[-1] == ("retrieve_policy_clauses", {"query": query, "category": "RETURNS"})


# --- intents -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["Okay, goodbye", "yes goodbye", "Alright bye", "bye now"])
def test_a_goodbye_after_an_acknowledgement_closes_the_call(text):
    assert intents.CLOSING.search(text)


@pytest.mark.parametrize("text", ["Hi, is this VoxCom?", "Is this the VoxCom store?", "hello"])
def test_checking_who_answered_is_a_greeting(text):
    assert intents.GREETING_ONLY.search(text)


@pytest.mark.parametrize("text", ["", "Is this VoxCom's return policy?", "Hi, is this TV in stock?"])
def test_a_question_that_only_starts_like_a_greeting_is_not_one(text):
    assert not intents.GREETING_ONLY.search(text)


@pytest.mark.parametrize(
    "text",
    ["What's the status of my warranty claim?", "my warranty claim, where is it?", "warranty claim my where is?"],
)
def test_asking_about_a_warranty_claim_reads_as_an_rma_status(text):
    assert intents.RMA_STATUS.search(text)


@pytest.mark.parametrize(
    "text",
    ["ORD-1003 says delivered but I never got it", "I haven't received ORD-1002", "ORD-1003 deliver i not received"],
)
def test_a_delivery_the_caller_did_not_get_is_recognised(text):
    assert intents.NOT_RECEIVED.search(text)


def test_lines_on_my_tv_screen_is_a_picture_fault():
    assert intents.fault_in("There are lines on my TV screen")[0] == "NO_PICTURE"


def test_a_faulty_product_the_caller_wants_exchanged_is_a_return_question_not_a_repair():
    assert not intents.repair_request("TV buy if it is faulty can i exchange for a new one?")
    assert intents.repair_request("my TV is faulty")


def test_a_trailing_how_asks_how_ordering_works():
    assert not intents.purchase_request("place an order how?")
    assert intents.purchase_request("I want to place an order")


# --- copy and render -----------------------------------------------------------------------------------------------
def test_the_payment_status_is_said_in_both_languages():
    assert copy.payment_status_line("ORD-1001", "PAID") == "Order ORD-1001 has been paid in full."
    assert copy_vi.payment_status_line("ORD-1001", "PAID") == "Đơn hàng ORD-1001 đã được thanh toán đầy đủ."
    assert copy.payment_status_line("ORD-1001", "REFUNDED") == "Order ORD-1001 has been refunded."


def test_stock_is_said_only_when_asked():
    rows = [("Panasonic washer", "WM-PAN-09", 8_990_000, "in_stock")]
    assert "in stock" not in copy.catalog_results_line(rows)
    assert copy.catalog_results_line(rows, say_stock=True).endswith(", in stock.")
    assert "còn hàng" in copy_vi.catalog_results_line(rows, say_stock=True)


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("Can I pay by card?", "whether you can pay by card"),
        ("Can you issue a VAT invoice?", "whether VoxCom can issue a VAT invoice"),
    ],
)
def test_a_can_question_without_a_policy_is_named_as_a_question(text, topic):
    assert inquiry_topic(text) == topic


# --- whole calls ---------------------------------------------------------------------------------------------------
async def test_an_order_marked_delivered_that_never_came_gets_an_apology_and_a_staff_check():
    (reply,) = await _call(["ORD-1003 says delivered but I never got it"])
    assert reply.assistant_text.startswith(copy.COMPLAINT_SORRY_PREFIX)
    assert reply.assistant_text.endswith(copy.NOT_RECEIVED_OFFER)


async def test_the_same_in_vietnamese(auto_language):
    (reply,) = await _call(["Đơn ORD-1003 báo đã giao mà tôi chưa nhận được"])
    assert reply.assistant_text.startswith(copy_vi.COMPLAINT_SORRY_PREFIX)
    assert reply.assistant_text.endswith(copy_vi.NOT_RECEIVED_OFFER)


async def test_asking_whether_an_order_is_paid_gets_the_payment_status():
    (reply,) = await _call(["Has order ORD-1001 been paid?"])
    assert reply.assistant_text.endswith("Order ORD-1001 has been paid in full.")


async def test_okay_goodbye_closes_the_call():
    (reply,) = await _call(["Okay, goodbye"])
    assert reply.outcome == "CONVERSATION_CLOSED"


async def test_a_vietnamese_warranty_claim_status_is_handed_to_staff(auto_language):
    (reply,) = await _call(["Yêu cầu bảo hành của tôi tới đâu rồi?"])
    assert reply.outcome == "HANDOFF_REQUEST_RECORDED"


async def test_a_vietnamese_reschedule_still_asks_for_the_day(auto_language):
    (reply,) = await _call(["Tôi muốn đổi lịch giao đơn ORD-1002"])
    assert reply.outcome == "NEEDS_DATE"


async def test_a_faulty_new_tv_to_exchange_is_not_asked_for_symptoms(auto_language):
    (reply,) = await _call(["Tivi mới mua bị lỗi thì có được đổi mới không?"])
    assert reply.outcome != "REPAIR_QUESTION"
    assert [call["name"] for call in reply.tool_calls] == ["retrieve_policy_clauses"]


# --- scenario review 2026-11-20 -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("Gói hàng của tôi đâu rồi?", "package my where is?"),
        ("Nếu shipper không liên lạc được với tôi thì sao?", "if the delivery staff cannot reach me what about?"),
        ("Đơn ORD-1001 sao rồi?", "ORD-1001 what's the status?"),
        ("Có chương trình thu cũ đổi mới không?", "trade-in?"),
        ("Tivi có được bảo hành tại nhà không?", "TV can i in-home warranty?"),
    ],
)
def test_the_gloss_keeps_the_topic_2026_11_20(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


def test_a_burst_pipe_is_glossed_as_a_leak():
    assert "leak" in gloss_vietnamese("Máy giặt bị vỡ ống nước, nước chảy lênh láng ra sàn")[0]


@pytest.mark.parametrize(
    ("text", "vietnamese", "topic"),
    [
        ("Can the TV be serviced at home or do I bring it in?", False, "WARRANTY"),
        ("What happens if the carrier cannot reach me?", False, "SHIPPING"),
        ("Nếu shipper không liên lạc được với tôi thì sao?", True, "SHIPPING"),
    ],
)
async def test_policy_questions_reach_the_right_topic(text, vietnamese, topic):
    calls = await _planned(text, vietnamese=vietnamese)
    assert [name for name, _ in calls] == ["retrieve_policy_clauses"]
    assert calls[0][1].get("category") == topic


async def test_a_policy_question_about_my_order_is_not_an_order_lookup():
    calls = await _planned("Can I cancel my order after it has been shipped?")
    assert [name for name, _ in calls] == ["retrieve_policy_clauses"]


def test_help_with_a_tv_is_a_product_problem():
    assert intents.PRODUCT_PROBLEM.search("i need help with my tv")


def test_a_bare_masked_address_is_an_address():
    assert intents.vi_address_in("[REDACTED_ADDRESS]", bare=True) == "[REDACTED_ADDRESS]"


async def test_i_want_to_buy_asks_what():
    (reply,) = await _call(["I want to buy"])
    assert reply.assistant_text == copy.PURCHASE_WHAT


async def test_tell_me_more_reads_the_specs_of_the_models_just_listed():
    _, reply = await _call(["Show me your TVs", "Tell me more about them"])
    assert [call["name"] for call in reply.tool_calls] == ["compare_products"]
    assert "(TV-SAM-55), 11,490,000 VND: 55-inch" in reply.assistant_text


async def test_thanks_goodbye_after_an_offer_closes_the_call():
    _, reply = await _call(["What are your opening hours?", "Thanks, goodbye"])
    assert reply.outcome == "CONVERSATION_CLOSED"


@pytest.mark.parametrize(
    ("text", "bare"),
    [("I want to buy", True), ("I want order status for ORD-1002", False), ("I want to buy a TV", False)],
)
def test_only_a_bare_want_to_buy_asks_what(text, bare):
    assert bool(intents.PURCHASE_BARE.search(text)) is bare


async def test_tell_me_more_after_a_single_model_reads_its_specs():
    _, reply = await _call(["Show me your washing machines", "Tell me more about it"])
    assert [call["name"] for call in reply.tool_calls] == ["search_catalog"]
    assert (
        reply.assistant_text
        == "Panasonic Inverter 9 kg washer (WM-PAN-09), 7,990,000 VND: 9 kg, front load, inverter, 1,400 rpm spin."
    )


def test_colour_variants_sharing_a_name_carry_their_colour():
    assert (
        copy.with_color("Samsung 340L Inverter refrigerator", "Silver") == "Samsung 340L Inverter refrigerator, silver"
    )
    assert copy_vi.with_color("Tủ lạnh Samsung Inverter 340 lít", "Black") == "Tủ lạnh Samsung Inverter 340 lít màu đen"
    assert copy.with_color("LG 55-inch 4K TV", None) == "LG 55-inch 4K TV"


def test_only_the_clauses_close_to_the_best_match_are_read():
    from voxcare.session.render import _focused

    clauses = [{"clause_ref": "1.3", "similarity_score": 0.49}, {"clause_ref": "1.2", "similarity_score": 0.40}]
    assert [clause["clause_ref"] for clause in _focused(clauses)] == ["1.3"]
    close = [{"clause_ref": "1.1", "similarity_score": 0.43}, {"clause_ref": "1.2", "similarity_score": 0.41}]
    assert [clause["clause_ref"] for clause in _focused(close)] == ["1.1", "1.2"]


# --- Mirrored EN/VI scenario set (2026-11-22): each case behaves the same in both languages --------------------------
async def _call_turns(turns: list[tuple[str, str]]):  # type: ignore[no-untyped-def]
    runtime = await make_runtime("memory")
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session()
    return [await boundary.handle_turn(session.session_id, text, source=source) for text, source in turns]


@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("Tôi muốn tra cứu về đơn hàng ORD một nghìn lẻ hai", "i want to check order ORD-1002"),
        ("Kiểm tra giúp tôi đơn ORD-1002", "check my order ORD-1002"),
    ],
)
def test_a_spoken_vietnamese_order_number_is_read_as_a_code(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


def test_a_sum_of_money_is_not_an_order_code():
    assert "ORD-" not in gloss_vietnamese("đơn hàng năm nghìn đồng")[0]


@pytest.mark.parametrize(
    ("change", "agree"),
    [
        ("Move the delivery of ORD-1001 to Monday", "I agree"),
        ("Move the delivery of ORD-1001 to Monday", "agreed"),
        ("Dời ngày giao đơn ORD-1001 sang thứ hai", "Đồng ý"),
    ],
)
async def test_agreeing_confirms_the_change(change, agree, auto_language):
    _, reply = await _call([change, agree])
    assert reply.outcome == "WRITE_REQUEST_RECORDED"


def test_a_vietnamese_address_is_form_is_the_new_address():
    text = "Địa chỉ của tôi là [REDACTED_ADDRESS], đổi giúp tôi địa chỉ giao đơn ORD-1001"
    assert intents.vi_address_in(text) == "[REDACTED_ADDRESS]"


def test_a_tp_city_name_is_masked_with_the_address():
    masked = pii.masker.mask("123 Nguyễn Trãi, Phường 2, Quận 5, TP. Hồ Chí Minh, đổi giúp tôi")
    assert masked == "[REDACTED_ADDRESS], đổi giúp tôi"


async def test_detailed_information_about_the_products_reads_their_specs():
    *_, reply = await _call(["I want to buy a new TV", "Do you have detailed information about the products?"])
    assert [call["name"] for call in reply.tool_calls] == ["compare_products"]


@pytest.mark.parametrize(("heard", "kept"), [("I want to buy a pnic", "Panasonic"), ("I panic", "panic")])
def test_a_misheard_brand_is_repaired_only_after_a_product_word(heard, kept):
    from voxcare.session.tools import normalize_spoken_terms

    assert kept in normalize_spoken_terms(heard)[0]


async def test_a_misheard_panasonic_is_the_listed_washer():
    _, reply = await _call_turns(
        [("I want to buy a new washing machine", "manual"), ("I want to buy a pnic", "asr_final")]
    )
    assert reply.outcome == "HANDOFF_REQUEST_RECORDED"
    assert "Panasonic Inverter 9 kg washer" in reply.assistant_text


@pytest.mark.parametrize("text", ["No thanks, I want to end the conversation here", "Okay, I want to end the call"])
def test_ending_the_call_after_no_thanks_closes_it(text):
    assert intents.CLOSING.search(text)


# --- an opening with no language in it (2026-11-22) -------------------------------------------------------------
async def _language_call(turns: list[str]):  # type: ignore[no-untyped-def]
    runtime = await make_runtime("memory")
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session(verified=True)
    results = [await boundary.handle_turn(session.session_id, text) for text in turns]
    return results, await boundary.get_locale(session.session_id)


async def test_an_english_call_opening_with_fillers_is_answered_in_english(auto_language):
    results, locale = await _language_call(["uh", "huh", "what?"])
    assert [r.outcome for r in results] == ["CLARIFICATION", "CLARIFICATION", "CLARIFICATION_LIMIT_REACHED"]
    assert all(detect_text_locale(r.assistant_text, default="") == "en-US" for r in results)
    assert locale == "en-US"


async def test_a_vietnamese_call_opening_with_fillers_stays_vietnamese(auto_language):
    results, locale = await _language_call(["ờ", "hả", "gì cơ"])
    assert all(detect_text_locale(r.assistant_text, default="") == "vi-VN" for r in results)
    assert locale == "vi-VN"


async def test_a_filler_does_not_fix_the_call_language(auto_language):
    results, locale = await _language_call(["uh", "Đơn hàng ORD-1002 của tôi đang ở đâu?"])
    assert detect_text_locale(results[0].assistant_text, default="") == "en-US"
    assert detect_text_locale(results[1].assistant_text, default="") == "vi-VN"
    assert locale == "vi-VN"


async def test_an_opening_that_never_shows_a_language_takes_the_default(auto_language):
    results, locale = await _language_call(["uh", "hmm", "ORD-1002"])
    assert [detect_text_locale(r.assistant_text, default="") for r in results] == ["en-US", "en-US", "vi-VN"]
    assert locale == "vi-VN"


# Re-run on the real catalogue (2026-11-23): with three Panasonic washers and three Panasonic air conditioners, a
# purchase that names the capacity ("9 kg", "1 ngựa") must pick that one model instead of asking which.
@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("Tôi muốn mua máy giặt Panasonic 9 kg", "i want to buy washing machine Panasonic 9 kg"),
        ("máy giặt 8,2 ký", "washing machine 8.2 kg"),
        ("máy lạnh 1 ngựa", "air conditioner 1 HP"),
        ("tủ lạnh 380 lít", "fridge 380 liters"),
    ],
)
def test_a_vietnamese_capacity_keeps_its_unit(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


def test_kg_after_a_word_is_still_the_typed_no():
    assert gloss_vietnamese("kg cần đâu")[0] == gloss_vietnamese("không cần đâu")[0]


@pytest.mark.parametrize(
    ("text", "sku"),
    [
        ("I want to buy the Panasonic 9 kg washing machine", "WM-B"),
        ("the 8.2 kg one", "WM-A"),
        ("the 1 HP one", "AC-C"),
    ],
)
def test_a_named_capacity_singles_out_the_model(text, sku):
    from voxcare.session.dialogue import _narrow_products

    rows = [
        {"sku": "WM-A", "product_name": "Panasonic 8.2 kg top-load washer", "brand": "Panasonic", "price_vnd": 1},
        {"sku": "WM-B", "product_name": "Panasonic Inverter 9 kg washer", "brand": "Panasonic", "price_vnd": 2},
        {
            "sku": "AC-C",
            "product_name": "Panasonic 1.0 HP Inverter air conditioner",
            "brand": "Panasonic",
            "price_vnd": 3,
        },
    ]
    assert [p["sku"] for p in _narrow_products(rows, text)] == [sku]
