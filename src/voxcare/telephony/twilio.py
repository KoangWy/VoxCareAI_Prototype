"""Twilio Programmable Voice: the incoming-call webhook and the Media Streams WebSocket.

Flow for one call (``docs/TELEPHONY.md``):

1. Twilio POSTs the incoming call to ``/telephony/twilio/voice``. The request
   must carry a valid ``X-Twilio-Signature`` (HMAC-SHA1 of the public URL plus
   the sorted form parameters, keyed with ``TWILIO_AUTH_TOKEN``); otherwise 403.
2. The answer is TwiML ``<Connect><Stream>`` pointing at
   ``wss://<public host>/telephony/twilio/media`` with a short-lived stream
   token bound to the ``CallSid`` as a custom parameter.
3. Twilio opens the media WebSocket; its ``start`` event must carry that token
   for the same ``CallSid``, or the socket is closed (1008) before any session
   exists. Then every ``media`` frame goes to the :class:`~.bridge.CallBridge`,
   ``mark`` events report playback, and ``stop`` (hang-up) tears the call down.

No language menu: the TwiML has no ``<Gather>``; the caller's first words pick
Vietnamese or English inside the voice session.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import logging
import time
from collections.abc import Iterable
from urllib.parse import urlsplit, urlunsplit
from xml.sax.saxutils import quoteattr

from fastapi import WebSocket, WebSocketDisconnect

from ..locales import SUPPORTED
from .bridge import CallBridge
from .config import TelephonySettings, load_telephony_settings

logger = logging.getLogger("voxcare.telephony")

CARRIER = "twilio"
MEDIA_PATH = "/telephony/twilio/media"
VOICE_PATH = "/telephony/twilio/voice"
STREAM_TOKEN_TTL_S = 120
# 8 kHz μ-law: 400 ms per outbound media message keeps the WebSocket chatter low and the clear() response fast.
MAX_MEDIA_PAYLOAD_BYTES = 3_200
_DEFAULT_PORTS = {"https": 443, "http": 80, "wss": 443, "ws": 80}


# -- request signature (Twilio's documented scheme) --


def twilio_signature(url: str, params: Iterable[tuple[str, str]], auth_token: str) -> str:
    """Base64 HMAC-SHA1 over the URL followed by every ``name + value``, sorted by name then value."""
    data = url + "".join(name + value for name, value in sorted(set(params)))
    digest = hmac.new(auth_token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def _port_variants(url: str) -> set[str]:
    """The URL as signed may or may not spell out the default port; Twilio's own validators accept both."""
    parts = urlsplit(url)
    default = _DEFAULT_PORTS.get(parts.scheme)
    variants = {url}
    if default is None or not parts.hostname:
        return variants
    host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
    if parts.port in (None, default):
        variants.add(urlunsplit(parts._replace(netloc=host)))
        variants.add(urlunsplit(parts._replace(netloc=f"{host}:{default}")))
    return variants


def valid_twilio_signature(url: str, params: list[tuple[str, str]], signature: str | None, auth_token: str) -> bool:
    if not signature or not auth_token:
        return False
    return any(
        hmac.compare_digest(twilio_signature(candidate, params, auth_token), signature)
        for candidate in _port_variants(url)
    )


# -- stream token: binds the media WebSocket to the call Twilio asked us to answer --


def _stream_key(secret: str) -> bytes:
    return hashlib.sha256(b"voxcare-telephony-stream\0" + secret.encode("utf-8")).digest()


