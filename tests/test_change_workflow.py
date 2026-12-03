import asyncio
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from voiceops.bookings import BookingError
from voiceops.dialogue import Dialogue
from voiceops.recovery import RecoveryWorker
from voiceops.workflow import BookingWorkflow


def saved_visit(store):
    draft = store.propose("original", 1, store.available("oven", "central")[0]["slot_id"], "central")
    return store.confirm("original", draft["proposal_id"], 1)


def session(store):
    dialogue = Dialogue(lambda event: None)
    dialogue.begin_response()
    dialogue.finish_generation(1)
    return BookingWorkflow("changes", dialogue, store)


@pytest.mark.asyncio
async def test_cancellation_requires_matching_standalone_voice_consent(store):
    receipt = saved_visit(store)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "cancel")
    rid = workflow.dialogue.begin_response("Confirm booking.")
    assert "does not match" in await workflow.begin_turn("Confirm booking.", rid)
    assert store.booking(receipt["booking_id"])["status"] == "active"
    workflow.dialogue.finish_generation(rid)
    await workflow.select_from_screen(receipt["booking_id"], 1, "cancel")
    rid = workflow.dialogue.begin_response("Confirm cancellation.")
    assert "has been cancelled" in await workflow.begin_turn("Confirm cancellation.", rid)
    assert store.booking(receipt["booking_id"])["status"] == "cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("phrase", ["Confirm cancellation 2.", "Confirm cancellation नहीं।"])
async def test_qualified_confirmation_cannot_authorize_cancellation(store, phrase):
    receipt = saved_visit(store)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "cancel")
    proposal_id = workflow.pending["proposal_id"]
    rid = workflow.dialogue.begin_response(phrase)
    await workflow.begin_turn(phrase, rid)
    assert store.operation(proposal_id) is None
    assert workflow.pending is None
    assert store.booking(receipt["booking_id"]) == receipt


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["screen", "voice"])
async def test_unknown_acceptance_resolves_to_not_recorded_when_database_returns(store, monkeypatch, source):
    receipt = saved_visit(store)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "cancel")
    draft = dict(workflow.pending)
    def unavailable(*args):
        raise psycopg.OperationalError("database unreachable before acceptance")
    with monkeypatch.context() as outage:
        outage.setattr(store, "accept", unavailable)
        outage.setattr(store, "operation", unavailable)
        with pytest.raises(BookingError, match="could not verify"):
            if source == "voice":
                phrase = "Confirm cancellation."
                rid = workflow.dialogue.begin_response(phrase)
                await workflow.begin_turn(phrase, rid)
            else:
                await workflow.confirm_from_screen(draft["proposal_id"], draft["revision"])
        assert workflow.operation["status"] == "unknown"
    snapshot = await workflow.reconcile()
    assert snapshot["operation"]["status"] == "not_recorded"
    assert store.operation(draft["proposal_id"]) is None
    assert store.booking(receipt["booking_id"]) == receipt
    if source == "screen":
        assert snapshot["proposal"]["proposal_id"] == draft["proposal_id"]
        result = await workflow.confirm_from_screen(draft["proposal_id"], draft["revision"])
        assert result["status"] == "cancelled"
    else:
        assert snapshot["proposal"] is None  # The voice turn advanced beyond the original proposal.


@pytest.mark.asyncio
async def test_review_and_refresh_keep_the_reschedule_target_and_area(store):
    slot = store.available("oven", "north")[0]
    original = store.propose("original", 1, slot["slot_id"], "north")
    receipt = store.confirm("original", original["proposal_id"], 1)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "reschedule")
    response = workflow.dialogue.response.id
    await workflow.execute("lookup_service", {"appliance": "oven"}, response)
    assert workflow.slots and workflow.selected_booking == receipt
    await workflow.execute("check_availability", {"appliance": "oven"}, response)
    with pytest.raises(BookingError, match="separate booking"):
        await workflow.execute("check_availability", {"appliance": "dryer", "area": "central"}, response)
    await workflow.execute("prepare_booking", {"slot_number": 1}, response)
    assert workflow.pending["kind"] == "reschedule"
    assert workflow.pending["area"] == "north"
    assert workflow.pending["booking_id"] == receipt["booking_id"]
    assert len(store.recent()) == 1 and store.booking(receipt["booking_id"]) == receipt


