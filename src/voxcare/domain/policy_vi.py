"""The Vietnamese wording of the policy clauses (``data/policies_vi.json``), spoken on Vietnamese calls.

Retrieval still runs on the English clauses (``data/policies.json``), which stay the authoritative text; a
Vietnamese call reads the translation of the same clause id, so the clause cited is the same in both languages.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from importlib.resources import files
from typing import Any

from ..locales import VI, current_locale


@lru_cache(maxsize=1)
def _clauses() -> dict[str, dict[str, str]]:
    raw = files("voxcare.domain").joinpath("data/policies_vi.json").read_text(encoding="utf-8")
    return dict(json.loads(raw)["clauses"])


def vietnamese_clause(clause_id: str) -> dict[str, str]:
    """``{"title_vi", "content_vi"}`` for a clause id, or ``{}`` when it has no translation."""
    entry = _clauses().get(clause_id)
    if not entry:
        return {}
    return {"title_vi": entry["title_vi"], "content_vi": entry["content_vi"]}


def clause_text(clause: Mapping[str, Any]) -> str:
    """The clause text in the call language (the English text when no translation exists)."""
    if current_locale.get() == VI:
        entry = _clauses().get(str(clause.get("clause_id") or clause.get("policy_id") or ""))
        if entry:
            return entry["content_vi"]
    return str(clause["text"])


__all__ = ["clause_text", "vietnamese_clause"]
