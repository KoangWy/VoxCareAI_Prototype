"""Purchase requests go to VoxCom staff: the assistant never creates an order (supervisor feedback 2026-09-21/28)."""

from __future__ import annotations

import pytest
from support import BACKENDS, P, ScriptedPlanner, boundary_for, drop_runtime, make_runtime

from voxcare.session import intents


@pytest.fixture(params=BACKENDS)
async def runtime(request):
    rt = await make_runtime(request.param)
    yield rt
    await drop_runtime(rt)


def _codes(result):
    return [step["code"] for step in result.activity["steps"] if step["kind"] == "route"]


def _tools(result):
    return [step["name"] for step in result.activity["steps"] if step["kind"] == "tool"]


@pytest.mark.parametrize(
    ("text", "context", "expected"),
    [
        ("I want to buy the Samsung 55-inch TV", False, True),
        ("Can I order an LG TV?", False, True),
        ("I'd like to place an order", False, True),
        ("I'll take it", True, True),
        ("ok, buy that one", True, True),
        ("add the Samsung to my cart", False, True),
        ("I want to buy a TV, what do you have under 15 million?", False, False),  # pre-purchase advice
        ("What did I buy before?", False, False),
        ("I want to order another ORD-1001", False, False),
        ("Where is my order?", False, False),
        ("I want to buy it", False, False),  # nothing discussed yet to point at
    ],
)
def test_purchase_intent(text, context, expected):
    assert intents.purchase_request(text, products_in_context=context) is expected


async def test_named_product_is_looked_up_and_recorded_for_staff(runtime):
    boundary = boundary_for(runtime, ScriptedPlanner())
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(
        session.session_id, "I want to buy the Samsung 55-inch TV with voucher VOXCOM_500K"
    )

    assert _codes(result) == ["PURCHASE_REQUEST"]
    assert _tools(result) == ["search_catalog", "apply_voucher", "escalate_to_human"]
    assert result.outcome == "HANDOFF_REQUEST_RECORDED"
    assert result.assistant_text.startswith("Orders are placed by VoxCom staff, not by this assistant.")
    assert "your request to buy the Samsung 55-inch 4K TV under reference ticket TICK-CS-" in result.assistant_text

    packets = await runtime.repository.list_agent_activity()
    assert packets  # a staff follow-up is queued
    record = await runtime.store.get_session(session.session_id)
    assert "TV-SAM-55" in record["recommendation"] and "10,990,000 VND" in record["recommendation"]
    names = [row["action_name"] for row in await runtime.repository.list_audit(session.session_id)]
    assert "EXECUTION_PENDING" not in names  # no order, no write


async def test_ill_take_it_refers_to_the_product_just_compared(runtime):
    planner = ScriptedPlanner([[P("compare_products", {"skus": ["TV-SAM-55", "TV-LG-55"]})]])
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)
    await boundary.handle_turn(session.session_id, "Compare the Samsung and the LG 55-inch TV")

    result = await boundary.handle_turn(session.session_id, "I'll take the LG")
    assert _codes(result) == ["PURCHASE_REQUEST"]
    assert _tools(result) == ["escalate_to_human"]  # the product is already known, no new search
    assert "your request to buy the LG 55-inch 4K TV" in result.assistant_text


async def test_purchase_without_a_product_still_goes_to_staff(runtime):
    boundary = boundary_for(runtime, ScriptedPlanner())
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "I'd like to place an order")
    assert result.outcome == "HANDOFF_REQUEST_RECORDED"
    assert "your request to place an order under reference ticket" in result.assistant_text


async def test_unverified_caller_is_verified_first(runtime):
    boundary = boundary_for(runtime, ScriptedPlanner())
    session = await boundary.create_session(verified=False)
    result = await boundary.handle_turn(session.session_id, "I want to buy the Samsung TV")
    assert result.outcome == "NEEDS_VERIFICATION"
    names = [row["action_name"] for row in await runtime.repository.list_audit(session.session_id)]
    assert "HANDOFF_REQUEST_RECORDED" not in names


async def test_browsing_question_is_not_a_purchase(runtime):
    boundary = boundary_for(runtime, ScriptedPlanner([[]]))
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "I want to buy a TV, what do you have under 15 million?")
    assert "PURCHASE_REQUEST" not in _codes(result)
