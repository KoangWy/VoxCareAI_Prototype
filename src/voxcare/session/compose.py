"""Natural wording of read answers, and the output guard that decides whether it may be spoken.

The guide (§8.2) lets the model write the reply under rules 1-7 with deterministic output guards. Here the
session always renders a correct draft from the tool results first; the model may then reword it
(``VOXCARE_REPLY_STYLE=natural``). The wording is spoken only when :func:`check_composed` finds nothing in it that
the tool results, the draft or the caller's words do not contain; otherwise the draft is spoken. Lines the design
fixes verbatim (refusals, out-of-domain admission, OPD fallbacks, handoff, write previews) are never reworded:
only answered reads are.

For turns where the model called no tool, its own short reply ("Sorry, I didn't catch that...") replaces the
generic clarification when :func:`check_small_talk` finds no facts or promises in it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Any

MAX_COMPOSED_CHARS = 700
MAX_SMALL_TALK_CHARS = 320

_CODE = re.compile(r"\b(?:ORD-\d{4}|TICK-CS-\d+|HND-[\w-]+|VOXCOM_\w+|[A-Z]{2,3}-[A-Z]{2,4}-\d{2,3}(?:-[A-Z]{2})?)\b")
_NUMBER = re.compile(r"\d[\d,.]*\d|\d")
_NUMBER_WORDS = {
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
    "twenty": "20",
    "thirty": "30",
    "forty": "40",
    "fifty": "50",
    "sixty": "60",
    "hundred": "100",
    "thousand": "1000",
    "million": "1000000",
}
_TIME_WORDS = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|june|july|"
    r"august|september|october|november|december|today|tonight|tomorrow|yesterday|soon|shortly|this\s+week|"
    r"next\s+week|any\s+day)\b",
    re.IGNORECASE,
)
# "I've cancelled", "I'll record", "we moved", "has been updated": an action the assistant did not take.
# Present-tense policy wording ("we deliver free within 10 km") is not a claim.
_ACTION_VERB = (
    r"(?:cancel|chang|mov|reschedul|updat|plac|submitt?|refund|record|book|arrang|creat|process|sen[dt]|"
    r"escalat|transferr?|connect|appl(?:y|ie)|dispatch)"
)
_ACTION_CLAIM = re.compile(
    rf"\b(?:i|we)(?:'ve|\s+have|'ll|\s+will|\s+just|\s+already|'m\s+going\s+to|\s+am\s+going\s+to)\s+"
    rf"(?:already\s+)?{_ACTION_VERB}\w*"
    rf"|\b(?:i|we)\s+{_ACTION_VERB}\w*ed\b|\b(?:i|we)\s+sent\b"
    rf"|\b(?:has|have)\s+been\s+{_ACTION_VERB}\w*",
    re.IGNORECASE,
)
# In small talk "how can I help you today?" is harmless; a day or arrival word is not.
_SCHEDULE_WORDS = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|yesterday|soon|shortly|"
    r"next\s+week|any\s+day|on\s+its\s+way|arriv\w*)\b",
    re.IGNORECASE,
)
# Comments on earlier turns ("I need to correct my last answer", "I haven't actually recorded...") are never the
# model's to make: it does not see the tool results of earlier turns in full (log SES-b084bbd8).
_PAST_CLAIM = re.compile(
    r"\b(?:correct\s+(?:my|that|something|myself)|shouldn'?t\s+have|don'?t\s+rely|not\s+actually|"
    r"(?:did\s*n[o']?t|have\s*n[o']?t|has\s*n[o']?t|was\s*n[o']?t|were\s*n[o']?t)\s+(?:actually\s+|really\s+)?"
    r"(?:look|check|record|search|log|create|been)|recorded|ticket|my\s+(?:last|earlier|previous)\s+answer)",
    re.I,
)
# A small-talk reply may not promise or acknowledge an action ("I'll go ahead with the technician request",
# "Thank you for confirming"): only the application records requests (log SES-b084bbd8 replay, turns 13-14).
_PROMISE = re.compile(
    r"\b(?:i'?ll|i\s+will|i\s+am\s+going\s+to|i'?m\s+going\s+to|go(?:ing)?\s+ahead|for\s+confirming|"
    r"(?:technician|service|repair)\s+(?:request|visit|appointment))\b",
    re.I,
)
# The model's own notes leak as replies: "The caller wants a human agent. Escalating now." (live log
# SES-2c52b930, turn 9) narrates the caller in the third person and announces a hand-off nobody recorded.
_NARRATION = re.compile(
    r"\bthe\s+(?:caller|customer|user)\s+(?:wants|is|has|asked|asks|needs|would|said|says|seems)\b"
    r"|\b(?:escalat\w*|transferring|connecting\s+(?:you|them|the\s+caller))\b|\bngười\s+gọi\b",
    re.I,
)
_LOOKUP_PROMISE = re.compile(
    r"\b(?:let\s+me|i'll|i\s+will|i\s+am\s+going\s+to)\s+(?:check|look|see|find|search|pull)\b"
    # "I can search our washing machine range for you right now" (live test 2026-11-15, O8): nothing was searched
    r"|\b(?:search|look\s+up|check|find|pull\s+up)\b[^.?!]{0,50}\bright\s+now\b",
    re.I,
)
_MARKUP = re.compile(r"[*_#`]|^\s*[-•]\s", re.MULTILINE)
# The D§9.3 condition (eligibility needs a technician's certification), not "certified technician dispatch".
_CERTIFICATION = re.compile(r"technician\s+certif|certified\s+by\s+a\s+voxcom", re.IGNORECASE)
_CLAUSE = re.compile(r"\bclause\s+(\d+(?:\.\d+)?)", re.IGNORECASE)


def facts_json(results: Iterable[Any]) -> str:
    """The tool results the model may use, as compact JSON (envelopes as the middleware returned them)."""
    items = [
        {"tool": result.name, "ok": bool(result.ok), "result": result.envelope}
        for result in results
        if getattr(result, "envelope", None) is not None
    ]
    return json.dumps(items, ensure_ascii=False, default=str)[:8000]


def clean(text: str) -> str:
    """Spoken text only: drop markdown marks and collapse whitespace."""
    return " ".join(_MARKUP.sub(" ", text or "").split())


def _numbers(text: str) -> set[str]:
    return {match.replace(",", "").rstrip(".") for match in _NUMBER.findall(text)}


_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


_DAY_FIRST_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def _date_words(corpus: str) -> set[str]:
    """Month and weekday names of the dates in the results: "2026-10-15" may be said "Thursday, October 15", and the
    policy's day-first "01/11/2022" "November 1, 2022" (live test 2026-11-15: both had been rejected as invented)."""
    words: set[str] = set()
    found = [(year, month, day) for year, month, day in _ISO_DATE.findall(corpus)]
    found += [(year, month, day) for day, month, year in _DAY_FIRST_DATE.findall(corpus)]
    for year, month, day in found:
        try:
            when = date(int(year), int(month), int(day))
        except ValueError:
            continue
        words.update({_MONTHS[when.month - 1], _WEEKDAYS[when.weekday()]})
    return words


