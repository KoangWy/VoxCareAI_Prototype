"""Typed HTTP request schemas for the REST surface."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TextTurnRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2_000)
    source: str = "manual"


class HandoffRequest(BaseModel):
    reason: str = Field(default="caller_requested_support", min_length=1, max_length=200)


class SessionCreateRequest(BaseModel):
    """``verified=false`` starts an unverified call (Scenario 2); a fixture id reuses a §17 session."""

    verified: bool = True
    fixture_session_id: str | None = Field(default=None, max_length=64)
    # The caller's number (E.164, "+84..."): the opening is said in the language it suggests. Not stored.
    caller_number: str | None = Field(default=None, max_length=32)
    # The language of the page a web chat starts from (the VoxCom shop is Vietnamese). Like the number it only picks
    # the opening; the visitor's own words still decide the conversation language. Wins over the number.
    locale_hint: Literal["vi-VN", "en-US"] | None = None


__all__ = ["HandoffRequest", "SessionCreateRequest", "TextTurnRequest"]
