"""Natural wording (VOXCARE_REPLY_STYLE=natural): the model may word answered reads and its own small talk, and the
output guard decides whether that wording may be spoken. Fixed lines keep their wording."""

from __future__ import annotations

import dataclasses

import pytest
from support import BACKENDS, P, ScriptedPlanner, boundary_for, drop_runtime, make_runtime

from voxcare.contracts import PlannedCalls
from voxcare.session.compose import check_composed, check_small_talk


@pytest.fixture(params=BACKENDS)
async def runtime(request):
    rt = await make_runtime(request.param)
    yield rt
    await drop_runtime(rt)


class WordingPlanner(ScriptedPlanner):
    """Plans like ScriptedPlanner; words every answer with the next scripted wording (or raises it)."""

    def __init__(self, turns, wordings=()):  # type: ignore[no-untyped-def]
        super().__init__(turns)
        self.wordings = list(wordings)
        self.compose_calls: list[dict] = []

    async def compose_reply(self, *, system, messages):  # type: ignore[no-untyped-def]
        self.compose_calls.append({"system": system, "messages": messages})
        wording = self.wordings.pop(0)
        if isinstance(wording, Exception):
            raise wording
        return wording


def _wording(result):
    return [step["text"] for step in result.activity["steps"] if step["kind"] == "wording"]


def _note(text: str) -> PlannedCalls:
    calls = PlannedCalls()
    calls.note = text
    return calls


WARRANTY = P("retrieve_policy_clauses", {"query": "What are the warranty policies?", "category": "WARRANTY"})


async def test_a_policy_answer_is_worded_by_the_model_when_every_fact_checks_out(runtime):
    worded = (
        "Each brand has its own warranty; for example, Clause 3.2 gives LG products 24 months of parts and labor. "
        "Which brand is your appliance?"
    )
    planner = WordingPlanner([[WARRANTY]], [worded])
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "i want to know about warranty policies")

    assert result.assistant_text == worded
    assert result.spoken_text and "Which brand" in result.spoken_text
    assert _wording(result)[0].startswith("Reply worded by the conversation model from the tool results")
    sent = planner.compose_calls[0]["messages"][-1]["content"]
    assert "TOOL RESULTS (JSON)" in sent and "DRAFT: According to VoxCom Warranty Policy Clause" in sent


async def test_an_invented_number_keeps_the_template_line(runtime):
    planner = WordingPlanner([[WARRANTY]], ["Clause 3.2 gives every LG product a 48-month warranty."])
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "i want to know about warranty policies")

    assert result.assistant_text.startswith("According to VoxCom Warranty Policy Clause")
    assert _wording(result) == [
        "Model wording not used (number 48 is not in the results); the template line was spoken"
    ]


async def test_a_wording_failure_keeps_the_template_line(runtime):
    planner = WordingPlanner([[WARRANTY]], [TimeoutError()])
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "i want to know about warranty policies")
    assert result.assistant_text.startswith("According to VoxCom Warranty Policy Clause")
    assert "unavailable (TimeoutError)" in _wording(result)[0]


async def test_fixed_lines_are_never_reworded(runtime):
    planner = WordingPlanner([[P("lookup_order_details", {"order_code": "ORD-2002"})]], ["anything"])
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "Please check order ORD-2002")
    assert result.assistant_text.startswith("For data privacy and security")
    assert planner.compose_calls == []


async def test_template_style_never_asks_for_wording(runtime):
    runtime.dialogue.flags = dataclasses.replace(runtime.dialogue.flags, reply_style="template")
    planner = WordingPlanner([[WARRANTY]], ["Clause 3.1, 24 months."])
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)
    result = await boundary.handle_turn(session.session_id, "i want to know about warranty policies")
    assert result.assistant_text.startswith("According to VoxCom Warranty Policy Clause")
    assert planner.compose_calls == []


async def test_small_talk_uses_the_models_own_reply_when_it_carries_no_facts(runtime):
    planner = WordingPlanner(
        [
            _note("Sorry, I didn't catch that. Is this about your washing machine, or something else?"),
            _note("Your order arrives tomorrow."),
        ]
    )
    boundary = boundary_for(runtime, planner)
    session = await boundary.create_session(verified=True)

    first = await boundary.handle_turn(session.session_id, "ákdjl")
    assert first.assistant_text == "Sorry, I didn't catch that. Is this about your washing machine, or something else?"
    assert first.outcome == "CLARIFICATION"
    assert not [s for s in first.activity["steps"] if s["kind"] == "note"]  # spoken, so not listed as unspoken

    second = await boundary.handle_turn(session.session_id, "hmm ok")
    assert second.assistant_text.startswith("I can help with order status")  # a date word: generic line instead
    assert "contains a date or time word" in _wording(second)[0]


async def test_unreadable_symptom_is_asked_again_and_dont_know_offers_a_technician(runtime):
    boundary = boundary_for(runtime, ScriptedPlanner())
    session = await boundary.create_session(verified=True)
    sid = session.session_id

    await boundary.handle_turn(sid, "my TV is not working")
    again = await boundary.handle_turn(sid, "jsdlf")
    assert again.assistant_text == "Sorry, I didn't quite catch that. In a few words, what is your TV doing?"
    offer = await boundary.handle_turn(sid, "no")
    assert offer.assistant_text.startswith("That's okay. I can record a request for a technician")
    accepted = await boundary.handle_turn(sid, "yes")
    assert accepted.outcome == "HANDOFF_REQUEST_RECORDED"


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("Clause 4.1 lets you swap it if a technician certifies the defect.", None),
        ("I've cancelled that for you. Clause 4.1 applies once a technician certifies it.", "claims an action"),
        ("Clause 4.1 applies once a technician certifies it, and it arrives tomorrow.", "time word"),
        ("You can return it within 30 days.", "drops the clause reference"),
        ("Clause 4.1 gives you a swap within 30 days.", "drops the technician condition"),
        ("Clause 4.1 needs a technician, see ORD-9999.", "code ORD-9999"),
    ],
)
def test_output_guard(reply, reason):
    draft = (
        "Under Return Policy Clause 4.1: replacement within 30 calendar days if a VoxCom or authorized brand "
        "technician certifies the defect."
    )
    found = check_composed(reply, draft=draft, facts="[]", user_text="can I return it")
    assert (found is None) if reason is None else (found is not None and reason in found)


def test_small_talk_guard():
    assert check_small_talk("Hi! What can I help you with today?") is None
    assert check_small_talk("Let me check that for you.") is not None
    assert check_small_talk("Your refund of 500,000 VND is on its way.") is not None
