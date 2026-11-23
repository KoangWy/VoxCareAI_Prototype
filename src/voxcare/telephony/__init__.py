"""Phone line: a carrier media stream in front of the voice session (``docs/TELEPHONY.md``).

- :mod:`.codec` — G.711 μ-law 8 kHz <-> PCM16 16 kHz.
- :mod:`.vad` — the caller voice-activity gate (the browser's VAD, server side).
- :mod:`.bridge` — :class:`CallBridge`: one call <-> one in-process voice session; :class:`CarrierLink`.
- :mod:`.twilio` — Twilio webhook signature, TwiML ``<Connect><Stream>``, Media Streams adapter.
- :mod:`.routes` — ``POST /telephony/twilio/voice`` and ``WS /telephony/twilio/media``.
"""

from __future__ import annotations

from .bridge import CallBridge, CarrierLink
from .config import TelephonySettings, load_telephony_settings

__all__ = ["CallBridge", "CarrierLink", "TelephonySettings", "load_telephony_settings"]
