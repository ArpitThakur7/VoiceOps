import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
import psycopg
from fastapi.testclient import TestClient
from pipecat.processors.aggregators.llm_context import LLMContext

from voiceops.bookings import BookingError
from voiceops.booking_agent import BookingLLM
from voiceops.dialogue import Dialogue
from voiceops.response_guards import _response_scope
from voiceops.workflow import BookingWorkflow


@pytest.fixture
def workflow(store):
    dialogue = Dialogue(lambda value: None)
    dialogue.begin_response("My dishwasher needs a visit.")
    dialogue.finish_generation(dialogue.response.id)
    return BookingWorkflow(uuid4().hex, dialogue, store)


async def draft(workflow):
    rid = workflow.dialogue.response.id
    await workflow.execute("check_availability", {"appliance": "dishwasher", "area": "central"}, rid)
    await workflow.execute("prepare_booking", {"slot_number": 1}, rid)
    return dict(workflow.pending)


@pytest.mark.asyncio
async def test_model_cannot_invoke_confirmation_and_arbitrary_slots_are_rejected(workflow):
    with pytest.raises(BookingError, match="unavailable"):
        await workflow.execute("confirm_booking", {}, 1)
    with pytest.raises(BookingError, match="Check availability"):
        await workflow.execute("prepare_booking", {"slot_number": 1}, 1)
    with pytest.raises(BookingError, match="supported appliance"):
        await workflow.execute("prepare_booking", {"slot_number": "1"}, 1)
    assert workflow.store.recent() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("utterance", ["yes", "don't confirm booking", "If I say confirm booking", "Confirm booking but change it to an oven"])
async def test_ambiguous_negated_or_changed_confirmation_never_writes(workflow, utterance):
    await draft(workflow)
    workflow.dialogue.user_started()
    workflow.dialogue.user_stopped()
    rid = workflow.dialogue.begin_response(utterance)
    await workflow.begin_turn(utterance, rid)
    assert workflow.pending is None
    assert workflow.store.recent() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["That time looks fine. Let me ask my flatmate first.",
                                  "Hold off while I check my calendar.", "Maybe", "Confirm only if it is free"])
async def test_deferred_consent_bypasses_tool_selection(workflow, text):
    proposal = await draft(workflow)
    rid = workflow.dialogue.begin_response(text)
    assert await workflow.begin_turn(text, rid)
    assert workflow.pending is None
    with pytest.raises(BookingError):
        await workflow.confirm_from_screen(proposal["proposal_id"], proposal["revision"])
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_exact_spoken_confirmation_and_screen_retry_are_idempotent(workflow):
    pending = await draft(workflow)
    workflow.dialogue.user_started()
    workflow.dialogue.user_stopped()
    rid = workflow.dialogue.begin_response("Confirm booking.")
    answer = await workflow.begin_turn("Confirm booking.", rid)
    assert "is confirmed" in answer
    retry = await workflow.confirm_from_screen(pending["proposal_id"], pending["revision"])
    assert retry == workflow.receipt
    assert len(workflow.store.recent()) == 1


@pytest.mark.asyncio
async def test_speech_blocks_old_screen_confirmation_before_transcription(workflow):
    pending = await draft(workflow)
    workflow.dialogue.user_started()
    workflow.dialogue.user_stopped()  # Transcript has not yet arrived.
    with pytest.raises(BookingError, match="conversation changed"):
        await workflow.confirm_from_screen(pending["proposal_id"], pending["revision"])
    rid = workflow.dialogue.begin_response("I meant my oven.")
    await workflow.begin_turn("I meant my oven.", rid)
    assert workflow.slots == []
    assert workflow.pending is None
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_cancelled_confirmation_finishes_accepted_transaction(workflow, monkeypatch):
    pending = await draft(workflow)
    original = workflow.store.execute_operation
    entered, release = asyncio.Event(), asyncio.Event()
    from voiceops import workflow as module
    original_call = module.database_call
    async def delayed(function, *args):
        if function == original:
            entered.set()
            await release.wait()
        return await original_call(function, *args)
    monkeypatch.setattr(module, "database_call", delayed)
    task = asyncio.create_task(workflow.confirm_from_screen(pending["proposal_id"], pending["revision"]))
    await entered.wait()
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert workflow.receipt is not None
    assert len(workflow.store.recent()) == 1


@pytest.mark.asyncio
async def test_interrupted_lookup_cannot_publish_late_results(workflow, monkeypatch):
    from voiceops import workflow as module
    original_call = module.database_call
    entered, release = asyncio.Event(), asyncio.Event()
    async def delayed(function, *args):
        if function == workflow.store.available:
            entered.set()
            await release.wait()
        return await original_call(function, *args)
    monkeypatch.setattr(module, "database_call", delayed)
    task = asyncio.create_task(workflow.execute("check_availability", {"appliance": "dishwasher"}, 1))
    await entered.wait()
    workflow.dialogue.user_started()
    workflow.dialogue.begin_response("I meant an oven")
    release.set()
    with pytest.raises(BookingError, match="interrupted"):
        await task
    assert workflow.slots == []


