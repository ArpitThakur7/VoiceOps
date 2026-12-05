"""Capture one synthetic WebRTC call and its audited replay for a portfolio recording."""
import asyncio
import json
import wave

import numpy as np

from evaluate_booking import fixtures
from evaluate_conversation import Peer, ROOT
from evaluate_heldout import inspect_database, tool
from voiceops.timeline import TimelineStore

OUT = ROOT / "runtime" / "portfolio"
REQUEST = "Please check oven availability in Central."
CORRECTION = "Sorry, I meant the dishwasher. Check available dishwasher appointments in North."
TRANSFER = "Could you put me through to someone on your team?"


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    samples = await asyncio.to_thread(fixtures, [REQUEST, CORRECTION, TRANSFER], OUT)
    incoming, outgoing = [], []
    async with Peer(audio_sink=lambda stamp, pcm: incoming.append((stamp, pcm))) as peer:
        sid = peer.session_id

        def say(text):
            utterance = peer.mic.say(samples[text])
            outgoing.append((text, utterance))
            return utterance

        after = len(peer.events)
        say(REQUEST)
        original = await peer.event("response_started", after)
        audible = await peer.wait(lambda: next((t for t, rms in peer.audio_levels if t >= original["received_at"] and rms > 120), None))
        await asyncio.sleep(.5)
        after = len(peer.events)
        corrected = say(CORRECTION)
        await peer.event("response_interrupted", after, response_id=original["response_id"])
        _, _, gap = await peer.finish_response(after, corrected)
        state = (await peer.client.get(f"/api/sessions/{sid}/booking")).json()
        assert state["area"] == "north" and state["slots"] and all(s["appliance"] == "dishwasher" for s in state["slots"])
        draft = (await tool(peer, "prepare_booking", {"slot_number": 1}))["proposal"]
        after = len(peer.events)
        say(TRANSFER)
        handoff = await peer.event("handoff_requested", after)
        final = (await peer.client.get(f"/api/sessions/{sid}/booking")).json()
        assert final["agent_paused"] and not final["proposal"]
        events = list(peer.events)
    db = inspect_database(sid)
    assert db["handoff"]["context"]["proposal"]["proposal_id"] == draft["proposal_id"]
    assert not db["bookings"] and not db["operations"]
    replay = TimelineStore().read(sid)
    start = outgoing[0][1].started - .35
    duration = handoff["received_at"] - start + .6
    sound = np.zeros(round(duration * 48000), dtype=np.float32)

    def mix(stamp, pcm, gain):
        offset = round((stamp - start) * 48000)
        first, last = max(0, offset), min(len(sound), offset + len(pcm))
        if last > first:
            sound[first:last] += pcm[first-offset:last-offset] * gain

    for received, pcm in incoming:
        mix(received - len(pcm) / 48000, pcm, .82)
    for _, utterance in outgoing:
        mix(utterance.started, utterance.samples, .85)
    with wave.open(str(OUT / "call.wav"), "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        output.writeframes(np.clip(sound, -32768, 32767).astype("<i2").tobytes())
    data = {"session_id": sid, "duration": duration, "corrected_gap_ms": gap,
            "first_reply_audio_s": audible - start,
            "caller": [{"at": u.started-start, "end": u.ended-start, "script": t} for t, u in outgoing],
            "events": [{k:v for k,v in e.items() if k in ("event","turn_id","text","message","name","value_ms","source","outcome")}
                       | {"at": e["received_at"]-start} for e in events if e["received_at"] >= start],
            "trace": replay["events"], "outcome": {"bookings": len(db["bookings"]), "operations": len(db["operations"]),
            "operator_state": db["handoff"]["state"], "proposal": final["proposal"], "reviewed_appliance": draft["appliance"],
            "reviewed_area": draft["area"]}}
    (OUT / "call.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    print(f"Verified {sid}, duration {duration:.1f}s, corrected reply {gap}ms")


if __name__ == "__main__":
    asyncio.run(main())
