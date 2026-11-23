"""Every spoken line, verbatim (P1 build guide §7, §11, §12, §13.4, §14; design D§4, D§6, D§7.2, D§8.4, D§13).

Lines marked ``# implementation choice`` are not given by the design; everything
else is copied character for character. A ``[CODE]``/``[inquiry topic]`` slot in
the design is a function parameter here. The renderer and the dialogue layer
import from this module only, so a spoken line has exactly one definition.
"""

from __future__ import annotations

import sys
import types
from datetime import date
from typing import Any

# --- lookup_order_details (D§4.2, guide §7.1) --------------------------------------------
ORDER_INVALID_INPUT = "Could you please tell me your order code?"
ORDER_UNAUTHENTICATED = "I could not verify this call session. Please start the call again so I can check your account."
ORDER_OUT_OF_SCOPE = "I can only share details for orders on your verified account."
ORDER_TIMEOUT = "The order system is not responding. I can connect you with an agent."
ORDER_SERVICE_ERROR = (
    "I could not complete that check. Nothing was changed. I can connect you with a customer service representative."
)


def order_not_found(order_code: str) -> str:
    return f"I could not find order {order_code}. Please check your order confirmation."


def order_out_of_scope_full(order_code: str) -> str:
    """Scenario 3: the full version of the OUT_OF_SCOPE line (G-5)."""
    return (
        "For data privacy and security, I can only share details for orders on your verified account. "
        f"Order {order_code} is not associated with your phone number."
    )


# --- verification sub-dialogue (FR-AUTH-01 proposal; Scenario 2, G-5) ---------------------
VERIFY_ACCOUNT_PROMPT = (
    "To access your order information, I need to verify your registered account. Please provide the phone "
    "number used during checkout, or check the verification SMS sent to you."
)
VERIFY_SUCCESS = (  # implementation choice (simulated verification, OPD-04)
    "Thank you. Your account is verified for this call."
)
VERIFY_FAILED = (  # implementation choice
    "I could not match that phone number to a VoxCom account. Please check the number used during checkout."
)

# --- track_shipment_status (D§4.3, guide §7.2) --------------------------------------------
SHIPMENT_NULL_ETA = (
    "The carrier has not provided an estimated delivery date yet. You will get an SMS once it is scheduled."
)
SHIPMENT_INVALID_INPUT = "Could you please tell me your order code, or the tracking code from your confirmation?"
SHIPMENT_OUT_OF_SCOPE = (
    "For privacy and security, I can only provide shipment updates for orders placed under your account."
)
SHIPMENT_TIMEOUT = "The courier network is not responding. I can connect you with an agent."
SHIPMENT_SERVICE_ERROR = "I could not reach the courier tracking network. I can connect you with an agent."


def shipment_not_found(tracking_code: str) -> str:
    return f"I checked tracking code {tracking_code} and could not find any active shipment for it."


_SHIPMENT_PHRASES = {  # implementation choice: status wording for the Scenario 1 sentence
    "label_created": "has a shipping label with",
    "in_transit": "is in transit with",
    "out_for_delivery": "is out for delivery with",
    "delivered": "was delivered by",
    "delivery_failed": "had a failed delivery attempt with",
    "returned": "was returned to VoxCom by",
}


def shipment_status_line(order_code: str, shipment_status: str, carrier: str, eta: str | None) -> str:
    """Scenario 1: "Order ORD-1002 is in transit with GHN. Estimated delivery date: 2026-10-15."."""
    phrase = _SHIPMENT_PHRASES.get(shipment_status, "is with")
    line = f"Order {order_code} {phrase} {carrier}."
    if eta and shipment_status not in {"delivered", "returned"}:
        line += f" Estimated delivery date: {eta}."
    return line


def shipment_eta_example(order_code: str, carrier: str, eta: date) -> str:
    """The guide §7.2 wording for a non-null ETA (kept for the live template check)."""
    return f"Your order {order_code} has shipped with {carrier} and is estimated to arrive on {month_day(eta)}."


# --- order status (lookup alone) and purchase history (G-3) -------------------------------
_ORDER_STATUS_PHRASES = {  # implementation choice
    "pending_confirmation": "is waiting for confirmation",
    "confirmed": "is confirmed",
    "processing": "is being processed",
    "ready_for_pickup": "is ready for pickup",
    "shipped": "has shipped",
    "out_for_delivery": "is out for delivery",
    "delivered": "was delivered",
    "delivery_failed": "had a failed delivery attempt",
    "return_requested": "has a return requested",
    "returned": "was returned",
    "cancelled": "is cancelled",
}


