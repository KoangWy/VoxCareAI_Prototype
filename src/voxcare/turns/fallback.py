"""Fallback turn judge: when the remote judge cannot answer, end turns with the baseline rule instead of stalling.

A remote judge (``jev`` or ``openrouter``) that is unconfigured, rejects the key, or keeps timing out never commits
a turn (TURN_CONTROL.md): every quiet episode then ends in two non-commit verdicts, ``DEGRADED`` and a recovery
prompt, so the caller's words are transcribed but never answered unless they press *Finish*. With
``VOXCARE_TURN_FALLBACK=baseline`` (the default) this wrapper answers such a judgment with
:class:`~voxcare.turns.controller.BaselineTurnJudge` instead, the same deterministic rule ``VOXCARE_TURN_MODE=baseline``
uses (ASR final and at least 500 ms of mic silence). The controller still decides; the fallback only supplies the
scores, so a turn is never committed on an error by itself.

- A hard failure (no key, HTTP 4xx other than 429, a malformed answer, a connection error) switches the session to
  the baseline rule for good: the credentials will not fix themselves mid-call.
- A soft failure (timeout, 429, 5xx) uses the baseline rule for that judgment only; two in a row switch for good.

Each switch leaves one notice (:meth:`FallbackTurnJudge.take_notice`) so the host can log it once.
"""

from __future__ import annotations

import asyncio

from .controller import BaselineTurnJudge, JevConfigurationError, JevJudge, JevJudgment, JevProviderError, TurnInput

FALLBACK_MODEL = "baseline-fallback"
SOFT_FAILURE_LIMIT = 2
# The judge must answer inside the controller's budget, or the controller times out first and holds.
_MARGIN_MS = 200
_SOFT_CODES = frozenset({"jev_timeout", "retryable_provider_error"})


def describe_failure(code: str) -> str:
    """A short, payload-free reason for the log."""
    if code == "jev_unconfigured":
        return "no API key is configured"
    if code in {"http_401", "http_403"}:
        return f"the API key was rejected (HTTP {code[5:]})"
    if code.startswith("http_"):
        return f"the judge answered HTTP {code[5:]}"
    if code == "jev_timeout":
        return "the judge did not answer in time"
    if code == "retryable_provider_error":
        return "the judge service is busy or failing"
    if code == "invalid_response":
        return "the judge sent an unreadable answer"
    return f"the judge could not be reached ({code})"


class FallbackTurnJudge:
    def __init__(self, primary: JevJudge, *, budget_ms: int, fallback: JevJudge | None = None) -> None:
        self.primary = primary
        self.fallback = fallback or BaselineTurnJudge()
        self.deadline_s = max(50, budget_ms - _MARGIN_MS) / 1000
        self.disabled_reason: str | None = None
        self._soft_failures = 0
        self._notice: str | None = None

    async def __call__(self, turn: TurnInput) -> JevJudgment:
        if self.disabled_reason is not None:
            return await self._baseline(turn)
        try:
            judgment = await asyncio.wait_for(self.primary(turn), timeout=self.deadline_s)
        except JevConfigurationError:
            return await self._fail(turn, "jev_unconfigured", hard=True)
        except TimeoutError:
            return await self._fail(turn, "jev_timeout", hard=False)
        except JevProviderError as exc:
            code = str(exc) or "provider_error"
            return await self._fail(turn, code, hard=code not in _SOFT_CODES)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # any other adapter fault is treated like a provider error
            return await self._fail(turn, type(exc).__name__, hard=True)
        self._soft_failures = 0
        return judgment

    def take_notice(self) -> str | None:
        """The reason of the latest switch to the baseline rule, once; None when nothing new happened."""
        notice, self._notice = self._notice, None
        return notice

    async def _fail(self, turn: TurnInput, code: str, *, hard: bool) -> JevJudgment:
        if not hard:
            self._soft_failures += 1
        if hard or self._soft_failures >= SOFT_FAILURE_LIMIT:
            self.disabled_reason = code
            self._notice = describe_failure(code)
        elif self._soft_failures == 1:
            self._notice = describe_failure(code) + " (this turn only)"
        return await self._baseline(turn)

    async def _baseline(self, turn: TurnInput) -> JevJudgment:
        judgment = await self.fallback(turn)
        return JevJudgment(
            turn_complete=judgment.turn_complete,
            holding_floor=judgment.holding_floor,
            addressed_to_agent=judgment.addressed_to_agent,
            taking_floor=judgment.taking_floor,
            model=FALLBACK_MODEL,
        )


__all__ = ["FALLBACK_MODEL", "FallbackTurnJudge", "describe_failure"]
