"""Live report 2026-11-19 (web voice app, English first):

- Spoken English was transcribed but never answered. Two non-committing verdicts in a row (``confirming``, then
  ``turn_not_complete``) degraded the episode about 2.4 s after the caller stopped, and a degraded episode only
  ever waited for the Finish button: the 5 s quiet cap could no longer close it.
- A pause of about 5 s between words wiped everything said before it. The quiet cap committed the words; the next
  word's VAD onset then cancelled the pending reply (barge-in off retires work in flight) and reset the turn
  buffers, so the question was neither answered nor kept.
- With the call following the caller's language, the newly followed recognizer numbered its segments from its
  own count, so a new final could reuse an id already in the turn and be dropped as a repeat.
- Vietnamese typed questions were answered on screen but only the first clause sentence was read aloud.
"""

from __future__ import annotations

import asyncio
import unittest

import pytest
from fastapi.testclient import TestClient
from support import boundary_for, drop_runtime, make_runtime
from test_language_follow import _LiveRecognizer, _until
from test_voice_barge_in import FakeASR, QuickTTS, receive_until

import voxcare.app as api
from voxcare import providers as voxcare_providers
from voxcare.contracts import PlannedToolCall
from voxcare.locales import EN, VI
from voxcare.providers.asr import LanguageDetectingAsr
from voxcare.providers.keyword import KeywordPlanner
from voxcare.turns import JevJudgment, TurnConfig, TurnController, TurnInput
from voxcare.voice.state import VoiceState


# --- a degraded episode still finishes on the quiet cap ----------------------------------------------------------
def quiet_turn(*, now: int, silence_ms: int, transcript: str = "where is my order") -> TurnInput:
    return TurnInput(
        session_id="s-1",
        turn_epoch=1,
        transcript=transcript,
        conversation_history=(),
        assistant_last_message=None,
        silence_ms=silence_ms,
        asr_final=True,
        stable_word_ratio=1.0,
        local_vad_quiet=True,
        now_ms=now,
    )


class Verdicts:
    def __init__(self, judgment: JevJudgment) -> None:
        self.judgment = judgment
        self.calls = 0

    async def __call__(self, _turn: TurnInput) -> JevJudgment:
        self.calls += 1
        return self.judgment


async def degraded(judgment: JevJudgment) -> tuple[TurnController, Verdicts]:
    judge = Verdicts(judgment)
    controller = TurnController(judge, TurnConfig())
    first = await controller.evaluate(quiet_turn(now=1_000, silence_ms=600))
    second = await controller.evaluate(quiet_turn(now=2_000, silence_ms=1_600))
    assert first.state == "HOLD" and second.state == "DEGRADED" and second.reason == "noncommit_limit"
    return controller, judge


async def test_a_degraded_turn_is_sent_once_the_caller_has_been_quiet_for_the_cap():
    controller, judge = await degraded(JevJudgment(turn_complete=0.4, holding_floor=0.1))

    early = await controller.evaluate(quiet_turn(now=4_000, silence_ms=3_600))
    assert early.state == "DEGRADED" and early.reason == "awaiting_caller_choice"

    done = await controller.evaluate(quiet_turn(now=5_500, silence_ms=TurnConfig().silence_cap_ms))
    assert done.state == "COMMIT" and done.reason == "quiet_cap_commit_after_degrade"
    assert judge.calls == 2  # the cap is the evidence: no third judgment
    event = done.audit_event
    assert event["action_name"] == "TURN_COMPLETION_FALLBACK_RESOLVED" and event["outcome_status"] == "SUCCESS"
    assert event["request_payload_json"]["resolution"] == "SILENCE_CAP_FINISH"


