"""Opening line (report §4.1.4, transparency): every session starts with VoxCare saying it is automated."""

from __future__ import annotations

import json
import struct

from fastapi.testclient import TestClient
from test_voice_barge_in import FakeASR, QuickTTS

import voxcare.app as api
from voxcare import providers as voxcare_providers
from voxcare.domain import copy
from voxcare.http import routes
from voxcare.providers.tts import PiperTTS


def test_greeting_says_the_assistant_is_automated():
    assert "VoxCare" in copy.GREETING and "automated" in copy.GREETING
    assert copy.GREETING.endswith("How can I help you today?")


def test_the_greeting_is_not_masked_as_a_personal_name():
    from voxcare.privacy import mask_pii

    assert mask_pii(copy.GREETING) == copy.GREETING
    assert mask_pii("Hi, this is Nguyen Van An") == "Hi, this is [REDACTED]"


def test_a_new_session_carries_and_logs_the_greeting():
    with TestClient(api.app) as client:
        session = client.post("/api/sessions").json()
        activity = client.get(
            f"/api/sessions/{session['session_id']}/activity", headers={"VoxCare-Session-Token": session["token"]}
        ).json()

    assert session["greeting"] == copy.GREETING
    opening = activity["entries"][0]
    assert opening["kind"] == "session"
    assert opening["steps"] == [{"kind": "reply", "text": copy.GREETING, "opening": True}]


def test_the_greeting_can_be_read_aloud_once_and_then_the_voice_path_does_not_repeat_it(monkeypatch):
    spoken: list[str] = []

    def runner(sentence: str) -> bytes:
        spoken.append(sentence)
        return struct.pack("<2h", 1000, -1000)

    monkeypatch.setattr(
        routes, "_REPLY_TTS", {"tts": PiperTTS(model_path="unused.onnx", voice_sample_rate=16_000, runner=runner)}
    )
    with TestClient(api.app) as client:
        session = client.post("/api/sessions").json()
        headers = {"VoxCare-Session-Token": session["token"]}
        audio = client.post(f"/api/sessions/{session['session_id']}/turns/greeting/speech", headers=headers)
        greeted = api.boundary._local[session["session_id"]].greeted  # the microphone will not greet again

    assert audio.status_code == 200 and audio.content
    assert greeted is True
    assert " ".join(spoken).startswith("Hello, this is VoxCare, VoxCom's automated voice assistant.")


def receive_until(socket, predicate, limit=60):
    """Like the barge-in helper, but audio frames (binary) are skipped."""
    seen = []
    for _ in range(limit):
        message = socket.receive()
        if message.get("text") is None:
            continue
        payload = json.loads(message["text"])
        seen.append(payload)
        if predicate(payload):
            return payload, seen
    raise AssertionError(f"event not received; saw {[item.get('type') for item in seen]}")


def _open_voice(monkeypatch, client):
    asr = FakeASR()
    monkeypatch.setattr(voxcare_providers.DeepgramConnection, "from_env", lambda *_: asr)
    monkeypatch.setattr(voxcare_providers.ElevenLabsTTS, "from_env", QuickTTS.from_env)
    monkeypatch.setenv("VOXCARE_VOICE_GREETING", "on")
    return client.post("/api/sessions").json()


def _start(socket):
    socket.send_json({"type": "start", "sample_rate": 16_000, "channels": 1, "encoding": "pcm_s16le"})
    started, _ = receive_until(socket, lambda m: m.get("type") in ("voice_started", "provider_unavailable"))
    if started["type"] == "provider_unavailable":
        assert socket.receive_json()["type"] == "voice_started"


def test_the_voice_path_speaks_the_greeting_when_the_microphone_first_opens(monkeypatch):
    with TestClient(api.app) as client:
        session = _open_voice(monkeypatch, client)
        with client.websocket_connect(f"/ws/sessions/{session['session_id']}?token={session['token']}") as socket:
            assert socket.receive_json()["type"] == "session"
            _start(socket)
            audio_start, _ = receive_until(socket, lambda m: m.get("type") == "audio_start")
            assert audio_start["turn_id"] == "greeting"
            receive_until(socket, lambda m: m.get("type") == "audio_end")
        # a second microphone start in the same session does not greet again
        assert api.boundary._local[session["session_id"]].greeted is True


def test_no_voice_greeting_when_switched_off(monkeypatch):
    with TestClient(api.app) as client:
        session = _open_voice(monkeypatch, client)
        monkeypatch.setenv("VOXCARE_VOICE_GREETING", "off")
        with client.websocket_connect(f"/ws/sessions/{session['session_id']}?token={session['token']}") as socket:
            assert socket.receive_json()["type"] == "session"
            _start(socket)
        assert api.boundary._local[session["session_id"]].greeted is False