def issue_stream_token(call_sid: str, secret: str, *, now: float | None = None, ttl_s: int = STREAM_TOKEN_TTL_S) -> str:
    expires = int(now if now is not None else time.time()) + ttl_s
    mac = hmac.new(_stream_key(secret), f"{call_sid}.{expires}".encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{mac}"


def verify_stream_token(token: object, call_sid: object, secret: str, *, now: float | None = None) -> bool:
    if not isinstance(token, str) or not isinstance(call_sid, str) or not call_sid or not secret:
        return False
    expires_text, _, mac = token.partition(".")
    if not expires_text.isdigit() or not mac:
        return False
    if int(expires_text) < (now if now is not None else time.time()):
        return False
    expected = hmac.new(_stream_key(secret), f"{call_sid}.{expires_text}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, mac)


# -- TwiML --


def media_stream_url(webhook_url: str, settings: TelephonySettings) -> str:
    """``wss://`` URL of the media socket on the same public host as the webhook."""
    base = settings.public_url or webhook_url
    parts = urlsplit(base)
    scheme = "ws" if parts.scheme in ("http", "ws") else "wss"
    return urlunsplit((scheme, parts.netloc, MEDIA_PATH, "", ""))


def connect_stream_twiml(stream_url: str, token: str, *, locale_hint: str | None = None) -> str:
    """``<Connect><Stream>``; ``locale_hint`` (the language of the caller's number) rides along as a stream
    parameter, so the media socket opens the call in it. The caller's number itself is not passed on."""
    hint = f'<Parameter name="locale_hint" value={quoteattr(locale_hint)}/>' if locale_hint in SUPPORTED else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response><Connect>"
        f"<Stream url={quoteattr(stream_url)}>"
        f'<Parameter name="token" value={quoteattr(token)}/>'
        f"{hint}"
        "</Stream>"
        "</Connect></Response>"
    )


def busy_twiml() -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response><Reject reason="busy"/></Response>'


# -- media stream --


class TwilioMediaStream:
    """:class:`~.bridge.CarrierLink` over one Twilio Media Streams WebSocket."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self.stream_sid: str | None = None
        self._lock = asyncio.Lock()
        self.open = True

    async def _send(self, message: dict) -> None:  # type: ignore[type-arg]
        if not self.open or self.stream_sid is None:
            return
        async with self._lock:
            try:
                await self.websocket.send_text(json.dumps({**message, "streamSid": self.stream_sid}))
            except Exception:
                self.open = False

    async def send_audio(self, ulaw: bytes) -> None:
        for start in range(0, len(ulaw), MAX_MEDIA_PAYLOAD_BYTES):
            payload = base64.b64encode(ulaw[start : start + MAX_MEDIA_PAYLOAD_BYTES]).decode("ascii")
            await self._send({"event": "media", "media": {"payload": payload}})

    async def send_mark(self, name: str) -> None:
        await self._send({"event": "mark", "mark": {"name": name}})

    async def clear(self) -> None:
        await self._send({"event": "clear"})


_active_calls = 0


def active_calls() -> int:
    """Calls this process is serving now (the webhook answers busy above ``VOXCARE_TELEPHONY_MAX_CALLS``)."""
    return _active_calls


async def media_socket(websocket: WebSocket, boundary, settings: TelephonySettings | None = None) -> None:  # type: ignore[no-untyped-def]
    """Serve one Twilio Media Streams connection until hang-up."""
    global _active_calls
    settings = settings or load_telephony_settings()
    await websocket.accept()
    stream = TwilioMediaStream(websocket)
    bridge: CallBridge | None = None
    reason = "hangup"
    try:
        while True:
            try:
                text = await websocket.receive_text()
            except WebSocketDisconnect:
                break
            except (KeyError, RuntimeError):  # a binary or malformed frame: Twilio only sends JSON text
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            event = message.get("event")
            if event == "start":
                if bridge is not None:
                    continue
                start = message.get("start") if isinstance(message.get("start"), dict) else {}
                call_sid = start.get("callSid")
                params = start.get("customParameters") if isinstance(start.get("customParameters"), dict) else {}
                if not verify_stream_token(params.get("token"), call_sid, settings.auth_token):
                    logger.warning("telephony: media stream rejected (bad or expired stream token)")
                    reason = "rejected"
                    with contextlib.suppress(Exception):
                        await websocket.close(code=1008, reason="stream token rejected")
                    return
                stream.stream_sid = str(message.get("streamSid") or start.get("streamSid") or "")
                bridge = await CallBridge.answer(
                    boundary,
                    stream,
                    carrier_name=CARRIER,
                    call_id=str(call_sid),
                    verified=settings.caller_verified,
                    half_duplex=settings.half_duplex,
                    locale_hint=params.get("locale_hint") if params.get("locale_hint") in SUPPORTED else None,
                )
                _active_calls += 1
            elif bridge is None:
                continue  # "connected", or media before "start"
            elif event == "media":
                media = message.get("media") if isinstance(message.get("media"), dict) else {}
                if media.get("track", "inbound") != "inbound":
                    continue
                try:
                    audio = base64.b64decode(str(media.get("payload") or ""), validate=True)
                except (binascii.Error, ValueError):
                    continue
                await bridge.on_caller_audio(audio)
            elif event == "mark":
                mark = message.get("mark") if isinstance(message.get("mark"), dict) else {}
                await bridge.on_mark(str(mark.get("name") or ""))
            elif event == "dtmf":
                dtmf = message.get("dtmf") if isinstance(message.get("dtmf"), dict) else {}
                await bridge.on_dtmf(str(dtmf.get("digit") or ""))
            elif event == "stop":
                break
            if bridge is not None and bridge.ended:
                reason = bridge.end_reason or "session_ended"
                break
    except Exception as exc:
        reason = "error"
        logger.warning("telephony call ended on error", extra={"error_type": type(exc).__name__})
    finally:
        stream.open = False
        if bridge is not None:
            try:
                await bridge.close(reason)
            finally:
                _active_calls -= 1
        with contextlib.suppress(Exception):
            await websocket.close(code=1000)


__all__ = [
    "MEDIA_PATH",
    "VOICE_PATH",
    "TwilioMediaStream",
    "active_calls",
    "busy_twiml",
    "connect_stream_twiml",
    "issue_stream_token",
    "media_socket",
    "media_stream_url",
    "twilio_signature",
    "valid_twilio_signature",
    "verify_stream_token",
]
