"""Free-form Vietnamese questions (comprehension review 2026-11-18).

Callers type and speak the way they chat: no diacritics, teen-code shorthand ("ko", "đc", "bn", "10tr", "dh"),
and everyday phrasing ("thì làm sao", "có cho trả góp không"). These tests pin the gloss the rule layer reads, the
tool the offline planner picks from it, and a few whole calls that must stay in Vietnamese end to end.
"""

from __future__ import annotations

import pytest
from support import boundary_for, make_runtime

from voxcare.domain import copy_vi
from voxcare.locales import VI
from voxcare.providers.keyword import KeywordPlanner
from voxcare.security import pii
from voxcare.session import intents
from voxcare.session.vi_gloss import expand_shorthand, gloss_vietnamese


@pytest.fixture
def auto_language(monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", "vi-VN")


# --- shorthand ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expanded"),
    [
        ("ko đc", "không được"),
        ("bn tiền vậy", "bao nhiêu tiền vậy"),
        ("cho mk gặp nv", "cho mình gặp nhân viên"),
        ("sp bị lỗi thì đổi đc ko", "sản phẩm bị lỗi thì đổi được không"),
        ("dh ORD-1002 bao h giao", "đơn hàng ORD-1002 bao giờ giao"),
        ("đh 1002 giao chưa z", "đơn hàng 1002 giao chưa vậy"),
        ("đh inverter nào rẻ", "điều hòa inverter nào rẻ"),
        ("dưới 10tr", "dưới 10 triệu"),
        ("tầm 15tr5", "tầm 15.5 triệu"),
        ("10 củ", "10 triệu"),
        ("500k", "500 nghìn"),
    ],
)
def test_chat_shorthand_is_spelled_out(text, expanded):
    assert expand_shorthand(text) == expanded


def test_unmarked_shorthand_stays_unmarked():
    assert expand_shorthand("ko dc", marked=False) == "khong duoc"


def test_one_letter_forms_can_be_left_alone():
    assert expand_shorthand("r u there", marked=False, letters=False) == "r u there"


