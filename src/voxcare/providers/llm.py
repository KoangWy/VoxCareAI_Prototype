"""Conversation adapters: OpenAI Responses, chat-completions gateways, Anthropic fallback, and the cascade.

Every adapter implements the same ``plan_turn`` contract: return every tool
call the model emitted, in order (empty list = no tool), capped at
``MAX_TOOL_CALLS_PER_TURN``. The session renders a
draft answer from the tool results; with ``VOXCARE_REPLY_STYLE=natural`` it
asks the same model to word that answer (``compose_reply``, no tools) and keeps
it only when the output guard finds every fact in the tool results.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, TypeVar

from anthropic import AsyncAnthropic, BadRequestError
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI

from ..contracts import MAX_TOOL_CALLS_PER_TURN, PlannedCalls, PlannedToolCall
from .base import SYSTEM_PROMPT, ProviderUnavailable, chat_completions_tools, chat_messages, responses_tools

logger = logging.getLogger("voxcare.providers")

_REQUEST_TIMEOUT_S = 12.0
# Room for three tool calls plus any text the model writes first: at 250, a multi-tool plan was cut inside the
# JSON arguments and arrived as tool calls with empty inputs.
_RESPONSES_MAX_OUTPUT_TOKENS = 1024
_COMPOSE_MAX_OUTPUT_TOKENS = 400  # two or three spoken sentences


T = TypeVar("T")


class EmptyWording(RuntimeError):
    """The model answered a wording request without any text; the reason is logged, the draft is spoken."""


def _is_unsupported_parameter(exc: Exception, parameter: str) -> bool:
    """True when a gateway rejected an optional request parameter (unknown/extra argument)."""
    if isinstance(exc, TypeError) and parameter in str(exc):
        return True
    if isinstance(exc, APIStatusError):
        try:
            detail = str(exc.response.json())
        except Exception:
            detail = str(exc)
        lowered = detail.lower()
        return parameter.lower() in lowered and any(
            marker in lowered for marker in ("unknown", "unrecognized", "unsupported", "unexpected", "extra", "invalid")
        )
    return False


def _parse_arguments(raw: object) -> dict[str, Any]:
    try:
        arguments = json.loads(raw or "{}")  # type: ignore[arg-type]
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid function arguments") from exc
    if not isinstance(arguments, dict):
        raise TypeError("invalid function arguments")
    return arguments


def _capped(calls: list[PlannedToolCall], note: str = "") -> PlannedCalls:
    if len(calls) > MAX_TOOL_CALLS_PER_TURN:
        logger.info("parallel tool calls truncated", extra={"emitted": len(calls), "cap": MAX_TOOL_CALLS_PER_TURN})
    planned = PlannedCalls(calls[:MAX_TOOL_CALLS_PER_TURN])
    planned.note = " ".join(note.split())[:500] or None
    return planned


class OpenAIResponsesAdapter:
    """Design transport: OpenAI Responses API with strict allowlisted functions."""

    label = "OpenAI Responses"

    def __init__(self, *, api_key: str, model: str, base_url: str | None = None) -> None:
        self.model = model
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=_REQUEST_TIMEOUT_S, max_retries=0)

    async def plan_turn(
        self, *, user_text: str, history: Sequence[Mapping[str, str]], available_tools: Sequence[Mapping[str, object]]
    ) -> list[PlannedToolCall]:
        payload: dict[str, Any] = {
            "model": self.model,
            "instructions": SYSTEM_PROMPT,
            "input": chat_messages(user_text, history),
            "tools": responses_tools(available_tools),
            "tool_choice": "auto",
            "reasoning": {"effort": "none"},
            "max_output_tokens": _RESPONSES_MAX_OUTPUT_TOKENS,
            "stream": True,
            "parallel_tool_calls": True,  # Scenario 1 needs lookup + track, Scenario 7 three calls
        }
        try:
            stream = await self.client.responses.create(**payload)
        except (APIStatusError, TypeError) as exc:
            if not _is_unsupported_parameter(exc, "parallel_tool_calls"):
                raise
            payload.pop("parallel_tool_calls")
            stream = await self.client.responses.create(**payload)
        calls: list[PlannedToolCall] = []
        text: list[str] = []
        async for event in stream:
            if getattr(event, "type", None) == "response.output_text.delta":
                text.append(str(getattr(event, "delta", "") or ""))
                continue
            if getattr(event, "type", None) != "response.output_item.done":
                continue
            item = getattr(event, "item", None)
            if getattr(item, "type", None) != "function_call":
                continue
            calls.append(PlannedToolCall(item.name, _parse_arguments(item.arguments), getattr(item, "call_id", "")))
        return _capped(calls, "".join(text))

    async def compose_reply(self, *, system: str, messages: Sequence[Mapping[str, str]]) -> str:
        response = await self.client.responses.create(
            model=self.model,
            instructions=system,
            input=list(messages),
            reasoning={"effort": "none"},
            max_output_tokens=_COMPOSE_MAX_OUTPUT_TOKENS,
        )
        return str(getattr(response, "output_text", "") or "")


class OpenAIChatCompletionsAdapter:
    """Chat-completions transport for OpenAI-compatible gateways (demo deviation from the Responses design).

    One stable ``x-opencode-session`` id per instance (one VoxCare session)
    lets the gateway reuse prompt caching; history is still sent in full.
    """

    label = "OpenAI Chat Completions"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str | None = None,
        session_header: str | None = None,
        max_tokens: int = 1024,
        reasoning_effort: str | None = None,
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        headers = {"x-opencode-session": session_header or str(uuid.uuid4())}
        self.client = AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=_REQUEST_TIMEOUT_S, max_retries=0, default_headers=headers
        )

    async def plan_turn(
        self, *, user_text: str, history: Sequence[Mapping[str, str]], available_tools: Sequence[Mapping[str, object]]
    ) -> list[PlannedToolCall]:
        """Sends ``parallel_tool_calls=True``; a gateway that rejects it gets the same request without it."""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *chat_messages(user_text, history)],
            "tools": chat_completions_tools(available_tools),
            "tool_choice": "auto",
            "parallel_tool_calls": True,  # Scenario 1 needs lookup + track, Scenario 7 three calls
            "max_tokens": self.max_tokens,
            "stream": True,
        }
        if self.reasoning_effort:
            payload["extra_body"] = {"reasoning_effort": self.reasoning_effort}
        try:
            stream = await self.client.chat.completions.create(**payload)
        except (APIStatusError, TypeError) as exc:
            if not _is_unsupported_parameter(exc, "parallel_tool_calls"):
                raise
            payload.pop("parallel_tool_calls")
            stream = await self.client.chat.completions.create(**payload)
        pending: dict[int, dict[str, str]] = {}
        text: list[str] = []
        async for event in stream:
            choices = getattr(event, "choices", None) or []
            delta = getattr(choices[0], "delta", None) if choices else None
            if isinstance(getattr(delta, "content", None), str):
                text.append(delta.content)
            for piece in getattr(delta, "tool_calls", None) or []:
                entry = pending.setdefault(
                    int(getattr(piece, "index", 0) or 0), {"id": "", "name": "", "arguments": ""}
                )
                if getattr(piece, "id", None):
                    entry["id"] = str(piece.id)
                function = getattr(piece, "function", None)
                if function is not None:
                    entry["name"] += str(getattr(function, "name", None) or "")
                    entry["arguments"] += str(getattr(function, "arguments", None) or "")
        calls = [
            PlannedToolCall(entry["name"], _parse_arguments(entry["arguments"]), entry["id"])
            for _, entry in sorted(pending.items())
        ]
        return _capped(calls, "".join(text))

    async def compose_reply(self, *, system: str, messages: Sequence[Mapping[str, str]]) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "max_tokens": max(self.max_tokens, _COMPOSE_MAX_OUTPUT_TOKENS),
        }
        if self.reasoning_effort:
            payload["extra_body"] = {"reasoning_effort": self.reasoning_effort}
        response = await self.client.chat.completions.create(**payload)
        choices = getattr(response, "choices", None) or []
        return str(getattr(getattr(choices[0], "message", None), "content", "") or "") if choices else ""


class AnthropicMessagesAdapter:
    """Anthropic Messages with one tool call per turn: the sticky fallback, or the primary model
    when ``VOXCARE_CONVERSATION_PROVIDER=anthropic``."""

    label = "Anthropic Messages"

    def __init__(self, *, api_key: str, model: str, base_url: str | None = None) -> None:
        self.model = model
        self.client = AsyncAnthropic(api_key=api_key, base_url=base_url, timeout=_REQUEST_TIMEOUT_S, max_retries=0)
        # Recent models may think before answering by default; on a 300-400 token budget the thinking used it all
        # and the wording came back empty (stop_reason max_tokens, only a thinking block), and it adds seconds to a
        # voice turn. Thinking is switched off; a model or gateway that rejects the parameter gets it dropped.
        self._thinking: dict[str, object] | None = {"type": "disabled"}

    async def _streamed(self, **kwargs: Any) -> Any:
        async with self.client.messages.stream(**kwargs) as stream:
            return await stream.get_final_message()

    async def _create(self, call: Callable[..., Awaitable[T]], **kwargs: object) -> T:
        if self._thinking is not None:
            try:
                return await call(**kwargs, thinking=self._thinking)
            except BadRequestError as exc:
                if "thinking" not in str(exc).lower():
                    raise
                self._thinking = None
        return await call(**kwargs)

    async def plan_turn(
        self, *, user_text: str, history: Sequence[Mapping[str, str]], available_tools: Sequence[Mapping[str, object]]
    ) -> list[PlannedToolCall]:
        tools = [
            {"name": tool["name"], "description": tool["description"], "input_schema": tool["parameters"]}
            for tool in available_tools
        ]
        response = await self._create(
            self._streamed,
            model=self.model,
            max_tokens=_RESPONSES_MAX_OUTPUT_TOKENS,
            system=SYSTEM_PROMPT,
            messages=chat_messages(user_text, history),
            tools=tools,
            # several tool_use blocks in one response (lookup + track, search + compare + voucher), capped at 3
            tool_choice={"type": "auto", "disable_parallel_tool_use": False},
        )
        calls = [
            PlannedToolCall(block.name, block.input, block.id)
            for block in response.content
            if getattr(block, "type", None) == "tool_use"
        ]
        note = " ".join(str(block.text) for block in response.content if getattr(block, "type", None) == "text")
        if getattr(response, "stop_reason", None) == "max_tokens":
            note = f"{note} [output cut at the token limit]".strip()
        return _capped(calls, note)

    async def compose_reply(self, *, system: str, messages: Sequence[Mapping[str, str]]) -> str:
        response = await self._create(
            self.client.messages.create,
            model=self.model,
            max_tokens=_COMPOSE_MAX_OUTPUT_TOKENS,
            system=system,
            messages=list(messages),
        )
        text = " ".join(str(block.text) for block in response.content if getattr(block, "type", None) == "text")
        if not text.strip():
            kinds = sorted({str(getattr(block, "type", "?")) for block in response.content}) or ["nothing"]
            raise EmptyWording(
                f"no text (stop_reason {getattr(response, 'stop_reason', None)}, got {', '.join(kinds)})"
            )
        return text


class CascadeDialogueProvider:
    """Primary model with a sticky fallback after two consecutive retryable failures."""

    def __init__(
        self,
        primary: OpenAIResponsesAdapter | OpenAIChatCompletionsAdapter | AnthropicMessagesAdapter,
        fallback: AnthropicMessagesAdapter | None,
        *,
        primary_timeout_s: float | None = None,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        # LLM_TTFT_TIMEOUT_MS (guide §3.2, §8.3): a primary slower than this is a qualifying SERVICE_TIMEOUT.
        # The planner returns tool calls only, so the first complete plan stands in for the first token.
        # Applied only when a fallback exists; without one a slow answer is still better than none.
        self.primary_timeout_s = primary_timeout_s if fallback is not None else None
        self._fallback_active = False
        self._consecutive_retryable_failures = 0
        self._events: list[dict[str, str]] = []

    def drain_events(self) -> tuple[dict[str, str], ...]:
        events = tuple(self._events)
        self._events.clear()
        return events

    async def plan_turn(
        self, *, user_text: str, history: Sequence[Mapping[str, str]], available_tools: Sequence[Mapping[str, object]]
    ) -> list[PlannedToolCall]:
        call = {"user_text": user_text, "history": history, "available_tools": available_tools}
        if self._fallback_active:
            if self.fallback is None:
                raise ProviderUnavailable("fallback provider unavailable")
            return await self.fallback.plan_turn(**call)
        try:
            if self.primary_timeout_s:
                result = await asyncio.wait_for(self.primary.plan_turn(**call), timeout=self.primary_timeout_s)
            else:
                result = await self.primary.plan_turn(**call)
        except Exception as exc:
            if not self._is_retryable(exc):
                raise
            self._consecutive_retryable_failures += 1
            if self._consecutive_retryable_failures < 2 or self.fallback is None:
                raise
            self._fallback_active = True
            event = {
                "event": "LLM_PROVIDER_FAILOVER",
                "from_provider": getattr(self.primary, "label", "primary"),
                "to_provider": getattr(self.fallback, "label", "fallback"),
                "primary_model": str(getattr(self.primary, "model", "primary")),
                "active_model": str(getattr(self.fallback, "model", "fallback")),
                "failure_count": str(self._consecutive_retryable_failures),
            }
            self._events.append(event)
            logger.warning(
                "LLM_PROVIDER_FAILOVER", extra={key: value for key, value in event.items() if key != "event"}
            )
            return await self.fallback.plan_turn(**call)
        self._consecutive_retryable_failures = 0
        return result

    async def compose_reply(self, *, system: str, messages: Sequence[Mapping[str, str]]) -> str:
        """Words a read answer with whichever model is active; a failure here only costs the natural wording."""
        active = self.fallback if (self._fallback_active and self.fallback is not None) else self.primary
        return await active.compose_reply(system=system, messages=messages)

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        if isinstance(exc, (APITimeoutError, APIConnectionError, TimeoutError, asyncio.TimeoutError)):
            return True
        return isinstance(exc, APIStatusError) and exc.status_code >= 500


__all__ = [
    "AnthropicMessagesAdapter",
    "CascadeDialogueProvider",
    "OpenAIChatCompletionsAdapter",
    "OpenAIResponsesAdapter",
]
