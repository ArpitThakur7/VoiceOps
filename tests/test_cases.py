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
    third = BookingWorkflow("third-call", Dialogue(lambda event: None), store)
    rid = third.dialogue.begin_response(resume)
    recap = await third.case_command(resume, rid)
    assert "Your visit is confirmed for" in recap and "India time" in recap


@pytest.mark.asyncio
@pytest.mark.parametrize("reported", [True, False])
async def test_persistent_code_advances_only_after_reported_attempt(store, reported):
    archive = TimelineStore(store.connect)
    archive.start("monday")
    writer = TimelineRecorder(archive, "monday", lambda event: None)
    monday = BookingWorkflow("monday", Dialogue(writer.send), store)
    text = "My Aster D100 dishwasher shows E24"
    rid = monday.dialogue.begin_response(text)
    monday.dialogue.token(rid, await monday.support.reply(text, rid, choose, monday.request_handoff))
    if reported:
        rid = monday.dialogue.begin_response("I tried it")
        await monday.support.reply("I tried it", rid, choose, monday.request_handoff)
        monday.checkpoint("attempt reported")
    await writer.close()

    archive.start("tuesday")
    writer = TimelineRecorder(archive, "tuesday", lambda event: None)
    tuesday = BookingWorkflow("tuesday", Dialogue(writer.send), store)
    text = "Continue my dishwasher case. The code is still there."
    rid = tuesday.dialogue.begin_response(text)
    reply = await tuesday.case_command(text, rid)
    tuesday.dialogue.token(rid, reply)
    await writer.close()
    case = tuesday.cases.read(monday.case_id)
    if reported:
        assert "Press Delay until" in reply
        assert case["facts"]["offered"][1] == tuesday.dialogue.response.sources[0]
        assert case["facts"]["attempted"] == case["facts"]["offered"][:1]
    else:
        assert "Did you try" in reply
        assert len(case["facts"]["offered"]) == 1 and not case["facts"]["attempted"]
    assert {e["session_id"] for e in case["events"]} == {"monday", "tuesday"}


@pytest.mark.asyncio
async def test_resume_keeps_symptom_report_while_caller_selects_a_case(store):
    archive = TimelineStore(store.connect)
    for model in ("D100", "D200"):
        archive.start(model)
        writer = TimelineRecorder(archive, model, lambda event: None)
        flow = BookingWorkflow(model, Dialogue(writer.send), store)
        text = f"My Aster {model} dishwasher shows E24"
        rid = flow.dialogue.begin_response(text)
        flow.dialogue.token(rid, await flow.support.reply(text, rid, choose, flow.request_handoff))
        await writer.close()
    caller = BookingWorkflow("return", Dialogue(lambda event: None), store)
    text = "Continue my dishwasher case. No change."
    rid = caller.dialogue.begin_response(text)
    options = await caller.case_command(text, rid)
    assert "D100" in options and "D200" in options and caller.case_id is None
    rid = caller.dialogue.begin_response("two")
    reply = await caller.case_command("two", rid)
    assert "Did you try" in reply and not caller.support.attempted
    rid = caller.dialogue.begin_response("Still there")
    reply = await caller.support.reply("Still there", rid, choose, caller.request_handoff)
    assert "Did you try" in reply and not caller.support.attempted
