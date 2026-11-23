"""Phone line: μ-law codec, caller VAD, Twilio signature/TwiML, and whole calls over a fake carrier.

No network and no paid provider: the recognizers and voices are scripted fakes that still hear (and speak) the
real decoded audio, the conversation is the offline keyword planner, the turn judge is the baseline rule.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import json
import math
import sys
import time
from array import array
from collections.abc import Callable
from typing import ClassVar
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from support import make_runtime

import voxcare.app as api
from voxcare.locales import EN, VI
from voxcare.providers.keyword import KeywordPlanner
from voxcare.session.boundary import SessionBoundary
from voxcare.telephony import codec
from voxcare.telephony.bridge import MARK_END, MARK_START, CallBridge
from voxcare.telephony.config import load_telephony_settings
from voxcare.telephony.twilio import (
    connect_stream_twiml,
    issue_stream_token,
    twilio_signature,
    valid_twilio_signature,
    verify_stream_token,
)
from voxcare.telephony.vad import CallerVad, frame_rms
from voxcare.turns import BaselineTurnJudge, TurnController
from voxcare.voice import connection as voice_connection

AUTH_TOKEN = "test-twilio-auth-token"


# --- audio helpers -------------------------------------------------------------------------------------------------
def _pcm(samples: list[int]) -> bytes:
    data = array("h", samples)
    if sys.byteorder != "little":
        data.byteswap()
    return data.tobytes()


def _samples(pcm: bytes) -> array:  # type: ignore[type-arg]
    data = array("h")
    data.frombytes(pcm)
    if sys.byteorder != "little":
        data.byteswap()
    return data


def _tone(freq: float, ms: int, rate: int, amplitude: int = 8000) -> list[int]:
    return [round(amplitude * math.sin(2 * math.pi * freq * i / rate)) for i in range(rate * ms // 1000)]


def _snr_db(reference: list[int], measured: array, lag: int) -> float:  # type: ignore[type-arg]
    span = range(200, len(reference) - 200)
    signal = sum(reference[i] ** 2 for i in span)
    noise = sum((measured[i + lag] - reference[i]) ** 2 for i in span)
    return 10 * math.log10(signal / max(noise, 1))


SPEECH_FRAME = codec.pcm16_to_ulaw(_pcm(_tone(700, 20, 8000)))  # 20 ms of "voice" as the carrier sends it
SILENCE_FRAME = b"\xff" * 160  # μ-law zero


# --- codec ---------------------------------------------------------------------------------------------------------
def test_every_ulaw_code_survives_a_round_trip():
    pcm = codec.ulaw_to_pcm16(bytes(range(256)))
    back = codec.pcm16_to_ulaw(pcm)
    # 0x7F and 0xFF both mean zero; every other code maps back to itself
    assert [b if b != 0x7F else 0xFF for b in back] == [b if b != 0x7F else 0xFF for b in range(256)]


def test_pcm_through_ulaw_keeps_the_signal_within_g711_quantization():
    samples = list(range(-32_000, 32_000, 97))
    decoded = _samples(codec.ulaw_to_pcm16(codec.pcm16_to_ulaw(_pcm(samples))))
    for original, value in zip(samples, decoded, strict=True):
        assert abs(original - value) <= max(8, abs(original) // 16)
    assert codec.pcm16_to_ulaw(_pcm([32_767, -32_768])) == bytes([0x80, 0x00])  # clipped, never wrapped


@pytest.mark.parametrize(("freq", "min_snr_db"), [(300, 60), (1000, 35), (2000, 15)])
def test_8k_to_16k_and_back_preserves_phone_band_speech(freq, min_snr_db):
    reference = _tone(freq, 500, 8000)
    up = codec.Upsampler8to16().process(_pcm(reference))
    assert len(up) == 2 * len(reference) * 2  # twice the samples, two bytes each
    back = _samples(codec.Downsampler16to8().process(up))
    assert _snr_db(reference, back, lag=3) > min_snr_db  # the short filters roll off towards 4 kHz


def test_downsampling_rejects_energy_above_the_phone_band():
    hiss = _tone(6000, 200, 16_000)  # would alias to 2 kHz without the low-pass
    out = _samples(codec.Downsampler16to8().process(_pcm(hiss)))
    assert max(abs(s) for s in out[10:]) < 0.25 * 8000


def test_converters_are_stateful_across_chunks_of_any_size():
    voice = _pcm(_tone(440, 300, 16_000))
    whole = codec.OutboundAudio().convert(voice)
    chunked_converter = codec.OutboundAudio()
    cuts = [0, 1, 2, 333, 1001, 4096, 7777, len(voice)]  # odd byte counts split samples in half
    chunked = b"".join(chunked_converter.convert(voice[a:b]) for a, b in itertools.pairwise(cuts))
    assert chunked == whole

    ulaw = codec.pcm16_to_ulaw(_pcm(_tone(440, 300, 8000)))
    inbound_whole = codec.InboundAudio().convert(ulaw)
    inbound = codec.InboundAudio()
    assert b"".join(inbound.convert(ulaw[i : i + 160]) for i in range(0, len(ulaw), 160)) == inbound_whole


# --- caller VAD ----------------------------------------------------------------------------------------------------
def _run_vad(frames: list[bytes], **kwargs):  # type: ignore[no-untyped-def]
    vad, events, clock = CallerVad(), [], 0.0
    inbound = codec.InboundAudio()
    for frame in frames:
        events += vad.process(frame_rms(inbound.convert(frame)), at_ms=clock, frame_ms=20, **kwargs)
        clock += 20
    return events


def test_vad_opens_after_sustained_speech_and_reports_quiet_after_silence():
    events = _run_vad([SILENCE_FRAME] * 25 + [SPEECH_FRAME] * 30 + [SILENCE_FRAME] * 40)
    assert [e.kind for e in events] == ["speech_start", "quiet"]
    start, quiet = events
    assert 600 < start.at_ms <= 640  # 500 ms of silence, then the 110 ms hold
    assert 1100 <= quiet.speech_end_ms <= 1120 and quiet.silence_ms >= 650  # end of the last voiced frame


def test_vad_ignores_a_click_and_bridges_a_short_dip():
    assert _run_vad([SILENCE_FRAME] * 10 + [SPEECH_FRAME] * 2 + [SILENCE_FRAME] * 10) == []
    dip = [SPEECH_FRAME] * 4 + [SILENCE_FRAME] * 2 + [SPEECH_FRAME] * 4 + [SILENCE_FRAME] * 40
    assert [e.kind for e in _run_vad([SILENCE_FRAME] * 10 + dip)] == ["speech_start", "quiet"]


def test_vad_holds_off_just_after_the_assistant_starts_talking():
    frames = [SILENCE_FRAME] * 5 + [SPEECH_FRAME] * 8
    assert _run_vad(frames, agent_speaking=True, agent_since_ms=0) == []  # inside the 350 ms refractory window


# --- Twilio webhook security ---------------------------------------------------------------------------------------
def test_signature_matches_twilios_published_example():
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": "+14158675309",
        "Digits": "1234",
        "From": "+14158675309",
        "To": "+18005551212",
    }
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    assert twilio_signature(url, params.items(), "12345") == "RSOYDt4T1cUTdK1PDd93/VVr8B8="
    assert valid_twilio_signature(url, list(params.items()), "RSOYDt4T1cUTdK1PDd93/VVr8B8=", "12345")
    tampered = [*params.items(), ("To", "+18005550000")]
    assert not valid_twilio_signature(url, tampered, "RSOYDt4T1cUTdK1PDd93/VVr8B8=", "12345")
    assert not valid_twilio_signature(url, list(params.items()), None, "12345")
    assert not valid_twilio_signature(url, list(params.items()), "RSOYDt4T1cUTdK1PDd93/VVr8B8=", "")


def test_signature_accepts_the_default_port_spelled_out_or_not():
    params = [("CallSid", "CA1")]
    signed = twilio_signature("https://voice.example.com:443/telephony/twilio/voice", params, AUTH_TOKEN)
    assert valid_twilio_signature("https://voice.example.com/telephony/twilio/voice", params, signed, AUTH_TOKEN)


def test_stream_token_is_bound_to_the_call_and_expires():
    token = issue_stream_token("CA1", AUTH_TOKEN, now=1_000)
    assert verify_stream_token(token, "CA1", AUTH_TOKEN, now=1_050)
    assert not verify_stream_token(token, "CA2", AUTH_TOKEN, now=1_050)
    assert not verify_stream_token(token, "CA1", "another-account", now=1_050)
    assert not verify_stream_token(token, "CA1", AUTH_TOKEN, now=1_000 + 121)
    assert not verify_stream_token(None, "CA1", AUTH_TOKEN, now=1_050)
    assert not verify_stream_token("garbage", "CA1", AUTH_TOKEN, now=1_050)


def test_twiml_connects_the_call_to_the_media_stream_with_no_language_menu():
    twiml = connect_stream_twiml("wss://voice.example.com/telephony/twilio/media?a=1&b=<2>", "1.abc")
    assert twiml.startswith('<?xml version="1.0" encoding="UTF-8"?><Response><Connect><Stream url=')
    assert 'url="wss://voice.example.com/telephony/twilio/media?a=1&amp;b=&lt;2&gt;"' in twiml
    assert '<Parameter name="token" value="1.abc"/>' in twiml
    assert "<Gather" not in twiml and "<Say" not in twiml


def test_settings_default_to_off_without_an_auth_token():
    settings = load_telephony_settings({})
    assert not settings.enabled and settings.caller_verified and not settings.half_duplex and settings.max_calls == 20
    tuned = load_telephony_settings(
        {
            "TWILIO_AUTH_TOKEN": " x ",
            "VOXCARE_TELEPHONY_PUBLIC_URL": "https://v.example.com/",
            "VOXCARE_TELEPHONY_CALLER_VERIFIED": "false",
            "VOXCARE_TELEPHONY_HALF_DUPLEX": "on",
            "VOXCARE_TELEPHONY_MAX_CALLS": "3",
        }
    )
    assert tuned.enabled and tuned.public_url == "https://v.example.com"
    assert not tuned.caller_verified and tuned.half_duplex and tuned.max_calls == 3


# --- fakes: carrier, recognizers, voices ---------------------------------------------------------------------------
class FakeCarrier:
    """A carrier media stream: records what the bridge sends and plays it back on demand."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []
        self.unplayed: list[tuple[str, object]] = []

    async def send_audio(self, ulaw: bytes) -> None:
        self.sent.append(("media", ulaw))
        self.unplayed.append(("media", ulaw))

    async def send_mark(self, name: str) -> None:
        self.sent.append(("mark", name))
        self.unplayed.append(("mark", name))

    async def clear(self) -> None:
        self.sent.append(("clear", None))

    def play(self) -> list[str]:
        """Everything queued has played: the marks the carrier reports back, in order."""
        marks = [str(name) for kind, name in self.unplayed if kind == "mark"]
        self.unplayed.clear()
        return marks

    def count(self, kind: str) -> int:
        return sum(1 for item, _ in self.sent if item == kind)


