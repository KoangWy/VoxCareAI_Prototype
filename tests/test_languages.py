"""Bilingual calls: the caller's first words choose Vietnamese or English, and the whole call follows.

A call centre line has no language menu. These tests cover the language decision (speech and typed text), the
Vietnamese gloss the rule layer reads, the Vietnamese wording of every customer-facing line and policy clause,
and complete calls in each language through the session boundary with the offline keyword planner.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from datetime import date
from importlib.resources import files

import pytest
from support import boundary_for, make_runtime

from voxcare.domain import copy, copy_vi
from voxcare.domain.services.policy import search_text
from voxcare.locales import EN, VI, decide, detect_text_locale, is_confident, use_locale
from voxcare.providers.asr import LanguageDetectingAsr
from voxcare.providers.keyword import KeywordPlanner
from voxcare.session.speech import speakable
from voxcare.session.vi_gloss import gloss_vietnamese


@pytest.fixture
def auto_language(monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", "vi-VN")


# --- the language decision ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        # what each recognizer produced for the same audio (measured on the demo models)
        ({EN: "the town", VI: "xin chào"}, (VI, True)),
        ({EN: "hello i want to check my order", VI: "hé lô ai quan tu chéc mai o đơ"}, (EN, True)),
        ({EN: "hi", VI: "hai"}, (EN, True)),
        ({EN: "the", VI: "thư"}, (VI, False)),  # "alô" or a cough: no evidence, the default language
        ({EN: "", VI: ""}, (VI, False)),
    ],
)
def test_first_words_decide_the_call_language(heard, expected):
    assert decide(heard, default=VI) == expected


@pytest.mark.parametrize(
    ("heard", "confident"),
    [
        ({EN: "the town", VI: "xin chào"}, True),
        ({EN: "hello i want to check my order", VI: "hé lô ai quan tu chéc mai o đơ"}, True),
        ({EN: "hi", VI: "hai"}, True),
        # Piper "Let me think.": the Vietnamese guess varies with the synthesis (measured)
        ({EN: "let me think", VI: "loại xịn"}, True),
        ({EN: "let me think", VI: "là suy suyển"}, False),  # a tie (1/3 each): too little to fix the call language
        ({EN: "let me", VI: "là suy"}, False),  # a narrow lead
        ({EN: "the", VI: "thư"}, False),  # no evidence
    ],
)
def test_an_unclear_first_utterance_is_not_confident(heard, confident):
    assert is_confident(heard) is confident


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Xin chào", VI),
        ("cho hỏi don hang ORD-1002", VI),
        ("Hello, where is my order?", EN),
        ("hi", EN),
        ("ORD-1002", VI),  # no evidence: the default language
    ],
)
def test_typed_first_message_decides_the_language(text, expected):
    assert detect_text_locale(text, default=VI) == expected


class _FakeRecognizer:
    """One language's streaming recognizer: emits the scripted final transcript when finalized."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.queue: asyncio.Queue = asyncio.Queue()
        self.audio = 0
        self.closed = False

    async def connect(self) -> None:
        return None

    async def send_audio(self, pcm16: bytes) -> None:
        self.audio += 1

    async def finalize(self) -> None:
        # like a real recognizer, a second finalize on the same audio has nothing new to report
        text, self.text = self.text, ""
        await self.queue.put({"type": "transcript", "text": text, "is_final": True})

    async def events(self):  # type: ignore[no-untyped-def]
        while True:
            item = await self.queue.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        self.closed = True
        await self.queue.put(None)


@pytest.mark.parametrize(("en_text", "vi_text", "chosen"), [("the town", "xin chào", VI), ("hello", "hé lô", EN)])
async def test_detecting_recognizer_answers_in_the_language_of_the_first_words(en_text, vi_text, chosen):
    recognizers = {EN: _FakeRecognizer(en_text), VI: _FakeRecognizer(vi_text)}
    decided: list[tuple[str, bool]] = []

    async def on_locale(locale: str, evidence: bool) -> None:
        decided.append((locale, evidence))

    asr = LanguageDetectingAsr(recognizers, on_locale=on_locale, default_locale=VI, settle_s=0.2, idle_settle_s=0.1)
    await asr.connect()
    await asr.send_audio(b"\0\0" * 160)
    assert recognizers[EN].audio == recognizers[VI].audio == 1  # undecided: both recognizers hear the caller
    await asr.finalize()
    stream = asr.events()
    event = await asyncio.wait_for(anext(stream), timeout=2)
    assert decided == [(chosen, True)]
    assert event["type"] == "transcript" and event["text"] == (vi_text if chosen == VI else en_text)
    await asr.send_audio(b"\0\0" * 160)
    assert recognizers[chosen].audio == 2  # decided: only the chosen recognizer still gets audio
    await asr.close()


