"""Findings of the live run of every manual scenario on 2026-11-15 (report VoxCare_test_2026-11-15.md)."""

from __future__ import annotations

import json

import pytest
from support import BACKENDS, P, ScriptedPlanner, boundary_for, drop_runtime, make_runtime

from voxcare.contracts import PlannedCalls
from voxcare.domain import copy
from voxcare.session.compose import check_composed, check_small_talk
from voxcare.session.render import _policy_voice, inquiry_topic
from voxcare.session.speech import relevant_sentence


@pytest.fixture(params=BACKENDS)
async def runtime(request):
    rt = await make_runtime(request.param)
    yield rt
    await drop_runtime(rt)


def _tools(result):  # type: ignore[no-untyped-def]
    return [step["name"] for step in result.activity["steps"] if step["kind"] == "tool"]


async def test_i2_the_product_chosen_after_a_comparison_is_named(runtime):
    compare = [
        P("search_catalog", {"category": "TV_AV", "keyword": "55 inch"}),
        P("compare_products", {"skus": ["TV-SAM-55", "TV-LG-55"]}),
    ]
    boundary = boundary_for(runtime, ScriptedPlanner([compare]))
    session = await boundary.create_session(verified=True)
    await boundary.handle_turn(session.session_id, "Compare the Samsung and the LG 55-inch TV")
    chosen = await boundary.handle_turn(session.session_id, "I'll take the LG")
    assert "your request to buy the LG 55-inch 4K TV" in chosen.assistant_text


async def test_d3_a_named_voucher_is_answered_by_the_voucher_check_alone(runtime):
    plans = [
        P("retrieve_policy_clauses", {"query": "voucher still valid", "category": "ORDERS"}),
        P("apply_voucher", {"voucher_code": "VOXCOM_TET_500K", "order_value_vnd": 11490000, "category": "TV_AV"}),
    ]
    boundary = boundary_for(runtime, ScriptedPlanner([plans]))
    session = await boundary.create_session(verified=True)
    reply = await boundary.handle_turn(session.session_id, "Does VOXCOM_TET_500K still work on the Samsung TV?")
    assert _tools(reply) == ["apply_voucher"]
    assert reply.assistant_text.startswith("That voucher code is no longer valid")


async def test_k3_an_accepted_offer_after_an_unknown_fault_is_a_technician_request(runtime):
    boundary = boundary_for(runtime, ScriptedPlanner())
    session = await boundary.create_session(verified=True)
    sid = session.session_id
    for line in ("my TV is not working", "jsdlf", "no"):
        await boundary.handle_turn(sid, line)
    accepted = await boundary.handle_turn(sid, "yes")
    assert accepted.assistant_text.startswith("I have recorded a technician request for your TV under reference ticket")


async def test_o8_information_on_a_product_category_searches_the_catalog(runtime):
    note = PlannedCalls()
    note.note = "Happy to help. Are you looking to browse washing machines or compare models?"
    boundary = boundary_for(runtime, ScriptedPlanner([note]))
    session = await boundary.create_session(verified=True)
    reply = await boundary.handle_turn(session.session_id, "i need some information on washing machine")
    assert _tools(reply) == ["search_catalog"]


def test_b1_the_best_clause_of_every_search_must_be_named():
    facts = json.dumps(
        [
            {
                "tool": "retrieve_policy_clauses",
                "result": {"clauses": [{"clause_ref": "Clause 3.1"}, {"clause_ref": "Clause 3.4"}]},
            },
            {
                "tool": "retrieve_policy_clauses",
                "result": {"clauses": [{"clause_ref": "Clause 4.1"}, {"clause_ref": "Clause 4.3"}]},
            },
        ]
    )
    draft = "Clause 3.1: ... Clause 3.4: ... Clause 4.1: ... Clause 4.3: ... technician certifies the defect"
    reply = "Under Clause 3.1 the compressor is covered; a technician must certify the defect."
    assert check_composed(reply, draft=draft, facts=facts, user_text="") == "drops Clause 4.1"
    both = "Clause 3.1 covers the compressor, and under Clause 4.1 a technician must certify the defect."
    assert check_composed(both, draft=draft, facts=facts, user_text="") is None  # 3.4 and 4.3 stay on screen


def test_a1_a_month_name_of_an_iso_date_is_not_invented():
    facts = json.dumps([{"tool": "track_shipment_status", "result": {"eta": "2026-10-15"}}])
    draft = "Order ORD-1002 is in transit with GHN. Estimated delivery date: 2026-10-15."
    reply = "Your order ORD-1002 is on its way with GHN and should arrive on Thursday, October 15."
    assert check_composed(reply, draft=draft, facts=facts, user_text="where is it") is None
    assert check_composed(reply.replace("October", "November"), draft=draft, facts=facts, user_text="") is not None