@pytest.mark.parametrize(
    "judgment",
    [
        JevJudgment(turn_complete=0.4, holding_floor=0.9),  # "wait, let me check" — the caller asked for time
        JevJudgment(turn_complete=0.9, holding_floor=0.0, addressed_to_agent=0.1),  # talking to someone else
    ],
)
async def test_held_or_side_talk_turns_still_wait_for_the_caller(judgment):
    controller, _ = await degraded(judgment)
    decision = await controller.evaluate(quiet_turn(now=9_000, silence_ms=8_600))
    assert decision.state == "DEGRADED"


async def test_a_degraded_episode_without_words_is_never_sent():
    controller, _ = await degraded(JevJudgment(turn_complete=0.4, holding_floor=0.1))
    decision = await controller.evaluate(quiet_turn(now=9_000, silence_ms=8_600, transcript="  "))
    assert decision.state == "DEGRADED"


# --- words before a pause are kept when the reply they started is cancelled -------------------------------------
def test_unanswered_words_seed_the_next_turn():
    state = VoiceState()
    state.apply_transcript("where is my", is_final=True, segment_id=1.0)
    state.unanswered_text = state.transcript
    state.reset_turn_buffers(new_turn_id=True)
    assert state.carry_unanswered() == "where is my"
    state.apply_transcript("order", is_final=True, segment_id=2.0)
    assert state.transcript == "where is my order"
    assert state.unanswered_text == "" and state.carry_unanswered() == ""


class SlowFirstDialogue:
    """The first plan stalls (the reply is still being prepared when the caller goes on); later ones answer."""

    def __init__(self) -> None:
        self.user_texts: list[str] = []

    async def plan_turn(self, **kwargs):  # type: ignore[no-untyped-def]
        self.user_texts.append(kwargs.get("user_text"))
        if len(self.user_texts) == 1:
            await asyncio.sleep(10)
        return PlannedToolCall("lookup_order_details", {"order_code": "ORD-1002"})


class PauseCarryOverTests(unittest.TestCase):
    def test_words_after_a_pause_join_the_unanswered_question(self):
        dialogue = SlowFirstDialogue()
        judge = Verdicts(JevJudgment(turn_complete=0.95, holding_floor=0.0))
        asr = FakeASR()
        with TestClient(api.app) as client, pytest.MonkeyPatch().context() as patch:
            patch.setattr(voxcare_providers.DeepgramConnection, "from_env", lambda *_: asr)
            patch.setattr(voxcare_providers.ElevenLabsTTS, "from_env", QuickTTS.from_env)
            patch.setattr(api.boundary, "dialogue_factory", lambda: dialogue)
            patch.setattr(api.boundary, "turn_controller_factory", lambda: TurnController(judge))
            patch.setenv("VOXCARE_TURN_MODE", "jev")
            session = client.post("/api/sessions").json()
            url = f"/ws/sessions/{session['session_id']}?token={session['token']}"
            with client.websocket_connect(url) as socket:
                assert socket.receive_json()["type"] == "session"
                socket.send_json({"type": "start", "sample_rate": 16_000, "channels": 1, "encoding": "pcm_s16le"})
                receive_until(socket, lambda m: m.get("type") == "voice_started")

                def say(text: str, segment: str, at: int) -> None:
                    socket.send_json({"type": "vad_speech_start", "segment_id": segment, "client_monotonic_ms": at})
                    receive_until(socket, lambda m: m.get("type") == "turn_control")
                    asr.queue.put({"type": "transcript", "text": text, "is_final": True, "speech_final": True})
                    receive_until(socket, lambda m: m.get("type") == "transcript_final")
                    socket.send_json(
                        {
                            "type": "vad_quiet",
                            "segment_id": segment,
                            "client_monotonic_ms": at + 800,
                            "speech_end_monotonic_ms": at + 200,
                            "silence_ms": 600,
                        }
                    )

                say("where is my order", "s1", 100)
                receive_until(socket, lambda m: m.get("type") == "turn_control" and m.get("state") == "COMMIT")
                # The caller goes on before the reply exists: the onset cancels it, and the words stay.
                socket.send_json({"type": "vad_speech_start", "segment_id": "s2", "client_monotonic_ms": 6_000})
                carried, _ = receive_until(socket, lambda m: m.get("type") == "transcript_partial")
                assert carried["text"] == "where is my order"
                receive_until(socket, lambda m: m.get("type") == "turn_control")
                asr.queue.put({"type": "transcript", "text": "ORD-1002", "is_final": True, "speech_final": True})
                final, _ = receive_until(socket, lambda m: m.get("type") == "transcript_final")
                assert final["text"] == "where is my order ORD-1002"
                socket.send_json(
                    {
                        "type": "vad_quiet",
                        "segment_id": "s2",
                        "client_monotonic_ms": 6_800,
                        "speech_end_monotonic_ms": 6_200,
                        "silence_ms": 600,
                    }
                )
                receive_until(socket, lambda m: m.get("type") == "turn")
        assert dialogue.user_texts[-1] == "where is my order ORD-1002"


