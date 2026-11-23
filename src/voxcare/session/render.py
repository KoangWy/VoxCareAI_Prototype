"""Grounded answers: one spoken line per tool result, taken verbatim from :mod:`voxcare.domain.copy`.

The model only *plans* tool calls; every sentence the caller hears is rendered
here from a tool envelope (guide §8.2 rule 7: "When a tool result has a spoken
line, use it verbatim"). Two variants come out of one render:

- ``text``: the transcript/screen version (dates as the tools return them, clause text in full);
- ``voice``: what TTS says (:func:`speech.speakable` rewrites); policy clauses are read as the screen shows
  them, trimmed at a sentence only past ``POLICY_VOICE_BUDGET_CHARS`` and then pointing at the screen.

Output guards (guide §8.2) run on both: the ETA guard and the write guard.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..domain import copy
from ..domain.policy_vi import clause_text, vietnamese_clause
from ..domain.rules import brands_in, mentions_date
from ..domain.services.catalog import CATEGORY_LABELS
from ..middleware.tool_middleware import ToolResult
from .speech import _sentences, relevant_sentence, speakable

_CONTRAST_WORDS = re.compile(r"\b(?:earlier|other|also|else|previous|rest)\b", re.I)
_HISTORY_WORDS = re.compile(r"\b(?:earlier|previous|past|history|before|bought|purchases?|ordered\s+before)\b", re.I)
_ATTRIBUTE_WORDS = {
    "refresh_rate_hz": re.compile(r"\brefresh(?:\s+rate)?|\bhz\b|hertz", re.I),
    "hdr": re.compile(r"\bhdr\b|dolby\s+vision", re.I),
    "panel_type": re.compile(r"\bpanel\b|oled|qled|\bled\b", re.I),
    "resolution": re.compile(r"\bresolution\b|\b4k\b|\b8k\b", re.I),
    "smart_platform": re.compile(r"\bsmart\b|operating\s+system|\bos\b|tizen|webos", re.I),
    "capacity_kg": re.compile(r"\bcapacity\b|\bkg\b|kilo", re.I),
    "max_spin_rpm": re.compile(r"\bspin\s+speed\b|\brpm\b", re.I),
}
_QUESTION_LEAD = re.compile(
    r"^\s*(?:hi|hello|hey|so|okay|ok|um|uh|please|and|also|well)?[\s,]*"
    r"(?:do|does|can|could|will|would|is|are|what(?:'s| is)?|how|tell\s+me(?:\s+about)?|"
    r"i(?:\s+want|'d\s+like|\s+would\s+like)\s+to\s+know(?:\s+about)?)\s+"
    # every optional word ends at a word boundary: "is installation" must not lose the "i" of "installation"
    r"(?:(?:you|voxcom|there|i|we|your)\b\s*)?(?:(?:have|offer|accept|support|take|do|get|allow|a|an|any|the)\b\s*)?",
    re.I,
)
_TOPIC_TAIL = re.compile(r"[?.!\s]+$")
# "Can I pay by card?" -> "whether you can pay by card", not "regarding pay by card" (scenario review 2026-11-18)
_CAN_LEAD = re.compile(
    r"^\s*(?:(?:hi|hello|so|okay|ok|and|also|well)[\s,]+)?(?:can|could|may)\s+(?P<who>i|we|you)\b", re.I
)
# the caller asks about payment or stock: the reply says so even when the answer is "yes"
_PAYMENT_ASK = re.compile(r"\b(?:paid|pay|payment|unpaid)\b", re.I)
_STATUS_ASK = re.compile(r"\b(?:status|state|confirmed|update|what(?:'s|\s+is)\s+happening)\b", re.I)
DETAILS_ASK = re.compile(
    r"\b(?:details?|detailed|tell\s+me\s+more|more\s+(?:about|info\w*)|specs?|specifications?|features?)\b", re.I
)
_STOCK_ASK = re.compile(r"\b(?:in\s+stock|out\s+of\s+stock|available|availability|stock)\b", re.I)


def inquiry_topic(text: str) -> str:
    """The ``[inquiry topic]`` slot of the out-of-domain admission line: the question without its lead words."""
    topic = _QUESTION_LEAD.sub("", text.strip(), count=1)
    topic = _TOPIC_TAIL.sub("", topic).strip()
    can = _CAN_LEAD.match(text)
    can = can if can and text[can.end() :].strip().lower().startswith(topic.lower()) else None
    topic = re.sub(
        r"\b(?:my|me|i|i'm|we|our)\b", lambda m: {"my": "your", "our": "your"}.get(m[0].lower(), ""), topic, flags=re.I
    )
    topic = re.sub(r"\s{2,}", " ", topic).strip(" ,")
    if can and topic:
        return f"whether {'VoxCom' if can['who'].lower() == 'you' else 'you'} can {topic}"
    if re.match(r"^\s*(?:is|are)\b", text, re.I):
        # "is installation free for my washing machine" → "whether installation is free for your washing machine"
        # (live test 2026-11-15, B6: the line had read "regarding installation free for your washing machine")
        predicate = _PREDICATE.match(topic)
        if predicate:
            verb = "are" if re.match(r"^\s*are\b", text, re.I) else "is"
            topic = f"whether {predicate['subject']} {verb} {predicate['rest']}"
    return topic or "that topic"


_PREDICATE = re.compile(
    r"^(?P<subject>.+?)\s+(?P<rest>(?:free|included|covered|possible|allowed|available|required|needed|charged|"
    r"refundable|eligible)\b.*)$",
    re.I,
)
_PROPER_LEADS = frozenset({"samsung", "lg", "panasonic", "electrolux", "toshiba", "voxcom", "voxcare", "vnpay", "i"})


def _clause_sentence(text: str, question: str = "", *, english: str = "") -> str:
    """The clause sentence that answers the question, joined after a comma ("Clause 3.3, the standard ...").

    On a Vietnamese call the question (its English gloss) is matched against the English clause and the
    Vietnamese sentence at the same place is spoken: "nhận thanh toán khi nhận hàng không?" was answered with the
    first sentence of Clause 1.2 (bulky items) instead of its COD sentence (realistic-call review 2026-11-17)."""
    sentence = relevant_sentence(text, question)
    if english and english != text and question.strip():
        source, spoken = _sentences(english), _sentences(text)
        if source and len(source) == len(spoken):
            best = relevant_sentence(english, question)
            if best in source:
                sentence = spoken[source.index(best)]
    head = sentence.split(" ", 1)[0]
    # lower-case after the comma unless the sentence starts with a name or an acronym ("LG", "RMA")
    keep = head.lower().strip(",.:;") in _PROPER_LEADS or (len(head) > 1 and head.isupper())
    return sentence if keep or not sentence else sentence[0].lower() + sentence[1:]


@dataclass
class Rendered:
    text: str
    voice: str
    outcome: str
    topic: str | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    needs_verification: bool = False
    missing_slot: str | None = None


_OUTCOME_PRIORITY = (
    "NEEDS_VERIFICATION",
    "OUT_OF_SCOPE",
    "THROTTLED",
    "SERVICE_TIMEOUT",
    "TOOL_ERROR",
    "NEEDS_ORDER_ID",
    "INVALID_INPUT",
    "NOT_FOUND",
    "STATE_CONFLICT",
    "INSUFFICIENT_EVIDENCE",
    "HANDOFF_REQUEST_RECORDED",
    "ANSWERED",
)


def _outcome_for(result: ToolResult) -> str:
    code = result.error_code
    if result.ok:
        return "HANDOFF_REQUEST_RECORDED" if result.name == "escalate_to_human" else "ANSWERED"
    if code == "UNAUTHENTICATED_SESSION":
        return "NEEDS_VERIFICATION"
    if code == "OUT_OF_SCOPE":
        return "THROTTLED" if result.internal.get("_throttled") else "OUT_OF_SCOPE"
    if code == "SERVICE_TIMEOUT":
        return "SERVICE_TIMEOUT"
    if code == "SERVICE_ERROR":
        return "TOOL_ERROR"
    if code == "INVALID_INPUT":
        return "NEEDS_ORDER_ID" if result.internal.get("_missing_slot") else "INVALID_INPUT"
    return str(code or "ANSWERED")


def _policy_voice(clauses: Sequence[Mapping[str, Any]], question: str = "") -> str:
    """One sentence per cited clause (top_k = 3), each with its clause reference."""
    parts = []
    for index, clause in enumerate(clauses[:3]):
        name = copy.POLICY_CATEGORY_NAMES.get(clause["category"], copy.POLICY_GENERIC_NAME)
        lead = copy.policy_lead(index, name, clause["clause_ref"])
        sentence = _clause_sentence(clause_text(clause), question, english=str(clause.get("text") or ""))
        parts.append(f"{lead}, {sentence}")
    extra = len(clauses) - len(parts)
    if extra:
        parts.append(copy.more_clauses(extra))
    return " ".join(parts)


# Spoken budget for a policy answer, in screen characters (~90 s of Piper speech; the Vietnamese number
# expansion stays well under dispatch.MAX_SPOKEN_CHARS and the TTS limit).
POLICY_VOICE_BUDGET_CHARS = 1_300


def _after_comma(sentence: str) -> str:
    """Lower-case a clause's first word after "According to ..., " unless it is a name or an acronym."""
    head = sentence.split(" ", 1)[0]
    keep = head.lower().strip(",.:;") in _PROPER_LEADS or (len(head) > 1 and head.isupper())
    return sentence if keep or not sentence else sentence[0].lower() + sentence[1:]


