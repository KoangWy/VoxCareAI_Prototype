"""Provider factories: per-session dialogue cascades and per-connection speech adapters.

Factories read validated :mod:`voxcare.config` settings; API keys are only
checked for presence. A provider/transport value that fails validation raises
:exc:`ProviderUnavailable` with a stable machine-readable ``code``.
"""

from __future__ import annotations

import os

from ..config import ConfigError, ProviderSettings, load_provider_settings
from ..locales import EN, VI, fixed_call_locale
from .asr import AsrConnection, DeepgramConnection, VoskConnection
from .base import ProviderUnavailable
from .keyword import KeywordPlanner
from .llm import AnthropicMessagesAdapter, CascadeDialogueProvider, OpenAIChatCompletionsAdapter, OpenAIResponsesAdapter
from .tts import ElevenLabsTTS, PiperTTS
from .vieneu import VieNeuTTS

SpeechSynthesizer = ElevenLabsTTS | PiperTTS | VieNeuTTS


def _settings(code: str) -> ProviderSettings:
    try:
        return load_provider_settings()
    except ConfigError as exc:
        raise ProviderUnavailable(str(exc), code=code) from None


def asr_connection_from_env(locale: str = EN) -> AsrConnection:
    if _settings("ASR_PROVIDER_UNSUPPORTED").asr_provider == "vosk":
        return VoskConnection.from_env(locale)
    return DeepgramConnection.from_env(locale)


def tts_from_env(locale: str = EN) -> SpeechSynthesizer:
    # VOXCARE_TTS_PROVIDER_VI can give Vietnamese replies their own voice provider.
    provider = _settings("TTS_PROVIDER_UNSUPPORTED").tts_provider_for(locale == VI)
    if provider == "vieneu":
        return VieNeuTTS.from_env(locale)
    if provider == "piper":
        return PiperTTS.from_env(locale)
    return ElevenLabsTTS.from_env(locale)


def call_speech_locales(locked: str | None = None) -> tuple[str, ...]:
    """The languages a voice call can be answered in, primary first.

    ``locked``: the call's language is already known (an earlier utterance or ``VOXCARE_CALL_LOCALE``). Otherwise
    every language whose recognizer and voice are both configured; English is the primary (it is what a
    single-language deployment speaks), Vietnamese joins when its models or provider settings are present.
    """
    wanted = locked or fixed_call_locale()
    if wanted:
        return (wanted,)
    available = [EN]
    for locale in (VI,):
        try:
            asr_connection_from_env(locale)
            tts_from_env(locale)
        except ProviderUnavailable:
            continue
        available.append(locale)
    return tuple(available)


def conversation_factory_from_env() -> CascadeDialogueProvider | KeywordPlanner | None:
    """Create an independent cascade for each session, or None when the primary key is absent."""
    settings = _settings("CONVERSATION_TRANSPORT_UNSUPPORTED")
    if settings.conversation_provider == "keyword":
        return KeywordPlanner()  # offline demo stand-in: no model, no network
    if settings.conversation_provider == "anthropic":
        # Anthropic as the primary model; there is no fallback in this mode.
        anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not anthropic_key:
            return None
        primary_anthropic = AnthropicMessagesAdapter(
            api_key=anthropic_key, model=settings.anthropic_model, base_url=settings.anthropic_base_url
        )
        return CascadeDialogueProvider(primary_anthropic, None)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    primary: OpenAIResponsesAdapter | OpenAIChatCompletionsAdapter
    if settings.openai_transport == "chat":
        primary = OpenAIChatCompletionsAdapter(
            api_key=api_key,
            model=settings.openai_model,
            base_url=settings.openai_base_url,
            session_header=settings.session_header,
            max_tokens=settings.openai_max_tokens,
            reasoning_effort=settings.openai_reasoning_effort,
        )
    else:
        primary = OpenAIResponsesAdapter(
            api_key=api_key, model=settings.openai_model, base_url=settings.openai_base_url
        )
    fallback_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    fallback = (
        AnthropicMessagesAdapter(
            api_key=fallback_key, model=settings.anthropic_model, base_url=settings.anthropic_base_url
        )
        if fallback_key
        else None
    )
    ttft_ms = os.getenv("VOXCARE_LLM_TTFT_TIMEOUT_MS", "").strip()
    timeout_s = int(ttft_ms) / 1000 if ttft_ms.isdigit() and int(ttft_ms) > 0 else 1.5
    return CascadeDialogueProvider(primary, fallback, primary_timeout_s=timeout_s)


__all__ = [
    "SpeechSynthesizer",
    "asr_connection_from_env",
    "call_speech_locales",
    "conversation_factory_from_env",
    "tts_from_env",
]