def order_status_line(order_code: str, status: str, items: list[str], total_vnd: int) -> str:
    """lookup_order_details alone. implementation choice."""
    phrase = _ORDER_STATUS_PHRASES.get(status, f"has status {status}")
    line = f"Order {order_code} {phrase}."
    if items:
        line += f" Items: {', '.join(items)}."
    return line + f" Total: {vnd(total_vnd)}."


_PAYMENT_PHRASES = {
    "PAID": "has been paid in full",
    "UNPAID": "has not been paid yet",
    "REFUND_PENDING": "has a refund in progress",
    "REFUNDED": "has been refunded",
}


def payment_status_line(order_code: str, payment_status: str) -> str:
    """The payment status of an order, when the caller asks about it. implementation choice."""
    phrase = _PAYMENT_PHRASES.get(payment_status, f"has payment status {payment_status.lower()}")
    return f"Order {order_code} {phrase}."


def purchase_history_line(entries: list[tuple[str, str, date | None]], *, also: bool) -> str:
    """Scenario 1: "Your account also shows ORD-1003, delivered on October 2."."""
    parts = []
    for code, status, on in entries:
        if status == "delivered" and on is not None:
            parts.append(f"{code}, delivered on {month_day(on)}")
        else:
            parts.append(f"{code}, which {_ORDER_STATUS_PHRASES.get(status, status)}")
    lead = "Your account also shows" if also else "Your account shows"
    return f"{lead} {_join(parts)}."


NO_OTHER_ORDERS = "I do not see any other orders on your account."  # implementation choice

# --- retrieve_policy_clauses (D§4.5, guide §7.3) ------------------------------------------
POLICY_INVALID_INPUT = "Could you rephrase what you would like to know about our policies?"
POLICY_TIMEOUT = "The policy system is not responding. I can connect you with an agent."
POLICY_SERVICE_ERROR = "I could not complete that check. I can connect you with a customer service representative."


def policy_insufficient_evidence(inquiry_topic: str) -> str:
    return (
        f"VoxCom does not currently have a published policy regarding {inquiry_topic}. "
        "Would you like me to connect you with our customer support desk for further assistance?"
    )


POLICY_CATEGORY_NAMES = {  # implementation choice: "According to VoxCom Warranty Policy Clause 3.1" (Scenario 4)
    "SHIPPING": "Shipping Policy",
    "INSTALLATION": "Installation Policy",
    "WARRANTY": "Warranty Policy",
    "RETURNS": "Return Policy",
    "ORDERS": "Order Policy",
    "SUPPORT": "Customer Support Policy",
}
# Rule 5 (guide §8.2): return/exchange eligibility is always conditional on technician certification.
POLICY_TECHNICIAN_CONDITION = (  # implementation choice, wording after Scenario 4
    "This applies only if a VoxCom or authorised brand technician certifies the defect, "
    "and that certification has not been done yet."
)
POLICY_NOT_A_DECISION = (  # implementation choice: rule 4, the terms are stated, never applied as an approval
    "These are the fictional demo terms, not a decision about your order."
)
POLICY_SCREEN_POINTER = "The full clause text is shown in the transcript."  # implementation choice (voice only)

# --- search_catalog / compare_products (D§9.2.3, D§4.6, guide §7.4-7.5) --------------------
CATALOG_INVALID_INPUT = (
    "Which category should I search — TV and audio, refrigeration, laundry, air conditioning, or kitchen?"
)
CATALOG_UNAUTHENTICATED = (
    "Before I look anything up, I need to verify your account. Could you confirm the phone number on the order?"
)
CATALOG_THROTTLED = "Bulk stock counts are not available by phone."
CATALOG_THROTTLE_POINTER = "You can browse every model on the VoxCom web storefront."  # implementation choice
CATALOG_TIMEOUT = "I could not reach the catalog system just now. Let me try once more."
CATALOG_SERVICE_ERROR = (
    "I cannot reach the catalog system right now. I can pass this to a customer service representative."
)
COMPARE_INVALID_INPUT = "I can compare two or three models from the same category — which second model would you like?"
COMPARE_TIMEOUT = "The catalog is not responding. I can connect you with an agent."
COMPARE_SERVICE_ERROR = (
    "I could not complete that comparison. Nothing was changed. I can connect you with a customer service "
    "representative."
)


