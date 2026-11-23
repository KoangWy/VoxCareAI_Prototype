"""Live report 2026-11-18: voice calls did not work.

- Spoken English showed its transcript but was never answered: the server also had to wait for the browser's
  ``vad_quiet`` (fixed in static/vad.js), and both Vosk recognizers decoded every 16 ms frame in its own worker-thread
  hop, so the call ran at about real time and fell seconds behind. Vosk now decodes 100 ms at a time.
- Spoken Vietnamese came out as English: the call language was fixed for good by the first word ("hello" / an
  unclear "alô"), and every later Vietnamese line went to the English model. The other recognizer now keeps
  listening and the call follows a caller who clearly speaks the other language.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from voxcare.locales import EN, VI, should_switch
from voxcare.providers.asr import VOSK_DECODE_BYTES, LanguageDetectingAsr, VoskConnection


# --- the switch rule (calibrated on Piper speech through both Vosk models) ---------------------------------------
@pytest.mark.parametrize(
    ("current", "current_text", "other", "other_text"),
    [
        # Vietnamese requests on a call fixed to English: the English model hears noise
        (EN, "things like bow hang mice that you they now", VI, "chính sách bảo hành máy giặt như thế nào"),
        (EN, "the chattel hi don't hang quarto down ago", VI, "nước cho câu hỏi đơn hàng của tôi đang ở đâu"),
        (EN, "the now people that took the in one", VI, "khi nào thì tôi nhận được tiền hoạch"),
        (EN, "that look at inventive and", VI, "thực khách nhân viên tư vấn"),
        # English requests on a call fixed to Vietnamese
        (VI, "vào hè gây ra", EN, "hello where is my order"),
        (VI, "bởi quá chú ơi mày chỉ vì", EN, "i want to return my tv"),
        (VI, "theo bi sắt kỳ quy định", EN, "can i speak to an agent"),
        (VI, "thứ hai phân tích cận sâu leo cao su", EN, "do you have any discounts on air conditioners"),
    ],
)
def test_a_clear_request_in_the_other_language_switches_the_call(current, current_text, other, other_text):
    assert should_switch(current, current_text, other, other_text)


@pytest.mark.parametrize(
    ("current", "current_text", "other", "other_text"),
    [
        # Vietnamese the Vietnamese model misheard; the English model's noise has function words, no content
        (VI, "du lịch như xã bằng nhiều", EN, "like know is that are you"),
        (VI, "đến hàng hóa đi một ngành công nghiệp gái của tôi sau trượt", EN, "then then why would it would man"),
        # short answers and fillers never switch, whichever way they are heard
        (VI, "được", EN, "that do"),
        (VI, "mua vé", EN, "the leader"),
        (EN, "yes please", VI, "giá sách thì"),
        (EN, "no thanks", VI, "nước pháp"),
        (EN, "hello", VI, "hơn"),
        # an English call: the Vietnamese model's reading of English is noise
        (EN, "i want to return my tv", VI, "bởi quá chú ơi mày chỉ vì"),
        (EN, "what is the warranty policy for washing machines", VI, "vô địch sau ba lần chị hồng sĩ phụ khoa"),
    ],
)
def test_misheard_lines_and_short_answers_never_switch_the_call(current, current_text, other, other_text):
    assert not should_switch(current, current_text, other, other_text)


# --- the detecting recognizer follows the caller ------------------------------------------------------------------
class _LiveRecognizer:
    """A streaming recognizer the test drives: partials while it hears, a final at its own endpoint or on finalize."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.hearing = ""
        self.finals = 0
        self.audio = 0
        self.closed = False

    async def connect(self) -> None:
        return None

    async def send_audio(self, pcm16: bytes) -> None:
        self.audio += 1

    async def hear(self, text: str) -> None:
        self.hearing = text
        await self.queue.put({"type": "transcript", "text": text, "is_final": False})

    async def endpoint(self) -> None:
        text, self.hearing = self.hearing, ""
        self.finals += 1
        await self.queue.put({"type": "transcript", "text": text, "is_final": True, "start": float(self.finals)})

    async def finalize(self) -> None:
        if self.hearing:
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


