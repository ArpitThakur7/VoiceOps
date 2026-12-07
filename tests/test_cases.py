import pytest

from voiceops.dialogue import Dialogue
from voiceops.timeline import TimelineRecorder, TimelineStore
from voiceops.workflow import BookingWorkflow


async def choose(question, candidates):
    return candidates[0]["step_id"]


@pytest.mark.asyncio
async def test_resume_branch_and_carry_brief_into_confirmed_visit(store):
    archive = TimelineStore(store.connect)
    archive.start("first-call")
    writer = TimelineRecorder(archive, "first-call", lambda event: None)
    first = BookingWorkflow("first-call", Dialogue(writer.send), store)
    text = "My Aster D100 dishwasher makes a noise"
    rid = first.dialogue.begin_response(text)
    question = await first.support.reply(text, rid, choose, first.request_handoff)
    assert "wash cycle" in question
    first.checkpoint("clarifying")
    await writer.close()

    archive.start("second-call")
    writer = TimelineRecorder(archive, "second-call", lambda event: None)
    second = BookingWorkflow("second-call", Dialogue(writer.send), store)
    resume = "Continue my dishwasher case"
    rid = second.dialogue.begin_response(resume)
    assert question in await second.case_command(resume, rid)
    text = "When pressing buttons"
    rid = second.dialogue.begin_response(text)
    reply = await second.support.reply(text, rid, choose, second.request_handoff)
    second.dialogue.token(rid, reply)
    assert second.support.active_step["section"] == "Quiet mode"
    assert not second.support.attempted
    rid = second.dialogue.begin_response("I tried it")
    await second.support.reply("I tried it", rid, choose, second.request_handoff)
    assert second.support.attempted == second.support.offered
    await second.execute("check_availability", {"appliance":"dishwasher"}, rid)
    await second.execute("prepare_booking", {"slot_number":1}, rid)
    assert second.cases.read(second.case_id)["visits"] == []
    rid = second.dialogue.begin_response("Confirm booking")
    await second.begin_turn("Confirm booking", rid)
    await writer.close()
    case = second.cases.read(first.case_id)
    assert case["visits"][0]["brief"]["attempted"][0]["section"] == "Quiet mode"
    assert {e["session_id"] for e in case["events"]} == {"first-call","second-call"}
