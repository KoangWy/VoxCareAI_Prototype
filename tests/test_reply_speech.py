"""Read-aloud for typed turns: only the reply given on that turn is synthesized (POST .../turns/{id}/speech)."""

from __future__ import annotations

import struct

from fastapi.testclient import TestClient

import voxcare.app as api
from voxcare.http import routes
from voxcare.providers.base import ProviderUnavailable
from voxcare.providers.tts import PiperTTS


def _client(monkeypatch, synthesizer):
    monkeypatch.setenv("VOXCARE_CONVERSATION_PROVIDER", "keyword")
    monkeypatch.setattr(routes, "_REPLY_TTS", {} if synthesizer is None else {"tts": synthesizer})
    return TestClient(api.app)


def test_the_reply_of_a_typed_turn_is_streamed_as_pcm(monkeypatch):
    spoken: list[str] = []

    def runner(sentence: str) -> bytes:
        spoken.append(sentence)
        return struct.pack("<4h", 1000, -1000, 2000, -2000)

    with _client(monkeypatch, PiperTTS(model_path="unused.onnx", voice_sample_rate=16_000, runner=runner)) as client:
        session = client.post("/api/sessions").json()
        headers = {"VoxCare-Session-Token": session["token"]}
        turn = client.post(
            f"/api/sessions/{session['session_id']}/turns", headers=headers, json={"text": "Where is order ORD-1002?"}
        ).json()
        audio = client.post(f"/api/sessions/{session['session_id']}/turns/{turn['turn_id']}/speech", headers=headers)
        unknown = client.post(f"/api/sessions/{session['session_id']}/turns/nope/speech", headers=headers)
        unauthenticated = client.post(f"/api/sessions/{session['session_id']}/turns/{turn['turn_id']}/speech")

    assert audio.status_code == 200
    assert audio.headers["content-type"].startswith("audio/L16")
    assert len(audio.content) % 2 == 0 and audio.content
    # the reply that was given, in its spoken form (codes spelled out, dates in words)
    assert " ".join(spoken).startswith("Order O R D one zero zero two is in transit with GHN.")
    assert unknown.status_code == 404
    assert unauthenticated.status_code == 401


def test_missing_tts_is_reported_with_its_code(monkeypatch):
    def broken(*_args):
        raise ProviderUnavailable("Piper voice model is not configured", code="PIPER_MODEL_NOT_CONFIGURED")

    monkeypatch.setattr(routes, "tts_from_env", broken)
    with _client(monkeypatch, None) as client:
        session = client.post("/api/sessions").json()
        headers = {"VoxCare-Session-Token": session["token"]}
        turn = client.post(
            f"/api/sessions/{session['session_id']}/turns", headers=headers, json={"text": "Where is order ORD-1002?"}
        ).json()
        audio = client.post(f"/api/sessions/{session['session_id']}/turns/{turn['turn_id']}/speech", headers=headers)

    assert audio.status_code == 503
    assert audio.json()["detail"] == "PIPER_MODEL_NOT_CONFIGURED"


def test_a_vietnamese_reply_is_read_by_the_vietnamese_voice(monkeypatch):
    """Live report 2026-11-18: a typed Vietnamese question got a Vietnamese answer, read by the English voice."""
    heard: dict[str, list[str]] = {"en-US": [], "vi-VN": []}

    def voice(locale: str) -> PiperTTS:
        def runner(sentence: str) -> bytes:
            heard[locale].append(sentence)
            return struct.pack("<2h", 1000, -1000)

        return PiperTTS(model_path="unused.onnx", voice_sample_rate=16_000, runner=runner)

    monkeypatch.setenv("VOXCARE_CONVERSATION_PROVIDER", "keyword")
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")  # the deployment: the caller's words pick the language
    monkeypatch.setattr(routes, "_REPLY_TTS", {"tts": voice("en-US"), "tts:vi-VN": voice("vi-VN")})
    with TestClient(api.app) as client:
        session = client.post("/api/sessions").json()
        headers = {"VoxCare-Session-Token": session["token"]}
        sid = session["session_id"]
        vi_turn = client.post(
            f"/api/sessions/{sid}/turns", headers=headers, json={"text": "Đơn hàng ORD-1002 của tôi đang ở đâu?"}
        ).json()
        vi_audio = client.post(f"/api/sessions/{sid}/turns/{vi_turn['turn_id']}/speech", headers=headers)

    assert vi_audio.status_code == 200 and vi_audio.content
    assert vi_audio.headers["content-language"] == "vi-VN"
    assert heard["vi-VN"] and not heard["en-US"]


def test_the_read_aloud_language_follows_the_reply_text():
    assert routes.reply_locale("Đơn hàng của anh đang được giao.", "en-US") == "vi-VN"
    assert routes.reply_locale("Your order is in transit.", "vi-VN") == "en-US"
    assert routes.reply_locale("ORD-1002", "vi-VN") == "vi-VN"  # nothing to go on: the call language
