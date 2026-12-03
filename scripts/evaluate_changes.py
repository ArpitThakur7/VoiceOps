"""Voice -> book -> reschedule -> cancel. Leaves one cancelled demo visit in history."""
import asyncio
from datetime import datetime, timezone
import json

from evaluate_booking import fixtures
from evaluate_conversation import Peer, ROOT

OUTPUT = ROOT / "runtime/change-evaluation"
UTTERANCES = ["Check dryer availability in Central.", "Prepare the first slot.", "Confirm booking.",
              "Reschedule booking one.", "Confirm reschedule.", "Cancel booking one.", "Confirm cancellation."]


async def main():
    samples = await asyncio.to_thread(fixtures, UTTERANCES, OUTPUT)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "passed": False, "turns": [],
              "conditions": "Synthetic Kokoro speech through local WebRTC, Whisper, Qwen, PostgreSQL and Kokoro output.",
              "limitations": "One demo workflow; not physical microphone, browser playback or production load."}
    try:
        async with Peer() as peer:
            async def say(text):
                after = len(peer.events)
                utterance = peer.mic.say(samples[text])
                _, reply, latency = await peer.finish_response(after, utterance)
                response = await peer.client.get(f"/api/sessions/{peer.session_id}/booking")
                response.raise_for_status()
                state = response.json()
                report["turns"].append({"input": text, "reply": reply, "response_ms": latency})
                print(json.dumps(report["turns"][-1]), flush=True)
                return state
            state = await say(UTTERANCES[0])
            assert len(state["slots"]) == 4
            state = await say(UTTERANCES[1])
            assert state["proposal"]["kind"] == "book"
            state = await say(UTTERANCES[2])
            original = state["receipt"]
            assert original["appliance"] == "dryer" and original["status"] == "active"
            operations = [state["operation"]["id"]]
            state = await say(UTTERANCES[3])
            assert state["mode"] == "reschedule" and state["selected_booking"]["booking_id"] == original["booking_id"]
            state = await say(UTTERANCES[0])
            assert state["slots"] and state["mode"] == "reschedule"
            assert state["selected_booking"]["booking_id"] == original["booking_id"]
            state = await say(UTTERANCES[1])
            draft = state["proposal"]
            assert draft["kind"] == "reschedule" and draft["previous_starts_at"] == original["starts_at"]
            assert draft["slot_id"] != original["slot_id"]
            state = await say(UTTERANCES[4])
            changed = state["receipt"]
            assert changed["booking_id"] == original["booking_id"] and changed["booking_revision"] == 2
            assert changed["starts_at"] == draft["starts_at"] and changed["status"] == "active"
            operations.append(state["operation"]["id"])
            state = await say(UTTERANCES[5])
            assert state["proposal"]["kind"] == "cancel" and state["proposal"]["booking_id"] == original["booking_id"]
            state = await say(UTTERANCES[6])
            cancelled = state["receipt"]
            assert cancelled["booking_id"] == original["booking_id"] and cancelled["status"] == "cancelled"
            assert cancelled["booking_revision"] == 3
            operations.append(state["operation"]["id"])
            for operation_id in operations:
                status = (await peer.client.get(f"/api/operations/{operation_id}")).json()["operation"]
                retry = (await peer.client.post(f"/api/operations/{operation_id}/retry")).json()["operation"]
                assert status["status"] == "succeeded" and status == retry
            saved = (await peer.client.get("/api/bookings")).json()["bookings"]
            assert next(b for b in saved if b["booking_id"] == original["booking_id"])["status"] == "cancelled"
            report.update({"passed": True, "booking_id": original["booking_id"], "operation_ids": operations,
                           "stable_booking_id": True, "revision": 3, "terminal_retries_unchanged": True})
            (OUTPUT / "events.json").write_text(json.dumps(peer.events, indent=2), encoding="utf-8")
    finally:
        (OUTPUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
