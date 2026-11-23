"""A remote turn judge that cannot answer must not leave every spoken turn waiting for the Finish button."""

from __future__ import annotations

import asyncio

import pytest

from voxcare.config import ConfigError, load_turn_settings
from voxcare.turns import JevConfigurationError, JevJudgment, JevProviderError, TurnConfig, TurnController, TurnInput
from voxcare.turns.fallback import FALLBACK_MODEL, FallbackTurnJudge, describe_failure


def turn(*, now=0, silence_ms=800, asr_final=True, transcript="Can you track ORD-1002?") -> TurnInput:
    return TurnInput(
        session_id="session-1",
        turn_epoch=1,
        transcript=transcript,
        conversation_history=(),
        assistant_last_message=None,
        silence_ms=silence_ms,
        asr_final=asr_final,
        stable_word_ratio=1.0,
        local_vad_quiet=True,
        now_ms=now,
    )


class Primary:
    """Scripted remote judge: each call takes the next outcome (a judgment, an exception, or 'hang')."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def __call__(self, _turn):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else JevJudgment(turn_complete=0.95, holding_floor=0.0)
        if outcome == "hang":
            await asyncio.sleep(10)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


async def test_a_rejected_key_switches_the_session_to_the_baseline_rule():
    primary = Primary(JevProviderError("http_401"))
    judge = FallbackTurnJudge(primary, budget_ms=2500)

    first = await judge(turn())
    assert first.model == FALLBACK_MODEL and first.turn_complete == pytest.approx(0.99)
    assert judge.disabled_reason == "http_401"
    assert judge.take_notice() == "the API key was rejected (HTTP 401)"
    assert judge.take_notice() is None  # logged once

    await judge(turn())
    assert primary.calls == 1  # the dead judge is not asked again


async def test_a_missing_key_falls_back_without_waiting():
    judge = FallbackTurnJudge(Primary(JevConfigurationError("no key")), budget_ms=2500)
    assert (await judge(turn())).model == FALLBACK_MODEL
    assert judge.take_notice() == "no API key is configured"


async def test_one_timeout_uses_the_baseline_for_that_turn_and_two_switch_for_good():
    primary = Primary("hang", JevJudgment(turn_complete=0.9, holding_floor=0.0), "hang", "hang")
    judge = FallbackTurnJudge(primary, budget_ms=250)

    assert (await judge(turn())).model == FALLBACK_MODEL
    assert judge.disabled_reason is None
    assert judge.take_notice().endswith("(this turn only)")
    assert (await judge(turn())).model is None  # the judge answered again: its own verdict is used
    await judge(turn())
    await judge(turn())
    assert judge.disabled_reason == "jev_timeout"


async def test_the_baseline_rule_still_needs_a_final_transcript_and_silence():
    judge = FallbackTurnJudge(Primary(JevProviderError("http_401")), budget_ms=2500)
    assert (await judge(turn(silence_ms=200))).turn_complete == 0.0
    assert (await judge(turn(asr_final=False))).turn_complete == 0.0


async def test_the_controller_commits_a_spoken_turn_when_the_judge_rejects_the_key():
    config = TurnConfig(jev_timeout_ms=2500, hold_deadline_ms=5000)
    controller = TurnController(
        judge=FallbackTurnJudge(Primary(JevProviderError("http_401")), budget_ms=2500), config=config
    )
    decision = await controller.evaluate(turn(silence_ms=800))
    assert decision.state == "COMMIT"
    assert controller.take_judge_notice() == "the API key was rejected (HTTP 401)"


async def test_without_the_fallback_the_same_failure_degrades_into_a_recovery_prompt():
    async def broken(_turn):
        raise JevProviderError("http_401")

    controller = TurnController(judge=broken, config=TurnConfig(jev_timeout_ms=2500, hold_deadline_ms=5000))
    first = await controller.evaluate(turn(now=0))
    second = await controller.evaluate(turn(now=1000))
    assert (first.state, first.reason) == ("HOLD", "jev_error")
    assert second.state == "DEGRADED"
    assert controller.take_judge_notice() is None


def test_fallback_setting():
    assert load_turn_settings({}).fallback == "baseline"
    assert load_turn_settings({"VOXCARE_TURN_FALLBACK": "off"}).fallback == "off"
    with pytest.raises(ConfigError):
        load_turn_settings({"VOXCARE_TURN_FALLBACK": "maybe"})


@pytest.mark.parametrize(
    ("code", "text"),
    [("http_404", "HTTP 404"), ("retryable_provider_error", "busy"), ("ConnectError", "ConnectError")],
)
def test_failure_reasons_are_short_and_carry_no_payload(code, text):
    assert text in describe_failure(code)


def test_a_spoken_turn_is_answered_when_the_openrouter_key_is_rejected(monkeypatch):
    """End to end: openrouter mode, the decisions endpoint answers 401, the caller still gets a reply."""
    import functools

    import httpx
    from fastapi.testclient import TestClient
    from test_voice_barge_in import FakeASR, FakeDialogue, QuickTTS, receive_until

    import voxcare.app as api
    from voxcare import providers as voxcare_providers
    from voxcare.http import bootstrap
    from voxcare.turns.openrouter import OpenRouterDecisionsJudge

    rejected = httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "invalid key"}))
    monkeypatch.setattr(bootstrap, "_openrouter_judges", {})
    monkeypatch.setattr(
        bootstrap, "OpenRouterDecisionsJudge", functools.partial(OpenRouterDecisionsJudge, transport=rejected)
    )
    monkeypatch.setenv("VOXCARE_TURN_MODE", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    asr = FakeASR()
    monkeypatch.setattr(voxcare_providers.DeepgramConnection, "from_env", lambda *_: asr)
    monkeypatch.setattr(voxcare_providers.ElevenLabsTTS, "from_env", QuickTTS.from_env)
    monkeypatch.setattr(api.boundary, "dialogue_factory", lambda: FakeDialogue())

    with TestClient(api.app) as client:
        session = client.post("/api/sessions").json()
        with client.websocket_connect(f"/ws/sessions/{session['session_id']}?token={session['token']}") as socket:
            assert socket.receive_json()["type"] == "session"
            socket.send_json({"type": "start", "sample_rate": 16_000, "channels": 1, "encoding": "pcm_s16le"})
            started, _ = receive_until(socket, lambda m: m.get("type") in ("voice_started", "provider_unavailable"))
            if started["type"] == "provider_unavailable":
                assert socket.receive_json()["type"] == "voice_started"
            socket.send_json({"type": "vad_speech_start", "segment_id": "s1", "client_monotonic_ms": 100})
            receive_until(socket, lambda m: m.get("type") == "turn_control")
            asr.queue.put(
                {"type": "transcript", "text": "Track ORD-1002", "is_final": True, "speech_final": True, "sequence": 1}
            )
            receive_until(socket, lambda m: m.get("type") == "transcript_final")
            socket.send_json(
                {
                    "type": "vad_quiet",
                    "segment_id": "s1",
                    "client_monotonic_ms": 900,
                    "speech_end_monotonic_ms": 300,
                    "silence_ms": 600,
                }
            )
            committed, seen = receive_until(
                socket, lambda m: m.get("type") == "turn_control" and m.get("state") in ("COMMIT", "DEGRADED"), 80
            )
            assert committed["state"] == "COMMIT", [m.get("reason") for m in seen if m.get("type") == "turn_control"]
            receive_until(socket, lambda m: m.get("type") == "audio_start", 80)
        activity = client.get(
            f"/api/sessions/{session['session_id']}/activity", headers={"VoxCare-Session-Token": session["token"]}
        ).json()

    notes = [entry for entry in activity["entries"] if "Turn judge unavailable" in entry.get("summary", "")]
    assert notes and "HTTP 401" in notes[0]["steps"][0]["text"]