def catalog_not_found(sku: str) -> str:
    return f"I cannot find {sku} in our catalog."


def attribute_not_recorded(sku: str) -> str:
    return f"That figure is not recorded for {sku}."


def out_of_stock(sku: str) -> str:
    return f"{sku} is out of stock today."


def catalog_results_line(results: list[tuple[str, str, int, str]], *, say_stock: bool = False) -> str:
    """search_catalog success: (short name, sku, price, availability). implementation choice.

    ``say_stock``: the caller asked whether it is in stock, so an in-stock model says so as well."""
    stock = {"in_stock": ", in stock" if say_stock else "", "low_stock": ", only a few left"}
    parts = [
        f"{name} ({sku}) at {vnd(price)}" + stock.get(availability, ", out of stock today")
        for name, sku, price, availability in results
    ]
    noun = "model" if len(parts) == 1 else "models"
    return f"I found {len(parts)} {noun}: {_join(parts)}."


def product_label(name: str) -> str:
    """A catalogue product's name in a reply: the English catalogue name (a Vietnamese call uses the storefront's
    Vietnamese name, copy_vi.product_label)."""
    return name


def with_color(label: str, color: str | None) -> str:
    """A colour variant of a model whose name it shares ("Samsung 340L Inverter refrigerator, silver")."""
    return f"{label}, {color.lower()}" if color else label


def product_voice_label(name: str, short: str) -> str:
    """How the voice names a product in a list: the short label ("Samsung 55")."""
    return short


def comparison_line(prices: list[tuple[str, int]]) -> str:
    """Scenario 7: "Samsung 55: 11,490,000 VND. LG 55: 23,690,000 VND."."""
    return " ".join(f"{label}: {vnd(price)}." for label, price in prices)


_INVERTER_KEYS = ("inverter", "inverter_compressor", "inverter_motor")


def _spec_phrases(attributes: dict[str, Any]) -> list[str]:
    """The recorded attributes in words; an attribute without a phrasing here is left out, never guessed."""
    a = attributes
    out: list[str] = []
    if a.get("screen_size_in"):
        out.append(f"{a['screen_size_in']}-inch")
    for key in ("resolution", "panel_type"):
        if a.get(key):
            out.append(str(a[key]))
    if a.get("refresh_rate_hz"):
        out.append(f"{a['refresh_rate_hz']} Hz")
    if a.get("hdr"):
        out.append(str(a["hdr"]))
    if a.get("smart_platform"):
        out.append(f"{a['smart_platform']} smart platform")
    if a.get("channels"):
        out.append(f"{a['channels']} channels")
    if a.get("capacity_hp"):
        out.append(f"{a['capacity_hp']:g} HP")
    if a.get("cooling_btu"):
        out.append(f"{a['cooling_btu']:,} BTU")
    if a.get("capacity_l"):
        out.append(f"{a['capacity_l']:g} litres")
    if a.get("capacity_kg"):
        out.append(f"{a['capacity_kg']:g} kg")
    for key in ("load_type", "door_type"):
        if a.get(key):
            out.append(str(a[key]).lower())
    if any(a.get(key) is True for key in _INVERTER_KEYS):
        out.append("inverter")
    if a.get("max_spin_rpm"):
        out.append(f"{a['max_spin_rpm']:,} rpm spin")
    if a.get("output_w"):
        out.append(f"{a['output_w']} W output")
    if a.get("power_w"):
        out.append(f"{a['power_w']:,} W")
    if a.get("energy_rating"):
        out.append(f"{a['energy_rating']} energy rating")
    if a.get("air_purifier"):
        out.append(f"{a['air_purifier']} air filter")
    if a.get("room_size_m2"):
        out.append(f"for rooms {a['room_size_m2']} square metres")
    if a.get("grill") is True:
        out.append("grill")
    if a.get("steam") is True:
        out.append("steam wash")
    return out


def product_details_line(label: str, sku: str, price: int, attributes: dict[str, Any]) -> str:
    """ "Tell me more about them" after a list (scenario review 2026-11-20): the recorded attributes of each model."""
    specs = _spec_phrases(attributes)
    head = f"{label} ({sku}), {vnd(price)}"
    return f"{head}: {', '.join(specs)}." if specs else f"{head}."