class ScriptedRecognizer:
    """Hears the decoded call audio; at the end of each burst of voice, reports the next scripted utterance."""

    instances: ClassVar[list[ScriptedRecognizer]] = []

    def __init__(self, utterances: list[str]) -> None:
        self.utterances = list(utterances)
        self.queue: asyncio.Queue = asyncio.Queue()
        self.voiced_ms = 0.0
        self.quiet_ms = 0.0
        self.audio_bytes = 0
        self.closed = False
        ScriptedRecognizer.instances.append(self)

    async def connect(self) -> None:
        return None

    async def send_audio(self, pcm16: bytes) -> None:
        self.audio_bytes += len(pcm16)
        ms = len(pcm16) / 32  # 16 kHz PCM16
        if frame_rms(pcm16) > 0.02:
            self.voiced_ms += ms
            self.quiet_ms = 0.0
            return
        self.quiet_ms += ms
        if self.voiced_ms >= 200 and self.quiet_ms >= 300:
            self.voiced_ms = 0.0
            text = self.utterances.pop(0) if self.utterances else ""
            await self.queue.put({"type": "transcript", "text": text, "is_final": True, "speech_final": True})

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


class ToneVoice:
    """A TTS voice: 160 ms of tone per line, in two chunks; remembers what it was asked to say."""

    spoken: ClassVar[list[tuple[str, str]]] = []
    hold: ClassVar[asyncio.Event | None] = None  # set by a test to stall the reply mid-stream

    def __init__(self, locale: str) -> None:
        self.locale = locale

    async def stream(self, text: str):  # type: ignore[no-untyped-def]
        ToneVoice.spoken.append((self.locale, text))
        tone = _pcm(_tone(500, 80, 16_000, amplitude=6000))
        yield tone
        if ToneVoice.hold is not None:
            await ToneVoice.hold.wait()
        yield tone


