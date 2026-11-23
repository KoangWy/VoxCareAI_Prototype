"""HTTP bootstrap: app factory, lifespan, turn-controller factory, and request-size bound.

Owns the FastAPI application object and the per-process
:class:`~voxcare.session.SessionBoundary` (the only shared mutable state).
Request bodies are capped at 64 KiB on the streamed body, not just on
``Content-Length``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ..config import ConfigError, TurnSettings, load_provider_settings, load_turn_settings
from ..observability.logging import configure_logging
from ..observability.otel import setup_tracing
from ..providers import conversation_factory_from_env
from ..runtime import build_runtime
from ..session import SessionBoundary
from ..turns import BaselineTurnJudge, TurnController
from ..turns.fallback import FallbackTurnJudge
from ..turns.jev import TypeSafeJevJudge
from ..turns.openrouter import OpenRouterDecisionsJudge

APP_ROOT = Path(__file__).resolve().parents[3]
STATIC_DIR = APP_ROOT / "static"
MAX_REQUEST_BYTES = 64 * 1024

load_dotenv(APP_ROOT / ".env", override=False)
configure_logging(
    level=os.getenv("VOXCARE_LOG_LEVEL", "INFO").strip().upper() or "INFO",
    fmt=os.getenv("VOXCARE_LOG_FORMAT", "json").strip().lower() or "json",
)
setup_tracing()
logger = logging.getLogger("voxcare.http")

# OpenRouter judges hold an httpx connection pool but no per-session state, so
# sessions share one judge per (model, budget); shutdown closes them.
_openrouter_judges: dict[tuple[str, int], OpenRouterDecisionsJudge] = {}


def build_turn_controller(settings: TurnSettings | None = None) -> TurnController:
    """A fresh per-session controller for the configured turn mode."""
    resolved = settings or load_turn_settings()
    config = resolved.config
    if resolved.mode == "baseline":
        return TurnController(judge=BaselineTurnJudge(), config=config)
    model = load_provider_settings().judge_model(resolved.mode)
    judge: TypeSafeJevJudge | OpenRouterDecisionsJudge
    if resolved.mode == "jev":
        judge = TypeSafeJevJudge(model=model, timeout_ms=config.jev_timeout_ms)
    else:
        key = (model, config.jev_timeout_ms)
        shared = _openrouter_judges.get(key)
        if shared is None:
            shared = _openrouter_judges[key] = OpenRouterDecisionsJudge(model=model, timeout_ms=config.jev_timeout_ms)
        judge = shared
    if resolved.fallback == "off":
        return TurnController(judge=judge, config=config)
    # Per session: a rejected key or a dead route switches this session to the baseline rule instead of
    # leaving every turn to degrade into a recovery prompt.
    return TurnController(judge=FallbackTurnJudge(judge, budget_ms=config.jev_timeout_ms), config=config)


boundary = SessionBoundary(
    dialogue=None,
    dialogue_factory=conversation_factory_from_env,
    turn_controller_factory=build_turn_controller,
)


def start_speech_preload() -> asyncio.Task | None:
    """Load the offline speech models in a worker thread while the server starts.

    The Vosk models take about 4 s (English) and 8 s (Vietnamese) to load on a laptop CPU; loaded on the first call,
    the caller's opening words waited behind them. Off with ``VOXCARE_PRELOAD_SPEECH=off``.
    """
    if os.getenv("VOXCARE_PRELOAD_SPEECH", "on").strip().lower() == "off":
        return None
    try:
        settings = load_provider_settings()
    except ConfigError:
        return None
    if settings.asr_provider != "vosk":
        return None
    from ..providers.asr import preload_vosk_models

    async def preload() -> None:
        try:
            loaded = await asyncio.to_thread(preload_vosk_models)
        except Exception as exc:  # never fatal: a call reports a missing model itself
            logger.warning("speech model preload failed: %s", type(exc).__name__)
            return
        logger.info("speech models preloaded: %s", ", ".join(loaded) or "none")

    return asyncio.get_running_loop().create_task(preload())


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    runtime = await build_runtime()
    boundary.attach(runtime)
    for note in runtime.notes:
        logger.info("data layer: %s", note)
    preload = start_speech_preload()
    try:
        yield
    finally:
        if preload is not None and not preload.done():
            preload.cancel()  # the worker thread finishes its load on its own; nothing waits for it
        detached = boundary.detach()
        if detached is not None:
            with contextlib.suppress(Exception):
                await detached.aclose()
    judges = list(_openrouter_judges.values())
    _openrouter_judges.clear()
    for judge in judges:
        with contextlib.suppress(Exception):
            await judge.aclose()


class RevalidatedStaticFiles(StaticFiles):
    """Static assets have no version in their URL, so the browser must revalidate them (ETag -> 304).

    Without an explicit directive browsers guess a freshness lifetime from Last-Modified, and staff keep
    running the previous release's JavaScript against the new API after an upgrade.
    """

    def file_response(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        response = super().file_response(*args, **kwargs)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


def create_app() -> FastAPI:
    from .. import __version__
    from . import routes

    app = FastAPI(title="VoxCare AI voice-support prototype", version=__version__, lifespan=lifespan)
    app.mount("/static", RevalidatedStaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def bound_request_size(request: Request, call_next):  # type: ignore[no-untyped-def]
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > MAX_REQUEST_BYTES:
            return JSONResponse(status_code=413, content={"error": "REQUEST_TOO_LARGE"})
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_REQUEST_BYTES:
                return JSONResponse(status_code=413, content={"error": "REQUEST_TOO_LARGE"})
        request._body = bytes(body)
        return await call_next(request)

    routes.register(app)
    return app


app = create_app()

__all__ = ["APP_ROOT", "MAX_REQUEST_BYTES", "STATIC_DIR", "app", "boundary", "build_turn_controller", "create_app"]