def _top_clauses(facts: str) -> set[str]:
    """The first clause number of each policy search in the results."""
    try:
        items = json.loads(facts)
    except (ValueError, TypeError):
        return set()
    tops: set[str] = set()
    for item in items if isinstance(items, list) else []:
        clauses = (item.get("result") or {}).get("clauses") if isinstance(item, dict) else None
        if item.get("tool") == "retrieve_policy_clauses" and clauses:
            found = _CLAUSE.findall(str(clauses[0].get("clause_ref", "")))
            tops.update(found[:1])
    return tops


def _counts(facts: str) -> set[str]:
    """How many items each list in the results holds: "two TVs" for a two-product comparison is not invented
    (live test 2026-11-15: D1 and I2 had been rejected for "two")."""
    counts: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            counts.add(str(len(value)))
            for item in value:
                walk(item)

    try:
        walk(json.loads(facts))
    except (ValueError, TypeError):
        return set()
    return counts


def _addresses(facts: str) -> list[str]:
    """The street part of every address in the results (what a reply must not read out)."""
    found: list[str] = []

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for name, item in value.items():
                walk(item, name)
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and "address" in key.lower() and len(value) > 6:
            found.append(value.split(",")[0].strip().lower())

    try:
        walk(json.loads(facts))
    except (ValueError, TypeError):
        return []
    return [street for street in found if len(street) > 6]