# --- apply_voucher (D§4.6, D§9.2.2, guide §7.6) -------------------------------------------
VOUCHER_INVALID_INPUT = "Could you read me the voucher code again?"
VOUCHER_TIMEOUT = "The promotion system is not responding. I can connect you with an agent."
VOUCHER_SERVICE_ERROR = (
    "I could not check that voucher. Nothing was changed. I can connect you with a customer service representative."
)
VOUCHER_500K_NOT_APPLICABLE = "VOXCOM_500K covers TV and audio only, and needs an order of 10,000,000 VND or more."
VOUCHER_RETIRED = "That voucher code is no longer valid."  # implementation choice (VOXCOM_TET_500K)


def voucher_not_applicable(code: str, category_label: str, minimum_vnd: int) -> str:
    """The design line, generalised to any promotion row (the VOXCOM_500K instance is verbatim)."""
    return f"{code} covers {category_label} only, and needs an order of {vnd(minimum_vnd)} or more."


def voucher_quote_line(code: str, label: str | None, quoted_vnd: int) -> str:
    """Scenario 7: "With VOXCOM_500K the Samsung is 10,990,000 VND." (a quote, never applied)."""
    target = f"the {label}" if label else "the order"
    return f"With {code} {target} is {vnd(quoted_vnd)}."


# --- escalate_to_human (D§7.2, guide §12) -------------------------------------------------
def handoff_recorded(ticket_number: str) -> str:
    return (
        "I have recorded your request to speak with a customer service representative under reference ticket "
        f"{ticket_number}, along with the full details and summary of our conversation so you won't need to "
        "repeat yourself. A support specialist will review your file and contact you via phone or SMS during "
        "business hours. Is there anything else I can assist you with right now?"
    )


HANDOFF_TIMEOUT = "The support system is not responding. Please try again in a moment."  # implementation choice
HANDOFF_SERVICE_ERROR = (  # implementation choice
    "I could not record your request just now. Nothing was changed. Please try again in a moment."
)
OFFER_HANDOFF = "Would you like me to record a request for a customer service representative?"  # implementation choice

# --- after-sales diagnosis (D§9.3, guide §14.1, Scenario 8) --------------------------------
DIAGNOSIS_Q1 = "Does it drain before it spins?"
DIAGNOSIS_Q2 = "Is the drum stiff to turn? One more question before I decide if a technician is needed."
DIAGNOSIS_CONDITIONAL = "Inside the 30-day window, but eligible only if a VoxCom technician confirms the fault."
DIAGNOSIS_OUTSIDE_WINDOW = (  # implementation choice
    "Your delivery date is outside the 30-day replacement window, so a technician will assess warranty repair."
)
DIAGNOSIS_OPTIONS = (  # implementation choice: AD-05 option set (UC-14, UC-15, UC-16)
    "I can record a request for an exchange, a return and refund, or a repair under warranty. Which would you like?"
)
DIAGNOSIS_RECORDED = "I recorded your request. No RMA ticket has been created yet."
DIAGNOSIS_DECLINED = (
    "All right, I have not recorded any request. Is there anything else I can help with?"  # impl. choice
)
DIAGNOSIS_FINAL = (
    "Your claim is inside the 30-day window, but it is eligible only if a VoxCom technician confirms the fault. "
    "I have recorded your request — no RMA ticket has been created yet."
)
DIAGNOSIS_UNKNOWN_SYMPTOM = (  # implementation choice
    "I cannot diagnose that symptom by phone. Would you like me to record a request for a technician to review it?"
)
DIAGNOSIS_NEEDS_ORDER = (  # implementation choice
    "I could not find a delivered washing machine on your verified account. Could you tell me the order code?"
)
RMA_STATUS_HANDOFF = (  # implementation choice (UC-17 has no read tool in Phase 1)
    "I cannot read repair ticket status in this demo. I have recorded a request so a representative can check it."
)

