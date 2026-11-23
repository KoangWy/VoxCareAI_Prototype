"""Dialogue manager: one caller turn → tool calls through the middleware → one grounded reply.

Order of decisions for a turn (first match wins):

1. a pending **resume question** (UC-23) is answered yes/no;
2. the **verification sub-dialogue** (FR-AUTH-01) takes the phone number;
3. a pending **handoff offer** is accepted;
4. a previewed **write** is confirmed or withdrawn (record-only in Phase 1);
5. an active **after-sales diagnosis** (≤ 3 diagnostic turns, D§9.3) continues;
6. an explicit request for a **person**, or for RMA status (UC-17), records a handoff;
7. an **open-policy-decision** topic gets its fallback line, the only permitted answer (D§8.4);
8. a **write request** (cancel, reschedule, address change, reinstatement) is previewed with zero mutations;
9. a reported **symptom** starts the diagnosis;
10. otherwise the conversation model **plans read tools**; the middleware runs them and
    :mod:`.render` speaks the result.

Writes are never proposed by, or visible to, the model.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..contracts import MAX_TOOL_CALLS_PER_TURN, PlannedToolCall
from ..domain import copy
from ..domain.clock import Clock, local_today
from ..domain.enums import Actor
from ..domain.rules import brands_in, classify_fault, detect_symptom, product_categories_in, within_return_window
from ..domain.services.writes import WriteOutcome, WriteService
from ..locales import VI, caller_words, current_locale
from ..middleware.registry import TOOLS
from ..middleware.tool_middleware import ToolContext, ToolMiddleware, ToolResult
from ..providers.base import COMPOSE_PROMPT, compose_messages
from ..providers.keyword import KeywordPlanner
from ..security import pii
from ..storage.db import Repository
from . import intents
from .compose import check_composed, check_small_talk, clean, facts_json, history_tail
from .render import DETAILS_ASK, Rendered, render_results, write_guard
from .speech import speakable

logger = logging.getLogger("voxcare.dialogue")

S_ORDER_AWAITING_IDENTIFIER = "S_ORDER_AWAITING_IDENTIFIER"
S_AUTH_AWAITING_PHONE = "S_AUTH_AWAITING_PHONE"
MAX_CLARIFICATIONS = 3
MAX_HISTORY_MESSAGES = 24
_META_QUESTION = re.compile(
    r"\b(?:what\s+do\s+you\s+mean|repeat|say\s+(?:that|it)\s+again|pardon|sorry\?|come\s+again)\b", re.I
)


@dataclass(frozen=True)
class Flags:
    fr_auth_01: bool = True  # verification sub-dialogue
    fr_auth_02: bool = True  # Scenario 3 full refusal wording
    fr_sec_01: bool = True  # anti-scraping throttle (applied in the middleware)
    write_mode: str = "record_only"  # record_only | fake_oms
    reply_style: str = "natural"  # natural: the model words answered reads (output-guarded) | template


@dataclass
class TurnReply:
    text: str
    voice: str
    outcome: str
    results: list[ToolResult] = field(default_factory=list)
    plans: list[PlannedToolCall] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    observations: list[dict[str, Any]] = field(default_factory=list)
    binding_changed: bool = False
    provider_error: BaseException | None = None
    topic: str | None = None
    write: WriteOutcome | None = None
    # How the turn was handled, in order: [{"code": ROUTE, ...details}] (read by the activity log).
    route: list[dict[str, Any]] = field(default_factory=list)


def _at(code: str, reply: TurnReply, **detail: Any) -> TurnReply:
    """Record the branch that handled this turn before any branch it delegated to."""
    reply.route.insert(0, {"code": code, **{key: value for key, value in detail.items() if value is not None}})
    return reply


def _shows_delivered(results: Sequence[ToolResult]) -> bool:
    """A lookup or tracking result that says the order was delivered."""
    for result in results:
        if not result.ok:
            continue
        record = result.envelope.get("order") or result.envelope.get("shipment") or {}
        if "delivered" in {record.get("order_status"), record.get("shipment_status")}:
            return True
    return False


def _reply(text: str, outcome: str, *, topic: str | None = None, **fields: Any) -> TurnReply:
    return TurnReply(text=text, voice=speakable(text), outcome=outcome, topic=topic, **fields)


class DialogueManager:
    def __init__(
        self,
        *,
        middleware: ToolMiddleware,
        writes: WriteService,
        repository: Repository,
        clock: Clock,
        flags: Flags | None = None,
    ) -> None:
        self.middleware = middleware
        self.writes = writes
        self.repository = repository
        self.clock = clock
        self.flags = flags or Flags()

    # ------------------------------------------------------------------ entry point

    async def respond(
        self,
        state: dict[str, Any],
        *,
        raw_text: str,
        text: str,
        planner: Any,
        is_current: Callable[[], bool],
    ) -> TurnReply:
        reply = await self._decide(state, raw_text=raw_text, text=text, planner=planner, is_current=is_current)
        if reply.outcome in {"STALE_DISCARDED", "DEPENDENCY_UNAVAILABLE"}:
            return reply
        # The output guard of the natural wording checks English against English facts: a Vietnamese call
        # speaks the fixed Vietnamese lines (voxcare.domain.copy_vi) instead.
        if self.flags.reply_style == "natural" and planner is not None and current_locale.get() != VI:
            await self._natural_wording(state, reply, text=text, planner=planner)
        if reply.write is not None:  # the write guard covers write-flow replies (reads may report a cancelled order)
            guarded = write_guard(reply.text, execution_confirmed=reply.write.kind in {"COMPLETED", "ALREADY_APPLIED"})
            if guarded != reply.text:
                reply.text, reply.voice = guarded, speakable(guarded)
        if reply.outcome not in {"CLARIFICATION", "CLARIFICATION_LIMIT_REACHED"}:
            state["clarifications"] = 0  # three unclear turns in a row, not three over the whole call
        self._maybe_ask_resume(state, reply)
        state["last_reply"] = reply.text
        if reply.topic:
            state["last_topic"] = reply.topic
        return reply

    async def _decide(
        self, state: dict[str, Any], *, raw_text: str, text: str, planner: Any, is_current: Callable[[], bool]
    ) -> TurnReply:
        """``raw_text`` feeds only the in-process rule detectors; ``text`` (masked) is what is stored or sent."""
        probe = raw_text
        intake = state.pop("repair_intake", None)  # the repair question is answered on the very next turn
        if state.get("resume_pending"):
            state["resume_pending"] = False
            paused = state.pop("paused_topic", None)
            if intents.YES.search(probe) and paused:
                reply = _reply(paused.get("reply") or copy.RESUME_NOTHING, "RESUMED", topic=paused.get("label"))
                return _at("RESUME_ANSWER", reply, answer="yes", topic=paused.get("label"))
            if intents.CLOSING.search(probe) and intents.BYE.search(probe):
                # "No need, I want to end the call here" (live log 2026-11-20) ends the call, not just the resume
                return _at("CLOSING", _reply(copy.GOODBYE, "CONVERSATION_CLOSED"))
            if intents.NO.search(probe):
                return _at("RESUME_ANSWER", _reply(copy.RESUME_DECLINED, "RESUME_DECLINED"), answer="no")

        if state.get("slot_state") == S_AUTH_AWAITING_PHONE:
            phone = pii.find_phone_number(raw_text)
            if phone:
                return await self._verify(state, phone, planner=planner, is_current=is_current)

        offered = state.pop("handoff_offered", None)
        repair_offer = state.pop("repair_offer", None)
        accepted = bool(intents.YES.search(probe) or intents.RECORD_IT.search(probe))
        if offered and accepted and not state.get("pending_action_id"):
            line_for = None
            if repair_offer:
                product, about = repair_offer.get("product"), repair_offer.get("about")
                line_for = lambda ticket: copy.technician_handoff(ticket, product, about)  # noqa: E731
            reply = await self._escalate(state, text, offered, "NORMAL", line_for=line_for)
            return _at("HANDOFF_OFFER_ACCEPTED", reply, reason=offered)
        if (
            offered
            and not state.get("pending_action_id")
            and (intents.CLOSING.search(probe) or (intents.NO.search(probe) and len(probe.split()) <= 3))
        ):
            # "no" to "Would you like me to record a request?" records nothing (log SES-b084bbd8); "thanks, goodbye"
            # also ends the call instead of asking "anything else?" (scenario review 2026-11-20)
            if intents.CLOSING.search(probe) and intents.BYE.search(probe):
                return _at("CLOSING", _reply(copy.GOODBYE, "CONVERSATION_CLOSED"))
            return _at("HANDOFF_OFFER_DECLINED", _reply(copy.OFFER_DECLINED, "OFFER_DECLINED"), reason=offered)
        if (
            offered
            and repair_offer
            and not state.get("pending_action_id")
            and (intents.REFERS_BACK.search(probe) or intents.fault_in(probe))
            and not intents.order_code_in(probe)
        ):
            # "as I said in earlier response" to "Would you like me to record a technician request?" (log
            # SES-b084bbd8 replay): the offer stays open and is asked once more; the model is not asked, it had
            # promised a request it could not record.
            state["handoff_offered"], state["repair_offer"] = offered, repair_offer
            reply = _reply(copy.offer_reconfirm(repair_offer.get("about")), "REPAIR_UNKNOWN_SYMPTOM")
            return _at("HANDOFF_OFFER_REPEATED", reply, reason=offered)

        dropped: WriteOutcome | None = None
        if state.get("pending_action_id"):
            if intents.YES.search(probe):
                return _at("WRITE_CONFIRMATION", await self._confirm_write(state))
            if intents.NO.search(probe) or intents.WITHDRAW.search(probe):
                return _at("WRITE_WITHDRAWAL", await self._withdraw(state, state.pop("pending_action_id")))
            # Anything else: a preview is confirmed only by the very next answer, so a later, unrelated "yes"
            # (to a diagnosis question, say) can never seal it (implementation choice).
            dropped = await self.writes.withdraw(state.pop("pending_action_id"), actor=Actor.SYSTEM)
        if state.get("submitted_action_id") and intents.WITHDRAW.search(probe):
            return _at("WRITE_WITHDRAWAL", await self._withdraw(state, state["submitted_action_id"]))

        reply = await self._decide_request(
            state, probe=probe, text=text, intake=intake, planner=planner, is_current=is_current
        )
        if dropped is not None and dropped.kind == "CANCELLED" and dropped.action:
            code = dropped.action["target_order_code"]
            new_action = (reply.write.action or {}) if reply.write else {}
            # "Actually make it Wednesday": a new preview of the same change already says what will happen.
            same_change = new_action.get("target_order_code") == code and new_action.get(
                "action_type"
            ) == dropped.action.get("action_type")
            if reply.outcome not in {"STALE_DISCARDED", "DEPENDENCY_UNAVAILABLE"} and not same_change:
                note = copy.pending_dropped(code)
                reply.text = f"{note} {reply.text}".strip()
                reply.voice = f"{speakable(note)} {reply.voice}".strip()
            route = "WRITE_REPLACED" if same_change else "WRITE_DROPPED"
            _at(route, reply, action_id=dropped.action["action_id"], order_code=code)
        return reply

    async def _decide_request(
        self,
        state: dict[str, Any],
        *,
        probe: str,
        text: str,
        intake: Mapping[str, Any] | None,
        planner: Any,
        is_current: Callable[[], bool],
    ) -> TurnReply:
        """Everything after the yes/no answers to a pending question: the caller's new request."""
        if state.get("diagnosis"):
            stage = state["diagnosis"].get("turn")
            if _leaves_diagnosis(probe, stage):
                # A new request is not an answer to the diagnosis question (logs SES-a70870f2, SES-7c2df43a):
                # the diagnosis ends unrecorded and the request is handled as usual.
                state.pop("diagnosis", None)
                reply = await self._decide_request(
                    state, probe=probe, text=text, intake=intake, planner=planner, is_current=is_current
                )
                return _at("DIAGNOSIS_LEFT", reply, stage=stage)
            return _at("DIAGNOSIS_STEP", await self._diagnosis_step(state, text, probe=probe), stage=stage)

        if intents.are_you_a_bot(probe):
            # "Are you a real person?" asks about the assistant; a callback is offered, nothing is recorded yet
            # (realistic-call review 2026-11-17)
            state["handoff_offered"] = "CUSTOMER_REQUESTED_ESCALATION"
            return _at("ARE_YOU_A_BOT", _reply(copy.ARE_YOU_A_BOT, "SMALL_TALK"))
        if intents.HUMAN.search(probe):
            return _at("HUMAN_REQUEST", await self._escalate(state, text, "CUSTOMER_REQUESTED_ESCALATION", "NORMAL"))
        if not intake and intents.CLOSING.search(probe):
            # "no" / "no thank you" after "Is there anything else...?" ends the call politely; it is never a new
            # request (log SES-b084bbd8, turns 8 and 15 had recorded a second handoff ticket).
            if intents.ANYTHING_ELSE.search(str(state.get("last_reply") or "")) or intents.BYE.search(probe):
                return _at("CLOSING", _reply(copy.GOODBYE, "CONVERSATION_CLOSED"))
            if intents.THANKS.search(probe):
                return _at("THANKS", _reply(copy.YOURE_WELCOME, "SMALL_TALK"))
        waiting = (
            intake
            or state.get("awaiting_purchase_choice")
            or state.get("awaiting_write_address")
            or state.get("awaiting_write_date")
            or state.get("slot_state") == S_ORDER_AWAITING_IDENTIFIER
        )
        if intents.GREETING_ONLY.search(probe):
            # "Alô" / "Xin chào" on its own is a greeting, not an unclear turn (realistic-call review 2026-11-17)
            return _at("GREETING", _reply(copy.HELLO_BACK, "SMALL_TALK"))
        if not waiting and intents.BARE_ACK.search(probe):
            # "ok" / "yes" with no question pending: acknowledged, never a clarification
            return _at("ACKNOWLEDGED", _reply(copy.ACKNOWLEDGED, "SMALL_TALK"))
        if intents.RMA_STATUS.search(probe):
            reply = await self._escalate(state, text, "COMPLEX_EXCEPTION", "NORMAL", spoken=copy.RMA_STATUS_HANDOFF)
            return _at("RMA_STATUS", reply)
        choices = state.pop("awaiting_purchase_choice", None)
        asked_for = set(product_categories_in(probe))
        if choices and asked_for and not asked_for & {p.get("category") for p in choices}:
            # "the Panasonic air conditioner" after a list of washers is a new request, not one of the washers
            # (live log 2026-11-20 had picked the Panasonic washer)
            choices = None
        if choices:
            # "Which model would you like?" -> "the 55-inch one" / "the second" / "TV-SAM-43"
            picked = _narrow_products(choices, probe)
            if len(picked) == 1:
                reply, products = await self._purchase(state, text, probe, chosen=picked)
                return _at("PURCHASE_CHOICE", reply, products=[p["sku"] for p in products])
        if intents.purchase_request(probe, products_in_context=bool(state.get("last_products"))):
            reply, products = await self._purchase(state, text, probe)
            return _at("PURCHASE_REQUEST", reply, products=[p["sku"] for p in products])
        if intents.PURCHASE_BARE.search(probe) and not state.get("last_products"):
            # "I want to buy" / "Tôi muốn mua" with nothing named: ask what, never "what would you like to do?"
            # (scenario review 2026-11-20)
            return _at("PURCHASE_WHAT", _reply(copy.PURCHASE_WHAT, "CLARIFICATION", topic="your purchase"))

        topic = intents.opd_topic(probe)
        if topic is not None:
            line = {
                "OPD-01": copy.OPD_01_RETURN_FREIGHT,
                "OPD-02": copy.OPD_02_REFUND_TURNAROUND,
                "OPD-05": copy.OPD_05_COSMETIC,
                "OPD-06": copy.OPD_06_BEYOND_30KM,
            }[topic]
            reply = _reply(
                line, "OPD_FALLBACK", topic="your question", observations=[{"event_type": "OPD_FALLBACK", "opd": topic}]
            )
            return _at("OPD_FALLBACK", reply, opd=topic)

        if state.get("awaiting_write_address"):
            pending_address = state.pop("awaiting_write_address")
            address = _caller_address(bare=True) or intents.new_address_in(probe)
            if address is None and current_locale.get() != VI and intents.ADDRESS_SHAPE.search(probe):
                address = probe.strip()
            if address:
                reply = await self._preview_write(
                    state, "AddressChange", pending_address["order_code"], text, probe=f"address to {address}"
                )
                return _at("WRITE_ADDRESS", reply, order_code=pending_address["order_code"])

        if state.get("awaiting_write_date"):
            pending = state.pop("awaiting_write_date")
            target = intents.parse_target_date(probe, local_today(self.clock))
            if target is not None:
                reply = await self._preview_write(
                    state, "Reschedule", pending["order_code"], text, target=target, probe=probe
                )
                return _at("WRITE_DATE", reply, order_code=pending["order_code"], target_date=target.isoformat())

        intent = intents.write_intent(probe)
        order_code = intents.order_code_in(probe) or (state.get("active_order_id") if intent else None)
        if intent and order_code:
            target = intents.parse_target_date(probe, local_today(self.clock)) if intent == "Reschedule" else None
            reply = await self._preview_write(state, intent, order_code, text, target=target, probe=probe)
            return _at("WRITE_REQUEST", reply, action_type=intent, order_code=order_code)

        symptom = detect_symptom(probe)
        washer_intake = bool(intake) and intake.get("category") == "WASHING_MACHINE"
        if symptom and (intents.WASHER_CONTEXT.search(probe) or symptom == "SPIN_CYCLE_ERROR_E4" or washer_intake):
            return _at("DIAGNOSIS_START", await self._start_diagnosis(state, text, symptom), symptom=symptom)
        if intake and not intents.order_code_in(probe) and intents.policy_category(probe) is None:
            label = str(intake.get("label") or "appliance")
            # the answer names the fault, or points back to it ("as I said earlier"): say what was understood
            fault = intents.fault_in(probe) or (
                self._recent_fault(state) if intents.REFERS_BACK.search(probe) else None
            )
            if fault is not None:
                return self._fault_offer(state, label, fault, topic=intake.get("topic"))
            restated = intents.repair_request(probe) or bool(intents.PRODUCT_PROBLEM.search(probe))
            if (intents.unclear_text(probe) or restated) and not intake.get("asked_again"):
                # "jsdlf" (log SES-07237101), or "I have some problems with my own TV" again (log SES-b084bbd8
                # replay): no fault named yet, so ask once more before offering a technician
                state["repair_intake"] = {**intake, "asked_again": True}
                line = copy.repair_symptom_again(label) if restated else copy.repair_symptom_retry(label)
                reply = _reply(line, "REPAIR_QUESTION", topic=intake.get("topic"))
                return _at("REPAIR_INTAKE_RETRY", reply, product=label)
            # the accepted request is a technician request for this product (live test 2026-11-15, K3)
            if intents.DONT_KNOW.search(probe):
                state["handoff_offered"] = "COMPLEX_EXCEPTION"
                state["repair_offer"] = {"product": label, "about": None}
                reply = _reply(copy.REPAIR_NO_DETAIL, "REPAIR_UNKNOWN_SYMPTOM", topic=intake.get("topic"))
                return _at("REPAIR_NO_DETAIL", reply, product=label)
            # implementation choice: only the washer E4/spin tree is diagnosable by phone in Phase 1
            state["handoff_offered"] = "COMPLEX_EXCEPTION"
            state["repair_offer"] = {"product": label, "about": None}
            reply = _reply(copy.DIAGNOSIS_UNKNOWN_SYMPTOM, "REPAIR_UNKNOWN_SYMPTOM", topic=intake.get("topic"))
            return _at("REPAIR_SYMPTOM", reply, product=intake.get("label"))
        if intents.vague_policy_question(probe):
            return _at("POLICY_TOPICS", _reply(copy.POLICY_TOPICS, "CAPABILITY_ANSWER", topic="VoxCom policies"))
        fault = intents.fault_in(probe)
        if (
            fault is not None
            and not intents.order_code_in(probe)
            and intents.policy_category(probe) is None
            and not intents.purchase_request(probe, products_in_context=False)
        ):
            # "the TV won't turn on", or "it is a Samsung and the screen is not going on" after the caller said the
            # TV has a problem (log SES-b084bbd8, turns 4 and 12): no need to ask what is wrong
            category = next(iter(product_categories_in(probe)), None) or self._recent_product(state)
            if category is not None:
                label = _PRODUCT_LABELS.get(category, "appliance")
                return self._fault_offer(state, label, fault, topic=f"the {label} repair", code="REPAIR_FAULT")
        if intents.repair_request(probe):
            category = product_categories_in(probe)[0]
            label = _PRODUCT_LABELS.get(category, "appliance")
            state["repair_intake"] = {"category": category, "label": label, "topic": f"the {label} repair"}
            reply = _reply(copy.repair_symptom_question(label), "REPAIR_QUESTION", topic=f"the {label} repair")
            return _at("REPAIR_INTAKE", reply, product=label)

        if intents.VOUCHER_LIST.search(probe) and not intents.VOUCHER_CODE_IN_TEXT.search(probe):
            # No tool lists promotions; the model otherwise re-quotes a code from earlier turns (log SES-7c2df43a).
            reply = _reply(copy.VOUCHER_LIST_UNAVAILABLE, "CAPABILITY_ANSWER", topic="vouchers")
            return _at("VOUCHER_LIST", reply)

        # --- realistic-call review 2026-11-17: fixed answers instead of "I didn't understand" ---------------------
        no_catalog_or_policy = not product_categories_in(probe) and intents.policy_category(probe) is None
        if intents.UNSUPPORTED_PRODUCT.search(probe) and not product_categories_in(probe):
            return _at("UNSUPPORTED_PRODUCT", _reply(copy.UNSUPPORTED_PRODUCT, "CAPABILITY_ANSWER", topic="products"))
        if intents.OPENING_HOURS.search(probe):
            return _at("OPENING_HOURS", _reply(copy.CONTACT_HOURS, "CAPABILITY_ANSWER", topic="opening hours"))
        if intents.OUT_OF_DOMAIN.search(probe) and no_catalog_or_policy and not intents.order_code_in(probe):
            return _at("OUT_OF_DOMAIN", _reply(copy.OUT_OF_DOMAIN, "OUT_OF_DOMAIN"))
        if intents.NOT_RECEIVED.search(probe) and intents.order_code_in(probe):
            reply = await self._plan_and_run(state, text, planner=planner, is_current=is_current)
            if _shows_delivered(reply.results) and reply.text:
                # the records say delivered, the caller says not: an apology and a request for staff to check it
                state["handoff_offered"] = "COMPLEX_EXCEPTION"
                reply.text = f"{copy.COMPLAINT_SORRY_PREFIX} {reply.text} {copy.NOT_RECEIVED_OFFER}"
                reply.voice = speakable(reply.text)
                return _at("NOT_RECEIVED", reply, order_code=intents.order_code_in(probe))
            return reply
        if intents.COMPLAINT.search(probe):
            order_code = intents.order_code_in(probe) or state.get("active_order_id")
            if not order_code:
                # "the delivery is so late, I'm upset": an apology, the order code is asked, a complaint is offered
                state["handoff_offered"] = "COMPLEX_EXCEPTION"
                return _at("COMPLAINT", _reply(copy.COMPLAINT_SORRY, "CLARIFICATION", topic="your complaint"))
            reply = await self._plan_and_run(state, text, planner=planner, is_current=is_current)
            if reply.outcome not in {"STALE_DISCARDED", "DEPENDENCY_UNAVAILABLE"} and reply.text:
                reply.text = f"{copy.COMPLAINT_SORRY_PREFIX} {reply.text}"
                reply.voice = f"{speakable(copy.COMPLAINT_SORRY_PREFIX)} {reply.voice}"
            return _at("COMPLAINT", reply, order_code=order_code)
        return await self._plan_and_run(state, text, planner=planner, is_current=is_current)

    # ------------------------------------------------------------------ model-planned reads

    async def _plan_and_run(
        self, state: dict[str, Any], text: str, *, planner: Any, is_current: Callable[[], bool]
    ) -> TurnReply:
        plans: list[PlannedToolCall] = []
        route = "MODEL_PLAN"
        if state.get("slot_state") == S_ORDER_AWAITING_IDENTIFIER:
            # The caller is answering "Could you please tell me your order code?": repeat the order reads
            # deterministically instead of letting the model re-guess the original intent.
            plans, route = self._slot_fill_plan(state, text), "SLOT_FILL"
        if not plans:
            if planner is None:
                return TurnReply("", "", "DEPENDENCY_UNAVAILABLE")
            try:
                raw = await planner.plan_turn(
                    user_text=_planner_words(planner, text),
                    history=tuple(state.get("history", ())),
                    available_tools=TOOLS,
                )
            except Exception as exc:  # the boundary logs and reports the provider failure
                return TurnReply("", "", "DEPENDENCY_UNAVAILABLE", provider_error=exc)
            if not is_current():
                return TurnReply("", "", "STALE_DISCARDED")
            note = getattr(raw, "note", None)
            plans, route = _normalise(raw), "MODEL_PLAN"
            if any(plan.name == "escalate_to_human" for plan in plans) and not intents.HUMAN.search(text):
                # A handoff is recorded only when the caller asks for a person (fixed rule) or accepts an offer;
                # a model-planned one on "no" or "no thank you" made duplicate tickets (log SES-b084bbd8).
                plans = [plan for plan in plans if plan.name != "escalate_to_human"]
                logger.info("model-planned handoff dropped: the caller did not ask for a person")
            plans = _split_policy_reads(plans, text)
            if not plans:
                return await self._no_tool(state, text, is_current=is_current, note=note)
            plans, completed = _complete_order_reads(plans, text, active_order=state.get("active_order_id"))
            keyword_plan = _normalise(
                await _KEYWORD_PLANNER.plan_turn(user_text=text, history=(), available_tools=TOOLS)
            )
            keyword_names = {plan.name for plan in keyword_plan}
            usable_keyword_plan = bool(keyword_plan) and not any(_missing_arguments(plan) for plan in keyword_plan)
            model_names = {plan.name for plan in plans}
            empty = [plan.name for plan in plans if _missing_arguments(plan)]
            reason = None
            if empty and set(empty) <= keyword_names and usable_keyword_plan:
                # A call with no usable arguments (seen when the model's output was cut inside its JSON).
                reason = f"{', '.join(empty)} had no arguments"
            elif "compare_products" in keyword_names - model_names and usable_keyword_plan:
                # The caller asked to compare and the model planned no comparison (log SES-7c2df43a, turn 13).
                reason = "the caller asked for a comparison and the model planned none"
            if reason:
                return await self._run_plans(
                    state,
                    text,
                    keyword_plan,
                    route="KEYWORD_FALLBACK",
                    is_current=is_current,
                    reason=reason,
                    model_note=note,
                )
            if (
                intents.VOUCHER_CODE_IN_TEXT.search(text)
                and all(plan.name != "apply_voucher" for plan in plans)
                and len(plans) < MAX_TOOL_CALLS_PER_TURN
            ):
                # The caller named a voucher code but the model did not check it (log SES-36e8a973, Scenario 7):
                # the keyword planner's voucher check, built from the caller's words, is appended.
                voucher = next((plan for plan in keyword_plan if plan.name == "apply_voucher"), None)
                if voucher is not None:
                    plans = [*plans, voucher]
                    completed.append(
                        f"apply_voucher for {voucher.arguments.get('voucher_code')} added: the caller named it"
                    )
            if intents.VOUCHER_CODE_IN_TEXT.search(text) and any(plan.name == "apply_voucher" for plan in plans):
                # "Does VOXCOM_TET_500K still work?" is answered by the voucher check; the voucher clause read in
                # full before it buried the answer (live test 2026-11-15, D3)
                kept = [plan for plan in plans if plan.name != "retrieve_policy_clauses"]
                if len(kept) < len(plans):
                    completed.append("retrieve_policy_clauses dropped: the voucher check answers the question")
                    plans = kept
            return await self._run_plans(
                state, text, plans, route=route, is_current=is_current, completed=completed or None, model_note=note
            )
        return await self._run_plans(state, text, plans, route=route, is_current=is_current)

    async def _run_plans(
        self,
        state: dict[str, Any],
        text: str,
        plans: list[PlannedToolCall],
        *,
        route: str,
        is_current: Callable[[], bool],
        **detail: Any,
    ) -> TurnReply:
        results: list[ToolResult] = []
        for plan in plans:
            result = await self.middleware.handle(self._context(state, text), plan.name, plan.arguments)
            if not is_current():
                return TurnReply("", "", "STALE_DISCARDED")
            results.append(result)
        rendered = render_results(results, user_text=text, active_order=state.get("active_order_id"))
        return _at(route, self._finish(state, text, rendered, results, plans), tool_calls=len(plans), **detail)

    async def _no_tool(
        self, state: dict[str, Any], text: str, *, is_current: Callable[[], bool], note: str | None = None
    ) -> TurnReply:
        """The model proposed no tool. A named policy topic still goes to the policy tool (with its category);
        then the offline keyword planner is tried (same tools, same middleware); a request for a list of
        promotions gets a capability answer; anything else is a clarification (implementation choices)."""
        category = intents.policy_category(text)
        if category is not None:
            plan = PlannedToolCall("retrieve_policy_clauses", {"query": text, "category": category}, "policy-fallback")
            return await self._run_plans(
                state,
                text,
                [plan],
                route="POLICY_FALLBACK",
                is_current=is_current,
                category=category,
                model_note=note,
            )
        if (
            note
            and self.flags.reply_style == "natural"
            and check_small_talk(clean(note)) is None
            and not intents.EXPLICIT_LOOKUP.search(text)
            and not (product_categories_in(text) and intents.BROWSE_WORDS.search(text))
        ):
            # The model chose to ask or answer briefly and nothing in the turn names a lookup: its reply is kept
            # rather than replaced by the keyword planner's guess (log SES-b084bbd8, turns 2-3 listed TVs instead).
            return _at("CLARIFY", self._clarify(state), model_note=note)
        fallback = _normalise(await _KEYWORD_PLANNER.plan_turn(user_text=text, history=(), available_tools=TOOLS))
        if fallback:
            return await self._run_plans(
                state, text, fallback, route="KEYWORD_FALLBACK", is_current=is_current, model_note=note
            )
        if intents.VOUCHER_LIST.search(text) and not intents.VOUCHER_CODE_IN_TEXT.search(text):
            reply = _reply(copy.VOUCHER_LIST_UNAVAILABLE, "CAPABILITY_ANSWER", topic="vouchers")
            return _at("CAPABILITY", reply, model_note=note)
        follow_up = self._follow_up_plan(state, text)
        if follow_up:
            # "When will it arrive?" after an order was read, "What about LG?" after TVs were listed
            # (realistic-call review 2026-11-17)
            return await self._run_plans(
                state, text, follow_up, route="FOLLOW_UP", is_current=is_current, model_note=note
            )
        return _at("CLARIFY", self._clarify(state), model_note=note)

    @staticmethod
    def _follow_up_plan(state: Mapping[str, Any], text: str) -> list[PlannedToolCall]:
        """A short follow-up that leans on the order or the products of the previous turns."""
        order = state.get("active_order_id")
        if order and _DELIVERY_FOLLOW_UP.search(text):
            return [PlannedToolCall("track_shipment_status", {"order_code": order, "tracking_code": None}, "follow-up")]
        brands = brands_in(text)
        recent = [p for p in state.get("last_products") or () if p.get("category")]
        if brands and recent and not product_categories_in(text):
            arguments = {"category": recent[0]["category"], "brand": brands[0], "max_price_vnd": None, "keyword": None}
            return [PlannedToolCall("search_catalog", arguments, "follow-up")]
        if recent and DETAILS_ASK.search(text):
            # "tell me more about them" / "Bạn có thông tin chi tiết về sản phẩm không?" after a list: the recorded
            # attributes of the models just read out (scenario review 2026-11-20)
            same = [p["sku"] for p in recent if p["category"] == recent[0]["category"]]
            skus = list(dict.fromkeys(same))[:3]
            if len(skus) >= 2:
                return [PlannedToolCall("compare_products", {"skus": skus}, "follow-up")]
            if len(skus) == 1:
                # one model read out: the comparison takes two or more, so its own catalog row (and specs)
                arguments = {
                    "category": recent[0]["category"],
                    "brand": None,
                    "max_price_vnd": None,
                    "keyword": skus[0],
                }
                return [PlannedToolCall("search_catalog", arguments, "follow-up")]
        return []

    async def _natural_wording(self, state: Mapping[str, Any], reply: TurnReply, *, text: str, planner: Any) -> None:
        """Let the model word an answered read, or its own small talk, when the output guard allows it.

        Only answers the model planned (or the planner fallbacks) are reworded; every line the design fixes
        verbatim (refusals, out-of-domain admission, OPD fallbacks, handoff, verification, write previews,
        diagnosis) keeps its wording. A rejected or failed wording leaves the draft, and the log says why.
        """
        codes = {item.get("code") for item in reply.route}
        if reply.outcome == "CLARIFICATION" and "CLARIFY" in codes:
            note = next((item["model_note"] for item in reply.route if item.get("model_note")), None)
            if not note:
                return
            spoken = clean(note)
            reason = check_small_talk(spoken)
            if reason is None:
                reply.text, reply.voice = spoken, speakable(spoken)
                reply.route.append({"code": "MODEL_WORDING", "kind": "small_talk"})
            else:
                reply.route.append({"code": "MODEL_WORDING_REJECTED", "kind": "small_talk", "reason": reason})
            return
        composer = getattr(planner, "compose_reply", None)
        if (
            composer is None
            or reply.outcome != "ANSWERED"
            or reply.write is not None
            or not reply.results
            or not codes & _WORDED_ROUTES
            or codes & {"WRITE_DROPPED", "PURCHASE_REQUEST"}
        ):
            return
        draft = reply.text
        facts = facts_json(reply.results)
        messages = compose_messages(text, history_tail(state.get("history", ())), facts, draft)
        try:
            raw = await asyncio.wait_for(composer(system=COMPOSE_PROMPT, messages=messages), _COMPOSE_TIMEOUT_S)
        except Exception as exc:  # the draft is always a correct answer; wording is optional
            logger.info("reply wording unavailable", extra={"error": type(exc).__name__})
            reason = f"{type(exc).__name__}: {exc}" if type(exc).__name__ == "EmptyWording" else type(exc).__name__
            reply.route.append({"code": "MODEL_WORDING_FAILED", "reason": reason[:160]})
            return
        spoken = clean(raw)
        reason = check_composed(spoken, draft=draft, facts=facts, user_text=text)
        if reason is not None:
            reply.route.append({"code": "MODEL_WORDING_REJECTED", "kind": "answer", "reason": reason, "draft": draft})
            return
        reply.text, reply.voice = spoken, speakable(spoken)
        reply.route.append({"code": "MODEL_WORDING", "kind": "answer", "draft": draft})

    def _slot_fill_plan(self, state: Mapping[str, Any], text: str) -> list[PlannedToolCall]:
        """After "Could you please tell me your order code?", a bare code re-issues the order reads."""
        if state.get("slot_state") != S_ORDER_AWAITING_IDENTIFIER:
            return []
        code = intents.order_code_in(text)
        if code:
            return [
                PlannedToolCall("lookup_order_details", {"order_code": code}, "slot-fill-1"),
                PlannedToolCall("track_shipment_status", {"order_code": code, "tracking_code": None}, "slot-fill-2"),
            ]
        tracking = intents.TRACKING_CODE_IN_TEXT.search(text)
        if tracking:
            return [
                PlannedToolCall(
                    "track_shipment_status",
                    {"order_code": None, "tracking_code": tracking.group(0).upper()},
                    "slot-fill",
                )
            ]
        return []

    def _finish(
        self,
        state: dict[str, Any],
        text: str,
        rendered: Rendered,
        results: list[ToolResult],
        plans: list[PlannedToolCall],
    ) -> TurnReply:
        if rendered.needs_verification:
            catalog = any(r.name == "search_catalog" and r.error_code == "UNAUTHENTICATED_SESSION" for r in results)
            if self.flags.fr_auth_01:
                state["slot_state"] = S_AUTH_AWAITING_PHONE
                state["verification"] = {
                    "pending_request": text,
                    # the calls the gate refused, re-run as they were once the caller is verified
                    "pending_plans": [{"name": plan.name, "arguments": dict(plan.arguments)} for plan in plans],
                    "attempts": 0,
                }
                line = copy.CATALOG_UNAUTHENTICATED if catalog else copy.VERIFY_ACCOUNT_PROMPT
            else:
                line = copy.CATALOG_UNAUTHENTICATED if catalog else copy.ORDER_UNAUTHENTICATED
            others = rendered.text.strip()
            full = f"{others} {line}".strip() if others else line
            return TurnReply(full, speakable(full), "NEEDS_VERIFICATION", results=results, plans=plans)
        if rendered.missing_slot:
            state["slot_state"] = S_ORDER_AWAITING_IDENTIFIER
        elif state.get("slot_state") == S_ORDER_AWAITING_IDENTIFIER:
            state["slot_state"] = None
        text_out, voice_out = rendered.text, rendered.voice
        if not self.flags.fr_auth_02:
            for result in results:
                if result.name == "lookup_order_details" and result.error_code == "OUT_OF_SCOPE":
                    code = result.internal.get("_order_code", "")
                    text_out = text_out.replace(copy.order_out_of_scope_full(code), copy.ORDER_OUT_OF_SCOPE)
                    voice_out = speakable(text_out)
        shown: list[dict[str, Any]] = []
        for result in results:
            if result.ok and result.name == "search_catalog":
                shown.extend(_product_rows(result.envelope.get("results") or []))
            elif result.ok and result.name == "compare_products":
                category = result.envelope.get("category")
                shown.extend(_product_rows(result.envelope.get("products") or [], category=category))
        if shown:  # what "I'll take it" or "buy the Samsung" refers to on a later turn
            state["last_products"] = _unique_products(shown)[:5]
        for result in results:
            if result.ok and result.name in {"lookup_order_details", "track_shipment_status"}:
                code = (result.envelope.get("order") or result.envelope.get("shipment") or {}).get("order_code")
                if code:
                    state["active_order_id"] = code
        if rendered.outcome in {"SERVICE_TIMEOUT", "TOOL_ERROR"}:
            state["handoff_offered"] = "COMPLEX_EXCEPTION"
        elif rendered.outcome == "INSUFFICIENT_EVIDENCE":
            state["handoff_offered"] = "LOW_CONFIDENCE_THRESHOLD"
        state["clarifications"] = 0
        return TurnReply(
            text_out,
            voice_out,
            rendered.outcome,
            results=results,
            plans=plans,
            evidence=rendered.evidence,
            topic=rendered.topic,
        )

    def _fault_offer(
        self, state: dict[str, Any], label: str, fault: tuple[str, str], *, topic: Any, code: str = "REPAIR_SYMPTOM"
    ) -> TurnReply:
        fault_code, phrase = fault
        state["handoff_offered"] = "COMPLEX_EXCEPTION"
        state["repair_offer"] = {"product": label, "about": phrase.format(product=label), "fault": fault_code}
        reply = _reply(copy.repair_fault_offer(label, phrase, fault_code), "REPAIR_UNKNOWN_SYMPTOM", topic=topic)
        return _at(code, reply, product=label, fault=fault_code)

    @staticmethod
    def _recent_messages(state: Mapping[str, Any], count: int = 4) -> list[Mapping[str, Any]]:
        return list(state.get("history", ()))[-count:][::-1]

    def _recent_product(self, state: Mapping[str, Any]) -> str | None:
        """The product the last few turns were about ("it is a Samsung and..." after "my TV has a problem")."""
        for item in self._recent_messages(state):
            found = product_categories_in(str(item.get("content", "")))
            if found:
                return found[0]
        return None

    def _recent_fault(self, state: Mapping[str, Any]) -> tuple[str, str] | None:
        for item in self._recent_messages(state, count=12):
            if item.get("role") == "user":
                found = intents.fault_in(str(item.get("content", "")))
                if found:
                    return found
        return None

    def _clarify(self, state: dict[str, Any]) -> TurnReply:
        state["clarifications"] = int(state.get("clarifications", 0)) + 1
        if state["clarifications"] >= MAX_CLARIFICATIONS:
            state["handoff_offered"] = "CLARIFICATION_LIMIT_EXCEEDED"
            return _reply(
                copy.CLARIFY_LIMIT,
                "CLARIFICATION_LIMIT_REACHED",
                observations=[{"event_type": "CLARIFICATION_REQUESTED", "count": state["clarifications"]}],
            )
        return _reply(
            copy.CLARIFY,
            "CLARIFICATION",
            observations=[{"event_type": "CLARIFICATION_REQUESTED", "count": state["clarifications"]}],
        )

    # ------------------------------------------------------------------ verification (FR-AUTH-01)

    async def _verify(
        self, state: dict[str, Any], phone: str, *, planner: Any, is_current: Callable[[], bool]
    ) -> TurnReply:
        customer = await self.repository.find_customer_by_phone(phone)
        verification = state.setdefault("verification", {"attempts": 0})
        if customer is None:
            verification["attempts"] = int(verification.get("attempts", 0)) + 1
            attempt = verification["attempts"]
            if attempt >= 2:
                state["slot_state"] = None
                state["handoff_offered"] = "LOW_CONFIDENCE_THRESHOLD"
                reply = _reply(f"{copy.VERIFY_FAILED} {copy.OFFER_HANDOFF}", "VERIFICATION_FAILED")
                return _at("VERIFICATION", reply, matched=False, attempt=attempt, phone=pii.mask_phone_number(phone))
            reply = _reply(copy.VERIFY_FAILED, "VERIFICATION_FAILED")
            return _at("VERIFICATION", reply, matched=False, attempt=attempt, phone=pii.mask_phone_number(phone))
        state["customer_id"] = customer["customer_id"]
        state["verified"] = True
        state["slot_state"] = None
        pending = verification.get("pending_request")
        pending_plans = verification.get("pending_plans") or []
        state.pop("verification", None)
        observation = {
            "event_type": "CALLER_VERIFIED_SIMULATED",
            "customer_id": customer["customer_id"],
            "note": copy.OPD_04_NOTE,
        }
        detail = {"matched": True, "customer_id": customer["customer_id"], "phone": pii.mask_phone_number(phone)}
        if not pending and not pending_plans:
            reply = _reply(copy.VERIFY_SUCCESS, "VERIFIED", binding_changed=True, observations=[observation])
            return _at("VERIFICATION", reply, **detail)
        if pending_plans:
            plans = [
                PlannedToolCall(item["name"], dict(item["arguments"]), f"resume-{index}")
                for index, item in enumerate(pending_plans)
            ]
            follow = await self._run_plans(state, pending or "", plans, route="RESUMED_REQUEST", is_current=is_current)
        else:
            follow = await self._decide(state, raw_text=pending, text=pending, planner=planner, is_current=is_current)
        follow.text = f"{copy.VERIFY_SUCCESS} {follow.text}".strip()
        follow.voice = f"{speakable(copy.VERIFY_SUCCESS)} {follow.voice}".strip()
        follow.binding_changed = True
        follow.observations.insert(0, observation)
        return _at("VERIFICATION", follow, **detail, resumed_request=pending)

    # ------------------------------------------------------------------ handoff

    async def _escalate(
        self,
        state: dict[str, Any],
        text: str,
        trigger: str,
        priority: str,
        *,
        spoken: str | None = None,
        line_for: Callable[[str], str] | None = None,
    ) -> TurnReply:
        result = await self.middleware.handle(
            self._context(state, text), "escalate_to_human", {"trigger_reason": trigger, "priority": priority}
        )
        if result.error_code == "UNAUTHENTICATED_SESSION":
            return self._finish(
                state,
                text,
                render_results([result], user_text=text),
                [result],
                [PlannedToolCall("escalate_to_human", {"trigger_reason": trigger, "priority": priority})],
            )
        rendered = render_results([result], user_text=text)
        line = spoken if (spoken and result.ok) else rendered.text
        if line_for is not None and result.ok:
            line = line_for(str(result.envelope.get("ticket_number", "")))
        return TurnReply(
            line,
            speakable(line),
            rendered.outcome,
            results=[result],
            topic=None,
            plans=[PlannedToolCall("escalate_to_human", {"trigger_reason": trigger, "priority": priority})],
        )

    # ------------------------------------------------------------------ purchase requests (staff only)

    async def _purchase(
        self, state: dict[str, Any], text: str, probe: str, *, chosen: list[dict[str, Any]] | None = None
    ) -> tuple[TurnReply, list[dict[str, Any]]]:
        """Record a purchase request for VoxCom staff; the assistant never creates an order.

        Out of scope by design (supervisor feedback 2026-09-21 and 2026-09-28): the product the caller chose is
        looked up (read-only, same middleware), a named voucher is quoted, and both go into the handoff packet so
        the specialist does not ask again.
        """
        results: list[ToolResult] = []
        plans: list[PlannedToolCall] = []
        products: list[dict[str, Any]] = []
        if chosen:
            products = chosen
        elif state.get("customer_id"):
            products = await self._purchase_products(state, text, probe, results, plans)
        if len(products) > 1:
            # Several models match ("I want to buy a Samsung TV"): read a short list and ask which one, so the
            # sales ticket names the model instead of "one of ..." (realistic-call review 2026-11-17).
            shown = products[:3]
            state["last_products"] = shown
            state["awaiting_purchase_choice"] = shown
            line = copy.catalog_results_line(
                [(copy.product_label(p["product_name"]), p["sku"], p["price_vnd"], "in_stock") for p in shown]
            )
            reply = _reply(f"{line} {copy.PURCHASE_WHICH_MODEL}", "CLARIFICATION", topic="your order request")
            said = copy.catalog_results_line(
                [
                    (
                        copy.product_voice_label(p["product_name"], p["product_name"]),
                        p["sku"],
                        p["price_vnd"],
                        "in_stock",
                    )
                    for p in shown
                ]
            )
            reply.voice = speakable(f"{said} {copy.PURCHASE_WHICH_MODEL}")
            reply.results, reply.plans = results, plans
            return reply, shown
        voucher_note = ""
        code = intents.VOUCHER_CODE_IN_TEXT.search(probe)
        if code and len(products) == 1:
            product = products[0]
            arguments = {
                "voucher_code": code.group(0).upper(),
                "order_value_vnd": product["price_vnd"],
                "category": product["category"],
            }
            quote = await self.middleware.handle(self._context(state, text), "apply_voucher", arguments)
            results.append(quote)
            plans.append(PlannedToolCall("apply_voucher", arguments))
            if quote.ok:
                price = product["price_vnd"] - int(quote.envelope.get("discount_vnd", 0))
                voucher_note = f"; with {arguments['voucher_code']} {price:,} VND"
            else:
                voucher_note = f"; voucher {arguments['voucher_code']} does not apply"
        if len(products) == 1:
            product = products[0]
            spoken_product = f"the {copy.product_label(product['product_name'])}"
            detail = f"{product['product_name']} ({product['sku']}), {product['price_vnd']:,} VND{voucher_note}"
        elif products:
            spoken_product = None
            detail = "one of " + ", ".join(f"{p['product_name']} ({p['sku']})" for p in products)
        else:
            spoken_product = None
            detail = "product not identified yet"
        state["recommendation"] = f"Purchase request for staff (the assistant does not place orders): {detail}"
        reply = await self._escalate(
            state,
            text,
            "CUSTOMER_REQUESTED_ESCALATION",
            "NORMAL",
            line_for=lambda ticket: copy.purchase_handoff(ticket, spoken_product),
        )
        if reply.outcome == "NEEDS_VERIFICATION":
            return reply, products
        reply.results = [*results, *reply.results]
        reply.plans = [*plans, *reply.plans]
        return reply, products

    async def _purchase_products(
        self,
        state: dict[str, Any],
        text: str,
        probe: str,
        results: list[ToolResult],
        plans: list[PlannedToolCall],
    ) -> list[dict[str, Any]]:
        """The product(s) the caller means: named in this turn, else the ones just discussed."""
        recent: list[dict[str, Any]] = _unique_products(state.get("last_products") or [])
        brands = set(brands_in(probe))
        named_kinds = product_categories_in(probe)
        if named_kinds:
            # "a Panasonic air conditioner" right after washers were discussed: only products of the kind named
            recent = [p for p in recent if p["category"] in named_kinds]
        if brands and recent:
            named = [p for p in recent if p["brand"] in brands]
            if named:
                return _narrow_products(named, probe)
        if not brands and (recent or not named_kinds):
            return _narrow_products(recent, probe)
        categories = named_kinds or tuple({p["category"] for p in recent}) or ("TV_AV",)
        size = re.search(r"\b(\d{2})(?:[\s-]*(?:inch|in\b|\"))", probe, re.IGNORECASE)
        found: list[dict[str, Any]] = []
        for brand in sorted(brands) or [None]:
            arguments = {
                "category": categories[0],
                "brand": brand,
                "max_price_vnd": None,
                "keyword": f"{size.group(1)} inch" if size else None,
            }
            result = await self.middleware.handle(self._context(state, text), "search_catalog", arguments)
            results.append(result)
            plans.append(PlannedToolCall("search_catalog", arguments))
            if result.ok:
                found.extend(_product_rows(result.envelope.get("results") or []))
        found = _narrow_products(_prefer_named_kind(_unique_products(found), probe), probe)
        if found:
            state["last_products"] = found[:5]
        return found

    # ------------------------------------------------------------------ writes (record-only in Phase 1)

    async def _preview_write(
        self,
        state: dict[str, Any],
        intent: str,
        order_code: str,
        text: str,
        *,
        target: date | None = None,
        probe: str | None = None,
    ) -> TurnReply:
        if not state.get("customer_id"):
            return self._needs_verification(state, text)
        if intent == "Reschedule" and target is None:
            state["awaiting_write_date"] = {"order_code": order_code}
            return _reply(copy.NEEDS_DATE, "NEEDS_DATE", topic=f"the change to {order_code}")
        reversal_of = state.get("last_completed_action") if intent == "Reversal" else None
        outcome = await self.writes.preview(
            session_id=state["session_id"],
            customer_id=state.get("customer_id"),
            action_type=intent,
            order_code=order_code,
            target_date=target,
            # the new address is stored masked, like every value in the stores ("PostgreSQL (masked values only)")
            new_address=_masked_address(probe or text) if intent == "AddressChange" else None,
            reversal_of=reversal_of,
        )
        if intent == "AddressChange" and outcome.kind == "NEEDS_ADDRESS":
            state["awaiting_write_address"] = {"order_code": order_code}
            state["active_order_id"] = order_code
            return _reply(copy.NEEDS_ADDRESS, "NEEDS_ADDRESS", topic=f"the change to {order_code}")
        observations = [{"event_type": "WRITE_PREVIEW", "action_type": intent, "result": outcome.kind}]
        if outcome.kind not in {"OUT_OF_SCOPE", "NOT_FOUND"}:
            state["active_order_id"] = order_code  # "move it to Monday" next refers to this order
        if outcome.kind == "PREVIEW" and outcome.action:
            state["pending_action_id"] = outcome.action["action_id"]
            return _reply(
                outcome.spoken,
                "CONFIRMATION_REQUESTED",
                topic=f"the change to {order_code}",
                write=outcome,
                observations=observations,
            )
        if outcome.kind == "OPD_03":
            # A shipped order can no longer be cancelled (owner decision 2026-11-20, Clause 5.3): the caller is told so,
            # offered refusal at delivery and pointed to the return policy; nothing is recorded, no one steps in.
            return _reply(
                outcome.spoken,
                "OPD_FALLBACK",
                topic=f"your order {order_code}",
                write=outcome,
                observations=[*observations, {"event_type": "OPD_FALLBACK", "opd": "OPD-03"}],
            )
        if outcome.kind == "REFUSED":
            state["handoff_offered"] = "COMPLEX_EXCEPTION"
        return _reply(outcome.spoken, outcome.kind, write=outcome, observations=observations)

    async def _confirm_write(self, state: dict[str, Any]) -> TurnReply:
        action_id = state["pending_action_id"]
        outcome = await self.writes.confirm(action_id)
        if outcome.kind == "CONFIRM_AGAIN":
            return _reply(outcome.spoken, "CONFIRMATION_REQUESTED", write=outcome)
        state.pop("pending_action_id", None)
        if outcome.kind != "SUBMITTED":
            return _reply(outcome.spoken, outcome.kind, write=outcome)
        state["submitted_action_id"] = action_id
        if self.flags.write_mode == "fake_oms" and self.writes.oms is not None:
            done = await self.writes.execute(action_id)
            if done.kind == "COMPLETED" and done.action:
                state.pop("submitted_action_id", None)
                state["last_completed_action"] = done.action
            return _reply(done.spoken, f"WRITE_{done.kind}", write=done)
        return _reply(outcome.spoken, "WRITE_REQUEST_RECORDED", write=outcome)

    async def _withdraw(self, state: dict[str, Any], action_id: str) -> TurnReply:
        outcome = await self.writes.withdraw(action_id)
        if outcome.kind in {"CANCELLED", "TOO_LATE"}:
            state.pop("submitted_action_id", None)
            state.pop("pending_action_id", None)
        if outcome.kind == "TOO_LATE" and outcome.action:
            state["last_completed_action"] = outcome.action
        return _reply(outcome.spoken, "WITHDRAWN" if outcome.kind == "CANCELLED" else outcome.kind, write=outcome)

    def _needs_verification(self, state: dict[str, Any], text: str) -> TurnReply:
        if self.flags.fr_auth_01:
            state["slot_state"] = S_AUTH_AWAITING_PHONE
            state["verification"] = {"pending_request": text, "attempts": 0}
            return _reply(copy.VERIFY_ACCOUNT_PROMPT, "NEEDS_VERIFICATION")
        return _reply(copy.ORDER_UNAUTHENTICATED, "NEEDS_VERIFICATION")

    # ------------------------------------------------------------------ after-sales diagnosis (D§9.3)

    async def _start_diagnosis(self, state: dict[str, Any], text: str, symptom: str) -> TurnReply:
        if not state.get("customer_id"):
            return self._needs_verification(state, text)
        listing = await self.middleware.handle(self._context(state, text), "list_customer_orders", {})
        order_code, delivered_on = None, None
        if listing.ok:
            for order in listing.envelope["orders"]:
                names = " ".join(order["item_names"]).lower()
                if order["order_status"] == "delivered" and ("washer" in names or "washing" in names):
                    order_code, delivered_on = order["order_code"], order["delivered_on"]
        state["diagnosis"] = {
            "symptom_code": symptom,
            "turn": 1,
            "answers": [],
            "order_code": order_code,
            "delivered_on": delivered_on,
            "symptom_text": pii.mask(text),
        }
        if order_code:
            state["active_order_id"] = order_code
        return _reply(copy.DIAGNOSIS_Q1, "DIAGNOSIS_QUESTION", topic="the washer diagnosis", results=[listing])

    async def _diagnosis_step(self, state: dict[str, Any], text: str, *, probe: str | None = None) -> TurnReply:
        probe = probe or text
        diagnosis = state["diagnosis"]
        stage = diagnosis["turn"]
        if stage in (1, 2) and _META_QUESTION.search(probe):  # meta-interactions do not consume the budget
            return _reply(
                copy.DIAGNOSIS_Q1 if stage == 1 else copy.DIAGNOSIS_Q2,
                "DIAGNOSIS_QUESTION",
                topic="the washer diagnosis",
            )
        if stage == 1:
            diagnosis["answers"].append({"question": copy.DIAGNOSIS_Q1, "answer": pii.mask(text)})
            diagnosis["turn"] = 2
            return _reply(copy.DIAGNOSIS_Q2, "DIAGNOSIS_QUESTION", topic="the washer diagnosis")
        if stage == 2:
            diagnosis["answers"].append({"question": copy.DIAGNOSIS_Q2, "answer": pii.mask(text)})
            diagnosis["turn"] = 3
            fault = classify_fault(diagnosis["symptom_code"])
            if fault is None:  # turn 3: escalate immediately
                state.pop("diagnosis", None)
                return await self._escalate(state, text, "COMPLEX_EXCEPTION", "NORMAL", spoken=copy.DIAGNOSIS_RECORDED)
            diagnosis["diagnosis_class"] = fault
            policy = await self.middleware.handle(
                self._context(state, text),
                "retrieve_policy_clauses",
                {
                    "query": "Can I get a 1-for-1 replacement for a washing machine with a manufacturing defect?",
                    "category": "RETURNS",
                },
            )
            grounded = policy.ok and any(clause["clause_id"] == "POL-RET-001" for clause in policy.envelope["clauses"])
            if not grounded:
                state.pop("diagnosis", None)
                state["handoff_offered"] = "COMPLEX_EXCEPTION"
                rendered = render_results([policy], user_text=text)
                return TurnReply(
                    f"{rendered.text} {copy.OFFER_HANDOFF}".strip(),
                    speakable(rendered.text),
                    rendered.outcome,
                    results=[policy],
                )
            delivered = diagnosis.get("delivered_on")
            inside = bool(delivered) and within_return_window(date.fromisoformat(delivered), local_today(self.clock))
            diagnosis["inside_window"] = inside
            diagnosis["turn"] = "options"
            lead = copy.DIAGNOSIS_CONDITIONAL if inside else copy.DIAGNOSIS_OUTSIDE_WINDOW
            rendered = render_results([policy], user_text=text)
            return TurnReply(
                f"{lead} {copy.DIAGNOSIS_OPTIONS}",
                speakable(f"{lead} {copy.DIAGNOSIS_OPTIONS}"),
                "DIAGNOSIS_OPTIONS",
                results=[policy],
                evidence=rendered.evidence,
                topic="the washer diagnosis",
            )
        choice = intents.diagnosis_choice(probe)
        if choice is None:
            if intents.NO.search(probe) or intents.WITHDRAW.search(probe):
                state.pop("diagnosis", None)
                return _reply(copy.DIAGNOSIS_DECLINED, "DIAGNOSIS_DECLINED")
            diagnosis["option_reasks"] = int(diagnosis.get("option_reasks", 0)) + 1
            if diagnosis["option_reasks"] >= 2:  # implementation choice: the options are asked at most twice more
                state.pop("diagnosis", None)
                state["handoff_offered"] = "COMPLEX_EXCEPTION"
                return _reply(copy.CLARIFY_LIMIT, "CLARIFICATION_LIMIT")
            return _reply(copy.DIAGNOSIS_OPTIONS, "DIAGNOSIS_OPTIONS", topic="the washer diagnosis")
        diagnosis["choice"] = choice
        recommendation = (
            f"Caller requests {choice.replace('_', ' ').lower()} for {diagnosis.get('order_code') or 'the washer'}; "
            f"diagnosis {diagnosis['diagnosis_class']} from {diagnosis['symptom_code']}; technician certification "
            "required before any RMA; no RMA ticket created."
        )
        state["recommendation"] = recommendation
        state["symptom_history"] = [
            {"symptom_code": diagnosis["symptom_code"], "report": diagnosis["symptom_text"]},
            *diagnosis["answers"],
            {"diagnosis_class": diagnosis["diagnosis_class"], "choice": choice},
        ]
        inside = diagnosis.get("inside_window")
        state.pop("diagnosis", None)
        return await self._escalate(
            state,
            text,
            "COMPLEX_EXCEPTION",
            "NORMAL",
            spoken=copy.DIAGNOSIS_FINAL if inside else copy.DIAGNOSIS_RECORDED,
        )

    # ------------------------------------------------------------------ helpers

    def _context(self, state: Mapping[str, Any], text: str) -> ToolContext:
        history = list(state.get("history", ()))[-MAX_HISTORY_MESSAGES:]
        return ToolContext(
            session_id=state["session_id"],
            customer_id=state.get("customer_id"),
            user_text=text,
            turn_epoch=int(state.get("turn_epoch", 0)),
            fixture_session=bool(state.get("fixture")),
            active_order_code=state.get("active_order_id"),
            transcript=[*history, {"role": "user", "content": text}],
            symptom_history=list(state.get("symptom_history", ())),
            recommendation=state.get("recommendation"),
            summary=_summary(state, text),
        )

    def _maybe_ask_resume(self, state: dict[str, Any], reply: TurnReply) -> None:
        """UC-23: after handling the interruption, ask whether to resume the paused topic."""
        paused = state.get("paused_topic")
        if (
            not paused
            or state.get("resume_pending")
            or reply.outcome
            in {
                "RESUMED",
                "RESUME_DECLINED",
                "CONFIRMATION_REQUESTED",
                "NEEDS_VERIFICATION",
                "NEEDS_ORDER_ID",
                "DIAGNOSIS_QUESTION",
                "DIAGNOSIS_OPTIONS",
                "NEEDS_DATE",
                "REPAIR_QUESTION",
            }
        ):
            return
        if paused.get("label") and paused.get("label") == reply.topic:
            state.pop("paused_topic", None)  # the caller came back to the same topic on their own
            return
        question = copy.resume_question(paused.get("label") or "what we were discussing")
        reply.text = f"{reply.text} {question}".strip()
        reply.voice = f"{reply.voice} {speakable(question)}".strip()
        state["resume_pending"] = True


