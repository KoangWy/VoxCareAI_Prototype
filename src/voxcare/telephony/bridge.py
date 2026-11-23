"""One phone call <-> one voice session, independent of the carrier.

A :class:`CallBridge` owns a :class:`~voxcare.voice.connection.VoiceConnection`
in-process and plays the browser's part of ``docs/VOICE_PROTOCOL.md`` for it:

- caller audio (8 kHz μ-law) is decoded to 16 kHz PCM16 and sent as the
  binary mic frames; :class:`~.vad.CallerVad` produces ``vad_speech_start`` /
  ``vad_quiet`` on the carrier's media clock;
- the session's TTS PCM16 is encoded back to 8 kHz μ-law for the carrier, with
  a carrier mark before and after each reply, so the bridge knows when the
  caller can actually hear the assistant (``playback_started``, the echo gate,
  barge-in);
- barge-in clears the carrier's playback buffer: at once on a caller onset
  (``VOXCARE_BARGE_IN=off``), or on the server's ``interrupt`` (``semantic``);
- a phone has no buttons, so ``recovery_required`` is answered for the caller:
  ``manual_finish`` when words were heard, ``caller_retry`` otherwise;
- hang-up closes the session's recognizer and every task the call started.

The call language is never asked: the session's ``LanguageDetectingAsr``
decides it from the caller's first words (``docs/LANGUAGES.md``). A carrier
adapter (Twilio Media Streams in :mod:`.twilio`; a SIP/RTP bridge such as
Asterisk AudioSocket or FreeSWITCH mod_audio_stream later) implements
:class:`CarrierLink` and feeds :meth:`CallBridge.on_caller_audio` /
:meth:`CallBridge.on_mark`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any, Protocol

from ..voice import protocol as vm
from ..voice.connection import VoiceConnection
from .codec import InboundAudio, OutboundAudio
from .vad import CallerVad, VadEvent, VadSettings, frame_rms

logger = logging.getLogger("voxcare.telephony")

CLOCK_NAME = "carrier_media"
MARK_START = "vox:start:"
MARK_END = "vox:end:"
# 8 kHz μ-law: one byte per sample.
ULAW_BYTES_PER_MS = 8
TEARDOWN_BUDGET_S = 5.0


class CarrierLink(Protocol):
    """What the bridge needs from a carrier media stream."""

    async def send_audio(self, ulaw: bytes) -> None:
        """Queue 8 kHz μ-law audio for playback to the caller."""

    async def send_mark(self, name: str) -> None:
        """Ask the carrier to report ``name`` back once everything queued before it has played."""

    async def clear(self) -> None:
        """Drop all queued, not yet played audio (barge-in)."""


class _SessionSocket:
    """The WebSocket a :class:`VoiceConnection` writes to, routed into the bridge."""

    def __init__(self, bridge: CallBridge) -> None:
        self._bridge = bridge

    async def send_json(self, payload: dict[str, Any]) -> None:
        await self._bridge._on_server_message(payload)

    async def send_bytes(self, data: bytes) -> None:
        await self._bridge._on_server_audio(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self._bridge._on_session_closed(code, reason)


class CallBridge:
    """Bridge one carrier call to one voice session. Not thread-safe; one event loop."""

    def __init__(
        self,
        boundary,  # type: ignore[no-untyped-def]
        session_id: str,
        carrier: CarrierLink,
        *,
        carrier_name: str,
        call_id: str,
        half_duplex: bool = False,
        vad_settings: VadSettings | None = None,
    ) -> None:
        self.boundary = boundary
        self.session_id = session_id
        self.carrier = carrier
        self.carrier_name = carrier_name
        self.call_id = call_id
        self.half_duplex = half_duplex
        self.connection = VoiceConnection(boundary, session_id, _SessionSocket(self))  # type: ignore[arg-type]
        self.inbound = InboundAudio()
        self.outbound = OutboundAudio()
        self.vad = CallerVad(vad_settings)
        self.barge_in = "off"
        self.media_ms = 0.0
        self.ended = False
        self.end_reason: str | None = None
        self.server_messages: list[str] = []  # message types seen, for diagnostics and tests
        self._segment = 0
        self._active_turn: str | None = None
        self._active_chunk: str | None = None
        self._drop_audio = False
        self._speaking_chunk: str | None = None  # queued at the carrier and not yet heard to the end
        self._agent_since_ms = 0.0
        self._pending: list[dict[str, Any]] = []
        self._closed = False

    # -- lifecycle --

    @classmethod
    async def answer(
        cls,
        boundary,  # type: ignore[no-untyped-def]
        carrier: CarrierLink,
        *,
        carrier_name: str,
        call_id: str,
        verified: bool = True,
        half_duplex: bool = False,
        vad_settings: VadSettings | None = None,
        locale_hint: str | None = None,
    ) -> CallBridge:
        """Open a voice session for an incoming call and attach speech to it (the greeting starts playing).

        ``locale_hint`` is the language of the caller's number: the opening is said in it."""
        session = await boundary.create_session(verified=verified, locale_hint=locale_hint)
        bridge = cls(
            boundary,
            session.session_id,
            carrier,
            carrier_name=carrier_name,
            call_id=call_id,
            half_duplex=half_duplex,
            vad_settings=vad_settings,
        )
        await boundary.record_observation(
            session.session_id, "telephony_call_started", carrier=carrier_name, call_id=call_id
        )
        try:
            await bridge.connection.hello()
            started = await bridge.connection.dispatch(
                {
                    "type": vm.CLIENT_START,
                    "sample_rate": 16_000,
                    "channels": 1,
                    "encoding": "pcm_s16le",
                    "client_clock": {"name": CLOCK_NAME, "resolution_ms": 20},
                }
            )
        except BaseException:
            await bridge.close("error")
            raise
        if not started:
            bridge._end("speech_unavailable")
        return bridge

    async def close(self, reason: str = "hangup") -> None:
        """Hang-up: stop the recognizer and every task this call started. Safe to call twice."""
        if self._closed:
            return
        self._closed = True
        self._end(reason)
        state = self.connection.state
        tasks = set(state.response_tasks) | set(state.evaluation_tasks) | set(state.deadline_tasks.values())
        try:
            await self.connection.close()
        finally:
            tasks |= set(state.response_tasks) | set(state.evaluation_tasks) | set(state.deadline_tasks.values())
            tasks = {task for task in tasks if not task.done()}
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.wait(tasks, timeout=TEARDOWN_BUDGET_S)
            with contextlib.suppress(Exception):
                await self.boundary.record_observation(
                    self.session_id,
                    "telephony_call_ended",
                    carrier=self.carrier_name,
                    call_id=self.call_id,
                    reason=self.end_reason,
                    media_ms=round(self.media_ms),
                )

    def _end(self, reason: str) -> None:
        if not self.ended:
            self.ended = True
            self.end_reason = reason

    # -- carrier -> session --

    async def on_caller_audio(self, ulaw: bytes) -> None:
        """One inbound media frame from the carrier (8 kHz μ-law)."""
        if self.ended or not ulaw:
            return
        await self._drain_pending()
        frame_ms = len(ulaw) / ULAW_BYTES_PER_MS
        at_ms = self.media_ms
        self.media_ms += frame_ms
        pcm = self.inbound.convert(ulaw)
        agent_audible = self._speaking_chunk is not None
        events = self.vad.process(
            frame_rms(pcm),
            at_ms=at_ms,
            frame_ms=frame_ms,
            agent_speaking=agent_audible,
            agent_since_ms=self._agent_since_ms,
        )
        for event in events:
            await self._on_vad(event)
        if not await self.connection.on_binary(pcm):
            self._end("session_audio_limit")

    async def on_mark(self, name: str) -> None:
        """The carrier played everything queued before mark ``name``."""
        if self.ended:
            return
        if name.startswith(MARK_START):
            chunk = name[len(MARK_START) :]
            if chunk != self._active_chunk or self._drop_audio:
                return
            self._agent_since_ms = self.media_ms
            await self.connection.dispatch(
                {
                    "type": vm.CLIENT_PLAYBACK_STARTED,
                    "turn_id": self._active_turn,
                    "audio_chunk_id": chunk,
                    "client_monotonic_ms": self.media_ms,
                    "clock_name": CLOCK_NAME,
                    "acoustic_confirmed": False,
                }
            )
        elif name.startswith(MARK_END) and name[len(MARK_END) :] == self._speaking_chunk:
            self._speaking_chunk = None
        await self._drain_pending()

    async def on_dtmf(self, digit: str) -> None:
        """A keypad press is noted, never its digit (it may be a PIN): the call is driven by speech, with no menu."""
        if self.ended:
            return
        await self.boundary.record_observation(self.session_id, "telephony_dtmf", key_pressed=bool(digit))

    async def _on_vad(self, event: VadEvent) -> None:
        if event.kind == "speech_start":
            agent_audible = self._speaking_chunk is not None
            if agent_audible and self.half_duplex:
                # Half-duplex line: the caller cannot talk over the assistant; the onset is treated as echo.
                self.vad.in_speech = False
                return
            self._segment += 1
            if agent_audible and self.barge_in != "semantic":
                await self._stop_playback()  # barge-in: the caller stops hearing the reply at once
            await self.connection.dispatch(
                {
                    "type": vm.CLIENT_VAD_SPEECH_START,
                    "segment_id": f"pstn-{self._segment}",
                    "client_monotonic_ms": event.at_ms,
                    "agent_speaking": agent_audible,
                }
            )
        elif event.kind == "quiet":
            await self.connection.dispatch(
                {
                    "type": vm.CLIENT_VAD_QUIET,
                    "segment_id": f"pstn-{self._segment}",
                    "client_monotonic_ms": event.at_ms,
                    "speech_end_monotonic_ms": event.speech_end_ms,
                    "silence_ms": event.silence_ms,
                }
            )

    async def _stop_playback(self) -> None:
        self._drop_audio = True
        self._speaking_chunk = None
        await self.carrier.clear()

    async def _drain_pending(self) -> None:
        # Controls decided inside a server message (which runs under the session's send lock) are sent from the
        # carrier's own loop instead, so the session never re-enters itself.
        while self._pending and not self.ended:
            await self.connection.dispatch(self._pending.pop(0))

    # -- session -> carrier --

    async def _on_server_message(self, payload: dict[str, Any]) -> None:
        kind = payload.get("type")
        self.server_messages.append(str(kind))
        if kind == vm.SERVER_SESSION:
            self.barge_in = str(payload.get("barge_in") or "off")
        elif kind == vm.SERVER_AUDIO_START:
            self._active_turn = payload.get("turn_id")
            self._active_chunk = payload.get("audio_chunk_id")
            self._drop_audio = False
            self.outbound.reset()
            self._speaking_chunk = self._active_chunk
            await self.carrier.send_mark(f"{MARK_START}{self._active_chunk}")
        elif kind == vm.SERVER_AUDIO_END:
            chunk = payload.get("audio_chunk_id")
            if chunk == self._active_chunk and not self._drop_audio:
                await self.carrier.send_mark(f"{MARK_END}{chunk}")
        elif kind == vm.SERVER_INTERRUPT:
            await self._stop_playback()
        elif kind == vm.SERVER_RECOVERY_REQUIRED:
            # No buttons on a phone: keep what was heard if there is anything, otherwise listen again.
            action = vm.CLIENT_MANUAL_FINISH if self.connection.state.transcript.strip() else vm.CLIENT_CALLER_RETRY
            self._pending.append(
                {
                    "type": action,
                    "transcript_version": payload.get("transcript_version"),
                    "turn_epoch": payload.get("turn_epoch"),
                    "hold_episode_id": payload.get("hold_episode_id"),
                }
            )
        elif kind == vm.SERVER_PROVIDER_UNAVAILABLE:
            logger.warning(
                "telephony call: provider unavailable",
                extra={"provider": payload.get("provider"), "error_code": payload.get("error")},
            )
        elif kind == vm.SERVER_SESSION_RESET:
            self._end("session_reset")

    async def _on_server_audio(self, pcm16: bytes) -> None:
        if self._drop_audio or self._active_chunk is None or self.ended:
            return
        ulaw = self.outbound.convert(pcm16)
        if ulaw:
            await self.carrier.send_audio(ulaw)

    def _on_session_closed(self, code: int, reason: str) -> None:
        self._end(f"session_closed_{code}")


__all__ = ["CLOCK_NAME", "MARK_END", "MARK_START", "CallBridge", "CarrierLink"]