@pytest.mark.asyncio
async def test_known_acceptance_remains_pending_if_execution_and_status_read_disconnect(store, monkeypatch):
    receipt = saved_visit(store)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "cancel")
    draft = dict(workflow.pending)
    def unavailable(*args):
        raise psycopg.OperationalError("connection lost after acceptance")
    with monkeypatch.context() as outage:
        outage.setattr(store, "execute_operation", unavailable)
        outage.setattr(store, "operation", unavailable)
        assert await workflow.confirm_from_screen(draft["proposal_id"], draft["revision"]) is None
        assert workflow.operation["status"] == "pending"
    store.recover_pending()
    snapshot = await workflow.reconcile()
    assert snapshot["operation"]["status"] == "succeeded"
    assert snapshot["receipt"]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_lost_acknowledgment_is_reconciled_from_committed_operation(store, monkeypatch):
    receipt = saved_visit(store)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "cancel")
    draft = dict(workflow.pending)
    original = store.execute_operation
    def lose_ack(operation_id):
        original(operation_id)
        raise psycopg.OperationalError("response lost after commit")
    monkeypatch.setattr(store, "execute_operation", lose_ack)
    result = await workflow.confirm_from_screen(draft["proposal_id"], draft["revision"])
    assert result["status"] == "cancelled"
    assert workflow.operation["status"] == "succeeded"
    assert store.booking(receipt["booking_id"])["booking_revision"] == 2


@pytest.mark.asyncio
async def test_accepted_operation_recovers_after_workflow_closes(store, monkeypatch):
    receipt = saved_visit(store)
    workflow = session(store)
    await workflow.select_from_screen(receipt["booking_id"], 1, "reschedule")
    await workflow.execute("prepare_booking", {"slot_number": 1}, 1)
    draft = dict(workflow.pending)
    original = store.execute_operation
    def unavailable(_):
        raise psycopg.OperationalError("database disconnected")
    monkeypatch.setattr(store, "execute_operation", unavailable)
    assert await workflow.confirm_from_screen(draft["proposal_id"], draft["revision"]) is None
    assert workflow.operation["status"] == "pending"
    await workflow.close()
    monkeypatch.setattr(store, "execute_operation", original)
    store.recover_pending()
    result = store.booking(receipt["booking_id"])
    assert result["slot_id"] == draft["slot_id"] and result["booking_revision"] == 2


@pytest.mark.asyncio
async def test_background_worker_recovers_existing_acceptance_only(store):
    draft = store.propose("session", 1, store.available("dryer", "north")[0]["slot_id"], "north")
    store.accept("session", draft["proposal_id"], 1)
    worker = RecoveryWorker(store, interval=0.05)
    task = asyncio.create_task(worker.run())
    try:
        async with asyncio.timeout(5):
            while (await asyncio.to_thread(store.operation, draft["proposal_id"]))["status"] == "pending":
                await asyncio.sleep(0.05)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(store.recent()) == 1


def test_api_reviews_reschedule_cancel_and_status_without_new_consent(store, monkeypatch):
    from voiceops import server
    receipt = saved_visit(store)
    workflow = session(store)
    monkeypatch.setattr(server.manager, "session_id", "changes")
    monkeypatch.setattr(server.manager, "workflow", workflow)
    monkeypatch.setattr(server, "BookingStore", lambda: store)
    with TestClient(server.app) as client:
        base = "/api/sessions/changes"
        selected = client.post(base + "/changes", json={"booking_id": receipt["booking_id"], "booking_revision": 1, "intent": "reschedule"})
        assert selected.status_code == 200 and selected.json()["mode"] == "reschedule"
        draft = client.post(base + "/tools", json={"name": "prepare_booking", "arguments": {"slot_number": 1}}).json()["proposal"]
        assert draft["kind"] == "reschedule"
        assert client.post(f"/api/operations/{draft['proposal_id']}/retry").status_code == 404
        assert store.booking(receipt["booking_id"]) == receipt
        response = client.post(base + "/confirm", json={"proposal_id": draft["proposal_id"], "revision": draft["revision"]})
        assert response.status_code == 200 and response.json()["receipt"]["booking_revision"] == 2
        assert client.post(f"/api/operations/{draft['proposal_id']}/retry").json()["operation"]["status"] == "succeeded"
        assert client.get(f"/api/operations/{draft['proposal_id']}").status_code == 200
        old = client.post(base + "/changes", json={"booking_id": receipt["booking_id"], "booking_revision": 1, "intent": "cancel"})
        assert old.status_code == 409
        cancel = client.post(base + "/changes", json={"booking_id": receipt["booking_id"], "booking_revision": 2, "intent": "cancel"}).json()["proposal"]
        result = client.post(base + "/confirm", json={"proposal_id": cancel["proposal_id"], "revision": cancel["revision"]})
        assert result.json()["receipt"]["status"] == "cancelled"
        assert len(client.get("/api/operations").json()["operations"]) == 3
        assert client.post(f"/api/operations/{cancel['proposal_id']}/retry", headers={"origin": "https://example.com"}).status_code == 403
        assert client.get(f"/api/operations/{uuid4()}").status_code == 404
