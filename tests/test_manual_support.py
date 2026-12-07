import pytest

from voiceops.bookings import BookingError
from voiceops.dialogue import Dialogue
from voiceops.workflow import BookingWorkflow


async def first_candidate(question, candidates):
    return candidates[0]["step_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("observation", "section"), [
    ("The display is blank", "Blank display"), ("It shows a clock", "Clock icon"),
])
async def test_display_observation_selects_its_reviewed_passage(store, observation, section):
    flow = BookingWorkflow("display-call", Dialogue(lambda event: None), store)
    question = "The display on my Aster D100 dishwasher looks unusual"
    rid = flow.dialogue.begin_response(question)
    prompt = await flow.support.reply(question, rid, first_candidate, flow.request_handoff)
    assert "blank" in prompt and "clock" in prompt
    rid = flow.dialogue.begin_response(observation)
    reply = await flow.support.reply(observation, rid, first_candidate, flow.request_handoff)
    flow.dialogue.token(rid, reply)
    source = flow.support.active_step
    passage = flow.support.library.passage(source["passage_id"])
    assert source["section"] == section and source["revision"] == "1.1"
    assert source["step_text"] in reply and source["step_text"] in passage["text"]


@pytest.mark.asyncio
async def test_appliance_mention_in_a_scheduling_question_stays_with_booking(store):
    dialogue = Dialogue(lambda event: None)
    flow = BookingWorkflow("scheduling-call", dialogue, store)
    for text in ("When can someone come for my dryer?", "Which times are open for my oven?"):
        rid = dialogue.begin_response(text)
        assert await flow.support.reply(text, rid, first_candidate, flow.request_handoff) is None
    assert flow.support.status == "idle"


@pytest.mark.asyncio
async def test_correction_replaces_procedure_and_handoff_separates_step_outcomes(store):
    events = []
    dialogue = Dialogue(events.append)
    flow = BookingWorkflow("manual-call", dialogue, store)

    async def say(text):
        rid = dialogue.begin_response(text)
        reply = await flow.support.reply(text, rid, first_candidate, flow.request_handoff)
        dialogue.token(rid, reply)
        dialogue.finish_generation(rid)
        return reply

    assert "delay" in (await say("My Aster D100 dishwasher shows E24")).lower()
    assert "rinse" in (await say("Actually my model is Aster D200")).lower()
    assert not flow.support.snapshot()["attempted"]
    await say("I tried it but it did not work")
    summary = flow.support.snapshot()
    assert len(summary["offered"]) == 2
    assert summary["attempted"] == summary["offered"][:1]
    assert summary["previous_cases"][0]["model_id"] == "Aster D100"
    await say("That worked")
    assert flow.support.snapshot()["resolved"] == summary["offered"][1:]
    assert [e["sources"][0]["model_id"] for e in events if e["event"] == "response_finished" and "sources" in e] == [
        "Aster D100", "Aster D200", "Aster D200"]


@pytest.mark.asyncio
async def test_interrupted_selection_cannot_offer_an_old_step(store):
    dialogue = Dialogue(lambda event: None)
    flow = BookingWorkflow("interrupted-call", dialogue, store)
    text = "My Aster D100 dishwasher shows E24"
    rid = dialogue.begin_response(text)

    async def interrupted(question, candidates):
        dialogue.interrupt()
        dialogue.begin_response("Actually it is the D200")
        return candidates[0]["step_id"]

    with pytest.raises(BookingError, match="interrupted"):
        await flow.support.reply(text, rid, interrupted, flow.request_handoff)
    assert flow.support.snapshot()["offered"] == []
    assert not dialogue.response.sources
