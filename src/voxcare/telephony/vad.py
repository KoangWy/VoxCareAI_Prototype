"""Caller voice-activity gate for phone audio (the server-side twin of ``static/vad.js``).

On the web page the browser runs the VAD and sends ``vad_speech_start`` /
``vad_quiet``; a phone call has no client code, so the gateway runs the same
"open fast, decide late" gate on the decoded caller audio:

- an adaptive noise floor with an SNR gate (``floor * factor``, never below an
  absolute minimum) — higher while the assistant is audible, so line echo of
  the reply does not read as the caller;
- an onset only after ``speech_hold_ms`` of sustained energy (short dips up to
  ``dip_grace_ms`` do not reset the streak), and none in the first
  ``agent_refractory_ms`` of assistant playback;
- ``quiet`` after ``quiet_ms`` below the gate. Quiet is an observation for the
  turn judge, never an end of turn by itself.

Time is the carrier's media clock (milliseconds of caller audio received), so
the gate is deterministic for a given stream whatever the network jitter.
"""

from __future__ import annotations

import math
import sys
from array import array
from dataclasses import dataclass


@dataclass(frozen=True)
class VadSettings:
    abs_min_rms: float = 0.006
    gate_factor_idle: float = 3.0
    gate_factor_agent: float = 5.0
    speech_hold_ms: int = 110
    dip_grace_ms: int = 60
    agent_refractory_ms: int = 350
    quiet_ms: int = 650
    floor_attack: float = 0.3
    floor_release: float = 0.002
    floor_min: float = 0.0005
    floor_start: float = 0.01


@dataclass(frozen=True)
class VadEvent:
    kind: str  # "speech_start" | "quiet"
    at_ms: float
    speech_end_ms: float | None = None
    silence_ms: float | None = None
    rms: float | None = None


def frame_rms(pcm16: bytes) -> float:
    """RMS of a PCM16 little-endian frame on the [-1, 1] scale."""
    samples = array("h")
    samples.frombytes(pcm16[: len(pcm16) - (len(pcm16) & 1)])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples)) / 32_768


class CallerVad:
    """Feed one frame at a time; returns the events that frame produced."""

    def __init__(self, settings: VadSettings | None = None) -> None:
        self.settings = settings or VadSettings()
        self.floor = self.settings.floor_start
        self.in_speech = False
        self._streak_start: float | None = None
        self._last_above_end: float | None = None

    def process(
        self, rms: float, *, at_ms: float, frame_ms: float, agent_speaking: bool = False, agent_since_ms: float = 0.0
    ) -> list[VadEvent]:
        s = self.settings
        end = at_ms + frame_ms
        factor = s.gate_factor_agent if agent_speaking else s.gate_factor_idle
        gate = max(s.abs_min_rms, self.floor * factor)
        above = rms >= gate
        events: list[VadEvent] = []
        if self.in_speech:
            if above:
                self._last_above_end = end
            elif self._last_above_end is not None and end - self._last_above_end >= s.quiet_ms:
                self.in_speech = False
                self._streak_start = None
                events.append(
                    VadEvent("quiet", end, speech_end_ms=self._last_above_end, silence_ms=end - self._last_above_end)
                )
            if rms < self.floor:  # the floor may fall during speech, never rise
                self._learn(rms)
            return events
        if above:
            if self._streak_start is None:
                self._streak_start = at_ms
            self._last_above_end = end
            refractory = agent_speaking and at_ms - agent_since_ms < s.agent_refractory_ms
            if end - self._streak_start >= s.speech_hold_ms and not refractory:
                self.in_speech = True
                events.append(VadEvent("speech_start", end, rms=rms))
            return events
        if self._streak_start is not None and self._last_above_end is not None:
            if end - self._last_above_end <= s.dip_grace_ms:
                return events  # a short dip inside the streak
            self._streak_start = None
        self._learn(rms)
        return events

    def _learn(self, rms: float) -> None:
        s = self.settings
        rate = s.floor_attack if rms < self.floor else s.floor_release
        self.floor = max(s.floor_min, self.floor + rate * (rms - self.floor))


__all__ = ["CallerVad", "VadEvent", "VadSettings", "frame_rms"]