@pytest.fixture
def phone_line(monkeypatch):  # type: ignore[no-untyped-def]
    """Fake speech for the voice session; ``script[locale]`` is what that recognizer will hear, in order."""
    script: dict[str, list[str]] = {}
    ScriptedRecognizer.instances = []
    ToneVoice.spoken = []
    ToneVoice.hold = None
    monkeypatch.setattr(
        voice_connection, "asr_connection_from_env", lambda locale=EN: ScriptedRecognizer(script[locale])
    )
    monkeypatch.setattr(voice_connection, "tts_from_env", lambda locale=EN: ToneVoice(locale))
    monkeypatch.setattr(
        voice_connection, "call_speech_locales", lambda locked=None: (locked,) if locked else tuple(script)
    )
    monkeypatch.setenv("VOXCARE_TURN_MODE", "baseline")
    monkeypatch.setenv("VOXCARE_BARGE_IN", "off")
    monkeypatch.setenv("VOXCARE_VOICE_GREETING", "on")
    return script


async def _boundary() -> SessionBoundary:
    return SessionBoundary(
        dialogue_factory=KeywordPlanner,
        runtime=await make_runtime("memory"),
        turn_controller_factory=lambda: TurnController(BaselineTurnJudge()),
    )


async def _pump(bridge: CallBridge, carrier: FakeCarrier, until: Callable[[], bool], *, play: bool = True) -> None:
    """Keep the line open (silence, in real time) and play what the bridge sends, until ``until()`` holds."""
    deadline = time.monotonic() + 8
    while not until():
        assert time.monotonic() < deadline, f"timed out; server sent {bridge.server_messages}"
        await bridge.on_caller_audio(SILENCE_FRAME)
        if play:
            for mark in carrier.play():
                await bridge.on_mark(mark)
        await asyncio.sleep(0.01)