_KEYWORD_PLANNER = KeywordPlanner()


def _planner_words(planner: Any, text: str) -> str:
    """A language model reads the caller's own words (Vietnamese included); the keyword planner reads the gloss."""
    provider = getattr(planner, "provider", planner)
    if isinstance(provider, KeywordPlanner):
        return text
    return caller_words.get() or text


def _caller_address(*, bare: bool = False) -> str | None:
    """When the rules read a gloss (a Vietnamese call, or Vietnamese words in an English one) the new address comes
    from the caller's own masked words: the gloss drops street names ("12 Nguyễn Huệ, Quận 1" -> "12 1")."""
    words = caller_words.get()
    if not words:
        return None
    if current_locale.get() == VI:
        return intents.vi_address_in(words, bare=bare)
    address = intents.new_address_in(words) or intents.vi_address_in(words, bare=bare)
    if address is None and bare and intents.ADDRESS_SHAPE.search(words):
        address = words.strip()
    return address


def _masked_address(text: str) -> str | None:
    address = _caller_address() or intents.new_address_in(text)
    return pii.mask(address) if address else None


_WORDED_ROUTES = frozenset(
    {"MODEL_PLAN", "KEYWORD_FALLBACK", "POLICY_FALLBACK", "SLOT_FILL", "RESUMED_REQUEST", "FOLLOW_UP"}
)
_COMPOSE_TIMEOUT_S = 6.0  # past this the draft is spoken
_ORDER_TOOLS = ("lookup_order_details", "track_shipment_status")
_ORDER_WORDS = re.compile(
    r"\b(?:orders?|where|track\w*|deliver\w*|arriv\w*|package|parcel|shipment|shipping|eta|status|bought|purchase\w*)\b",
    re.I,
)
_DELIVERY_WORDS = re.compile(
    r"\b(?:where|track\w*|deliver\w*|arriv\w*|package|parcel|shipment|shipping|eta|status)\b", re.I
)


