"""Streaming ASR connections: Deepgram Nova-2 live adapter + offline Vosk adapter.

Both emit the same normalized event dicts (``transcript`` /
``provider_error`` / ``SpeechStarted`` / ``UtteranceEnd``) so the voice
socket flow is unchanged whichever provider is selected.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import websockets

from ..config import ConfigError, load_provider_settings
from ..locales import EN, VI, decide, is_confident, should_switch
from .base import ProviderUnavailable

logger = logging.getLogger("voxcare.providers")


#: Deepgram closes a live stream that received neither audio nor a KeepAlive for about 10 s (NET-0001). The voice
#: socket withholds the caller's audio while the assistant speaks (half-duplex echo gate), so a long greeting or
#: reply would starve the stream; a KeepAlive goes out once audio has paused this long (Deepgram advises 3-5 s).
DEEPGRAM_KEEPALIVE_S = 4.0

#: Brand and product words a Vietnamese caller says in English. Without a hint the Vietnamese model writes them as
#: Vietnamese-sounding words (live log 2026-11-20: "Panasonic" came back as "pnic", "Panda", "axonic"). Nova-2 takes
#: ``keywords=WORD:BOOST`` in every language; Nova-3 takes ``keyterm=WORD`` (no boost) instead.
DEEPGRAM_KEYWORDS_VI: tuple[str, ...] = (
    "Samsung",
    "Panasonic",
    "Toshiba",
    "Electrolux",
    "LG",
    "VoxCom",
    "OLED",
    "QLED",
    "Inverter",
    "Soundbar",
)
DEEPGRAM_KEYWORD_BOOST = 2


class DeepgramConnection:
    """Live Nova-2 WebSocket adapter; audio is PCM16 mono at 16 kHz."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "nova-2",
        language: str = "en-US",
        connector: Callable[..., Any] | None = None,
        keepalive_s: float = DEEPGRAM_KEEPALIVE_S,
        keywords: tuple[str, ...] = (),
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.language = language
        self.keywords = keywords
        self._connector = connector or websockets.connect
        self.socket = None
        self._receive_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._keepalive_s = keepalive_s
        self._last_audio_at = 0.0
        self._events: asyncio.Queue[dict[str, object] | None] = asyncio.Queue(maxsize=100)
        self._sequence = 0

    @classmethod
    def from_env(cls, locale: str = EN) -> DeepgramConnection:
        key = os.getenv("DEEPGRAM_API_KEY", "").strip()
        if not key:
            raise ProviderUnavailable("Deepgram API key is not configured", code="DEEPGRAM_NOT_CONFIGURED")
        if locale == VI:
            try:
                model = load_provider_settings().deepgram_model_vi
            except ConfigError as exc:
                raise ProviderUnavailable(str(exc), code="ASR_PROVIDER_UNSUPPORTED") from None
            return cls(api_key=key, model=model, language="vi", keywords=DEEPGRAM_KEYWORDS_VI)
        return cls(api_key=key)

    def _hints(self) -> dict[str, list[str]]:
        if not self.keywords:
            return {}
        if self.model.startswith("nova-3"):
            return {"keyterm": list(self.keywords)}
        return {"keywords": [f"{word}:{DEEPGRAM_KEYWORD_BOOST}" for word in self.keywords]}

    async def connect(self) -> None:
        query = urlencode(
            {
                "model": self.model,
                "language": self.language,
                "encoding": "linear16",
                "sample_rate": 16000,
                "channels": 1,
                "interim_results": "true",
                "smart_format": "true",
                "endpointing": 1000,
                "utterance_end_ms": 1000,
                "vad_events": "true",
                **self._hints(),
            },
            doseq=True,
        )
        self.socket = await self._connector(
            f"wss://api.deepgram.com/v1/listen?{query}",
            additional_headers={"Authorization": f"Token {self.api_key}"},
            max_size=1_048_576,
            ping_interval=20,
            open_timeout=8,
        )
        self._last_audio_at = asyncio.get_running_loop().time()
        self._receive_task = asyncio.create_task(self._receive())
        if self._keepalive_s > 0:
            self._keepalive_task = asyncio.create_task(self._keepalive())

    async def send_audio(self, pcm16: bytes) -> None:
        if self.socket is None:
            raise ProviderUnavailable("Deepgram connection is not open")
        if len(pcm16) > 64 * 1024:
            raise ValueError("audio frame too large")
        await self.socket.send(pcm16)
        self._last_audio_at = asyncio.get_running_loop().time()

    async def _keepalive(self) -> None:
        """Keep the stream open while no audio is flowing (the caller is muted during assistant speech)."""
        loop = asyncio.get_running_loop()
        tick = min(1.0, self._keepalive_s / 4)
        message = json.dumps({"type": "KeepAlive"})
        while True:
            await asyncio.sleep(tick)
            socket = self.socket
            if socket is None:
                return
            if loop.time() - self._last_audio_at < self._keepalive_s:
                continue
            try:
                await socket.send(message)
            except Exception as exc:  # the receive loop reports the ended stream; nothing more to keep alive
                logger.info("Deepgram keepalive stopped", extra={"error_type": type(exc).__name__})
                return
            self._last_audio_at = loop.time()

    async def finalize(self) -> None:
        if self.socket is not None:
            await self.socket.send(json.dumps({"type": "Finalize"}))

    async def events(self) -> AsyncIterator[dict[str, object]]:
        while True:
            item = await self._events.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            await asyncio.gather(self._keepalive_task, return_exceptions=True)
            self._keepalive_task = None
        if self.socket is not None:
            socket, self.socket = self.socket, None
            try:
                await socket.send(json.dumps({"type": "CloseStream"}))
            except Exception as exc:  # already closed by Deepgram (idle timeout, network): still tear down below
                logger.info("Deepgram stream already closed", extra={"error_type": type(exc).__name__})
            with contextlib.suppress(Exception):
                await socket.close()
        if self._receive_task is not None:
            self._receive_task.cancel()
            await asyncio.gather(self._receive_task, return_exceptions=True)
            self._receive_task = None

    async def _receive(self) -> None:
        try:
            assert self.socket is not None  # noqa: S101 - connect() invariant, not a security check
            async for raw in self.socket:
                if not isinstance(raw, str):
                    continue
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = message.get("type")
                if kind == "Results":
                    channel = message.get("channel") or {}
                    alternatives = channel.get("alternatives") or []
                    transcript = alternatives[0].get("transcript", "") if alternatives else ""
                    # A Finalize flush answers with from_finalize, not speech_final: the server asked for it because
                    # the caller went quiet, so it ends the utterance. An empty one still says "nothing more is
                    # coming" and is passed on, so the turn is not left waiting for a speech_final that never lands.
                    speech_final = bool(message.get("speech_final")) or bool(message.get("from_finalize"))
                    if transcript or speech_final:
                        self._sequence += 1
                        await self._events.put(
                            {
                                "type": "transcript",
                                "text": transcript,
                                "is_final": bool(message.get("is_final")) or speech_final,
                                "speech_final": speech_final,
                                "start": message.get("start"),
                                "duration": message.get("duration"),
                                "sequence": self._sequence,
                            }
                        )
                elif kind in {"SpeechStarted", "UtteranceEnd"}:
                    await self._events.put({"type": kind})
                elif kind == "Error":
                    await self._events.put({"type": "provider_error", "error_type": "DeepgramStreamError"})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Deepgram stream ended", extra={"error_type": type(exc).__name__})
            await self._events.put({"type": "provider_error", "error_type": type(exc).__name__})
        finally:
            await self._events.put(None)