async def _say(bridge: CallBridge, carrier: FakeCarrier, voiced_ms: int = 600, *, play: bool = True) -> None:
    for _ in range(voiced_ms // 20):
        await bridge.on_caller_audio(SPEECH_FRAME)
        if play:
            for mark in carrier.play():
                await bridge.on_mark(mark)
        await asyncio.sleep(0)


async def _quiet(bridge: CallBridge, ms: int) -> None:
    for _ in range(ms // 20):
        await bridge.on_caller_audio(SILENCE_FRAME)


async def _trace(boundary: SessionBoundary, bridge: CallBridge) -> list[str]:
    return [str(event.get("event_type")) for event in (await boundary.session_trace(bridge.session_id) or ())]


def _pending_tasks(before: set[asyncio.Task]) -> set[asyncio.Task]:
    current = asyncio.current_task()
    return {task for task in asyncio.all_tasks() if task not in before and task is not current and not task.done()}


# --- whole calls through the bridge --------------------------------------------------------------------------------
async def test_a_phone_call_is_greeted_answered_and_hung_up_cleanly(phone_line, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", EN)
    phone_line[EN] = ["where is my order ORD-1002"]
    boundary = await _boundary()
    carrier = FakeCarrier()
    before = set(asyncio.all_tasks())

    bridge = await CallBridge.answer(boundary, carrier, carrier_name="fake", call_id="CA-test")
    await _pump(bridge, carrier, lambda: carrier.count("mark") >= 2)  # the greeting played to its end mark
    assert ToneVoice.spoken and ToneVoice.spoken[0][0] == EN
    greeting_audio = carrier.count("media")
    assert greeting_audio > 0 and all(len(ulaw) for kind, ulaw in carrier.sent if kind == "media")

    await _say(bridge, carrier)
    await _pump(bridge, carrier, lambda: "turn" in bridge.server_messages and carrier.count("mark") >= 4)
    history = await boundary.get_conversation_history(bridge.session_id)
    assert history[-1]["content"].startswith("Order ORD-1002 is in transit with GHN")
    assert carrier.count("media") > greeting_audio  # the answer went back down the line as μ-law
    marks = [name for kind, name in carrier.sent if kind == "mark"]
    assert marks[-2].startswith(MARK_START) and marks[-1].startswith(MARK_END)
    assert carrier.count("clear") == 0
    trace = await _trace(boundary, bridge)
    assert {"TELEPHONY_CALL_STARTED", "PLAYBACK_STARTED", "LOCAL_VAD_SPEECH_START", "LOCAL_VAD_QUIET"} <= set(trace)

    await bridge.on_dtmf("7")
    trace_events = await boundary.session_trace(bridge.session_id) or ()
    dtmf = [event for event in trace_events if event.get("event_type") == "TELEPHONY_DTMF"]
    assert dtmf and "digit" not in dtmf[0] and dtmf[0]["key_pressed"] is True  # a press is noted, never its digit

    await bridge.close("hangup")
    await bridge.close("hangup")  # a second hang-up report is harmless
    assert bridge.ended and bridge.end_reason == "hangup"
    assert all(recognizer.closed for recognizer in ScriptedRecognizer.instances)
    assert _pending_tasks(before) == set()


async def test_the_first_words_on_the_phone_choose_vietnamese(phone_line, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", VI)
    phone_line[EN] = ["the town see order or the one double two"]
    phone_line[VI] = ["xin chào đơn hàng ORD-1002 của tôi đang ở đâu"]
    boundary = await _boundary()
    carrier = FakeCarrier()
    before = set(asyncio.all_tasks())

    bridge = await CallBridge.answer(boundary, carrier, carrier_name="fake", call_id="CA-vi")
    await _pump(bridge, carrier, lambda: carrier.count("mark") >= 2)
    await _say(bridge, carrier)
    await _pump(bridge, carrier, lambda: "turn" in bridge.server_messages and carrier.count("mark") >= 4)

    assert "language_detected" in bridge.server_messages
    assert await boundary.get_locale(bridge.session_id) == VI
    history = await boundary.get_conversation_history(bridge.session_id)
    assert history[-1]["content"].startswith("Đơn hàng ORD-1002 đang được vận chuyển")
    assert ToneVoice.spoken[-1][0] == VI  # the Vietnamese voice reads the answer
    await bridge.close()
    assert _pending_tasks(before) == set()


async def test_caller_barge_in_clears_the_carrier_buffer(phone_line, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", EN)
    phone_line[EN] = ["where is my order ORD-1002", "never mind"]
    boundary = await _boundary()
    carrier = FakeCarrier()
    before = set(asyncio.all_tasks())
    bridge = await CallBridge.answer(boundary, carrier, carrier_name="fake", call_id="CA-barge")
    await _pump(bridge, carrier, lambda: carrier.count("mark") >= 2)

    ToneVoice.hold = asyncio.Event()  # the answer stalls after its first chunk: still talking
    await _say(bridge, carrier)
    await _pump(bridge, carrier, lambda: "turn" in bridge.server_messages and carrier.count("mark") >= 3)
    assert carrier.count("clear") == 0
    for mark in carrier.play():  # the reply starts playing on the phone
        await bridge.on_mark(mark)
    await _quiet(bridge, 400)  # past the echo hold-off at the start of the reply (carrier media clock)
    await _say(bridge, carrier, voiced_ms=300)  # the caller talks over the assistant
    assert carrier.count("clear") == 1
    audio_after_clear = carrier.count("media")
    ToneVoice.hold.set()  # the cancelled reply's next chunk must not reach the caller
    for _ in range(10):
        await bridge.on_caller_audio(SPEECH_FRAME)
        await asyncio.sleep(0.01)
    assert carrier.count("media") == audio_after_clear
    assert (await _trace(boundary, bridge)).count("LOCAL_VAD_SPEECH_START") == 2
    await bridge.close()
    assert _pending_tasks(before) == set()


async def test_hanging_up_mid_reply_leaves_nothing_running(phone_line, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", EN)
    phone_line[EN] = ["where is my order ORD-1002"]
    boundary = await _boundary()
    carrier = FakeCarrier()
    before = set(asyncio.all_tasks())
    bridge = await CallBridge.answer(boundary, carrier, carrier_name="fake", call_id="CA-hangup")
    ToneVoice.hold = asyncio.Event()  # the greeting never finishes
    await _pump(bridge, carrier, lambda: carrier.count("media") > 0)
    assert _pending_tasks(before)  # the stalled greeting is running
    await bridge.close("hangup")
    assert _pending_tasks(before) == set()
    sent = len(carrier.sent)
    await bridge.on_caller_audio(SPEECH_FRAME)  # late frames after hang-up are dropped
    assert len(carrier.sent) == sent


async def test_half_duplex_line_ignores_speech_while_the_assistant_talks(phone_line, monkeypatch):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", EN)
    phone_line[EN] = ["hello"]
    boundary = await _boundary()
    carrier = FakeCarrier()
    bridge = await CallBridge.answer(boundary, carrier, carrier_name="fake", call_id="CA-hd", half_duplex=True)
    ToneVoice.hold = asyncio.Event()
    await _pump(bridge, carrier, lambda: carrier.count("media") > 0)
    for mark in carrier.play():
        await bridge.on_mark(mark)
    await _quiet(bridge, 400)
    await _say(bridge, carrier, voiced_ms=400, play=False)
    assert carrier.count("clear") == 0
    assert "LOCAL_VAD_SPEECH_START" not in await _trace(boundary, bridge)
    await bridge.close()


async def test_a_line_without_speech_providers_ends_the_call(monkeypatch):
    def unavailable(locale=EN):  # type: ignore[no-untyped-def]
        from voxcare.providers import ProviderUnavailable

        raise ProviderUnavailable("ASR_NOT_CONFIGURED")

    monkeypatch.setattr(voice_connection, "asr_connection_from_env", unavailable)
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", EN)
    monkeypatch.setenv("VOXCARE_TURN_MODE", "baseline")
    bridge = await CallBridge.answer(await _boundary(), FakeCarrier(), carrier_name="fake", call_id="CA-none")
    assert bridge.ended and bridge.end_reason in {"speech_unavailable", "session_closed_1013"}
    await bridge.close()


# --- the Twilio routes over the app ----------------------------------------------------------------------------------
def _signed_post(client: TestClient, params: dict[str, str], *, url: str = "http://testserver/telephony/twilio/voice"):
    signature = twilio_signature(url, params.items(), AUTH_TOKEN)
    return client.post(
        "/telephony/twilio/voice",
        content=urlencode(params),
        headers={"content-type": "application/x-www-form-urlencoded", "x-twilio-signature": signature},
    )


def test_incoming_call_webhook_answers_with_a_signed_stream(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    params = {"CallSid": "CA42", "From": "+84900000000", "To": "+84280000000", "CallStatus": "ringing"}
    with TestClient(api.app) as client:
        response = _signed_post(client, params)
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/xml")
        assert '<Stream url="ws://testserver/telephony/twilio/media">' in response.text
        token = response.text.split('name="token" value="')[1].split('"')[0]
        assert verify_stream_token(token, "CA42", AUTH_TOKEN)
        assert "+849" not in response.text  # the caller's number is not echoed anywhere

        forged = client.post(
            "/telephony/twilio/voice",
            content=urlencode(params),
            headers={"content-type": "application/x-www-form-urlencoded", "x-twilio-signature": "bm9wZQ=="},
        )
        assert forged.status_code == 403

        monkeypatch.setenv("VOXCARE_TELEPHONY_PUBLIC_URL", "https://voice.example.com")
        public = _signed_post(client, params, url="https://voice.example.com/telephony/twilio/voice")
        assert public.status_code == 200
        assert '<Stream url="wss://voice.example.com/telephony/twilio/media">' in public.text
        assert _signed_post(client, params).status_code == 403  # signed for the internal URL, not the public one

        monkeypatch.setenv("VOXCARE_TELEPHONY_MAX_CALLS", "1")
        monkeypatch.setattr("voxcare.telephony.routes.active_calls", lambda: 1)
        busy = _signed_post(client, params, url="https://voice.example.com/telephony/twilio/voice")
        assert '<Reject reason="busy"/>' in busy.text


def test_webhook_is_off_without_an_auth_token(monkeypatch):
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    with TestClient(api.app) as client:
        response = client.post("/telephony/twilio/voice", content="CallSid=CA1")
        assert response.status_code == 503


def _start_event(call_sid: str, token: str) -> str:
    return json.dumps(
        {
            "event": "start",
            "sequenceNumber": "1",
            "streamSid": "MZ1",
            "start": {
                "streamSid": "MZ1",
                "callSid": call_sid,
                "tracks": ["inbound"],
                "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1},
                "customParameters": {"token": token},
            },
        }
    )


def _media(frame: bytes) -> str:
    return json.dumps(
        {
            "event": "media",
            "streamSid": "MZ1",
            "media": {"track": "inbound", "payload": base64.b64encode(frame).decode()},
        }
    )


def test_media_stream_rejects_a_socket_without_the_calls_token(monkeypatch, phone_line):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    phone_line[EN] = []
    with TestClient(api.app) as client, client.websocket_connect("/telephony/twilio/media") as socket:
        socket.send_text(json.dumps({"event": "connected", "protocol": "Call", "version": "1.0.0"}))
        socket.send_text(_start_event("CA7", issue_stream_token("CA-other", AUTH_TOKEN)))
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
        assert closed.value.code == 1008
    assert ScriptedRecognizer.instances == []  # no session, no recognizer


def test_a_twilio_media_stream_call_end_to_end(monkeypatch, phone_line):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", EN)
    monkeypatch.setattr(api.boundary, "dialogue_factory", KeywordPlanner)
    phone_line[EN] = ["where is my order ORD-1002"]
    with TestClient(api.app) as client, client.websocket_connect("/telephony/twilio/media") as socket:
        socket.send_text(json.dumps({"event": "connected", "protocol": "Call", "version": "1.0.0"}))
        socket.send_text(_start_event("CA9", issue_stream_token("CA9", AUTH_TOKEN)))

        def collect_until_mark(prefix: str) -> list[dict]:
            seen = []
            while True:
                message = json.loads(socket.receive_text())
                assert message["streamSid"] == "MZ1"
                seen.append(message)
                if message["event"] == "mark" and message["mark"]["name"].startswith(prefix):
                    return seen

        greeting = collect_until_mark(MARK_END)
        assert greeting[0]["event"] == "mark" and greeting[0]["mark"]["name"].startswith(MARK_START)
        assert any(m["event"] == "media" and base64.b64decode(m["media"]["payload"]) for m in greeting)
        for message in greeting:  # Twilio reports each mark once the audio before it has played
            if message["event"] == "mark":
                socket.send_text(json.dumps({"event": "mark", "streamSid": "MZ1", "mark": message["mark"]}))

        for _ in range(30):
            socket.send_text(_media(SPEECH_FRAME))
        for _ in range(60):
            socket.send_text(_media(SILENCE_FRAME))
        reply = collect_until_mark(MARK_END)
        assert any(m["event"] == "media" for m in reply)
        socket.send_text(json.dumps({"event": "stop", "streamSid": "MZ1", "stop": {"callSid": "CA9"}}))
    assert ToneVoice.spoken[-1][1].startswith("Order")
    assert all(recognizer.closed for recognizer in ScriptedRecognizer.instances)
