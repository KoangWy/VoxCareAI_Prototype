"""Log SES-b084bbd8 (2026-11-14): the conversation felt scripted and missed requests outside the script.

The planner below answers as the logged model did on each turn (same tool choices, same notes), so the test
checks what the application now does around it: product problems go to the repair questions, a described fault is
not asked for again, "no" after "anything else?" ends the call instead of recording a second ticket, the model's
own question is kept instead of a keyword guess, and the model sees what was actually done on earlier turns.
"""

from __future__ import annotations

import pytest
from support import BACKENDS, P, boundary_for, drop_runtime, make_runtime

from voxcare.contracts import PlannedCalls
from voxcare.domain import copy
from voxcare.middleware.tool_middleware import ToolResult
from voxcare.providers.base import chat_messages
from voxcare.session import intents
from voxcare.session.compose import check_small_talk
from voxcare.session.render import render_results


@pytest.fixture(params=BACKENDS)
async def runtime(request):
    rt = await make_runtime(request.param)
    yield rt
    await drop_runtime(rt)


def _note(text: str) -> PlannedCalls:
    calls = PlannedCalls()
    calls.note = text
    return calls


class LoggedModel:
    """The logged model's choice for each caller line; anything else gets no tool and no note."""

    def __init__(self, script):  # type: ignore[no-untyped-def]
        self.script = script
        self.seen: list[dict] = []

    async def plan_turn(self, *, user_text, history, available_tools):  # type: ignore[no-untyped-def]
        self.seen.append({"user_text": user_text, "history": list(history)})
        for key, answer in self.script.items():
            if key in user_text.lower():
                return answer
        return []


HANDOFF = P("escalate_to_human", {"trigger_reason": "CUSTOMER_REQUESTED_ESCALATION", "priority": "NORMAL"})
SCRIPT = {
    "support with my television": _note(
        "I can help with your television. Is it a problem with the TV itself, a warranty question, or an order?"
    ),
    "problems with my own tv": _note("Could you tell me the TV's brand and what's going wrong?"),
    "information on washing machine": [P("search_catalog", {"category": "WASHING_MACHINE"})],
    "no": [HANDOFF],  # the logged model recorded a second ticket on "no" and on "no thank you"
}


async def test_the_logged_conversation(runtime):
    model = LoggedModel(SCRIPT)
    boundary = boundary_for(runtime, model)
    session = await boundary.create_session(verified=True)
    sid = session.session_id

    async def say(text):  # type: ignore[no-untyped-def]
        return await boundary.handle_turn(sid, text)

    # turns 2-3: a product problem is a repair conversation, not a catalog listing
    support = await say("i need some support with my television")
    assert support.outcome == "REPAIR_QUESTION"
    assert "What is happening with your TV?" in support.assistant_text

    # turn 3: restating the problem is not a symptom; the question is asked once more
    again = await say("i mean i have some problems with my own TV")
    assert again.assistant_text.startswith("I understand, something is wrong with your TV.")

    # turn 4: the fault is understood from the answer, the brand is not a new question
    fault = await say("it is a samsung and the screen is not going on")
    assert fault.assistant_text.startswith("I'm sorry about your TV not turning on.")
    assert "record a technician request" in fault.assistant_text

    # turn 7: the accepted request says what was recorded
    accepted = await say("yes")
    assert accepted.outcome == "HANDOFF_REQUEST_RECORDED"
    assert "technician request for your TV not turning on under reference ticket TICK-CS-" in accepted.assistant_text

    # turn 8: "no" to "anything else?" ends the call; no second ticket
    tickets = len(await runtime.store.list_handoffs(sid))
    goodbye = await say("no")
    assert goodbye.assistant_text == copy.GOODBYE
    assert all(r["tool_name"] != "escalate_to_human" for r in _tools(goodbye))
    assert len(await runtime.store.list_handoffs(sid)) == tickets

    # turn 12: a described leak is not asked for again
    leak = await say(
        "record them. My old washing machine has its pipe broken and the water is leaking all over the floor"
    )
    assert leak.assistant_text.startswith("I'm sorry about the water leak from your washing machine.")
    assert "turning off the tap" in leak.assistant_text

    # the model now sees what the application did earlier (the logged model denied tickets that existed)
    history = (await runtime.store.get_session(sid))["history"]
    rendered = chat_messages("next", history)
    assert any("[application note: on this turn VoxCare recorded a staff follow-up" in m["content"] for m in rendered)

    # replay turn 13: "as I said" to the offer keeps the offer open; "yes" then records it
    confirm = await say("as i said in earlier response")
    assert (
        confirm.assistant_text
        == "Just to confirm: shall I record a technician request for the water leak from your washing machine?"
    )
    recorded = await say("yes")
    assert recorded.outcome == "HANDOFF_REQUEST_RECORDED"
    assert "technician request for the water leak from your washing machine" in recorded.assistant_text
    assert (await say("no thank you")).assistant_text == copy.GOODBYE

    # turn 13 of the original log: "as I said" after a new repair question points back to the leak
    await say("my washing machine is broken")
    pointed = await say("as i said in earlier response")
    assert pointed.assistant_text.startswith("I'm sorry about the water leak from your washing machine.")

    declined = await say("no thank you")
    assert declined.assistant_text == copy.OFFER_DECLINED  # the technician offer was declined: nothing recorded
    closing = await say("no thank you")
    assert closing.assistant_text == copy.GOODBYE


