"""HTTP and WebSocket routes of the phone line (Twilio first)."""

from __future__ import annotations

import logging
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from fastapi import FastAPI, Request, Response, WebSocket

from ..locales import caller_number_locale
from .config import TelephonySettings, load_telephony_settings
from .twilio import (
    MEDIA_PATH,
    VOICE_PATH,
    active_calls,
    busy_twiml,
    connect_stream_twiml,
    issue_stream_token,
    media_socket,
    media_stream_url,
    valid_twilio_signature,
)

logger = logging.getLogger("voxcare.telephony")
XML = "text/xml; charset=utf-8"


def webhook_url(request: Request, settings: TelephonySettings) -> str:
    """The URL Twilio requested (and signed): the public base when one is configured, else this request's URL."""
    if not settings.public_url:
        return str(request.url)
    base = urlsplit(settings.public_url)
    prefix = base.path.rstrip("/")
    return urlunsplit((base.scheme, base.netloc, prefix + request.url.path, request.url.query, ""))


async def twilio_voice_answer(request: Request, settings: TelephonySettings | None = None) -> Response:
    settings = settings or load_telephony_settings()
    if not settings.enabled:
        return Response(status_code=503, content="TELEPHONY_NOT_CONFIGURED", media_type="text/plain")
    body = (await request.body()).decode("utf-8", errors="replace")
    params = parse_qsl(body, keep_blank_values=True)
    url = webhook_url(request, settings)
    if not valid_twilio_signature(url, params, request.headers.get("x-twilio-signature"), settings.auth_token):
        logger.warning("telephony: webhook rejected (bad Twilio signature)")
        return Response(status_code=403, content="TWILIO_SIGNATURE_INVALID", media_type="text/plain")
    form = dict(params)
    call_sid = form.get("CallSid", "")
    if not call_sid:
        return Response(status_code=400, content="CALL_SID_MISSING", media_type="text/plain")
    if active_calls() >= settings.max_calls:
        return Response(content=busy_twiml(), media_type=XML)
    token = issue_stream_token(call_sid, settings.auth_token)
    # A Vietnamese number (+84) hears the Vietnamese opening, another country's the English one; the caller's words
    # still decide the call language (locales.caller_number_locale)
    hint = caller_number_locale(form.get("From"))
    return Response(
        content=connect_stream_twiml(media_stream_url(url, settings), token, locale_hint=hint), media_type=XML
    )


def register(app: FastAPI) -> None:
    from ..http.bootstrap import boundary

    @app.post(VOICE_PATH, include_in_schema=False)
    async def twilio_voice(request: Request) -> Response:
        """Incoming call: answer with ``<Connect><Stream>`` to the media socket (signature-checked)."""
        return await twilio_voice_answer(request)

    @app.websocket(MEDIA_PATH)
    async def twilio_media(websocket: WebSocket) -> None:
        await media_socket(websocket, boundary)


__all__ = ["register", "twilio_voice_answer", "webhook_url"]