VOSK_ALTERNATIVES = 3


def choose_alternative(result: dict[str, Any], locale: str = EN) -> str:
    """The transcript to use from a Vosk final result (plain, or n-best with ``alternatives``).

    The recognizer's first choice wins unless a lower one reads clearly more like a VoxCom request (an order code,
    a known term, more domain words): small models often rank "two monday" above "to monday" or "eerie for"
    above "eerie four" (implementation choice, measured on Piper speech). Vietnamese calls are rescored on
    Vietnamese VoxCom words and brands the same way.
    """
    # Session layer helpers, imported lazily to keep providers standalone.
    from ..session.tools import domain_score
    from ..session.vi_gloss import normalize_vietnamese_brands, vi_domain_score

    alternatives = [str(item.get("text", "")).strip() for item in result.get("alternatives", []) or []]
    alternatives = [text for text in alternatives if text] or [str(result.get("text", "")).strip()]
    score = domain_score if locale == EN else vi_domain_score
    best, best_score = alternatives[0], score(alternatives[0])
    for text in alternatives[1:]:
        candidate = score(text)
        if candidate > best_score:
            best, best_score = text, candidate
    # The Vietnamese recognizer spells foreign brands syllable by syllable ("sam sung"): write them as brands.
    return best if locale == EN else normalize_vietnamese_brands(best)