def _complete_order_reads(
    plans: list[PlannedToolCall], text: str, *, active_order: str | None = None
) -> tuple[list[PlannedToolCall], list[str]]:
    """Deterministic repairs of the model's order reads, from the caller's own words only (implementation choice).

    - an order tool with an empty code gets the one ORD code the caller said;
    - a delivery question answered with lookup alone also gets the tracking read for that code (the prompt asks
      for both; Scenario 1).
    """
    codes = sorted({code.upper() for code in intents.ORDER_CODE_IN_TEXT.findall(text)})
    notes: list[str] = []
    repaired: list[PlannedToolCall] = []
    has_other_tools = any(plan.name not in _ORDER_TOOLS for plan in plans)
    for plan in plans:
        arguments = dict(plan.arguments or {})
        planned_code = str(arguments.get("order_code") or "").upper()
        if plan.name in _ORDER_TOOLS and planned_code:
            if len(codes) == 1 and planned_code != codes[0]:
                # The caller named one order; a read of another one is the model carrying an earlier order over
                # (log SES-ba23ffdc, turn 3: ORD-2002 asked, ORD-1002 tracked).
                notes.append(f"{plan.name} read {codes[0]} as named, not {planned_code} from an earlier turn")
                arguments["order_code"] = codes[0]
            elif not codes and has_other_tools and not _ORDER_WORDS.search(text):
                # A policy or product question with an order read nobody asked for (log SES-7c2df43a, turn 2).
                notes.append(f"{plan.name}({planned_code}) dropped: the caller did not ask about an order")
                continue
        if plan.name in _ORDER_TOOLS and not arguments.get("order_code") and not arguments.get("tracking_code"):
            if len(codes) == 1:
                arguments["order_code"] = codes[0]
                if plan.name == "track_shipment_status":
                    arguments.setdefault("tracking_code", None)
                notes.append(f"order_code {codes[0]} for {plan.name} taken from the caller's words")
        repaired.append(PlannedToolCall(plan.name, arguments, plan.call_id))
    unique: list[PlannedToolCall] = []
    for plan in repaired:
        if not any(p.name == plan.name and p.arguments == plan.arguments for p in unique):
            unique.append(plan)
    repaired = unique
    tracked = {p.arguments.get("order_code") for p in repaired if p.name == "track_shipment_status"}
    for plan in list(repaired):
        code = plan.arguments.get("order_code")
        if (
            plan.name == "lookup_order_details"
            and code
            and code not in tracked
            and _DELIVERY_WORDS.search(text)
            and len(repaired) < MAX_TOOL_CALLS_PER_TURN
        ):
            repaired.insert(
                repaired.index(plan) + 1,
                PlannedToolCall("track_shipment_status", {"order_code": code, "tracking_code": None}, "paired"),
            )
            tracked.add(code)
            notes.append(f"track_shipment_status added for {code}: the caller asked about delivery")
    return repaired, notes


