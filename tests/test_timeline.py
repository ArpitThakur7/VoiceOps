import pytest

from voiceops.dialogue import Dialogue
from voiceops.timeline import TimelineRecorder, TimelineStore


@pytest.mark.asyncio
async def test_ordered_timeline_survives_reopen_and_duplicate_delivery(store):
    archive = TimelineStore(store.connect)
    archive.start("session-a")
    archive.start("session-b")
    live = []
    writer = TimelineRecorder(archive, "session-a", live.append)
    dialogue = Dialogue(writer.send)
    dialogue.emit("session_started")
    first = dialogue.begin_response("Check the dryer")
    dialogue.token(first, "Checking")
    dialogue.interrupt()
    second = dialogue.begin_response("It is the oven.")
    dialogue.token(second, "The oven.")
    dialogue.finish_generation(second)
    dialogue.emit("tool_started", name="confirm_booking", source="screen")
    dialogue.emit("operation_status", status="succeeded", receipt={"booking_id": "demo"})
    dialogue.emit("session_ended")
    await writer.close()
    archive.append("session-a", [live[0]])
    reopened = TimelineStore(store.connect)
    saved = reopened.read("session-a")
    assert saved["ended_at"] and len(reopened.recent()) == 2
    assert reopened.read("session-b")["events"] == []
    assert reopened.read("missing") is None
    events = saved["events"]
    assert [e["event"] for e in events] == [
        "session_started", "transcript", "latency_stage", "response_interrupted", "transcript", "latency_stage", "response_finished",
        "tool_started", "operation_status", "session_ended"]
    for index in (2, 5):
        assert events[index]["detail"]["name"] == "Decision and tools to first reply text"
        assert events[index]["detail"]["value_ms"] >= 0
    assert events[3]["detail"]["generated_text"] == "Checking"
    assert events[6]["detail"]["text"] == "The oven."
    assert events[8]["detail"]["receipt"]["booking_id"] == "demo"
    assert [e["sequence"] for e in events] == sorted({e["sequence"] for e in events})


def test_replay_api_preserves_confirmed_booking(store, monkeypatch):
    from fastapi.testclient import TestClient
    from voiceops import server

    archive = TimelineStore(store.connect)
    monkeypatch.setattr(server, "timeline", archive)
    archive.start("demo")
    slot = store.available("oven", "central")[0]
    proposal = store.propose("demo", 1, slot["slot_id"], "central")
    receipt = store.confirm("demo", proposal["proposal_id"], 1)
    before = store.operation(proposal["proposal_id"])
    archive.append("demo", [{"sequence": 14, "turn_id": 1, "elapsed_ms": 5200,
                             "event": "operation_status", "receipt": receipt}])
    with TestClient(server.app) as client:
        assert client.get("/api/history").json()["sessions"][0]["id"] == "demo"
        for _ in range(2):
            replay = client.get("/api/history/demo").json()
            assert replay["events"][0]["detail"]["receipt"] == receipt
        assert client.get("/api/history/missing").status_code == 404
    assert store.operation(proposal["proposal_id"]) == before
    assert store.recent() == [receipt]