# --- policy decisions OPD-01..06 (D§8.4, guide §13.4), decided in policy table 3.0 on 22 November 2026 ------
# Each topic is answered with this fixed line, written from the clause named beside it.
OPD_01_RETURN_FREIGHT = (  # Clause 4.2
    "A change-of-mind return is accepted within 15 days of delivery if the item has not been installed or "
    "activated and comes back complete with its box, accessories and gifts. The fee is 10% of the invoice price "
    "with the seal intact, or 20% if the box was opened, and you pay the collection fee or bring the item to a "
    "VoxCom warehouse. If the item is defective or we sent the wrong one, VoxCom pays the return shipping."
)
OPD_02_REFUND_TURNAROUND = (  # Clause 4.4
    "VoxCom issues your refund within 3 working days, always to your original payment method. As a guide, it then "
    "takes 3 to 7 working days for VNPAY QR, 5 to 10 for a domestic ATM card and 7 to 15 for an international "
    "card; your bank sets the actual time. For a cash on delivery order, we transfer the money within 3 to 5 "
    "working days after you give us a bank account in the orderer's name."
)
OPD_03_CANCEL_SHIPPED = (  # Clause 5.3; owner decision 2026-11-20
    "Your order has already been shipped, so it can no longer be cancelled. You can refuse it at delivery: a cash "
    "on delivery order costs you nothing, and a prepaid order gets a refund once the item is back and checked. After "
    "delivery, you can ask for a return under our return policy."
)
OPD_04_NOTE = (  # design note, not a spoken line (Clause 6.1)
    "The prototype uses the simulated session_customer_id scope. Production sends a 6-digit SMS OTP (Clause 6.1)."
)
OPD_05_COSMETIC = (  # Clause 1.4
    "Sorry about the damage. If you find it at delivery or before installation, you can refuse the item or get a "
    "free replacement. Otherwise, report it within 48 hours of delivery with photos of the box and the product: if "
    "it is confirmed as transit damage, you get a 1-for-1 exchange, or keep the item with a 5% voucher, up to "
    "500,000 VND."
)
OPD_06_BEYOND_30KM = (  # Clauses 1.1 and 1.3
    "Standard delivery covers up to 30 km from our warehouse. Beyond 30 km, we quote the regional freight fee "
    "before confirming the order, you can cancel free of charge if you do not accept it, and delivery takes 2 to 6 "
    "working days."
)

# --- guarded writes (D§6, guide §11, Scenarios 6, 11-16) -----------------------------------


def cancel_preview(order_code: str, total_vnd: int) -> str:  # implementation choice ("reads back order, fee, action")
    return (
        f"I can submit a cancellation for {order_code}, total {vnd(total_vnd)}, with no cancellation fee. "
        "Do you confirm?"
    )


def reschedule_preview(order_code: str, target: date) -> str:
    return f"I can move {order_code} to {weekday_month_day(target)}. Do you confirm?"


def reschedule_unchanged(order_code: str, target: date, window: str | None) -> str:  # implementation choice
    slot = f", between {window.replace('-', ' and ')}" if window else ""
    return (
        f"{order_code} is already scheduled for delivery on {weekday_month_day(target)}{slot}. Nothing needs to change."
    )


def reschedule_done(order_code: str, target: date) -> str:
    return f"The delivery window for {order_code} is now {weekday_month_day(target)}."


def address_preview(order_code: str) -> str:  # implementation choice (address is masked PII)
    return f"I can submit the new delivery address for {order_code}. Do you confirm?"


def cancel_done(order_code: str, total_vnd: int) -> str:
    """Scenario 6, only after the explicit execution result."""
    return f"{order_code} is cancelled. VoxCom will refund {vnd(total_vnd)} to your card."


REINSTATE_PREVIEW = "I can submit the reinstatement. Do you confirm?"


def reinstated(order_code: str) -> str:
    return f"Order {order_code} is active again."


REVERSAL_REFUSED_REFUND_DISPATCHED = (
    "The refund batch was already dispatched, so this cancellation cannot be undone. I can ask a human colleague "
    "to help."
)
REVERSAL_REFUSED_GENERIC = (  # implementation choice
    "That change cannot be reversed by phone. I can ask a human colleague to help."
)


def write_recorded(order_code: str) -> str:
    """Phase 1 demo: the request is recorded for VoxCom, never claimed as executed. implementation choice."""
    return (
        f"I have recorded your request for {order_code}. VoxCom will process it and confirm the result; "
        "nothing has changed yet."
    )


WRITE_STILL_PROCESSING_INTERIM = "Your request is being processed. I will confirm only after VoxCom replies."  # choice


def pending_dropped(order_code: str) -> str:  # implementation choice: the caller moved on without confirming
    return f"I have not submitted the change to {order_code}."


