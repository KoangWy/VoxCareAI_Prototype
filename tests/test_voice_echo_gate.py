"""Live report 2026-11-18: Vietnamese voice calls were not understood.

The microphone kept streaming while the opening played, so the recognizers heard the assistant's own voice: a
bilingual opening ("Xin chào ... For English, just say hello.") gave both languages evidence, the call could lock to
English and the caller's Vietnamese then went to the English model. Fixes covered here:

- the undecided opening is one English line (owner decision), with no second-language invite;
- half-duplex calls keep the assistant's echo away from the recognizer until playback (plus a tail) is over;
- a recognizer closed while a frame is decoding (language just chosen) ends quietly instead of failing the stream.
"""

from __future__ import annotations

import asyncio
import re

import pytest

from voxcare.domain import copy
from voxcare.providers.asr import VoskConnection, choose_alternative
from voxcare.session.vi_gloss import normalize_vietnamese_brands
from voxcare.voice import connection as voice_connection
from voxcare.voice.connection import ECHO_TAIL_MS, VoiceConnection
from voxcare.voice.dispatch import speak_line
from voxcare.voice.state import monotonic_ms

VIETNAMESE_LETTERS = re.compile(r"[ăâđêôơưàáảãạèéẻẽẹìíỉĩịòóỏõọùúủũụỳýỷỹỵ]", re.IGNORECASE)


# --- the opening ------------------------------------------------------------------------------------------------
def test_an_undecided_call_is_greeted_in_english_only():
    assert copy.greeting_lines(None) == [("en-US", copy.GREETING)]
    assert copy.greeting_for(None) == copy.GREETING
    assert not VIETNAMESE_LETTERS.search(copy.greeting_for(None))


def test_a_decided_call_is_greeted_in_its_own_language():
    assert copy.greeting_lines("vi-VN") == [("vi-VN", copy.GREETING_VI)]
    assert copy.greeting_lines("en-US") == [("en-US", copy.GREETING)]


# --- the echo gate ----------------------------------------------------------------------------------------------
class _Recorder:
    def __init__(self) -> None:
        self.frames: list[bytes] = []

    async def send_audio(self, frame: bytes) -> None:
        self.frames.append(frame)


def _connection(barge_in: str = "off") -> tuple[VoiceConnection, _Recorder]:
    conn = VoiceConnection(boundary=None, session_id="SES-test", websocket=None)  # type: ignore[arg-type]
    recorder = _Recorder()
    conn.state.asr = recorder
    conn.state.barge_in = barge_in
    return conn, recorder


async def test_mic_frames_are_kept_from_the_recognizer_while_the_assistant_is_heard():
    conn, recorder = _connection()
    conn.state.playback_until_ms = monotonic_ms() + 5_000
    assert await conn.on_binary(b"\x01\x00" * 320) is True
    assert recorder.frames == []
    assert conn.state.echo_frames_dropped == 1


async def test_the_gate_covers_a_short_tail_after_playback(monkeypatch):
    conn, recorder = _connection()
    now = monotonic_ms()
    conn.state.playback_until_ms = now
    monkeypatch.setattr(voice_connection, "monotonic_ms", lambda: now + ECHO_TAIL_MS - 1)
    await conn.on_binary(b"\x00" * 640)
    assert recorder.frames == []
    monkeypatch.setattr(voice_connection, "monotonic_ms", lambda: now + ECHO_TAIL_MS)
    await conn.on_binary(b"\x00" * 640)
    assert len(recorder.frames) == 1


async def test_a_caller_onset_retires_the_audio_and_opens_the_gate():
    conn, recorder = _connection()
    conn.state.playback_until_ms = monotonic_ms() + 5_000
    conn.state.retire_audio()  # what an off-mode vad_speech_start does
    await conn.on_binary(b"\x00" * 640)
    assert len(recorder.frames) == 1


async def test_semantic_barge_in_keeps_streaming_for_the_judge():
    conn, recorder = _connection("semantic")
    conn.state.playback_until_ms = monotonic_ms() + 5_000
    await conn.on_binary(b"\x00" * 640)
    assert len(recorder.frames) == 1


class _Boundary:
    async def record_observation(self, *_args, **_kwargs) -> None:
        return None

    async def get_session(self, _session_id):  # type: ignore[no-untyped-def]
        return object()


class _TwoSecondVoice:
    async def stream(self, _text):  # type: ignore[no-untyped-def]
        for _ in range(4):
            yield b"\x00" * 16_000  # 0.5 s of 16 kHz PCM16


async def test_speaking_sets_the_gate_to_the_end_of_real_time_playback():
    from voxcare.voice.state import VoiceState

    state = VoiceState()
    state.tts = _TwoSecondVoice()

    async def ignore(_payload) -> None:  # type: ignore[no-untyped-def]
        return None

    before = monotonic_ms()
    await speak_line(_Boundary(), ignore, ignore, "SES-test", state, "greeting", copy.GREETING)
    after = monotonic_ms()
    assert before + 2_000 <= state.playback_until_ms <= after + 2_000


# --- the recognizer close race ----------------------------------------------------------------------------------
class _ClosingRecognizer:
    """Decodes one frame while the call's language is chosen and this recognizer is closed."""

    def __init__(self, connection_ref: list[VoskConnection]) -> None:
        self.ref = connection_ref

    def AcceptWaveform(self, _pcm: bytes) -> bool:
        asyncio.run_coroutine_threadsafe(self.ref[0].close(), self.loop).result()
        return True

    def Result(self) -> str:
        return '{"text": "xin chào"}'

    def PartialResult(self) -> str:
        return '{"partial": ""}'


async def test_a_recognizer_closed_mid_frame_ends_quietly():
    ref: list[VoskConnection] = []
    recognizer = _ClosingRecognizer(ref)
    recognizer.loop = asyncio.get_running_loop()  # type: ignore[attr-defined]
    connection = VoskConnection(model_path="unused", recognizer_factory=lambda _path: recognizer)
    ref.append(connection)
    await connection.connect()
    await connection.send_audio(b"\x00" * 3_200)  # one decode block (100 ms)
    events = [event async for event in connection.events()]
    assert events == []  # no provider_error, no transcript from a closed recognizer


# --- Vietnamese brand names from the recognizer -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("cho tôi hỏi bảo hành tivi sam sung", "cho tôi hỏi bảo hành tivi Samsung"),
        ("tủ lạnh xâm xung", "tủ lạnh Samsung"),
        ("máy giặt pa na sô níc", "máy giặt Panasonic"),
        ("tủ lạnh tô si ba", "tủ lạnh Toshiba"),
        ("máy giặt e léc trô lúc", "máy giặt Electrolux"),
        ("tivi lờ giê 55 inch", "tivi LG 55 inch"),
        ("tôi đi sầm sơn", "tôi đi sầm sơn"),  # ordinary Vietnamese stays as it is
        ("anh lo gì", "anh lo gì"),
    ],
)
def test_brands_spelled_out_by_the_vietnamese_recognizer_are_written_as_brands(heard, expected):
    assert normalize_vietnamese_brands(heard) == expected


def test_the_vietnamese_n_best_prefers_the_reading_with_a_voxcom_brand():
    result = {"alternatives": [{"text": "cư sầm sơn"}, {"text": "từ samsung"}, {"text": "thư samsung"}]}
    assert choose_alternative(result, "vi-VN") == "từ Samsung"
    assert choose_alternative({"text": "xin chào"}, "vi-VN") == "xin chào"