@lru_cache(maxsize=4)
def _load_vosk_model(model_path: str) -> Any:
    """One loaded Vosk model per path, shared by every connection (recognizers stay per-connection)."""
    from vosk import Model, SetLogLevel  # optional demo dependency

    SetLogLevel(-1)
    return Model(model_path)


def preload_vosk_models() -> list[str]:
    """Load the configured Vosk models once at start-up (about 4 s English, 8 s Vietnamese on a laptop CPU).

    Without it the first call after a restart waits for the load while the caller is already talking. Blocking: run
    it in a worker thread. Returns the locales that were loaded; a missing or unconfigured model is skipped quietly.
    """
    loaded: list[str] = []
    for locale in (EN, VI):
        try:
            connection = VoskConnection.from_env(locale)
        except ProviderUnavailable:
            continue
        try:
            _load_vosk_model(connection.model_path)
        except Exception as exc:  # reported, never fatal: the call path reports a missing model itself
            logger.warning("Vosk preload failed", extra={"locale": locale, "error_type": type(exc).__name__})
            continue
        loaded.append(locale)
    return loaded


# Decode granularity. The browser uplinks 16 ms frames (62 per second); one worker-thread hop per frame for each of
# two recognizers kept a call at about real time on a laptop CPU, so any extra load built a backlog (measured
# 2026-11-18: transcripts and VAD events up to 7 s late, turns never committed). Decoding 100 ms at a time and asking
# for a partial at most every 150 ms keeps both recognizers well under real time; 100 ms is far below what a caller
# notices.
VOSK_DECODE_BYTES = 3_200  # 100 ms of 16 kHz PCM16
VOSK_PARTIAL_INTERVAL_S = 0.15


def _join_results(first: str, rest: str, locale: str) -> str:
    """One final result from an endpoint plus the flushed tail after it (both Vosk JSON results)."""
    a, b = json.loads(first or "{}"), json.loads(rest or "{}")
    text = " ".join(part for part in (choose_alternative(a, locale), choose_alternative(b, locale)) if part)
    return json.dumps({"text": text})


