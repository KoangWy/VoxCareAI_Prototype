"""Live report 2026-11-20: after switching speech recognition to Deepgram, replies stopped being heard.

Deepgram closes a live stream that gets neither audio nor a KeepAlive for about 10 s (NET-0001). Caller audio is
withheld while the assistant speaks, so the greeting starved both streams: the call showed ASR_STREAM_FAILED, the
next mic frame hit the closed socket and tore the voice connection down without a close code (1006), and a shadow
recognizer's closed stream failed every later frame. The adapter now sends KeepAlive (test_speech_adapters.py);
these tests cover what happens when a stream is lost anyway.
"""

from __future__ import annotations

import asyncio
from queue import Queue

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import voxcare.app as api
from voxcare import providers as voxcare_providers
from voxcare.locales import EN, VI
from voxcare.providers.asr import LanguageDetectingAsr


class _Recognizer:
    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.audio = 0
        self.dead = False
        self.closed = False

    async def connect(self) -> None:
        return None

    async def send_audio(self, pcm16: bytes) -> None:
        if self.dead:
            raise ConnectionError("received 1011 (internal error) NET-0001")
        self.audio += 1

    async def finalize(self) -> None:
        return None

    async def events(self):  # type: ignore[no-untyped-def]
        while True:
            item = await self.queue.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        self.closed = True
        await self.queue.put(None)


async def _english_call_following_language():  # type: ignore[no-untyped-def]
    en, vi = _Recognizer(), _Recognizer()

    async def on_locale(locale: str, evidence: bool) -> None:
        return None

    asr = LanguageDetectingAsr(
        {EN: en, VI: vi}, on_locale=on_locale, default_locale=EN, follow_language=True, initial_locale=EN
    )
    await asr.connect()
    return asr, en, vi


async def test_a_shadow_recognizer_whose_stream_closed_is_dropped_and_the_call_keeps_listening():
    asr, en, vi = await _english_call_following_language()
    vi.dead = True  # the provider closed the shadow's stream; its pump has not seen the end yet

    await asr.send_audio(b"\x00\x00")  # must not fail the call's frame
    await asr.send_audio(b"\x00\x00")

    assert en.audio == 2
    assert VI not in asr.connections
    assert vi.closed
    await asr.close()


async def test_the_call_recognizer_whose_stream_closed_still_reports_the_failure():
    asr, en, _vi = await _english_call_following_language()
    en.dead = True

    with pytest.raises(ConnectionError):
        await asr.send_audio(b"\x00\x00")
    await asr.close()


class _SocketASR:
    """The single-locale recognizer a voice-socket test drives from the test thread."""

    def __init__(self) -> None:
        self.queue: Queue = Queue()
        self.dead = False

    async def connect(self) -> None:
        return None

    async def send_audio(self, frame: bytes) -> None:
        if self.dead:
            raise ConnectionError("received 1011 (internal error) NET-0001")

    async def finalize(self) -> None:
        return None

    async def close(self) -> None:
        self.queue.put(None)

    async def events(self):  # type: ignore[no-untyped-def]
        while True:
            event = await asyncio.to_thread(self.queue.get)
            if event is None:
                return
            yield event


class _SilentTTS:
    @classmethod
    def from_env(cls, *_):  # type: ignore[no-untyped-def]
        return cls()

    async def stream(self, text):  # type: ignore[no-untyped-def]
        yield b"\x00\x00"


def _close_code_after(socket, limit: int = 30) -> tuple[int, list[dict]]:  # type: ignore[no-untyped-def]
    seen: list[dict] = []
    for _ in range(limit):
        try:
            seen.append(socket.receive_json())
        except WebSocketDisconnect as closed:
            return closed.code, seen
    raise AssertionError(f"socket stayed open; saw {[item.get('type') for item in seen]}")


@pytest.fixture
def voice_asr(monkeypatch):  # type: ignore[no-untyped-def]
    asr = _SocketASR()
    monkeypatch.setattr(voxcare_providers.DeepgramConnection, "from_env", lambda *_: asr)
    monkeypatch.setattr(voxcare_providers.ElevenLabsTTS, "from_env", _SilentTTS.from_env)
    monkeypatch.setenv("VOXCARE_TURN_MODE", "baseline")
    return asr


def _started(client):  # type: ignore[no-untyped-def]
    session = client.post("/api/sessions").json()
    socket = client.websocket_connect(f"/ws/sessions/{session['session_id']}?token={session['token']}")
    return socket


def test_a_mic_frame_for_a_closed_recognizer_ends_the_socket_with_a_retryable_code(voice_asr):
    with TestClient(api.app) as client, _started(client) as socket:
        assert socket.receive_json()["type"] == "session"
        socket.send_json({"type": "start", "sample_rate": 16_000, "channels": 1, "encoding": "pcm_s16le"})
        assert socket.receive_json()["type"] == "voice_started"
        voice_asr.dead = True
        socket.send_bytes(b"\x00\x00\x01\x00")

        code, seen = _close_code_after(socket)

    assert code == 1011  # retryable: the client reconnects with a fresh start instead of a dead call
    assert {"type": "provider_unavailable", "provider": "asr", "error": "ASR_STREAM_FAILED"} in seen


def test_a_recognizer_stream_that_ends_on_its_own_ends_the_socket_for_a_reconnect(voice_asr):
    with TestClient(api.app) as client, _started(client) as socket:
        assert socket.receive_json()["type"] == "session"
        socket.send_json({"type": "start", "sample_rate": 16_000, "channels": 1, "encoding": "pcm_s16le"})
        assert socket.receive_json()["type"] == "voice_started"
        voice_asr.queue.put({"type": "provider_error", "error_type": "ConnectionClosedError"})
        voice_asr.queue.put(None)  # the provider closed the stream

        code, seen = _close_code_after(socket)

    assert code == 1011
    assert any(item.get("error") == "ASR_STREAM_FAILED" for item in seen)