def check_composed(reply: str, *, draft: str, facts: str, user_text: str) -> str | None:
    """Why the model's wording may not be spoken (a short reason), or None when it passes.

    Every code, number, number word, date or arrival word must already be in the draft, the tool results or the
    caller's words; no action may be claimed; the clause and the technician condition of the draft must survive.
    """
    if not reply:
        return "empty"
    if len(reply) > MAX_COMPOSED_CHARS:
        return "too long"
    corpus = f"{draft}\n{facts}\n{user_text}"
    corpus_lower = corpus.lower()
    for code in _CODE.findall(reply):
        if code not in corpus:
            return f"code {code} is not in the results"
    allowed_numbers = _numbers(corpus) | _counts(facts)
    for number in _numbers(reply):
        if number not in allowed_numbers:
            return f"number {number} is not in the results"
    for word in re.findall(r"[a-z]+", reply.lower()):
        digits = _NUMBER_WORDS.get(word)
        if digits and word not in corpus_lower and digits not in allowed_numbers:
            return f"number word '{word}' is not in the results"
    dated = _date_words(corpus)
    for match in _TIME_WORDS.finditer(reply):
        word = match.group(0).lower()
        if word not in corpus_lower and word not in dated:
            return f"time word '{match.group(0)}' is not in the results"
    reply_lower = reply.lower()
    for street in _addresses(facts):
        if street in reply_lower:
            return "reads out the delivery address"
    claim = _ACTION_CLAIM.search(reply)
    if claim:
        return f"claims an action ('{claim.group(0)}')"
    draft_clauses = set(_CLAUSE.findall(draft))
    named = set(_CLAUSE.findall(reply))
    if draft_clauses and not draft_clauses & named:
        return "drops the clause reference"
    # the best clause of every search is named (live test 2026-11-15: B1 had kept 3.1 and dropped the return
    # clause 4.1); lower-ranked clauses may be left to the screen
    missing = sorted(_top_clauses(facts) - named)
    if missing:
        return f"drops Clause {', '.join(missing)}"
    if _CERTIFICATION.search(draft) and "technician" not in reply.lower():
        return "drops the technician condition"
    return None


def check_small_talk(reply: str) -> str | None:
    """Why the model's no-tool reply may not be spoken, or None. It may carry no facts, promises or look-ups."""
    if not reply:
        return "empty"
    if len(reply) > MAX_SMALL_TALK_CHARS:
        return "too long"
    if _CODE.search(reply) or _NUMBER.search(reply):
        return "contains a code or number"
    if _SCHEDULE_WORDS.search(reply):
        return "contains a date or time word"
    if _ACTION_CLAIM.search(reply):
        return "claims an action"
    if _PROMISE.search(reply):
        return "promises or acknowledges an action"
    if _NARRATION.search(reply):
        return "narrates the call instead of answering"
    if _LOOKUP_PROMISE.search(reply):
        return "promises a look-up that will not happen"
    if "[output cut" in reply or "[" in reply:
        return "cut off" if "[output cut" in reply else "contains a bracketed note"
    if _PAST_CLAIM.search(reply):
        return "comments on an earlier turn"
    return None


def actions_note(results: Sequence[Any]) -> str:
    """What the application did on a turn, in a few words, for the model's view of the conversation.

    The model sees only the spoken replies otherwise, and took answers it had not planned for its own guesses: it
    apologised for "warranty clauses I didn't look up" and told the caller nothing had been recorded when two
    tickets had been (log SES-b084bbd8, turns 2, 3 and 11).
    """
    parts: list[str] = []
    for result in results:
        name = getattr(result, "name", "")
        envelope = getattr(result, "envelope", None) or {}
        if not getattr(result, "ok", False):
            parts.append(f"{name} failed ({getattr(result, 'error_code', None) or 'error'})")
        elif name == "retrieve_policy_clauses":
            refs = [str(clause.get("clause_ref", "")).replace("Clause ", "") for clause in envelope.get("clauses", [])]
            parts.append(f"quoted policy clauses {', '.join(refs)} from the policy tool" if refs else "found no clause")
        elif name in {"search_catalog", "compare_products"}:
            rows = envelope.get("results") or envelope.get("products") or []
            skus = [str(row.get("sku")) for row in rows if row.get("sku")]
            parts.append(f"{name} returned {', '.join(skus) or 'no products'}")
        elif name == "escalate_to_human":
            parts.append(f"recorded a staff follow-up request, ticket {envelope.get('ticket_number')}")
        elif name in {"lookup_order_details", "track_shipment_status"}:
            order = envelope.get("order") or envelope.get("shipment") or {}
            parts.append(f"{name} for {order.get('order_code') or 'the order'}")
        else:
            parts.append(f"{name} answered")
    return "; ".join(parts) if parts else "no tool used"


def history_tail(history: Sequence[Mapping[str, str]], turns: int = 6) -> list[Mapping[str, str]]:
    return list(history)[-turns:]


__all__ = ["actions_note", "check_composed", "check_small_talk", "clean", "facts_json", "history_tail"]
