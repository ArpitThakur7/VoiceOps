from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from voiceops import server
from voiceops.bookings import BookingError
from voiceops.dialogue import Dialogue
from voiceops.handoffs import HandoffStore, wants_operator
from voiceops.timeline import TimelineStore
from voiceops.workflow import BookingWorkflow


def test_request_wording():
    assert wants_operator("I want to speak to a person.")
    assert wants_operator("Please connect me to an operator!")
    assert not wants_operator("I do not want to speak to a person.")
    assert not wants_operator("The operator repaired my dryer.")
    assert wants_operator("Could you put me through to someone on your team?")
    assert wants_operator("Hang on before you book that. I'd rather talk to a real person.")
    assert wants_operator("Could I speak with a live representative?")
    assert not wants_operator("Please don't connect me to an operator.")
    assert not wants_operator("What happens if I talk to a human?")


@pytest.mark.asyncio
async def test_spoken_transfer_closes_draft_and_preserves_original_booking(store):
    sid = "voice"
    TimelineStore(store.connect).start(sid)
    slot = store.available("oven", "central")[0]["slot_id"]
    draft = store.propose("original", 1, slot, "central")
    saved = store.confirm("original", draft["proposal_id"], 1)
    live = []
    dialogue = Dialogue(live.append)
    flow = BookingWorkflow(sid, dialogue, store)
    rid = dialogue.begin_response("I need to move my oven visit.")
    await flow.begin_turn(dialogue.latest_user_text, rid)
    dialogue.finish_generation(rid)
    await flow.select_from_screen(saved["booking_id"], 1, "cancel")
    proposal = flow.pending
    rid = dialogue.begin_response("I want to speak to a person.")
    await flow.begin_turn(dialogue.latest_user_text, rid)
    assert not dialogue.accepts(rid) and flow.pending is None
    with pytest.raises(BookingError, match="operator"):
        await flow.confirm_from_screen(proposal["proposal_id"], proposal["revision"])
    with store.connect() as conn:
        assert conn.execute("SELECT state FROM proposals WHERE id=%s", (proposal["proposal_id"],)).fetchone()["state"] == "invalid"
    assert store.booking(saved["booking_id"]) == saved
    assert await flow.request_handoff("screen") == sid
    room = HandoffStore(store.connect).read(sid)
    assert room["context"]["request"] == "I need to move my oven visit."
    assert room["context"]["booking"] == saved
    assert room["context"]["source"] == "voice"
    assert [e["event"] for e in live].count("handoff_requested") == 1


def test_screen_transfer_and_durable_two_way_conversation(store, monkeypatch):
    sid = "screen-transfer"
    TimelineStore(store.connect).start(sid)
    flow = BookingWorkflow(sid, Dialogue(lambda e: None), store)
    monkeypatch.setattr(server.manager, "session_id", sid)
    monkeypatch.setattr(server.manager, "workflow", flow)
    monkeypatch.setattr(server, "handoffs", HandoffStore(store.connect))
    path = f"/api/handoffs/{sid}"
    with TestClient(server.app) as client:
        assert client.post(f"/api/sessions/{sid}/handoff", json={"question": "Is there a morning visit?"}).status_code == 200
        client.delete(f"/api/sessions/{sid}").raise_for_status()
        assert client.get("/api/handoffs").json()["handoffs"][0]["session_id"] == sid
        assert client.get(path).json()["context"]["question"] == "Is there a morning visit?"
        message = {"body": "Can you help?", "request_id": str(uuid4()), "sender": "caller"}
        reply = {"body": "I can help.", "request_id": str(uuid4()), "sender": "operator"}
        assert client.post(path + "/messages", json=reply).status_code == 409
        client.post(path + "/messages", json=message).raise_for_status()
        client.post(path + "/claim").raise_for_status()
        client.post(path + "/claim").raise_for_status()
        client.post(path + "/messages", json=reply).raise_for_status()
        client.post(path + "/resolve").raise_for_status()
        client.post(path + "/messages", json=reply).raise_for_status()
        assert client.post(path + "/messages", json={**reply, "body": "changed"}).status_code == 409
        assert client.post(path + "/messages", json={**reply, "request_id": str(uuid4())}).status_code == 409
        assert client.post(path + "/claim").status_code == 409
        assert client.get("/api/handoffs/absent").status_code == 404
    loaded = HandoffStore(store.connect).read(sid)
    assert loaded["state"] == "resolved"
    assert [m["body"] for m in loaded["messages"]] == ["Can you help?", "I can help."]