def _leaves_diagnosis(probe: str, stage: Any) -> bool:
    """True when the caller makes a new request instead of answering the diagnosis (implementation choice)."""
    if stage in (1, 2) and (intents.YES.search(probe) or intents.NO.search(probe)):
        return False
    if stage == "options" and (intents.diagnosis_choice(probe) or intents.NO.search(probe)):
        return False
    if (
        intents.HUMAN.search(probe)
        or intents.ORDER_CODE_IN_TEXT.search(probe)
        or intents.write_intent(probe)
        or intents.opd_topic(probe)
        or intents.VOUCHER_CODE_IN_TEXT.search(probe)
        or intents.purchase_request(probe)
    ):
        return True
    other_products = set(product_categories_in(probe)) - {"WASHING_MACHINE"}
    if other_products:  # "my TV is broken" is not an answer about the washer
        return True
    return stage == "options" and detect_symptom(probe) is not None


_NO_ARGUMENT_TOOLS = frozenset({"list_customer_orders"})


def _missing_arguments(plan: PlannedToolCall) -> bool:
    if plan.name in _NO_ARGUMENT_TOOLS:
        return False
    return not any(value not in (None, "", [], {}) for value in (plan.arguments or {}).values())


_PRODUCT_LABELS = {
    "WASHING_MACHINE": "washing machine",
    "TV_AV": "TV",
    "REFRIGERATOR": "refrigerator",
    "AIR_CONDITIONER": "air conditioner",
    "KITCHEN": "appliance",
}