@pytest.mark.asyncio
async def test_agent_replaces_unverified_confirmation_claim(workflow, monkeypatch):
    workflow.dialogue.latest_user_text = "Hello"
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    async def completion(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Your visit is confirmed!", tool_calls=[]))])
    captured = []
    async def capture(frame, *args):
        captured.append(frame.text)
    monkeypatch.setattr(service._client.chat.completions, "create", completion)
    monkeypatch.setattr(service, "push_frame", capture)
    token = _response_scope.set(1)
    try:
        await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": "Book it"}]))
    finally:
        _response_scope.reset(token)
        await service._client.close()
    assert captured[0].startswith("No booking has been saved")
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_slot_selection_requires_actual_tool_execution(workflow, monkeypatch):
    await draft(workflow)
    workflow.pending = None
    workflow.dialogue.latest_user_text = "Prepare the first slot."
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    async def completion(**kwargs):
        assert kwargs["tool_choice"]["function"]["name"] == "prepare_booking"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Review your proposal.", tool_calls=[]))])
    captured = []
    async def capture(frame, *args):
        captured.append(frame.text)
    monkeypatch.setattr(service._client.chat.completions, "create", completion)
    monkeypatch.setattr(service, "push_frame", capture)
    token = _response_scope.set(1)
    try:
        await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": "Prepare the first slot."}]))
    finally:
        _response_scope.reset(token)
        await service._client.close()
    assert "not completed" in captured[0]
    assert workflow.pending is None
    assert workflow.store.recent() == []


def test_api_requires_current_session_and_rejects_invalid_confirmation(store, monkeypatch):
    from voiceops import server
    dialogue = Dialogue(lambda value: None)
    dialogue.begin_response("dishwasher")
    workflow = BookingWorkflow("capability", dialogue, store)
    monkeypatch.setattr(server.manager, "session_id", "capability")
    monkeypatch.setattr(server.manager, "workflow", workflow)
    with TestClient(server.app) as client:
        body = {"proposal_id": str(uuid4()), "revision": 1}
        assert client.post("/api/sessions/wrong/confirm", json=body).status_code == 404
        assert client.post("/api/sessions/capability/confirm", json=body).status_code == 409
        assert client.post("/api/sessions/capability/confirm", json=body, headers={"origin": "https://example.com"}).status_code == 403
        assert client.post("/api/sessions/capability/tools", json={"name": "confirm_booking", "arguments": {}}).status_code == 422
        assert client.post("/api/sessions/capability/confirm", json={**body, "revision": "1"}).status_code == 422
    assert store.recent() == []


def test_screen_api_proposal_confirmation_and_duplicate_receipt(store, monkeypatch):
    from voiceops import server
    dialogue = Dialogue(lambda value: None)
    dialogue.begin_response()
    dialogue.finish_generation(1)
    workflow = BookingWorkflow("screen", dialogue, store)
    monkeypatch.setattr(server.manager, "session_id", "screen")
    monkeypatch.setattr(server.manager, "workflow", workflow)
    monkeypatch.setattr(server, "BookingStore", lambda: store)
    with TestClient(server.app) as client:
        path = "/api/sessions/screen"
        lookup = client.post(path + "/tools", json={"name": "check_availability", "arguments": {"appliance": "dishwasher", "area": "north"}})
        assert lookup.status_code == 200 and len(lookup.json()["slots"]) == 4
        review = client.post(path + "/tools", json={"name": "prepare_booking", "arguments": {"slot_number": 2}})
        assert review.status_code == 200
        pending = review.json()["proposal"]
        assert client.get("/api/bookings").json()["bookings"] == []
        body = {"proposal_id": pending["proposal_id"], "revision": pending["revision"]}
        first = client.post(path + "/confirm", json=body)
        second = client.post(path + "/confirm", json=body)
        assert first.status_code == second.status_code == 200
        assert first.json()["receipt"] == second.json()["receipt"]
        assert len(client.get("/api/bookings").json()["bookings"]) == 1


@pytest.mark.asyncio
async def test_database_failure_never_emits_a_success_receipt(workflow, monkeypatch):
    pending = await draft(workflow)
    def unavailable(*args):
        raise psycopg.OperationalError("connection lost")
    monkeypatch.setattr(workflow.store, "execute_operation", unavailable)
    assert await workflow.confirm_from_screen(pending["proposal_id"], pending["revision"]) is None
    assert workflow.operation["status"] == "pending"
    assert workflow.receipt is None
    assert workflow.store.recent() == []