NEEDS_ADDRESS = "What is the new delivery address?"  # implementation choice


def withdrawn_pending(order_code: str) -> str:
    """Case A: pending, zero OMS interaction."""
    return f"Cancelled. No changes were made to order {order_code}."


def withdrawn_submitted(order_code: str) -> str:
    """Case B: submitted, intercepted before execution."""
    return f"Stopped before execution. No changes were made to {order_code}."


WITHDRAW_ASKING_OMS = "I am asking the fulfilment system to stop the request."


def withdrawn_executing(order_code: str) -> str:
    """Case C, abort accepted. The Scenario 12 wording, which matches Case A (G-14)."""
    return f"The request was stopped. No changes were made to order {order_code}."


WITHDRAW_TOO_LATE = (
    "It was already committed by the fulfilment centre. Undoing it needs a reinstatement (reversal) request "
    "— I can submit one if you want."
)
REPLAY_STILL_PROCESSING = "The change is still being processed."
REPLAY_ALREADY_APPLIED = "That change was already applied."
REPLAY_OUTCOME_UNKNOWN = "I could not confirm the result yet. I am checking with the fulfilment system."


def replay_conflict(order_code: str) -> str:
    return f"That change can no longer be applied to {order_code}."


WRITE_NOT_CANCELLABLE = (  # implementation choice: FSM refuses the transition (not the shipped case, which is OPD-03)
    "That order can no longer be cancelled by phone. I can ask a human colleague to help."
)
WRITE_PREVIEW_EXPIRED = (  # implementation choice: pending -> failed after the 300 s TTL
    "That request expired before it was confirmed, so nothing was changed. Would you like to start again?"
)
WRITE_DECLINED_KEEP = "Okay, I will leave it as it is. Nothing was changed."  # implementation choice

# --- dialogue control (implementation choice) ---------------------------------------------
# --- capability and repair intake (implementation choices: no design line covers these) -----------------
VOUCHER_LIST_UNAVAILABLE = (
    "I cannot list every current promotion in this demo. I can check whether a specific voucher code applies to a "
    "product; for example, ask me whether VOXCOM_500K applies to the Samsung 55-inch TV."
)


POLICY_TOPICS = (
    "VoxCom's demo policies cover delivery, installation, warranty, returns and refunds, orders and cancellations, "
    "and privacy and support. Which one would you like to know about?"
)


_SYMPTOM_EXAMPLES = {  # implementation choice: examples that fit the product (log SES-e388fcd3, turn 1)
    "washing machine": "does it show an error code, or stop during a cycle?",
    "TV": "is there no picture, no sound, or does the screen flicker?",
    "refrigerator": "is it not cooling, leaking, or making a noise?",
    "air conditioner": "is it not cooling, leaking, or showing an error code?",
}


# Opening line of every session. Report §4.1.4 (transparency): the assistant says it is automated at the start of
# the call. Implementation choice; wording kept short for voice.
GREETING = (
    "Hello, this is VoxCare, VoxCom's automated voice assistant. "
    "I can help with orders, deliveries, products and policies. How can I help you today?"
)
GREETING_TURN_ID = "greeting"
GREETING_VI = (
    "Xin chào, đây là VoxCare, trợ lý giọng nói tự động của VoxCom. "
    "Tôi có thể hỗ trợ về đơn hàng, giao hàng, sản phẩm và chính sách. Anh chị cần hỗ trợ gì ạ?"
)
# A call centre has no language menu. While the caller's language is undecided the opening is said in English only
# (one language, no second "how to switch" line): the caller answers in their own language and the call follows.
# Owner decision 2026-11-18, after a bilingual opening sounded odd and its echo confused language detection.
UNDECIDED_GREETING_LOCALE = "en-US"


def greeting_lines(locale: str | None, hint: str | None = None) -> list[tuple[str, str]]:
    """The opening as (language, line) pairs: the call's language once decided; while undecided, the language the
    caller's number suggests (``hint``, :func:`voxcare.locales.caller_number_locale`), else English."""
    texts = {"en-US": GREETING, "vi-VN": GREETING_VI}
    for candidate in (locale, hint):
        if candidate in texts:
            return [(candidate, texts[candidate])]
    return [(UNDECIDED_GREETING_LOCALE, texts[UNDECIDED_GREETING_LOCALE])]


def greeting_for(locale: str | None, hint: str | None = None) -> str:
    return " ".join(text for _, text in greeting_lines(locale, hint))