def _normalise(raw: PlannedToolCall | Sequence[PlannedToolCall] | None) -> list[PlannedToolCall]:
    if raw is None:
        return []
    if isinstance(raw, PlannedToolCall):
        return [raw]
    return list(raw)[:MAX_TOOL_CALLS_PER_TURN]


def _split_policy_reads(plans: list[PlannedToolCall], text: str) -> list[PlannedToolCall]:
    """One clause search per policy topic the caller named.

    "What is the warranty ... and can I return it ...?" was one search over every category, and its top three were
    all warranty clauses: the return clause (4.1) never reached the answer (live test 2026-11-15, B1).
    """
    topics = [name for name, pattern in intents.POLICY_TOPIC.items() if pattern.search(text)]
    reads = [plan for plan in plans if plan.name == "retrieve_policy_clauses"]
    if len(topics) < 2 or len(reads) != 1:
        return plans
    if {str(plan.arguments.get("category")) for plan in reads} >= set(topics):
        return plans
    room = MAX_TOOL_CALLS_PER_TURN - (len(plans) - 1)
    # the caller's own words: the model's query had dropped "Samsung", so the brand rule could not apply
    query = text.strip()[:300] or str(reads[0].arguments.get("query") or "")
    split = [
        PlannedToolCall(name="retrieve_policy_clauses", arguments={"query": query, "category": topic})
        for topic in topics[: max(1, room)]
    ]
    return [plan for plan in plans if plan.name != "retrieve_policy_clauses"] + split