def _policy_voice_full(clauses: Sequence[Mapping[str, Any]]) -> tuple[str, bool]:
    """The clauses the screen shows, in the same order and in full, read whole sentence by whole sentence.

    The voice used to read one sentence per clause and point at the screen; callers heard a fraction of the
    printed answer ("phần đọc ... bị cắt xén", user test 2026-11-19). Only a long answer is trimmed, at a
    sentence boundary, and then the pointer to the screen is spoken. Returns (voice, trimmed).
    """
    parts: list[str] = []
    used = 0
    trimmed = False
    for index, clause in enumerate(clauses):
        name = copy.POLICY_CATEGORY_NAMES.get(clause["category"], copy.POLICY_GENERIC_NAME)
        lead = copy.policy_lead(index, name, clause["clause_ref"])
        sentences = _sentences(clause_text(clause))
        kept: list[str] = []
        for sentence in sentences:
            cost = len(sentence) + 1 + (len(lead) + 2 if not kept else 0)
            if parts or kept:
                if used + cost > POLICY_VOICE_BUDGET_CHARS:
                    trimmed = True
                    break
            kept.append(sentence)
            used += cost
        if kept:
            parts.append(f"{lead}, {_after_comma(kept[0])} {' '.join(kept[1:])}".strip())
        if trimmed or len(kept) < len(sentences):
            trimmed = True
            break
    return " ".join(parts), trimmed


