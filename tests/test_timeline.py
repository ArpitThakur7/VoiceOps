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
        "session_started", "transcript", "response_interrupted", "transcript", "response_finished",
        "tool_started", "operation_status", "session_ended"]
    assert events[2]["detail"]["generated_text"] == "Checking"
    assert events[4]["detail"]["text"] == "The oven."
    assert events[6]["detail"]["receipt"]["booking_id"] == "demo"
    assert [e["sequence"] for e in events] == sorted({e["sequence"] for e in events})