def repair_symptom_again(product: str) -> str:
    """Implementation choice: the caller restated that the product has a problem without saying what it is."""
    return f"I understand, something is wrong with your {product}. What exactly is it doing, or not doing?"


def repair_symptom_retry(product: str) -> str:
    """Implementation choice: the symptom question asked again after input that is not an answer."""
    return f"Sorry, I didn't quite catch that. In a few words, what is your {product} doing?"


REPAIR_NO_DETAIL = (  # implementation choice: the caller cannot describe the fault
    "That's okay. I can record a request for a technician to take a look at it. Would you like me to do that?"
)


PURCHASE_WHICH_MODEL = "Which model would you like to order?"
PURCHASE_WHAT = (  # implementation choice (scenario review 2026-11-20)
    "What would you like to buy? For example a TV, a fridge, a washing machine, an air conditioner or a kitchen "
    "appliance. I can read you the models and prices."
)


def purchase_handoff(ticket: str, product: str | None) -> str:
    """Purchase requests go to staff (supervisor feedback 2026-09-21/28: the assistant never places an order).

    Implementation choice; the design's §12 handoff line names a representative, this one names the order.
    """
    what = f"your request to buy {product}" if product else "your request to place an order"
    return (
        "Orders are placed by VoxCom staff, not by this assistant. "
        f"I have recorded {what} under reference ticket {ticket}. "
        "A VoxCom sales specialist will contact you by phone or SMS during business hours to complete the order. "
        "You can also order directly on the VoxCom web storefront."
    )


def repair_fault_offer(product: str, phrase: str, fault: str) -> str:
    """A described fault the phone diagnosis does not cover (log SES-b084bbd8): say what was understood, then offer a
    technician request instead of asking the caller to describe it again (implementation choice)."""
    about = phrase.format(product=product)
    line = (
        f"I'm sorry about {about}. That needs a technician to check it, I can't fix it over the phone. "
        "Would you like me to record a technician request with these details?"
    )
    if fault == "LEAK":
        line = line.replace(
            "over the phone. ", "over the phone. If water is still coming out, turning off the tap to it will help. "
        )
    return line


def technician_handoff(ticket: str, product: str | None, about: str | None) -> str:
    """The handoff line after a technician request was accepted (the §12 line names a representative)."""
    what = f"for {about}" if about else (f"for your {product}" if product else "")
    return (
        f"I have recorded a technician request {what} under reference ticket {ticket}, with the details you gave me, "
        "so you won't need to repeat them. A VoxCom support specialist will contact you by phone or SMS during "
        "business hours about the next step. Is there anything else I can help with?"
    ).replace("request  under", "request under")


def offer_reconfirm(about: str | None) -> str:
    """The caller answered a technician offer with neither yes nor no ("as I said earlier")."""
    what = f"a technician request for {about}" if about else "that request"
    return f"Just to confirm: shall I record {what}?"


GOODBYE = "Thank you for calling VoxCom. Have a great day!"  # implementation choice
YOURE_WELCOME = "You're welcome! Is there anything else I can help you with?"  # implementation choice
OFFER_DECLINED = "All right, I won't record anything. Is there anything else I can help you with?"  # impl. choice

# --- everyday call turns (realistic-call review 2026-11-17; implementation choices) ----------------------------------
HELLO_BACK = "Hello! This is VoxCom's automated assistant. How can I help you today?"
ACKNOWLEDGED = "All right. Is there anything else I can help you with?"
COMPLAINT_SORRY = (
    "I'm very sorry about this. If you tell me your order code, I can check it right away. "
    "Or would you like me to record a complaint so a customer service representative contacts you?"
)
COMPLAINT_SORRY_PREFIX = "I'm very sorry about this."
NOT_RECEIVED_OFFER = (
    "Since you have not received it, I can record a request for a customer service representative "
    "to check this delivery with the carrier and call you back. Would you like that?"
)
ARE_YOU_A_BOT = (
    "I'm VoxCom's automated voice assistant, not a person. "
    "I can record a request for a customer service representative to contact you. Would you like that?"
)
OUT_OF_DOMAIN = (
    "I'm sorry, I can only help with VoxCom orders, deliveries, products and policies. "
    "Is there anything about those I can help you with?"
)
UNSUPPORTED_PRODUCT = (
    "VoxCom sells home appliances and electronics: TVs and audio, refrigerators, washing machines, "
    "air conditioners and kitchen appliances. We don't sell phones or computers. "
    "Would you like information on one of our products?"
)
# Clause 6.4 (policy v3.0): the contact hours, instead of the old "I don't have the opening hours" line
CONTACT_HOURS = (
    "You can talk to me, VoxCare, at any time. The VoxCom hotline 1800 6868 is open from 08:00 to 21:00 every day, "
    "and support requests on the website are handled by staff in the same hours. "
    "Is there anything else I can help you with?"
)
POLICY_WHICH_BRAND = "Which brand is your product? I can go through its terms."  # implementation choice