def _for_named_brands(clauses: Sequence[Mapping[str, Any]], user_text: str) -> list[Mapping[str, Any]]:
    """Another brand's own clause is left out when the caller named a brand ("a Samsung refrigerator compressor"
    had been answered with the Panasonic clause first; live test 2026-11-15, B1). Clauses for every brand stay."""
    named = set(brands_in(user_text))
    if not named:
        return list(clauses)
    kept = []
    for clause in clauses:
        rule = (clause.get("applicability_rules") or {}).get("brands")
        if isinstance(rule, list) and rule and not named & set(rule):
            continue
        kept.append(clause)
    return kept or list(clauses)


# A clause scoring well under the best one of the same search is read as a "see also" only on the screen's evidence
# panel, not spoken: "if the carrier cannot reach me" had read clause 1.3 and then the bulky-goods and complaint
# clauses (scenario review 2026-11-20).
POLICY_FOCUS_RATIO = 0.85
POLICY_FOCUS_MARGIN = 0.03  # a near tie stays, whatever the embedding's score scale


def _focused(clauses: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    scores = [float(clause.get("similarity_score") or 0.0) for clause in clauses]
    best = max(scores, default=0.0)
    if best <= 0:
        return list(clauses)
    return [
        clause
        for clause, score in zip(clauses, scores, strict=True)
        if score >= best * POLICY_FOCUS_RATIO or best - score <= POLICY_FOCUS_MARGIN
    ]


def _brand_choice(clauses: Sequence[Mapping[str, Any]], user_text: str) -> bool:
    """Several brands' own clauses answered a question that named no brand."""
    if len(clauses) < 2 or brands_in(user_text):
        return False
    brands: set[str] = set()
    for clause in clauses:
        rule = (clause.get("applicability_rules") or {}).get("brands")
        if isinstance(rule, list) and len(rule) == 1:
            brands.add(rule[0])
    return len(brands) >= 2


def _policy_text(clauses: Sequence[Mapping[str, Any]]) -> str:
    parts = []
    for index, clause in enumerate(clauses):
        name = copy.POLICY_CATEGORY_NAMES.get(clause["category"], copy.POLICY_GENERIC_NAME)
        parts.append(f"{copy.policy_lead(index, name, clause['clause_ref'])}: {clause_text(clause)}")
    return " ".join(parts)


def _price_labels(results: Sequence[ToolResult]) -> dict[int, str]:
    """Order value → brand ("the Samsung") from catalog results in the same turn."""
    labels: dict[int, str] = {}
    for result in results:
        if not result.ok:
            continue
        rows = result.envelope.get("products") or result.envelope.get("results") or []
        for row in rows:
            labels.setdefault(int(row["price_vnd"]), row["brand"])
    return labels


def render_results(results: Sequence[ToolResult], *, user_text: str = "", active_order: str | None = None) -> Rendered:
    texts: list[str] = []
    voices: list[str] = []
    evidence: list[dict[str, Any]] = []
    outcomes: list[str] = []
    topic: str | None = None
    needs_verification = False
    missing_slot: str | None = None
    names = [result.name for result in results]
    shipments = [
        result.envelope["shipment"] for result in results if result.name == "track_shipment_status" and result.ok
    ]
    # The shipment line replaces the order line only when there is a shipment to speak of: an order not handed to
    # a carrier yet ("What's the status of ORD-1001?") was answered with the bare no-ETA line and never said the
    # order was confirmed (scenario review 2026-11-18).
    tracked_orders = {shipment["order_code"] for shipment in shipments if shipment["shipment_id"] is not None}
    # ... but "Where is my package?" -> "ORD-1001" keeps the one no-ETA line of acceptance scenario 17: the order
    # line joins it when the caller asked for the status
    untracked = {shipment["order_code"] for shipment in shipments if shipment["shipment_id"] is None}
    status_asked = bool(_STATUS_ASK.search(user_text))
    mentioned = {shipment["order_code"] for shipment in shipments}
    labels = _price_labels(results)

    def add(text: str, voice: str | None = None) -> None:
        if text and text not in texts:
            texts.append(text)
            voices.append(speakable(voice if voice is not None else text))

    policy_pointer = False
    for result in results:
        env, internal = result.envelope, result.internal
        outcome = _outcome_for(result)
        outcomes.append(outcome)
        code = result.error_code
        name = result.name
        if code == "UNAUTHENTICATED_SESSION":
            needs_verification = True
            continue  # the dialogue layer speaks the verification prompt
        if name == "lookup_order_details":
            order_code = internal.get("_order_code") or result.arguments.get("order_code", "")
            if result.ok:
                order = env["order"]
                mentioned.add(order["order_code"])
                topic = f"your order {order['order_code']}"
                if order["order_code"] not in tracked_orders and (order["order_code"] not in untracked or status_asked):
                    items = [copy.product_label(item["product_name"]) for item in order["items"]]
                    add(
                        copy.order_status_line(
                            order["order_code"], order["order_status"], items, order["total_amount_vnd"]
                        )
                    )
                if order.get("payment_status") and _PAYMENT_ASK.search(user_text):
                    add(copy.payment_status_line(order["order_code"], order["payment_status"]))
            elif code == "INVALID_INPUT":
                missing_slot = "order_code"
                add(copy.ORDER_INVALID_INPUT)
            elif code == "OUT_OF_SCOPE":
                add(copy.order_out_of_scope_full(order_code))
            elif code == "NOT_FOUND":
                add(copy.order_not_found(order_code))
            elif code == "SERVICE_TIMEOUT":
                add(copy.ORDER_TIMEOUT)
            else:
                add(copy.ORDER_SERVICE_ERROR)
        elif name == "track_shipment_status":
            if result.ok:
                shipment = env["shipment"]
                topic = f"your order {shipment['order_code']}"
                if shipment["shipment_id"] is None or (
                    shipment["estimated_delivery_date"] is None
                    and shipment["shipment_status"] not in {"delivered", "returned"}
                ):
                    line = copy.SHIPMENT_NULL_ETA
                else:
                    line = copy.shipment_status_line(
                        shipment["order_code"],
                        shipment["shipment_status"],
                        shipment["carrier_name"],
                        shipment["estimated_delivery_date"],
                    )
                    if shipment["estimated_delivery_date"] is None and mentions_date(line):
                        line = copy.SHIPMENT_NULL_ETA  # ETA guard (guide §8.2)
                add(line)
            elif code == "INVALID_INPUT":
                missing_slot = "order_code"
                add(copy.SHIPMENT_INVALID_INPUT)
            elif code == "OUT_OF_SCOPE":
                denied_lookup = any(
                    r.name == "lookup_order_details" and r.error_code == "OUT_OF_SCOPE" for r in results
                )
                if not denied_lookup:  # one refusal per order: the lookup line already covers it
                    add(copy.SHIPMENT_OUT_OF_SCOPE)
            elif code == "NOT_FOUND":
                if result.arguments.get("order_code"):
                    add(copy.order_not_found(internal.get("_order_code") or result.arguments["order_code"]))
                else:
                    add(
                        copy.shipment_not_found(
                            internal.get("_tracking_code") or result.arguments.get("tracking_code", "")
                        )
                    )
            elif code == "SERVICE_TIMEOUT":
                add(copy.SHIPMENT_TIMEOUT)
            else:
                add(copy.SHIPMENT_SERVICE_ERROR)
        elif name == "list_customer_orders":
            if result.ok:
                history_mode = bool(_HISTORY_WORDS.search(user_text)) or bool(mentioned)
                entries = []
                for order in env["orders"]:
                    if order["order_code"] in mentioned:
                        continue
                    if history_mode and order["order_status"] not in {"delivered", "returned", "return_requested"}:
                        continue
                    delivered = date.fromisoformat(order["delivered_on"]) if order["delivered_on"] else None
                    entries.append((order["order_code"], order["order_status"], delivered))
                # "also" when this reply already named an order, or the caller contrasts with the one discussed
                # ("What about my earlier purchases?"); not for a plain "What did I buy before?" (log SES-ba23ffdc)
                also = bool(mentioned) or (bool(active_order) and bool(_CONTRAST_WORDS.search(user_text)))
                add(copy.purchase_history_line(entries, also=also) if entries else copy.NO_OTHER_ORDERS)
                topic = topic or "your purchase history"
            elif code == "SERVICE_TIMEOUT":
                add(copy.ORDER_TIMEOUT)
            else:
                add(copy.ORDER_SERVICE_ERROR)
        elif name == "retrieve_policy_clauses":
            topic = "your policy question"
            if result.ok:
                clauses = _for_named_brands(env["clauses"], user_text)
                read = clauses
                if _brand_choice(clauses, user_text):
                    # "tell me about warranty policies": three brands' clauses read in full was a wall of text
                    # (log SES-b084bbd8, turn 1). One sentence each, then which brand; the full text stays in the
                    # evidence panel.
                    text = voice = f"{_policy_voice(clauses)} {copy.POLICY_WHICH_BRAND}"
                else:
                    # the voice follows the screen: the same clauses in the same order, in full; only a long
                    # answer is trimmed at a sentence and then points at the screen once at the end
                    read = _focused(clauses)
                    text = _policy_text(read)
                    voice, trimmed = _policy_voice_full(read)
                    policy_pointer = policy_pointer or trimmed
                if any(clause["clause_id"] == "POL-RET-001" for clause in read):
                    text += " " + copy.POLICY_TECHNICIAN_CONDITION
                    voice += " " + copy.POLICY_TECHNICIAN_CONDITION
                add(text, voice)
                for clause in clauses:
                    evidence.append(
                        {
                            "policy_id": clause["clause_id"],
                            "clause_ref": clause["clause_ref"],
                            "category": clause["category"],
                            "title": clause["title"],
                            "content_en": clause["text"],
                            **vietnamese_clause(clause["clause_id"]),
                            "similarity_score": clause["similarity_score"],
                            "applicability_rules": clause.get("applicability_rules"),
                            "corpus_id": env["corpus_id"],
                            "is_fictional": env["is_fictional"],
                            "clause_version": env["clause_version"],
                        }
                    )
            elif code == "INSUFFICIENT_EVIDENCE":
                add(copy.policy_insufficient_evidence(inquiry_topic(user_text or result.arguments.get("query", ""))))
            elif code == "INVALID_INPUT":
                add(copy.POLICY_INVALID_INPUT)
            elif code == "SERVICE_TIMEOUT":
                add(copy.POLICY_TIMEOUT)
            else:
                add(copy.POLICY_SERVICE_ERROR)
        elif name == "search_catalog":
            topic = "your product search"
            if result.ok:
                if "compare_products" in names:
                    continue  # the comparison line carries the prices (Scenario 7)
                rows = env["results"]
                short = internal.get("_labels", {})
                colors = internal.get("_colors", {})
                specs = internal.get("_specs", {})
                asked_sku = str(result.arguments.get("keyword") or "").strip().upper()
                if asked_sku in specs and DETAILS_ASK.search(user_text):
                    # "tell me more" after a single model: its recorded specifications (scenario review 2026-11-20)
                    row = next(row for row in rows if row["sku"] == asked_sku)
                    add(
                        copy.product_details_line(
                            copy.product_label(row["product_name"]), row["sku"], row["price_vnd"], specs[asked_sku]
                        ),
                        copy.product_details_line(
                            copy.product_voice_label(row["product_name"], short.get(row["sku"], row["product_name"])),
                            row["sku"],
                            row["price_vnd"],
                            specs[asked_sku],
                        ),
                    )
                    continue
                say_stock = bool(_STOCK_ASK.search(user_text))
                add(
                    copy.catalog_results_line(
                        [
                            (
                                copy.with_color(copy.product_label(row["product_name"]), colors.get(row["sku"])),
                                row["sku"],
                                row["price_vnd"],
                                row["availability"],
                            )
                            for row in rows
                        ],
                        say_stock=say_stock,
                    ),
                    copy.catalog_results_line(
                        [
                            (
                                copy.with_color(
                                    copy.product_voice_label(
                                        row["product_name"], short.get(row["sku"], row["product_name"])
                                    ),
                                    colors.get(row["sku"]),
                                ),
                                row["sku"],
                                row["price_vnd"],
                                row["availability"],
                            )
                            for row in rows
                        ],
                        say_stock=say_stock,
                    ),
                )
            elif code == "OUT_OF_SCOPE":
                add(f"{copy.CATALOG_THROTTLED} {copy.CATALOG_THROTTLE_POINTER}")
            elif code == "NOT_FOUND":
                add(copy.catalog_not_found(internal.get("_missing") or result.arguments.get("keyword") or "that model"))
            elif code == "STATE_CONFLICT":
                add(copy.out_of_stock(internal.get("_sku", "That model")))
            elif code == "INVALID_INPUT":
                add(copy.CATALOG_INVALID_INPUT)
            elif code == "SERVICE_TIMEOUT":
                add(copy.CATALOG_TIMEOUT)
            else:
                add(copy.CATALOG_SERVICE_ERROR)
        elif name == "compare_products":
            topic = "the product comparison"
            if result.ok and DETAILS_ASK.search(user_text):
                # "tell me more about them" after a list: each model's recorded attributes, not the prices alone
                short = internal.get("_labels", {})
                rows = env["products"]
                add(
                    " ".join(
                        copy.product_details_line(
                            copy.product_label(row.get("product_name", "")),
                            row["sku"],
                            row["price_vnd"],
                            row.get("attributes") or {},
                        )
                        for row in rows
                    ),
                    " ".join(
                        copy.product_details_line(
                            copy.product_voice_label(row.get("product_name", ""), short.get(row["sku"], row["sku"])),
                            row["sku"],
                            row["price_vnd"],
                            row.get("attributes") or {},
                        )
                        for row in rows
                    ),
                )
            elif result.ok:
                short = internal.get("_labels", {})
                line = copy.comparison_line(
                    [
                        (
                            copy.product_voice_label(row.get("product_name", ""), short.get(row["sku"], row["sku"])),
                            row["price_vnd"],
                        )
                        for row in env["products"]
                    ]
                )
                missing = []
                for sku, attributes in (env.get("not_recorded") or {}).items():
                    if any(
                        _ATTRIBUTE_WORDS.get(attr) and _ATTRIBUTE_WORDS[attr].search(user_text) for attr in attributes
                    ):
                        missing.append(copy.attribute_not_recorded(sku))
                add(" ".join([line, *missing]))
            elif code == "INVALID_INPUT":
                add(copy.COMPARE_INVALID_INPUT)
            elif code == "NOT_FOUND":
                add(copy.catalog_not_found(internal.get("_missing") or "that model"))
            elif code == "SERVICE_TIMEOUT":
                add(copy.COMPARE_TIMEOUT)
            else:
                add(copy.COMPARE_SERVICE_ERROR)
        elif name == "apply_voucher":
            topic = topic or "the voucher"
            voucher = internal.get("_code") or str(result.arguments.get("voucher_code", "")).upper()
            if result.ok:
                value = int(result.arguments["order_value_vnd"])
                brand = labels.get(value)
                add(
                    copy.voucher_quote_line(
                        voucher, brand, internal.get("_quoted_price_vnd", value - env["discount_vnd"])
                    )
                )
            elif code == "INVALID_INPUT":
                reason = internal.get("_reason")
                promotion = internal.get("_promotion")
                if reason in {"CATEGORY_MISMATCH", "BELOW_MINIMUM", "NOT_IN_VALIDITY"} and promotion:
                    if voucher == "VOXCOM_500K":
                        add(copy.VOUCHER_500K_NOT_APPLICABLE)
                    else:
                        add(
                            copy.voucher_not_applicable(
                                voucher,
                                CATEGORY_LABELS.get(promotion["category"], promotion["category"]),
                                promotion["min_order_value"],
                            )
                        )
                elif reason == "RETIRED":
                    add(copy.VOUCHER_RETIRED)
                else:
                    add(copy.VOUCHER_INVALID_INPUT)
            elif code == "SERVICE_TIMEOUT":
                add(copy.VOUCHER_TIMEOUT)
            else:
                add(copy.VOUCHER_SERVICE_ERROR)
        elif name == "escalate_to_human":
            if result.ok:
                add(copy.handoff_recorded(env["ticket_number"]))
            elif code == "SERVICE_TIMEOUT":
                add(copy.HANDOFF_TIMEOUT)
            else:
                add(copy.HANDOFF_SERVICE_ERROR)
        else:  # not allowlisted (a future-only write or an invented name): nothing ran
            add(copy.REQUEST_NOT_COMPLETED)

    if policy_pointer and voices:
        voices[-1] = f"{voices[-1]} {copy.POLICY_SCREEN_POINTER}"
    outcome = next((item for item in _OUTCOME_PRIORITY if item in outcomes), "ANSWERED")
    return Rendered(
        text=" ".join(texts),
        voice=" ".join(voices),
        outcome=outcome,
        topic=topic,
        evidence=evidence,
        needs_verification=needs_verification,
        missing_slot=missing_slot,
    )


_WRITE_CLAIM = re.compile(
    r"\b(?:is|has\s+been|was|were)\s+(?:now\s+)?(?:cancelled|canceled|rescheduled|moved|reinstated|refunded|updated)\b"
    r"|\bis\s+now\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|\bactive\s+again\b",
    re.I,
)


def write_guard(text: str, *, execution_confirmed: bool) -> str:
    """A success claim for a write is allowed only after an explicit execution result (guide §8.2)."""
    if execution_confirmed or not _WRITE_CLAIM.search(text):
        return text
    return copy.WRITE_STILL_PROCESSING_INTERIM


def eta_guard(text: str, *, null_eta: bool) -> str:
    """With a null ETA, any date or relative-date word replaces the text with the null-ETA line (guide §8.2)."""
    if null_eta and mentions_date(text):
        return copy.SHIPMENT_NULL_ETA
    return text


__all__ = ["Rendered", "eta_guard", "inquiry_topic", "render_results", "write_guard"]