class VoskConnection:
    """Offline Vosk streaming ASR (demo stack deviation from design §2.1).

    Emits the same normalized event dicts as DeepgramConnection so the voice
    socket flow is unchanged. Vosk final results stand in for speech_final;
    turn commit still requires the browser-local VAD quiet signal.
    """

    def __init__(
        self,
        *,
        model_path: str,
        recognizer_factory: Callable[[str], Any] | None = None,
        locale: str = EN,
    ) -> None:
        self.model_path = model_path
        self.locale = locale
        self._recognizer_factory = recognizer_factory
        self._recognizer: Any = None
        self._events: asyncio.Queue[dict[str, object] | None] = asyncio.Queue(maxsize=100)
        self._sequence = 0
        self._segment_id = 0.0
        self._last_partial = ""
        self._buffer = bytearray()
        self._partial_at = float("-inf")
        self._decoding = asyncio.Lock()  # a Kaldi recognizer is not thread-safe: one decode or finalize at a time

    @classmethod
    def from_env(cls, locale: str = EN) -> VoskConnection:
        try:
            settings = load_provider_settings()
        except ConfigError as exc:
            raise ProviderUnavailable(str(exc), code="ASR_PROVIDER_UNSUPPORTED") from None
        model_path = settings.vosk_model_vi if locale == VI else settings.vosk_model
        if not model_path:
            raise ProviderUnavailable("Vosk model path is not configured", code="VOSK_MODEL_NOT_CONFIGURED")
        if not Path(model_path).is_dir():
            raise ProviderUnavailable("Vosk model directory is missing", code="VOSK_MODEL_MISSING")
        if importlib.util.find_spec("vosk") is None:
            raise ProviderUnavailable("vosk is not installed (uv sync --group demo)", code="VOSK_NOT_INSTALLED")
        return cls(model_path=model_path, locale=locale)

    async def connect(self) -> None:
        if self._recognizer_factory is not None:
            self._recognizer = self._recognizer_factory(self.model_path)
            return

        def build() -> Any:
            from vosk import KaldiRecognizer  # optional demo dependency

            recognizer = KaldiRecognizer(_load_vosk_model(self.model_path), 16_000)
            recognizer.SetMaxAlternatives(VOSK_ALTERNATIVES)  # n-best, rescored for VoxCom terms in _emit_final
            return recognizer

        self._recognizer = await asyncio.to_thread(build)

    async def send_audio(self, pcm16: bytes) -> None:
        recognizer = self._recognizer
        if recognizer is None:
            raise ProviderUnavailable("Vosk connection is not open", code="VOSK_NOT_CONNECTED")
        if len(pcm16) > 64 * 1024:
            raise ValueError("audio frame too large")
        self._buffer.extend(pcm16)
        if len(self._buffer) < VOSK_DECODE_BYTES:
            return
        pcm, self._buffer = bytes(self._buffer), bytearray()
        async with self._decoding:
            await self._decode(recognizer, pcm)

    async def _decode(self, recognizer: Any, pcm: bytes) -> None:
        loop = asyncio.get_running_loop()
        want_partial = loop.time() - self._partial_at >= VOSK_PARTIAL_INTERVAL_S

        def run() -> tuple[bool, str | None]:
            if recognizer.AcceptWaveform(pcm):
                return True, recognizer.Result()
            return False, recognizer.PartialResult() if want_partial else None

        try:
            finalized, raw = await asyncio.to_thread(run)
            if self._recognizer is not recognizer:
                return  # closed while this audio was decoding (the call's language was just chosen): nothing to emit
            if finalized:
                await self._emit_final(raw or "{}")
            elif raw is not None:
                self._partial_at = loop.time()
                await self._emit_partial(raw)
        except ProviderUnavailable:
            raise
        except Exception as exc:
            logger.warning("Vosk stream failed", extra={"error_type": type(exc).__name__})
            await self._events.put({"type": "provider_error", "error_type": type(exc).__name__})

    async def _emit_final(self, raw: str) -> None:
        text = choose_alternative(json.loads(raw), self.locale)
        self._last_partial = ""
        if not text:
            return
        self._segment_id += 1.0
        self._sequence += 1
        await self._events.put(
            {
                "type": "transcript",
                "text": text,
                "is_final": True,
                "speech_final": True,
                "start": self._segment_id,
                "duration": None,
                "sequence": self._sequence,
            }
        )

    async def _emit_partial(self, raw: str) -> None:
        if self._recognizer is None:
            return
        text = str(json.loads(raw).get("partial", "")).strip()
        if not text or text == self._last_partial:
            return
        started = not self._last_partial
        self._last_partial = text
        self._sequence += 1
        if started:
            await self._events.put({"type": "SpeechStarted"})
        await self._events.put(
            {
                "type": "transcript",
                "text": text,
                "is_final": False,
                "speech_final": False,
                "start": self._segment_id + 1.0,
                "duration": None,
                "sequence": self._sequence,
            }
        )

    async def finalize(self) -> None:
        recognizer = self._recognizer
        if recognizer is None:
            return
        async with self._decoding:
            pcm, self._buffer = bytes(self._buffer), bytearray()
            locale = self.locale

            def run() -> str:
                # The tail still buffered belongs to this utterance: decode it before the recognizer is flushed.
                if pcm and recognizer.AcceptWaveform(pcm):
                    return _join_results(recognizer.Result(), recognizer.FinalResult(), locale)
                return str(recognizer.FinalResult())

            raw = await asyncio.to_thread(run)
            if self._recognizer is recognizer:
                await self._emit_final(raw)

    async def events(self) -> AsyncIterator[dict[str, object]]:
        while True:
            item = await self._events.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        self._recognizer = None
        self._buffer = bytearray()
        await self._events.put(None)