class _LiveRecognizer:
    """A streaming recognizer the test drives: partials while it hears, a final at its own endpoint or on finalize."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.hearing = ""
        self.finals = 0
        self.closed = False

    async def connect(self) -> None:
        return None

    async def send_audio(self, pcm16: bytes) -> None:
        return None

    async def hear(self, text: str) -> None:
        self.hearing = text
        await self.queue.put({"type": "transcript", "text": text, "is_final": False})

    async def endpoint(self) -> None:
        text, self.hearing = self.hearing, ""
        self.finals += 1
        await self.queue.put({"type": "transcript", "text": text, "is_final": True, "start": float(self.finals)})

    async def finalize(self) -> None:
        await self.endpoint()

    async def events(self):  # type: ignore[no-untyped-def]
        while True:
            item = await self.queue.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        self.closed = True
        await self.queue.put(None)


async def _until(predicate, timeout: float = 2.0) -> None:  # type: ignore[no-untyped-def]
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


def _detecting(recognizers, decided: list[tuple[str, bool]], **timing):  # type: ignore[no-untyped-def]
    async def on_locale(locale: str, evidence: bool) -> None:
        decided.append((locale, evidence))

    asr = LanguageDetectingAsr(
        recognizers, on_locale=on_locale, default_locale=VI, settle_s=0.2, idle_settle_s=0.05, **timing
    )
    events: list[dict] = []

    async def collect() -> None:
        async for event in asr.events():
            events.append(event)

    return asr, events, collect


async def test_a_hesitant_english_opening_does_not_lock_the_call_into_vietnamese():
    """offline_voice_e2e Scenario 2, 2026-11-17: Piper "Let me think." -> en "let me think", vi "là suy suyển".

    The English model endpoints first; the detector finalizes the Vietnamese one, which reports "là suy suyển". Both
    score 1/3 ("me" / "là"), a tie, which used to lock the call into the default language (vi-VN) and turn the
    English question that followed into a CLARIFICATION. The lock now waits for the caller's next words.
    """
    en, vi = _LiveRecognizer(), _LiveRecognizer()
    decided: list[tuple[str, bool]] = []
    asr, events, collect = _detecting({EN: en, VI: vi}, decided, defer_s=30)
    await asr.connect()
    collector = asyncio.create_task(collect())

    await vi.hear("là suy suyển")
    await en.hear("let me think")
    await en.endpoint()  # the English final wins the race; the Vietnamese recognizer is finalized on the same audio
    await _until(lambda: vi.finals == 1)
    await asyncio.sleep(0.1)  # the decision has run (settle_s / idle_settle_s are far shorter)
    assert decided == [] and asr.locale is None  # undecided: before the fix, [(vi-VN, False)] here
    assert [event for event in events if event["type"] == "transcript"] == []  # nothing emitted in a guessed language
    assert not en.closed and not vi.closed  # both recognizers keep listening

    await en.hear("what is the return window for my tv")
    await vi.hear("quát i đờ ri tơn uyn đâu pho mai ti vi")
    await vi.endpoint()  # this time the Vietnamese final comes first: the order of the finals does not matter
    await _until(lambda: decided != [])
    await _until(lambda: any(event["type"] == "transcript" for event in events))

    assert decided == [(EN, True)] and asr.locale == EN
    transcripts = [event for event in events if event["type"] == "transcript"]
    assert [event["text"] for event in transcripts] == ["let me think what is the return window for my tv"]
    assert transcripts[0]["is_final"] and transcripts[0]["speech_final"]
    assert vi.closed and not en.closed
    await asr.close()
    await collector


async def test_an_unclear_opening_followed_by_silence_still_gets_a_language():
    """A caller who stops after an unclear opening is not left waiting: after ``defer_s`` the best reading wins."""
    en, vi = _LiveRecognizer(), _LiveRecognizer()
    decided: list[tuple[str, bool]] = []
    asr, events, collect = _detecting({EN: en, VI: vi}, decided, defer_s=0.2)
    await asr.connect()
    collector = asyncio.create_task(collect())

    await vi.hear("là suy suyển")
    await en.hear("let me think")
    await en.endpoint()
    await _until(lambda: decided != [])  # a tie: the default language, as before, only later

    assert decided == [(VI, False)] and asr.locale == VI
    await _until(lambda: any(event["type"] == "transcript" for event in events))
    assert [event["text"] for event in events if event["type"] == "transcript"] == ["là suy suyển"]
    assert en.closed
    await asr.close()
    await collector


async def test_closing_while_the_language_is_deferred_leaves_no_task_behind():
    en, vi = _LiveRecognizer(), _LiveRecognizer()
    before = set(asyncio.all_tasks())
    asr, _, collect = _detecting({EN: en, VI: vi}, [], defer_s=30)
    await asr.connect()
    collector = asyncio.create_task(collect())
    await vi.hear("thư")
    await en.hear("the")
    await en.endpoint()  # no evidence either way: deferred
    await _until(lambda: vi.finals == 1)
    await asyncio.sleep(0.05)
    assert asr.locale is None
    await asr.close()
    await collector
    leftover = {task for task in asyncio.all_tasks() if task not in before and task is not asyncio.current_task()}
    assert all(task.done() for task in leftover)


# --- the Vietnamese gloss read by the rules and the offline planner ----------------------------------------------
@pytest.mark.parametrize(
    ("text", "gloss"),
    [
        ("Xin chào", "hello"),
        ("đơn hàng một không không hai giao chưa", "order ORD-1002 deliver"),
        ("Tôi muốn gặp nhân viên", "i want to speak to an agent"),
        ("có", "yes"),
        ("không, cảm ơn", "no thank you"),
        ("dời sang thứ sáu", "move to friday"),
    ],
)
def test_vietnamese_words_are_glossed_for_the_rule_layer(text, gloss):
    assert gloss_vietnamese(text)[0] == gloss


def test_hesitation_is_not_read_as_yes():
    assert gloss_vietnamese("ờ ờ")[0] != "yes"


def test_may_i_ask_is_politeness_only():
    assert gloss_vietnamese("Xin chào, cho tôi hỏi chính sách đổi trả tivi")[0] == "hello policy return TV"


@pytest.mark.parametrize(
    ("query", "searched"),
    [
        ("Hello, what is the return window for my TV?", "what is the return window for my TV?"),
        ("hello, policy return TV", "policy return TV"),
        ("hi there, warranty for LG", "warranty for LG"),
        ("high end TV warranty", "high end TV warranty"),
        ("hello", "hello"),
    ],
)
def test_an_opening_greeting_is_not_part_of_the_policy_search(query, searched):
    assert search_text(query) == searched


# --- Vietnamese wording -----------------------------------------------------------------------------------------
def test_every_customer_facing_line_has_a_vietnamese_version_with_the_same_slots():
    english = set(copy.__all__) - copy._NOT_SWAPPED
    assert english <= set(copy_vi.__all__)
    for name in english:
        en, vi = copy.__dict__[name], getattr(copy_vi, name)
        assert callable(en) == callable(vi), name
        if callable(en):
            assert list(inspect.signature(en).parameters) == list(inspect.signature(vi).parameters), name


def test_copy_follows_the_call_language():
    assert copy.GOODBYE.startswith("Thank you")
    with use_locale(VI):
        assert copy.GOODBYE == copy_vi.GOODBYE
        assert copy.GREETING.startswith("Hello")  # the greeting helpers take the language explicitly
        assert copy.reschedule_preview("ORD-1002", date(2026, 11, 20)) == (
            "Em có thể dời đơn ORD-1002 sang thứ Sáu, ngày 20 tháng 11. Anh chị xác nhận ạ?"
        )
    assert copy.GOODBYE.startswith("Thank you")


def test_vietnamese_voice_reads_codes_amounts_and_dates_in_vietnamese():
    with use_locale(VI):
        line = copy.cancel_preview("ORD-1002", 11_490_000)
        assert speakable(line) == (
            "Em có thể gửi yêu cầu hủy đơn ô rờ đê một không không hai, tổng mười một triệu bốn trăm chín mươi "
            "nghìn đồng, không mất phí hủy. Anh chị xác nhận ạ?"
        )
        assert "điều ba chấm một" in speakable(copy.policy_lead(0, "Chính sách bảo hành", "Clause 3.1"))


@pytest.mark.parametrize(
    ("text", "heard"),
    [
        # live test 2026-11-20: the carrier was heard as the letters "GHTK", product names with English sounds
        (
            "Đơn hàng ORD-3002 đang được vận chuyển bởi GHTK.",
            "Đơn hàng ô rờ đê ba không không hai đang được vận chuyển bởi Giao Hàng Tiết Kiệm.",
        ),
        ("Mã vận đơn GHTK-VN-771204.", "Mã vận đơn giê hát tê ca, vê nờ, bảy bảy một hai không bốn."),
        (
            "Giao bởi GHN, ViettelPost hoặc J&T Express.",
            "Giao bởi Giao Hàng Nhanh, Vi ét ten Pốt hoặc Giây en Ti Ếch pờ rét.",
        ),
        (
            "Smart Tivi Samsung Crystal UHD 4K 43 inch",
            "Xì mát ti vi Sam sung Cờ rít tồ u hát đê bốn ca bốn mươi ba inh",
        ),
        ("Máy giặt Samsung AI Ecobubble 9.5 kg", "Máy giặt Sam sung Ây Ai Ê cô báp bồ chín phẩy năm ki lô gam"),
        ("Điều hòa Panasonic Inverter 1.0 HP", "Điều hòa Pa na sô ních In vơ tơ một ngựa"),
        ("Điều hòa LG Dual Inverter 1.5 HP", "Điều hòa Eo Gi đu ồ In vơ tơ một phẩy năm ngựa"),
        ("Loa thanh Samsung 3.1 kênh 340W", "Loa thanh Sam sung ba chấm một kênh ba trăm bốn mươi oát"),
        ("Em là trợ lý của VoxCom. Ai cần thanh toán COD?", "Em là trợ lý của Vốc Com. Ai cần thanh toán xê ô đê?"),
        ("Mã VOXCOM_500K, phí 30.000 VND/km", "Mã Vốc Com năm trăm ca, phí ba mươi nghìn đồng mỗi ki lô mét"),
    ],
)
def test_vietnamese_voice_reads_brands_carriers_and_english_product_words_in_vietnamese(text, heard):
    assert speakable(text, VI) == heard
    assert speakable(text, EN) != heard  # the English voice keeps the English names


def test_english_voice_keeps_brand_names():
    assert speakable("Your order ORD-3002 is with GHTK: Samsung 43-inch TV", EN) == (
        "Your order O R D three zero zero two is with GHTK: Samsung 43-inch TV"
    )


def test_every_policy_clause_has_a_vietnamese_text_with_the_same_numbers():
    english = json.loads(files("voxcare.domain").joinpath("data/policies.json").read_text(encoding="utf-8"))
    vietnamese = json.loads(files("voxcare.domain").joinpath("data/policies_vi.json").read_text(encoding="utf-8"))

    def numbers(text: str) -> list[str]:
        return sorted(item.replace(".", "").replace(",", "") for item in re.findall(r"\d+(?:[.,]\d+)*", text))

    assert {clause["policy_id"] for clause in english["clauses"]} == set(vietnamese["clauses"])
    for clause in english["clauses"]:
        translated = vietnamese["clauses"][clause["policy_id"]]
        assert translated["title_vi"].strip() and translated["content_vi"].strip()
        assert numbers(translated["content_vi"]) == numbers(clause["content_en"]), clause["policy_id"]


# --- whole calls ------------------------------------------------------------------------------------------------
async def _call(turns: list[str]):  # type: ignore[no-untyped-def]
    runtime = await make_runtime("memory")
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session()
    results = [await boundary.handle_turn(session.session_id, text) for text in turns]
    return boundary, session.session_id, results


async def test_a_call_that_opens_with_xin_chao_is_answered_in_vietnamese(auto_language):
    boundary, session_id, results = await _call(
        [
            "Xin chào, đơn hàng ORD-1002 của tôi đang ở đâu?",
            "Chính sách bảo hành Samsung thế nào?",
            "Tôi muốn hủy đơn ORD-1001",
            "không",
            "Tôi muốn gặp nhân viên",
            "không, cảm ơn",
        ]
    )
    assert await boundary.get_locale(session_id) == VI
    shipment, policy, cancel, withdrawn, handoff, goodbye = results
    assert shipment.assistant_text.startswith("Đơn hàng ORD-1002 đang được vận chuyển bởi Giao Hàng Nhanh")
    assert policy.assistant_text.startswith("Theo Chính sách bảo hành của VoxCom, điều 3.1: Thiết bị điện tử")
    assert policy.evidence and policy.evidence[0]["content_vi"].startswith("Thiết bị điện tử tiêu dùng Samsung")
    assert cancel.outcome == "CONFIRMATION_REQUESTED" and cancel.assistant_text.startswith("Em có thể gửi yêu cầu hủy")
    assert withdrawn.assistant_text == copy_vi.withdrawn_pending("ORD-1001")
    assert handoff.outcome == "HANDOFF_REQUEST_RECORDED" and "mã TICK-CS-" in handoff.assistant_text
    assert goodbye.assistant_text == copy_vi.GOODBYE
    # the caller's own words are what the transcript keeps, not the English gloss the rules read
    assert results[0].user_text.startswith("Xin chào")


async def test_a_vietnamese_call_names_products_and_carriers_in_vietnamese(auto_language):
    # live test 2026-11-20: the Vietnamese voice read the English catalogue names and "GHN" as letters
    _, _, (shipment, search, compare) = await _call(
        [
            "Xin chào, đơn ORD-1002 đang ở đâu?",
            "Tôi muốn tìm tivi Samsung",
            "So sánh tivi Samsung 55 inch và LG 55 inch",
        ]
    )
    assert "bởi Giao Hàng Nhanh" in shipment.assistant_text and "GHN" not in shipment.spoken_text
    assert "Smart Tivi Samsung Mini LED 4K 55 inch (TV-SAM-55)" in search.assistant_text
    assert "ti vi Sam sung năm mươi lăm inh giá mười một triệu" in search.spoken_text
    assert compare.assistant_text.startswith("Tivi Samsung 55 inch: 11.490.000 VND. Tivi LG 55 inch:")
    _, _, (english,) = await _call(["Hello, I am looking for a Samsung TV"])
    assert "Samsung 55-inch 4K TV (TV-SAM-55)" in english.assistant_text


def test_vietnamese_product_names_come_from_the_storefront():
    assert copy_vi.product_label("Panasonic 1.0 HP Inverter air conditioner") == "Máy lạnh Panasonic Inverter 1 HP"
    assert copy_vi.product_voice_label("Samsung 9.5 kg front-load washer", "Samsung") == "Máy giặt Samsung 9.5 kg"
    assert copy_vi.product_label("Unknown gadget") == "Unknown gadget"
    assert (
        copy.product_label("Panasonic 1.0 HP Inverter air conditioner") == "Panasonic 1.0 HP Inverter air conditioner"
    )


async def test_a_call_that_opens_with_hello_is_answered_in_english(auto_language):
    boundary, session_id, results = await _call(["Hello, where is my order ORD-1002?", "thanks, bye"])
    assert await boundary.get_locale(session_id) == EN
    assert results[0].assistant_text.startswith("Order ORD-1002 is in transit with GHN")
    assert results[1].assistant_text == copy.GOODBYE


async def test_a_greeting_in_front_of_a_policy_question_still_finds_the_clause(auto_language):
    _, _, (vietnamese,) = await _call(["Xin chào, cho tôi hỏi chính sách đổi trả tivi"])
    _, _, (english,) = await _call(["Hello, what is the return policy for my TV?"])
    assert vietnamese.outcome == english.outcome == "ANSWERED"
    assert vietnamese.assistant_text.startswith("Theo Chính sách đổi trả của VoxCom")
    assert english.assistant_text.startswith("According to VoxCom Return Policy")


async def test_the_language_holds_for_the_whole_call(auto_language):
    boundary, session_id, results = await _call(["Xin chào", "where is ORD-1002?"])
    assert await boundary.get_locale(session_id) == VI
    assert results[1].assistant_text.startswith("Đơn hàng ORD-1002")
