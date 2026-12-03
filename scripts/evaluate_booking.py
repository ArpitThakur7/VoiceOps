"""Real-model voice booking evaluation. Saves one labelled demo booking per run."""
import asyncio
from datetime import datetime, timezone
import hashlib
import json

from kokoro_onnx import Kokoro
import numpy as np

from evaluate_conversation import Peer, ROOT

OUTPUT = ROOT / "runtime/booking-evaluation"
UTTERANCES = [
    "Check dishwasher availability in Central.",
    "Prepare the first slot.",
    "Sorry, I meant my oven, not my dishwasher.",
    "Check oven availability in Central.",
    "Yes.",
    "Confirm booking.",
]


def fixtures(texts=UTTERANCES, output=OUTPUT):
    output.mkdir(parents=True, exist_ok=True)
    model, result = None, {}
    for text in texts:
        path = output / (hashlib.sha256(("af_heart:" + text).encode()).hexdigest()[:20] + ".npy")
        if not path.exists():
            model = model or Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
            samples, rate = model.create(text, voice="af_heart", lang="en-us")
            samples = np.interp(np.arange(round(len(samples) * 48000 / rate)) * rate / 48000, np.arange(len(samples)), samples)
            np.save(path, (np.clip(samples, -1, 1) * 32767).astype(np.int16))
        result[text] = np.load(path)
    return result


async def main():
    samples = await asyncio.to_thread(fixtures)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "passed": False,
              "conditions": "Synthetic Kokoro speech through local aiortc, Whisper, Qwen, PostgreSQL and Kokoro output.",
              "limitations": "Saves one demo booking; no physical microphone or browser audio validation.", "turns": []}
    try:
        async with Peer() as peer:
            before_bookings = (await peer.client.get("/api/bookings")).json()["bookings"]
            async def say(text):
                after = len(peer.events)
                utterance = peer.mic.say(samples[text])
                start, reply, latency = await peer.finish_response(after, utterance)
                state = (await peer.client.get(f"/api/sessions/{peer.session_id}/booking")).json()
                report["turns"].append({"input": text, "reply": reply, "response_ms": latency, "turn_id": start["turn_id"]})
                print(json.dumps(report["turns"][-1]), flush=True)
                return state
            state = await say(UTTERANCES[0])
            assert len(state["slots"]) == 4, state
            state = await say(UTTERANCES[1])
            old = state["proposal"]
            assert old and old["appliance"] == "dishwasher", state
            state = await say(UTTERANCES[2])
            assert state["proposal"] is None and state["slots"] == [], state
            denied = await peer.client.post(f"/api/sessions/{peer.session_id}/confirm", json={"proposal_id": old["proposal_id"], "revision": old["revision"]})
            assert denied.status_code == 409
            state = await say(UTTERANCES[3])
            assert state["slots"][0]["appliance"] == "oven", state
            state = await say(UTTERANCES[1])
            assert state["proposal"]
            state = await say(UTTERANCES[4])
            assert state["proposal"] is None and state["receipt"] is None, state
            state = await say(UTTERANCES[1])
            pending = state["proposal"]
            assert pending and pending["appliance"] == "oven", state
            state = await say(UTTERANCES[5])
            receipt = state["receipt"]
            assert receipt and receipt["proposal_id"] == pending["proposal_id"], state
            retry = await peer.client.post(f"/api/sessions/{peer.session_id}/confirm", json={"proposal_id": pending["proposal_id"], "revision": pending["revision"]})
            assert retry.status_code == 200 and retry.json()["receipt"]["booking_id"] == receipt["booking_id"]
            saved = (await peer.client.get("/api/bookings")).json()["bookings"]
            assert receipt["booking_id"] not in [r["booking_id"] for r in before_bookings]
            assert sum(r["booking_id"] == receipt["booking_id"] for r in saved) == 1
            report["booking_id"] = receipt["booking_id"]
            report["correction_invalidated_proposal"] = True
            report["ambiguous_yes_rejected"] = True
            report["retry_returned_same_receipt"] = True
            (OUTPUT / "events.json").write_text(json.dumps(peer.events, indent=2), encoding="utf-8")
        async with Peer() as peer:
            state = (await peer.client.get(f"/api/sessions/{peer.session_id}/booking")).json()
            assert state["proposal"] is None and state["receipt"] is None
            saved = (await peer.client.get("/api/bookings")).json()["bookings"]
            assert any(r["booking_id"] == report["booking_id"] for r in saved)
            report["new_session_clean_saved_receipt_persists"] = True
        report["passed"] = True
    finally:
        (OUTPUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