async def _following(initial_locale: str | None = None):  # type: ignore[no-untyped-def]
    en, vi = _LiveRecognizer(), _LiveRecognizer()
    decided: list[tuple[str, bool]] = []

    async def on_locale(locale: str, evidence: bool) -> None:
        decided.append((locale, evidence))

    asr = LanguageDetectingAsr(
        {EN: en, VI: vi},
        on_locale=on_locale,
        default_locale=VI,
        settle_s=0.2,
        idle_settle_s=0.05,
        switch_settle_s=0.2,
        follow_language=True,
        initial_locale=initial_locale,
    )
    await asr.connect()
    texts: list[str] = []

    async def collect() -> None:
        async for event in asr.events():
            if event.get("type") == "transcript" and event.get("is_final"):
                texts.append(str(event["text"]))

    return asr, en, vi, decided, texts, asyncio.create_task(collect())


async def test_a_call_opened_with_hello_follows_the_caller_into_vietnamese_and_back():
    asr, en, vi, decided, texts, collector = await _following()

    await en.hear("hello")
    await vi.hear("hơn")
    await en.endpoint()
    await _until(lambda: texts == ["hello"])
    assert decided == [(EN, True)] and asr.locale == EN
    assert not vi.closed  # the Vietnamese recognizer keeps listening

    await asr.send_audio(b"\x00" * 512)
    assert en.audio == vi.audio == 1  # both hear the call

    # The caller goes on in Vietnamese. The English model's final comes first; the Vietnamese one is finalized on
    # the same words and its reading is what the call answers.
    await vi.hear("chính sách bảo hành máy giặt như thế nào")
    await en.hear("things like bow hang mice that you they now")
    await en.endpoint()
    await _until(lambda: len(texts) == 2)
    assert texts[1] == "chính sách bảo hành máy giặt như thế nào"
    assert decided[-1] == (VI, True) and asr.locale == VI

    # And back to English: the English recognizer is now the one listening alongside.
    await en.hear("i want to return my tv")
    await vi.hear("bởi quá chú ơi mày chỉ vì")
    await vi.endpoint()
    await _until(lambda: len(texts) == 3)
    assert texts[2] == "i want to return my tv"
    assert decided[-1] == (EN, True) and asr.locale == EN
    assert not en.closed and not vi.closed

    await asr.close()
    await collector


async def test_a_short_answer_in_the_other_language_keeps_the_call_where_it_is():
    asr, en, vi, decided, texts, collector = await _following()
    await en.hear("hello where is my order")
    await vi.hear("vào hè gây ra")
    await en.endpoint()
    await _until(lambda: len(texts) == 1)

    await vi.hear("được")
    await en.hear("that do")
    await en.endpoint()
    await _until(lambda: len(texts) == 2)
    assert texts[1] == "that do" and asr.locale == EN
    assert decided == [(EN, True)]
    await asr.close()
    await collector


async def test_a_known_language_is_kept_without_a_second_announcement():
    """A second microphone start in a Vietnamese call: Vietnamese at once, and a misheard line stays Vietnamese."""
    asr, en, vi, decided, texts, collector = await _following(initial_locale=VI)
    assert asr.locale == VI and decided == []

    await en.hear("like know is that are you")
    await vi.hear("du lịch như xã bằng nhiều")
    await vi.endpoint()
    await _until(lambda: len(texts) == 1)
    assert texts == ["du lịch như xã bằng nhiều"] and asr.locale == VI and decided == []
    await asr.close()
    await collector


async def test_without_following_the_other_recognizer_is_closed_as_before():
    en, vi = _LiveRecognizer(), _LiveRecognizer()
    asr = LanguageDetectingAsr({EN: en, VI: vi}, initial_locale=EN)
    await asr.connect()
    assert asr.locale == EN and vi.closed and not en.closed
    await asr.close()


# --- Vosk decodes in 100 ms blocks ---------------------------------------------------------------------------------
class _CountingRecognizer:
    def __init__(self) -> None:
        self.blocks: list[int] = []
        self.partials = 0

    def AcceptWaveform(self, pcm: bytes) -> bool:
        self.blocks.append(len(pcm))
        return False

    def PartialResult(self) -> str:
        self.partials += 1
        return json.dumps({"partial": "where is"})

    def Result(self) -> str:
        return json.dumps({"text": ""})

    def FinalResult(self) -> str:
        return json.dumps({"text": "where is my order"})