def _unique_products(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row per SKU: a search and a comparison of the same TVs listed each twice, so "I'll take the LG" matched
    two rows and the request named no product (live test 2026-11-15, I2)."""
    seen: dict[str, dict[str, Any]] = {}
    for row in rows:
        seen.setdefault(str(row["sku"]), dict(row))
    return list(seen.values())


# "When will it arrive?" / "Where is it now?" with an order already read in the call
_DELIVERY_FOLLOW_UP = re.compile(
    r"\b(?:when|arrive|arriving|arrival|deliver(?:ed|y)?|where|status|late|delayed|ship(?:ped|ping)?)\b", re.I
)

_ORDINALS = (
    (re.compile(r"\b(?:first|1st|number\s+one)\b", re.I), 0),
    (re.compile(r"\b(?:second|2nd|number\s+two)\b", re.I), 1),
    (re.compile(r"\b(?:third|3rd|number\s+three)\b", re.I), 2),
)
_SIZE_WORD = re.compile(r"\b(\d{2})(?:[\s-]*(?:inch|in\b|\"))", re.I)
# A capacity the caller names ("the 9 kg one", "1.5 HP", "máy lạnh 1 ngựa", "tủ lạnh 380 lít"), in a canonical unit.
_CAPACITY = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(kg|hp|ngựa|l|lít|lit|liters?|litres?)(?!\w)", re.I)
_UNIT = {"kg": "kg", "hp": "hp", "ngựa": "hp"}


def _capacities(text: str) -> set[tuple[float, str]]:
    return {(float(n.replace(",", ".")), _UNIT.get(u.lower(), "l")) for n, u in _CAPACITY.findall(text)}


_TV_WORD = re.compile(r"\b(?:tvs?|televisions?)\b", re.I)


def _prefer_named_kind(products: list[dict[str, Any]], probe: str) -> list[dict[str, Any]]:
    """A caller asking for a TV means a TV, not the soundbar in the same TV_AV category."""
    if _TV_WORD.search(probe):
        tvs = [p for p in products if _TV_WORD.search(p["product_name"])]
        if tvs:
            return tvs
    return products


def _narrow_products(products: Sequence[dict[str, Any]], probe: str) -> list[dict[str, Any]]:
    """The model(s) the caller singles out among ``products`` (SKU, screen size, ordinal, cheapest, brand)."""
    rows = list(products)
    if len(rows) <= 1:
        return rows
    named = [p for p in rows if re.search(rf"\b{re.escape(p['sku'])}\b", probe, re.I)]
    if named:
        return named
    brands = set(brands_in(probe))
    if brands:
        rows = [p for p in rows if p["brand"] in brands] or rows
    size = _SIZE_WORD.search(probe) or re.search(r"^\s*(?:the\s+)?(\d{2})\s*(?:one)?\s*[.?!]?\s*$", probe)
    if size:
        rows = [p for p in rows if re.search(rf"\b{size.group(1)}(?:[\s-]*inch|\b)", p["product_name"], re.I)] or rows
    wanted = _capacities(probe)
    if wanted:
        rows = [p for p in rows if wanted & _capacities(p["product_name"])] or rows
    if len(rows) > 1:
        if re.search(r"\bcheap(?:est|er)\b|\blowest\s+price\b", probe, re.I):
            return [min(rows, key=lambda p: p["price_vnd"])]
        if re.search(r"\b(?:most\s+expensive|priciest|dearest)\b", probe, re.I):
            return [max(rows, key=lambda p: p["price_vnd"])]
        for pattern, index in _ORDINALS:
            if pattern.search(probe) and index < len(products):
                return [list(products)[index]]
    return rows


def _product_rows(rows: Sequence[Mapping[str, Any]], *, category: str | None = None) -> list[dict[str, Any]]:
    return [
        {
            "sku": str(row["sku"]),
            "product_name": str(row.get("product_name", row["sku"])),
            "brand": str(row.get("brand", "")),
            "category": str(row.get("category") or category or ""),
            "price_vnd": int(row.get("price_vnd", 0)),
        }
        for row in rows
        if row.get("sku")
    ]


def _summary(state: Mapping[str, Any], text: str) -> str:
    """Deterministic AI summary for the handoff packet (implementation choice: extractive, masked)."""
    users = [item["content"] for item in state.get("history", ()) if item.get("role") == "user"][-3:]
    parts = [f"Caller requests: {pii.mask(text)}"]
    if users:
        parts.append("Earlier in the call: " + " | ".join(pii.mask(item) for item in users))
    if state.get("active_order_id"):
        parts.append(f"Active order: {state['active_order_id']}")
    if state.get("last_reply"):
        parts.append(f"Last answer: {pii.mask(state['last_reply'])}")
    return ". ".join(parts)[:1200]


__all__ = [
    "MAX_CLARIFICATIONS",
    "MAX_HISTORY_MESSAGES",
    "S_AUTH_AWAITING_PHONE",
    "S_ORDER_AWAITING_IDENTIFIER",
    "DialogueManager",
    "Flags",
    "TurnReply",
]