# --- a followed recognizer never reuses a segment id --------------------------------------------------------------
async def test_segment_ids_stay_unique_after_the_call_follows_the_caller():
    en, vi = _LiveRecognizer(), _LiveRecognizer()
    asr = LanguageDetectingAsr(
        {EN: en, VI: vi},
        default_locale=VI,
        settle_s=0.2,
        idle_settle_s=0.05,
        switch_settle_s=0.2,
        follow_language=True,
        initial_locale=EN,
    )
    await asr.connect()
    finals: list[tuple[str, float]] = []

    async def collect() -> None:
        async for event in asr.events():
            if event.get("type") == "transcript" and event.get("is_final"):
                finals.append((str(event["text"]), float(event["start"])))

    collector = asyncio.create_task(collect())
    # English lines the Vietnamese recognizer heard nothing of: only the English one counts segments.
    for count, line in enumerate(("hello", "i have a question", "about an order"), start=1):
        await en.hear(line)
        await en.endpoint()
        await _until(lambda count=count: len(finals) == count)
    # The caller switches to Vietnamese, then goes on in Vietnamese.
    await vi.hear("chính sách bảo hành máy giặt như thế nào")
    await en.hear("things like bow hang mice that you they now")
    await en.endpoint()
    await _until(lambda: len(finals) == 4)
    assert asr.locale == VI
    await vi.hear("đến hàng hóa đi một ngành công nghiệp gái của tôi sau trượt")
    await en.hear("then then why would it would man")
    await vi.endpoint()
    await _until(lambda: len(finals) == 5)
    starts = [start for _, start in finals]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)
    state = VoiceState()
    for text, start in finals:
        state.apply_transcript(text, is_final=True, segment_id=start)
    assert len(state.finalized_segments) == 5  # nothing dropped as a repeat
    await asr.close()
    await collector


# --- the spoken policy answer follows the screen ------------------------------------------------------------------
@pytest.mark.parametrize(
    "question",
    [
        "Chính sách đổi trả của cửa hàng như thế nào?",
        "Bảo hành tủ lạnh Samsung bao lâu?",
        "What is your return policy?",
    ],
)
async def test_a_policy_answer_is_read_in_full(monkeypatch, question):
    monkeypatch.setenv("VOXCARE_CALL_LOCALE", "auto")
    monkeypatch.setenv("VOXCARE_DEFAULT_LOCALE", "vi-VN")
    runtime = await make_runtime("memory")
    try:
        await _assert_read_in_full(runtime, question)
    finally:
        await drop_runtime(runtime)


async def _assert_read_in_full(runtime, question: str) -> None:  # type: ignore[no-untyped-def]
    boundary = boundary_for(runtime, KeywordPlanner())
    session = await boundary.create_session()
    reply = await boundary.handle_turn(session.session_id, question)
    assert reply.assistant_text and reply.spoken_text
    # Before the fix the voice kept one sentence per clause (Vietnamese: 416 of 1030 characters).
    assert len(reply.spoken_text) >= 0.9 * len(reply.assistant_text)
