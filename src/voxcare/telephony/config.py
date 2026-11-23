"""Telephony settings, read from the environment on each call (see ``.env.example`` and ``docs/TELEPHONY.md``)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


@dataclass(frozen=True)
class TelephonySettings:
    # Twilio account auth token: verifies X-Twilio-Signature and keys the media-stream token. Empty: phone off.
    auth_token: str = ""
    # Public base URL Twilio calls (https://voice.example.com), when a proxy or tunnel sits in front of the app.
    public_url: str = ""
    # true: a caller is the simulated verified demo customer, as on the web page; false: unverified (Scenario 2).
    caller_verified: bool = True
    # true: speech while the assistant is audible is ignored as line echo (no barge-in on this line).
    half_duplex: bool = False
    # Calls one process serves at once; above it the webhook answers busy.
    max_calls: int = 20

    @property
    def enabled(self) -> bool:
        return bool(self.auth_token)


def _flag(raw: str | None, default: bool) -> bool:
    value = (raw or "").strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    return default


def load_telephony_settings(env: Mapping[str, str] | None = None) -> TelephonySettings:
    source = os.environ if env is None else env
    raw_max = (source.get("VOXCARE_TELEPHONY_MAX_CALLS") or "").strip()
    max_calls = int(raw_max) if raw_max.isdigit() and int(raw_max) > 0 else TelephonySettings.max_calls
    return TelephonySettings(
        auth_token=(source.get("TWILIO_AUTH_TOKEN") or "").strip(),
        public_url=(source.get("VOXCARE_TELEPHONY_PUBLIC_URL") or "").strip().rstrip("/"),
        caller_verified=_flag(source.get("VOXCARE_TELEPHONY_CALLER_VERIFIED"), True),
        half_duplex=_flag(source.get("VOXCARE_TELEPHONY_HALF_DUPLEX"), False),
        max_calls=max_calls,
    )


__all__ = ["TelephonySettings", "load_telephony_settings"]