def _tools(result):  # type: ignore[no-untyped-def]
    return [
        {"tool_name": step["name"]}
        for entry in [result.activity]
        for step in entry.get("steps", [])
        if step.get("kind") == "tool"
    ]


async def test_the_model_question_is_kept_when_the_turn_names_no_lookup(runtime):
    model = LoggedModel(
        {"what can you do": _note("I can help with orders, deliveries and products. What do you need?")}
    )
    boundary = boundary_for(runtime, model)
    session = await boundary.create_session(verified=True)
    reply = await boundary.handle_turn(session.session_id, "what can you do for my tv")
    assert reply.assistant_text == "I can help with orders, deliveries and products. What do you need?"
    assert not _tools(reply)


async def test_a_model_planned_handoff_needs_the_caller_to_ask(runtime):
    model = LoggedModel({"ok": [HANDOFF], "speak to a person": [HANDOFF]})
    boundary = boundary_for(runtime, model)
    session = await boundary.create_session(verified=True)
    not_asked = await boundary.handle_turn(session.session_id, "ok cool")
    assert not _tools(not_asked)
    asked = await boundary.handle_turn(session.session_id, "can I speak to a person")
    assert asked.outcome == "HANDOFF_REQUEST_RECORDED"


def test_no_sound_after_the_symptom_question_is_understood():
    assert intents.fault_in("no sound")[0] == "NO_SOUND"
    assert intents.fault_in("the screen is not going on")[0] == "NO_POWER"
    assert intents.fault_in("as i said in earlier response") is None
    assert intents.fault_in("I'm flying to Bangkok") is None


@pytest.mark.parametrize(
    ("text", "closing"),
    [
        ("no", True),
        ("no thank you", True),
        ("No, thanks.", True),
        ("that's all", True),
        ("bye", True),
        ("no i want to cancel ORD-1002", False),
        ("no sound", False),
        ("no, the other one", False),
    ],
)
def test_closing_lines(text, closing):
    assert bool(intents.CLOSING.search(text)) is closing


def test_small_talk_may_not_promise_a_request():
    assert check_small_talk("Thanks for your patience. I'll go ahead with the technician request.") is not None
    assert check_small_talk("Thank you for confirming. Please keep the tap turned off.") is not None


def test_small_talk_may_not_comment_on_earlier_turns():
    assert check_small_talk("I need to correct my last answer: I didn't look up those clauses.") is not None
    assert check_small_talk("I haven't actually recorded the earlier requests.") is not None
    assert check_small_talk("Sorry, I shouldn't have mentioned those models.") is not None
    assert check_small_talk("Which brand is your TV, and what is going wrong?") is None


def _clause(ref: str, brand: str) -> dict:
    return {
        "clause_id": f"POL-{brand}",
        "clause_ref": ref,
        "category": "WARRANTY",
        "title": brand,
        "text": f"{brand} products carry a 24-month warranty. Second sentence with more detail.",
        "similarity_score": 0.5,
        "applicability_rules": {"brands": [brand]},
    }


def test_several_brands_answer_briefly_and_ask_which():
    result = ToolResult(
        "retrieve_policy_clauses",
        {},
        {
            "outcome": "SUCCESS",
            "corpus_id": "VOXCOM-DEMO-POLICY-V1",
            "is_fictional": True,
            "clause_version": "2.0-demo",
            "clauses": [_clause("Clause 3.2", "LG"), _clause("Clause 3.1", "Samsung")],
        },
    )
    brief = render_results([result], user_text="tell me about warranty policies")
    assert brief.text.endswith(copy.POLICY_WHICH_BRAND)
    assert "Second sentence" not in brief.text and "Clause 3.2" in brief.text and "Clause 3.1" in brief.text

    named = render_results([result], user_text="what is the warranty for my LG fridge")
    assert "Second sentence" in named.text