# --- the gloss and the tool it leads to ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("dh ORD-1002 bao h giao vậy shop", "order ORD-1002 when deliver"),
        ("cho mk gặp nv", "i speak to an agent"),
        ("e muốn hủy đh ORD-1001", "i want to cancel the order ORD-1001"),
        ("điều hòa dưới 10tr có loại nào", "air conditioner under 10 million which models"),
        ("Tivi mua về bị sọc màn hình thì làm sao?", "TV bought lines on the screen what should i do?"),
        ("tivi bi soc man hinh thi lam sao", "TV lines on the screen what should i do"),
        ("Bao lâu thì nhận được hàng?", "how long does delivery take?"),
        ("Có hỗ trợ trả góp không?", "do you offer installment payments?"),
        ("Có được kiểm tra hàng trước khi nhận không?", "can i inspect the goods before paying for the delivery?"),
        ("Có giao hàng tận nhà không?", "do you offer home delivery?"),
        ("Có mã giảm giá không shop?", "any voucher?"),
        ("sp bị lỗi thì đổi đc ko", "the product is defective can i exchange it"),
        ("shop có cho đổi trả ko", "do you allow return"),
        # "thôi" already reads "no": the phrase is not doubled into "no no thanks that's all"
        ("thôi không cần đâu", "no thanks that's all"),
    ],
)
def test_free_form_questions_are_glossed(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


async def _planned(text: str) -> list[tuple[str, object]]:
    # the planner reads the masked gloss, as the boundary hands it over
    calls = await KeywordPlanner().plan_turn(
        user_text=pii.mask(gloss_vietnamese(text)[0]), history=[], available_tools=[]
    )
    return [(call.name, call.arguments.get("category")) for call in calls]


@pytest.mark.parametrize(
    ("text", "planned"),
    [
        ("đh 1002 giao chưa z", [("lookup_order_details", None), ("track_shipment_status", None)]),
        ("cho mk gặp nv", [("escalate_to_human", None)]),
        ("điều hòa dưới 10tr có loại nào", [("search_catalog", "AIR_CONDITIONER")]),
        ("tivi tầm 15tr5 có loại nào", [("search_catalog", "TV_AV")]),
        ("Có tivi nào tầm 10 củ", [("search_catalog", "TV_AV")]),
        ("Bao lâu thì nhận được hàng?", [("retrieve_policy_clauses", "ALL")]),
        ("Bên mình có cho trả góp không?", [("retrieve_policy_clauses", "ALL")]),
        ("Có giao hàng tận nhà không?", [("retrieve_policy_clauses", "ALL")]),
        ("sp bị lỗi thì đổi đc ko", [("retrieve_policy_clauses", "RETURNS")]),
    ],
)
async def test_free_form_questions_reach_the_right_tool(text, planned):
    assert await _planned(text) == planned


@pytest.mark.parametrize(
    "text",
    [
        "Có giao hàng tận nhà không?",  # Vietnamese, through the gloss
        "Do you deliver to my home?",  # English: the mask turns "my home" into [REDACTED_ADDRESS]
    ],
)
async def test_the_privacy_mask_is_not_read_as_a_voucher_code(text):
    masked = pii.mask(gloss_vietnamese(text)[0] if not text.isascii() else text)
    assert intents.VOUCHER_CODE_IN_TEXT.search(masked) is None
    calls = await KeywordPlanner().plan_turn(user_text=masked, history=[], available_tools=[])
    assert "apply_voucher" not in [call.name for call in calls]


@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("chính sách bảo hành ti vi sam sung", "policy warranty TV Samsung"),  # typed, not only heard
        ("bảo hành tivi sầm sung", "warranty TV Samsung"),
        ("tủ lạnh pa na sô níc giá bao nhiêu", "fridge Panasonic price how much"),
        # what the offline recognizer made of "cho tôi hỏi chính sách bảo hành tivi Samsung"
        ("xin chào cho tuổi họ chính sách bảo hành vi sàm sỡ", "hello policy warranty TV Samsung"),
        # the same words about a person keep their meaning: a complaint, not a brand
        ("nhân viên giao hàng sàm sỡ tôi", "the delivery staff complaint harassment i"),
        ("vi phạm chính sách", "vi policy"),
        # what Deepgram's Vietnamese model made of "Panasonic" (live log 2026-11-20)
        ("mua một cái pnic", "buy Panasonic"),
        ("Tôi muốn mua máy giặt Panda", "i want to buy washing machine Panasonic"),
        ("máy giặt axonic", "washing machine Panasonic"),
        ("con gấu panda", "panda"),  # not after a product word: left alone
        ("Tôi muốn đặt hẹn một cái tủ lạnh mới", "i want to buy fridge"),
        ("Không cần tôi muốn kết thúc cuộc trò chuyện ở đây", "no need i want to end the call"),
    ],
)
def test_brands_spelled_by_syllable_are_read_as_brands(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


def test_installment_payments_are_not_installation():
    assert intents.policy_category("do you offer installment payments") != "INSTALLATION"
    assert intents.policy_category("how much is installation") == "INSTALLATION"


def test_lines_on_the_screen_are_a_picture_fault():
    assert intents.fault_in(gloss_vietnamese("Tivi bị sọc màn hình")[0])[0] == "NO_PICTURE"


def test_a_search_with_no_match_names_the_category_in_vietnamese():
    assert copy_vi.catalog_not_found("air conditioning") == "Em không tìm thấy điều hòa trong danh mục sản phẩm."
    assert copy_vi.catalog_not_found("Samsung TV and audio") == (
        "Em không tìm thấy tivi và âm thanh Samsung trong danh mục sản phẩm."
    )
    assert copy_vi.catalog_not_found("TV-SAM-55") == "Em không tìm thấy TV-SAM-55 trong danh mục sản phẩm."


# --- whole calls ------------------------------------------------------------------------------------------------
async def _last_reply(turns: list[str]):  # type: ignore[no-untyped-def]
    runtime = await make_runtime("memory")
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session()
    for text in turns:
        result = await boundary.handle_turn(session.session_id, text)
    assert await boundary.get_locale(session.session_id) == VI
    return result


@pytest.mark.parametrize(
    "turns",
    [
        ["Tivi mua về bị sọc màn hình thì làm sao?"],
        ["Xin chào", "tivi bi soc man hinh thi lam sao"],
    ],
)
async def test_a_screen_fault_in_free_words_offers_a_technician(auto_language, turns):
    result = await _last_reply(turns)
    assert result.outcome == "REPAIR_UNKNOWN_SYMPTOM"
    assert result.assistant_text.startswith("Em rất tiếc về việc lỗi hình ảnh của tivi.")


async def test_shorthand_tracking_is_answered_in_vietnamese(auto_language):
    result = await _last_reply(["đh 1002 giao chưa z"])
    assert result.assistant_text.startswith("Đơn hàng ORD-1002 đang được vận chuyển bởi Giao Hàng Nhanh")


async def test_shorthand_request_for_staff_is_recorded(auto_language):
    result = await _last_reply(["cho mk gặp nv"])
    assert result.outcome == "HANDOFF_REQUEST_RECORDED" and "mã TICK-CS-" in result.assistant_text


async def test_asking_for_vouchers_gets_the_voucher_answer(auto_language):
    result = await _last_reply(["Có mã giảm giá không shop?"])
    assert result.outcome == "CAPABILITY_ANSWER"
    assert result.assistant_text.startswith("Bản demo này chưa liệt kê được tất cả khuyến mãi")


@pytest.mark.parametrize(
    "complaint", ["nhân viên giao hàng thô lỗ với tôi", "shipper chửi tôi", "nhân viên giao hàng sàm sỡ tôi"]
)
async def test_a_complaint_about_staff_is_heard_as_a_complaint(auto_language, complaint):
    result = await _last_reply([complaint])
    assert result.assistant_text.startswith("Em thành thật xin lỗi anh chị về chuyện này.")
    assert "ghi nhận khiếu nại" in result.assistant_text


async def test_a_brand_said_by_syllable_finds_its_own_warranty(auto_language):
    result = await _last_reply(["Xin chào", "bảo hành tivi sầm sung thế nào"])
    assert result.assistant_text.startswith("Theo Chính sách bảo hành của VoxCom, điều 3.1")
    assert "Samsung" in result.assistant_text


@pytest.mark.parametrize(
    "turns",
    [
        ["Xin chào", "Không cần tôi muốn kết thúc cuộc trò chuyện ở đây"],
        ["Xin chào", "kết thúc cuộc gọi"],
    ],
)
async def test_asking_to_end_the_call_ends_it(auto_language, turns):
    result = await _last_reply(turns)
    assert result.outcome == "CONVERSATION_CLOSED"


async def test_a_misheard_panasonic_after_a_product_word_buys_the_panasonic(auto_language):
    result = await _last_reply(["Tôi muốn mua máy giặt Panda"])
    assert "Máy giặt Panasonic" in result.assistant_text


async def test_a_different_kind_of_product_is_not_picked_from_the_last_list(auto_language):
    # live log 2026-11-20: "máy lạnh Panasonic" after washers had recorded the Panasonic washer
    result = await _last_reply(["Tôi muốn mua máy giặt", "Tôi muốn mua cái máy lạnh Panasonic"])
    assert "Máy giặt" not in result.assistant_text


def test_the_resume_question_names_topics_in_vietnamese():
    assert copy_vi.resume_question("your order request") == "Anh chị có muốn quay lại yêu cầu mua hàng không ạ?"
    assert copy_vi.resume_question("your order ORD-1002") == "Anh chị có muốn quay lại đơn hàng ORD-1002 không ạ?"


@pytest.mark.parametrize("closing", ["thôi không cần đâu", "ok tks shop"])
async def test_a_casual_no_thanks_is_not_asked_to_repeat(auto_language, closing):
    result = await _last_reply(["Xin chào", closing])
    assert result.outcome == "SMALL_TALK"
    assert result.assistant_text.endswith("Anh chị cần em hỗ trợ gì thêm không ạ?")