async def test_vosk_decodes_whole_blocks_and_flushes_the_tail_on_finalize():
    recognizer = _CountingRecognizer()
    connection = VoskConnection(model_path="unused", recognizer_factory=lambda _path: recognizer)
    await connection.connect()
    for _ in range(10):  # 10 browser frames of 16 ms = 5120 bytes
        await connection.send_audio(b"\x00" * 512)
    assert recognizer.blocks == [3584]  # one decode for the first 112 ms, not seven
    assert all(size >= VOSK_DECODE_BYTES for size in recognizer.blocks)
    await connection.finalize()
    assert sum(recognizer.blocks) == 5120  # the buffered tail is decoded before the final
    await connection.close()
    events = [event async for event in connection.events()]
    finals = [event["text"] for event in events if event.get("is_final")]
    assert finals == ["where is my order"]


async def test_vosk_partials_are_rate_limited():
    recognizer = _CountingRecognizer()
    connection = VoskConnection(model_path="unused", recognizer_factory=lambda _path: recognizer)
    await connection.connect()
    for _ in range(20):  # 20 blocks of 100 ms, sent faster than real time
        await connection.send_audio(b"\x00" * VOSK_DECODE_BYTES)
    assert len(recognizer.blocks) == 20
    assert recognizer.partials < 5  # at most one partial per 150 ms of wall time
    await connection.close()


# --- the speech models load at start-up ---------------------------------------------------------------------------
async def test_speech_preload_only_runs_for_the_offline_recognizer(monkeypatch):
    from voxcare.http import bootstrap

    monkeypatch.setenv("VOXCARE_ASR_PROVIDER", "deepgram")
    assert bootstrap.start_speech_preload() is None
    monkeypatch.setenv("VOXCARE_ASR_PROVIDER", "vosk")
    monkeypatch.setenv("VOXCARE_PRELOAD_SPEECH", "off")
    assert bootstrap.start_speech_preload() is None


def test_preload_skips_models_that_are_not_configured(monkeypatch):
    from voxcare.providers import asr

    monkeypatch.setenv("VOXCARE_ASR_PROVIDER", "vosk")
    monkeypatch.delenv("VOXCARE_VOSK_MODEL", raising=False)
    monkeypatch.delenv("VOXCARE_VOSK_MODEL_VI", raising=False)
    assert asr.preload_vosk_models() == []


# --- the caller's quiet asks the recognizer for its reading ---------------------------------------------------------
class _QuietBoundary:
    def __init__(self) -> None:
        self.observations: list[str] = []

    async def record_observation(self, session_id: str, kind: str, **fields: object) -> None:
        self.observations.append(kind)


class _FinalizingAsr:
    def __init__(self, fail: bool = False) -> None:
        self.finalized = 0
        self.fail = fail

    async def finalize(self) -> None:
        self.finalized += 1
        if self.fail:
            raise RuntimeError("recognizer gone")


def _quiet_connection(monkeypatch, asr: _FinalizingAsr):  # type: ignore[no-untyped-def]
    from voxcare.voice import connection as voice_connection

    scheduled: list[object] = []
    monkeypatch.setattr(voice_connection, "schedule_after_quiet", lambda state, evaluate: scheduled.append(evaluate))
    boundary = _QuietBoundary()
    conn = voice_connection.VoiceConnection(boundary=boundary, session_id="SES-test", websocket=None)  # type: ignore[arg-type]
    conn.state.asr = asr
    return conn, boundary, scheduled


async def test_the_callers_quiet_asks_the_recognizer_for_its_final(monkeypatch):
    """Vosk does not endpoint on its own in a noisy room: without this the turn waited for the 30 s hold deadline."""
    asr = _FinalizingAsr()
    conn, boundary, scheduled = _quiet_connection(monkeypatch, asr)
    conn.state.apply_transcript("where is my", is_final=False, segment_id=None)
    await conn.on_vad_quiet({"silence_ms": 650.4})
    assert asr.finalized == 1
    assert boundary.observations == ["local_vad_quiet"] and len(scheduled) == 1

    # A final is already in and nothing is pending: nothing more to ask for.
    conn.state.apply_transcript("where is my order", is_final=True, segment_id=1.0)
    conn.state.asr_final = True
    await conn.on_vad_quiet({"silence_ms": 700})
    assert asr.finalized == 1 and len(scheduled) == 2


async def test_a_failed_finalize_still_lets_the_turn_be_judged(monkeypatch):
    asr = _FinalizingAsr(fail=True)
    conn, _boundary, scheduled = _quiet_connection(monkeypatch, asr)
    conn.state.apply_transcript("hello", is_final=False, segment_id=None)
    await conn.on_vad_quiet({"silence_ms": 650})
    assert asr.finalized == 1 and len(scheduled) == 1