LocaleCallback = Callable[[str, bool], Awaitable[None]]


class LanguageDetectingAsr:
    """A call centre line with no language menu: the caller's first words pick the recognizer.

    Until the first utterance is understood, every frame goes to one recognizer per language. When one of them
    finalizes, the others are finalized on the same audio, :func:`voxcare.locales.decide` picks the language whose
    recognizer heard words of its own language ("xin chào" -> vi-VN, "hello" -> en-US), ``on_locale`` runs (the
    session switches voice and wording) and only then is the chosen recognizer's text emitted, so the first answer
    is already in the caller's language. The other recognizers are closed; from then on this is a pass-through.

    A wrong lock fails the whole call, so a first utterance that does not clearly read as one language
    (:func:`voxcare.locales.is_confident`: a tie, no evidence, a narrow lead, such as a hesitant "let me think" that
    the Vietnamese model hears as "là suy suyển") does not lock it. Nothing is emitted for it, both recognizers keep
    listening, and the next final decides on everything each one has heard so far ("let me think what is the return
    window for my TV" is plainly English). At most ``max_deferrals`` utterances are deferred; when the caller says
    nothing more for ``defer_s`` the best reading so far is taken (the default language on a tie), so a caller who
    stops after an unclear opening is still answered.

    Partial transcripts are held back while undecided (each recognizer's guess at the other language is noise).
    Exposes the same interface and event dicts as the single-language adapters.

    ``follow_language``: the call may change language later. The other recognizers are not closed once the language
    is chosen; they keep hearing the call as shadows, and each final of the call's recognizer is compared with what
    the shadows heard for the same audio (:func:`voxcare.locales.should_switch`). On a clear switch ``on_locale``
    runs again and the shadow's reading is emitted instead, so that answer is already in the caller's language (live
    report 2026-11-18: a call fixed to English on its first word turned every later Vietnamese line into English
    noise). ``initial_locale``: the call's language is already known (an earlier microphone start); it is chosen
    without asking ``on_locale`` again, and with ``follow_language`` the other recognizers still listen.
    """

    def __init__(
        self,
        connections: Mapping[str, Any],
        *,
        on_locale: LocaleCallback | None = None,
        default_locale: str | None = None,
        settle_s: float = 1.5,
        idle_settle_s: float = 0.25,
        defer_s: float = 4.0,
        max_deferrals: int = 2,
        follow_language: bool = False,
        initial_locale: str | None = None,
        switch_settle_s: float = 0.6,
    ) -> None:
        if not connections:
            raise ValueError("at least one recognizer is required")
        self.connections: dict[str, Any] = dict(connections)
        self.on_locale = on_locale
        self.default_locale = default_locale
        self.settle_s = settle_s
        self.idle_settle_s = idle_settle_s
        self.defer_s = defer_s
        self.max_deferrals = max_deferrals
        self.follow_language = follow_language
        self.initial_locale = initial_locale
        self.switch_settle_s = switch_settle_s
        self._shadow_heard: dict[str, list[str]] = {locale: [] for locale in self.connections}
        self.locale: str | None = None
        self._events: asyncio.Queue[dict[str, object] | None] = asyncio.Queue()
        self._pumps: dict[str, asyncio.Task] = {}
        self._locks = {locale: asyncio.Lock() for locale in self.connections}
        self._heard: dict[str, list[str]] = {locale: [] for locale in self.connections}
        self._last_final: dict[str, dict[str, object]] = {}
        self._pending = dict.fromkeys(self.connections, False)
        self._final_seen = {locale: asyncio.Event() for locale in self.connections}
        self._deciding = False
        self._deferrals = 0
        self._defer_task: asyncio.Task | None = None
        self._activity = asyncio.Event()  # the caller is still speaking while the lock is deferred
        self._speech_started = False
        self._sequence = 0
        # Each recognizer numbers its own segments: after a language switch the new one's ids are shifted past
        # every id already forwarded, so the voice transcript never mistakes new words for a repeat and drops them.
        self._start_offset: dict[str, float] = dict.fromkeys(self.connections, 0.0)
        self._max_start = 0.0
        self._closed = False

    async def connect(self) -> None:
        items = list(self.connections.items())
        results = await asyncio.gather(*(connection.connect() for _, connection in items), return_exceptions=True)
        failure: BaseException | None = None
        for (locale, _), result in zip(items, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning("ASR connection failed", extra={"locale": locale, "error_type": type(result).__name__})
                failure = failure or result
                self.connections.pop(locale)
        if not self.connections:
            assert failure is not None  # noqa: S101 - every connect() failed
            raise failure
        for locale, connection in self.connections.items():
            self._pumps[locale] = asyncio.create_task(self._pump(locale, connection))
        if len(self.connections) == 1:
            self._deciding = True
            await self._choose(next(iter(self.connections)), evidence=False)
        elif self.initial_locale in self.connections:
            self._deciding = True
            self.locale = self.initial_locale  # already known: no second announcement
            if not self.follow_language:
                await self._close_others(self.initial_locale)

    async def send_audio(self, pcm16: bytes) -> None:
        if self.locale is not None and not self.follow_language:
            await self._send(self.locale, pcm16)
            return
        await asyncio.gather(*(self._send(locale, pcm16) for locale in list(self.connections)))

    async def _send(self, locale: str, pcm16: bytes) -> None:
        connection = self.connections.get(locale)
        if connection is None:
            return
        try:
            async with self._locks[locale]:
                await connection.send_audio(pcm16)
        except Exception as exc:
            if self._closed or locale == self.locale or len(self.connections) <= 1:
                raise  # the call's own recognizer is gone: the caller decides what that means
            # A second recognizer whose stream the provider closed: the call goes on with the others. Its pump may
            # not have seen the end of the stream yet, so drop it here rather than fail every later frame.
            logger.warning("ASR stream lost on send", extra={"locale": locale, "error_type": type(exc).__name__})
            if self.locale is None:
                await self._drop(locale)
            else:
                await self._drop_shadow(locale)

    async def finalize(self) -> None:
        targets = [self.locale] if self.locale is not None else list(self.connections)
        for locale in targets:
            await self._finalize(locale)
        if self.locale is not None and self.follow_language:
            # The shadows' reading of the same words, ready for the comparison on the call recognizer's final.
            for locale in [item for item in self.connections if item != self.locale]:
                with contextlib.suppress(Exception):
                    await self._finalize(locale)

    async def _finalize(self, locale: str) -> None:
        connection = self.connections.get(locale)
        if connection is None:
            return
        async with self._locks[locale]:
            await connection.finalize()

    async def events(self) -> AsyncIterator[dict[str, object]]:
        while True:
            item = await self._events.get()
            if item is None:
                return
            yield item

    async def close(self) -> None:
        # Everything that ends the streams happens before the first await, so a cancelled close leaves no task behind.
        self._closed = True
        connections, self.connections = list(self.connections.values()), {}
        current = asyncio.current_task()
        pumps = [task for task in self._pumps.values() if task is not current]
        if self._defer_task is not None and self._defer_task is not current:
            pumps.append(self._defer_task)
        for task in pumps:
            task.cancel()
        self._events.put_nowait(None)
        try:
            for connection in connections:
                with contextlib.suppress(Exception):
                    await connection.close()
        finally:
            await asyncio.gather(*pumps, return_exceptions=True)

    # -- internals --

    def _forward(self, event: dict[str, object]) -> None:
        if event.get("type") == "transcript":
            self._sequence += 1
            event = {**event, "sequence": self._sequence}
            start = event.get("start")
            if isinstance(start, (int, float)) and not isinstance(start, bool):
                self._max_start = max(self._max_start, float(start))
        self._events.put_nowait(event)

    async def _pump(self, locale: str, connection: Any) -> None:
        try:
            async for event in connection.events():
                if self._closed:
                    return
                if self.locale is not None:
                    if locale == self.locale:
                        await self._call_event(locale, event)
                    else:
                        await self._shadow_event(locale, event)
                    continue
                await self._undecided(locale, event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("ASR stream failed", extra={"locale": locale, "error_type": type(exc).__name__})
            if self.locale is None:
                await self._drop(locale)
                return
            if locale == self.locale:
                self._forward({"type": "provider_error", "error_type": type(exc).__name__})
            else:
                await self._drop_shadow(locale)
                return
        if not self._closed and locale == self.locale:
            self._events.put_nowait(None)  # the chosen recognizer ended, so does this stream

    # -- after the decision: the call's recognizer, and shadows that may take over --

    async def _call_event(self, locale: str, event: dict[str, object]) -> None:
        start = event.get("start")
        offset = self._start_offset.get(locale, 0.0)
        if offset and isinstance(start, (int, float)) and not isinstance(start, bool):
            event = {**event, "start": float(start) + offset}
        if (
            not self.follow_language
            or len(self.connections) < 2
            or event.get("type") != "transcript"
            or not event.get("is_final")
            or not str(event.get("text", "")).strip()
        ):
            self._forward(event)
            return
        start = event.get("start")
        floor = float(start) if isinstance(start, (int, float)) and not isinstance(start, bool) else 0.0
        switched = await self._maybe_switch(str(event.get("text", "")).strip(), id_floor=floor)
        self._forward(event if switched is None else {**event, "text": switched})

    async def _shadow_event(self, locale: str, event: dict[str, object]) -> None:
        if not self.follow_language:
            return
        kind = event.get("type")
        if kind == "provider_error":
            await self._drop_shadow(locale)
            return
        if kind != "transcript":
            return
        text = str(event.get("text", "")).strip()
        if not event.get("is_final"):
            self._pending[locale] = bool(text)
            return
        self._pending[locale] = False
        if text:
            self._shadow_heard.setdefault(locale, []).append(text)
        self._final_seen[locale].set()

    async def _maybe_switch(self, call_text: str, *, id_floor: float = 0.0) -> str | None:
        """Compare one final of the call's recognizer with the shadows' reading; switch on a clear lead."""
        current = self.locale
        if current is None:
            return None
        others = [locale for locale in self.connections if locale != current]
        for locale in others:
            if not self._pending.get(locale):
                continue  # the shadow already finalized these words (or heard nothing)
            self._final_seen[locale].clear()
            try:
                await self._finalize(locale)
            except Exception as exc:
                logger.warning("ASR finalize failed", extra={"locale": locale, "error_type": type(exc).__name__})
                continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._final_seen[locale].wait(), timeout=self.switch_settle_s)
        heard = {locale: " ".join(self._shadow_heard.get(locale, [])) for locale in others}
        for locale in others:
            self._shadow_heard[locale] = []
        self._shadow_heard[current] = []
        winner = next((locale for locale in others if should_switch(current, call_text, locale, heard[locale])), None)
        if winner is None or self._closed:
            return None
        self.locale = winner
        self._start_offset[winner] = max(self._max_start, id_floor)  # before any await: its next ids follow
        logger.info("call language switched", extra={"from": current, "to": winner})
        if self.on_locale is not None:
            try:
                await self.on_locale(winner, True)
            except Exception as exc:
                logger.warning("language switch failed", extra={"locale": winner, "error_type": type(exc).__name__})
        return heard[winner]

    async def _drop_shadow(self, locale: str) -> None:
        connection = self.connections.pop(locale, None)
        if connection is not None:
            with contextlib.suppress(Exception):
                await connection.close()

    async def _undecided(self, locale: str, event: dict[str, object]) -> None:
        kind = event.get("type")
        if kind == "SpeechStarted":
            if not self._speech_started:
                self._speech_started = True
                self._forward(event)
            return
        if kind == "provider_error":
            await self._drop(locale)
            return
        if kind != "transcript":
            return
        text = str(event.get("text", "")).strip()
        if text:
            self._activity.set()
        if not event.get("is_final"):
            self._pending[locale] = self._pending[locale] or bool(text)
            return
        if text:
            self._heard[locale].append(text)
            self._last_final[locale] = event
        self._pending[locale] = False
        self._final_seen[locale].set()
        if text and not self._deciding:
            self._deciding = True
            await self._decide(first=locale)

    async def _drop(self, locale: str) -> None:
        connection = self.connections.pop(locale, None)
        self._final_seen[locale].set()
        if connection is None:
            return  # already dropped (a failed send and the stream's own error both report the same loss)
        with contextlib.suppress(Exception):
            await connection.close()
        if not self.connections:
            self._forward({"type": "provider_error", "error_type": "AllRecognizersFailed"})
            self._events.put_nowait(None)
        elif len(self.connections) == 1 and not self._deciding:
            self._deciding = True
            await self._choose(next(iter(self.connections)), evidence=False)

    async def _decide(self, *, first: str) -> None:
        others = [locale for locale in self.connections if locale != first]
        for locale in others:
            if self._final_seen[locale].is_set():
                continue
            try:
                await self._finalize(locale)
            except Exception as exc:
                logger.warning("ASR finalize failed", extra={"locale": locale, "error_type": type(exc).__name__})
                continue
            wait = self.settle_s if self._pending[locale] else self.idle_settle_s
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._final_seen[locale].wait(), timeout=wait)
        heard = {locale: " ".join(self._heard[locale]) for locale in self.connections}
        if (
            len(self.connections) > 1
            and self._deferrals < self.max_deferrals
            and not self._closed
            and not is_confident(heard)
        ):
            self._defer()
            return
        await self._choose_from(heard, first=first)

    async def _choose_from(self, heard: dict[str, str], *, first: str) -> None:
        locale, evidence = decide(heard, default=self.default_locale)
        if locale not in self.connections:
            locale = first
        await self._choose(locale, evidence=evidence)

    def _defer(self) -> None:
        """Too little to go on: keep both recognizers listening; the next final (or ``defer_s`` of quiet) decides."""
        self._deferrals += 1
        for seen in self._final_seen.values():
            seen.clear()  # the next decision finalizes and waits for every recognizer again
        self._activity.clear()
        self._deciding = False
        logger.info("call language deferred", extra={"deferrals": self._deferrals})
        if self._defer_task is None or self._defer_task.done():
            self._defer_task = asyncio.create_task(self._decide_when_quiet())

    async def _decide_when_quiet(self) -> None:
        """No more words after an unclear opening: take the best reading so far rather than leave the caller waiting."""
        while True:
            try:
                await asyncio.wait_for(self._activity.wait(), timeout=self.defer_s)
            except TimeoutError:
                break
            self._activity.clear()  # still talking: the next final decides; otherwise wait for quiet again
        if self.locale is not None or self._deciding or self._closed or not self.connections:
            return
        self._deciding = True
        heard = {locale: " ".join(self._heard[locale]) for locale in self.connections}
        await self._choose_from(heard, first=next(iter(self.connections)))

    async def _choose(self, locale: str, *, evidence: bool) -> None:
        deferred = self._defer_task
        if deferred is not None and deferred is not asyncio.current_task():
            deferred.cancel()
        if self.on_locale is not None:
            try:
                await self.on_locale(locale, evidence)
            except Exception as exc:
                logger.warning("language switch failed", extra={"locale": locale, "error_type": type(exc).__name__})
        text = " ".join(self._heard.get(locale, []))
        if text:
            base = self._last_final.get(locale) or {"start": 1.0, "duration": None}
            self._forward({**base, "type": "transcript", "text": text, "is_final": True, "speech_final": True})
        self.locale = locale
        if self.follow_language:
            for other in self.connections:
                self._pending[other] = False  # the shadows start from the next words
            return
        await self._close_others(locale)

    async def _close_others(self, locale: str) -> None:
        for other in [item for item in self.connections if item != locale]:
            connection = self.connections.pop(other)
            with contextlib.suppress(Exception):
                await connection.close()


AsrConnection = DeepgramConnection | VoskConnection | LanguageDetectingAsr