def test_a5_the_delivery_address_is_not_read_out():
    facts = json.dumps(
        [{"tool": "lookup_order_details", "result": {"order": {"delivery_address": "123 Nguyen Trai, Ward 2"}}}]
    )
    reply = "Thank you, you're verified. Order ORD-1001 is going to 123 Nguyen Trai, Ward 2."
    assert check_composed(reply, draft="Order ORD-1001", facts=facts, user_text="") == "reads out the delivery address"


def test_o8_a_search_promised_right_now_is_not_spoken():
    assert check_small_talk("I can search our washing machine range for you right now.") is not None


def test_b6_the_admission_line_reads_as_a_sentence():
    assert inquiry_topic("is installation free for my washing machine") == (
        "whether installation is free for your washing machine"
    )
    assert inquiry_topic("Do you accept trade-ins for 10-year-old microwave ovens with cash back?") == (
        "trade-ins for 10-year-old microwave ovens with cash back"
    )


def test_k1_a_clause_sentence_after_a_comma_is_not_capitalised():
    clause = {
        "category": "WARRANTY",
        "clause_ref": "Clause 3.3",
        "text": "The standard warranty period depends on origin. More text.",
    }
    assert "Clause 3.3, the standard warranty period" in _policy_voice([clause])


def test_l5_the_sentence_that_answers_is_spoken():
    clause = (
        "Orders are placed on the VoxCom web storefront or by VoxCom sales staff. The assistant does not take payment. "
        "Payment methods include cash on delivery, VNPAY QR, domestic ATM cards and international cards."
    )
    assert relevant_sentence(clause, "Which payment methods do you accept?").startswith("Payment methods include")
    assert relevant_sentence(clause, "").startswith("Orders are placed")


def test_g2_the_clarification_limit_offers_choices():
    assert copy.CLARIFY_LIMIT.endswith("Which would you like?")


def test_rerun_b1_a_named_brand_drops_other_brands_clauses():
    from voxcare.middleware.tool_middleware import ToolResult
    from voxcare.session.render import render_results

    def clause(ref, brands, text):  # type: ignore[no-untyped-def]
        return {
            "clause_id": ref,
            "clause_ref": ref,
            "category": "WARRANTY",
            "title": ref,
            "text": text,
            "similarity_score": 0.5,
            "applicability_rules": {"brands": brands},
        }

    envelope = {
        "outcome": "SUCCESS",
        "corpus_id": "VOXCOM-DEMO-POLICY-V1",
        "is_fictional": True,
        "clause_version": "2.0-demo",
        "clauses": [
            clause("Clause 3.3", ["Panasonic"], "Panasonic appliances depend on origin."),
            clause("Clause 3.1", ["Samsung"], "Samsung consumer electronics carry 24 months."),
            clause("Clause 4.1", "ALL", "Replacement within 30 days if a technician certifies the defect."),
        ],
    }
    rendered = render_results(
        [ToolResult("retrieve_policy_clauses", {}, envelope)],
        user_text="What is the warranty for a Samsung refrigerator compressor and can I return it?",
    )
    assert "3.3" not in rendered.text and "3.1" in rendered.text and "4.1" in rendered.text


def test_rerun_day_first_dates_and_list_counts_are_not_invented():
    facts = json.dumps([{"tool": "compare_products", "result": {"products": [{"sku": "A"}, {"sku": "B"}]}}])
    draft = "Products purchased between 01/11/2022 and 31/03/2026 carry 20 years, see Clause 3.1."
    reply = "Clause 3.1: bought from November 1, 2022 to March 31, 2026, the two models carry 20 years."
    assert check_composed(reply, draft=draft, facts=facts, user_text="") is None


async def test_rerun_b1_a_warranty_and_return_question_searches_both_topics(runtime):
    combined = P("retrieve_policy_clauses", {"query": "compressor warranty and return for defect", "category": "ALL"})
    boundary = boundary_for(runtime, ScriptedPlanner([[combined]]))
    session = await boundary.create_session(verified=True)
    reply = await boundary.handle_turn(
        session.session_id,
        "What is the warranty period for a Samsung refrigerator compressor and can I return it if it is defective?",
    )
    reads = [step for step in reply.activity["steps"] if step["kind"] == "tool"]
    assert [step["arguments"]["category"] for step in reads] == ["WARRANTY", "RETURNS"]