def repair_symptom_question(product: str) -> str:
    example = _SYMPTOM_EXAMPLES.get(product, "does it show an error code, or stop working?")
    return f"I'm sorry to hear that. What is happening with your {product}? For example, {example}"


CLARIFY = (
    "I can help with order status, delivery tracking, VoxCom policies, product questions, vouchers, "
    "or a request for a customer service representative. What would you like to do?"
)
CLARIFY_LIMIT = (  # implementation choice; softened after the live test of 2026-11-15 (G2)
    "Sorry, I'm still not sure what you need. I can help with orders, deliveries, products and VoxCom policies, "
    "or I can record a request for a customer service representative to call you back. Which would you like?"
)
PROVIDER_UNAVAILABLE = "I am having trouble right now. Please try again in a moment."


def resume_question(topic: str) -> str:
    """UC-23: after an interruption, ask whether to resume the paused topic."""
    return f"Would you like to go back to {topic}?"


RESUME_DECLINED = "Okay, I have set that aside. Nothing on your orders was changed."
RESUME_NOTHING = "There is nothing to go back to."


# --- small render lines (implementation choice) --------------------------------------------
POLICY_GENERIC_NAME = "Policy"
NEEDS_DATE = "Which day would you like the delivery moved to?"
RESCHEDULE_REFUSED = "I cannot move that delivery to that day. I can ask a human colleague to help."
ADDRESS_REFUSED = "I cannot change the address on that order by phone. I can ask a human colleague to help."
CONFIRM_AGAIN = "Please confirm once more."
REQUEST_NOT_COMPLETED = "I could not complete that request. Nothing was changed."


def policy_lead(index: int, name: str, clause_ref: str) -> str:
    """How a cited clause is introduced: "According to VoxCom Warranty Policy W-1" first, "Under ..." after."""
    return f"According to VoxCom {name} {clause_ref}" if index == 0 else f"Under {name} {clause_ref}"


def more_clauses(extra: int) -> str:
    return "There is 1 more applicable clause." if extra == 1 else f"There are {extra} more applicable clauses."


# --- formatting helpers -------------------------------------------------------------------
def vnd(amount: int) -> str:
    return f"{int(amount):,} VND"


def month_day(day: date) -> str:
    return f"{day.strftime('%B')} {day.day}"


def weekday_month_day(day: date) -> str:
    return f"{day.strftime('%A')}, {month_day(day)}"


def _join(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return f"{', '.join(parts[:-1])}, and {parts[-1]}"


__all__ = [
    name for name in dir() if not name.startswith("_") and name not in {"annotations", "date", "sys", "types", "Any"}
]

# --- the call language -------------------------------------------------------------------
# While the call is in Vietnamese (voxcare.locales.current_locale), ``copy.NAME`` returns the line of the same
# name in voxcare.domain.copy_vi; a name it lacks keeps the English line. The greeting helpers take the language
# explicitly (the opening of an undecided call says both), so they are never swapped.
_NOT_SWAPPED = frozenset(
    {
        "GREETING",
        "GREETING_VI",
        "GREETING_TURN_ID",
        "UNDECIDED_GREETING_LOCALE",
        "greeting_lines",
        "greeting_for",
        "OPD_04_NOTE",
    }
)


class _LocalizedCopy(types.ModuleType):
    def __getattribute__(self, name: str):  # type: ignore[no-untyped-def]
        if name[:1] != "_" and name not in _NOT_SWAPPED:
            from ..locales import VI, current_locale

            if current_locale.get() == VI:
                from . import copy_vi

                if name in copy_vi.__dict__:
                    return copy_vi.__dict__[name]
        return super().__getattribute__(name)


sys.modules[__name__].__class__ = _LocalizedCopy
