"""Provider adapters (ASR, conversation, TTS) and the factories that select them from the environment."""

from __future__ import annotations

from .asr import AsrConnection, DeepgramConnection, LanguageDetectingAsr, VoskConnection
from .base import SYSTEM_PROMPT, ProviderStatus, ProviderUnavailable, provider_status
from .factories import (
    SpeechSynthesizer,
    asr_connection_from_env,
    call_speech_locales,
    conversation_factory_from_env,
    tts_from_env,
)
from .llm import AnthropicMessagesAdapter, CascadeDialogueProvider, OpenAIChatCompletionsAdapter, OpenAIResponsesAdapter
from .tts import ElevenLabsTTS, PiperTTS
from .vieneu import VieNeuTTS

__all__ = [
    "SYSTEM_PROMPT",
    "AnthropicMessagesAdapter",
    "AsrConnection",
    "CascadeDialogueProvider",
    "DeepgramConnection",
    "ElevenLabsTTS",
    "LanguageDetectingAsr",
    "OpenAIChatCompletionsAdapter",
    "OpenAIResponsesAdapter",
    "PiperTTS",
    "ProviderStatus",
    "ProviderUnavailable",
    "SpeechSynthesizer",
    "VieNeuTTS",
    "VoskConnection",
    "asr_connection_from_env",
    "call_speech_locales",
    "conversation_factory_from_env",
    "provider_status",
    "tts_from_env",
]
