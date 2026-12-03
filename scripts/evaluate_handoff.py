"""Exercise spoken transfer, disconnection, human replies and replay on the local app."""
import asyncio
import json
from uuid import uuid4

import httpx

from evaluate_booking import fixtures
from evaluate_conversation import Peer, ROOT

OUTPUT = ROOT / "runtime/handoff-evaluation"
LOOKUP = "Check dryer availability in Central."
TRANSFER = "I want to speak to a person."


async def main():
    samples = await asyncio.to_thread(fixtures, [LOOKUP, TRANSFER], OUTPUT)
    async with Peer() as peer:
        sid = peer.session_id
        before = (await peer.client.get("/api/operations")).json()
        after = len(peer.events)
        await peer.finish_response(after, peer.mic.say(samples[LOOKUP]))
        proposal = await peer.client.post(f"/api/sessions/{sid}/tools", json={
            "name": "prepare_booking", "arguments": {"slot_number": 1}})
        proposal.raise_for_status()
        draft = proposal.json()["proposal"]
        after = len(peer.events)
        peer.mic.say(samples[TRANSFER])
        await peer.event("handoff_requested", after)
        blocked = await peer.client.post(f"/api/sessions/{sid}/confirm", json={
            "proposal_id": draft["proposal_id"], "revision": draft["revision"]})
        assert blocked.status_code == 409 and blocked.json()["code"] == "agent_paused"

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8080") as client:
        room = f"/api/handoffs/{sid}"
        ticket = (await client.get(room)).json()
        assert ticket["state"] == "waiting" and ticket["context"]["source"] == "voice"
        assert ticket["context"]["proposal"]["proposal_id"] == draft["proposal_id"]
        assert "dryer" in ticket["context"]["request"].lower()
        (await client.post(room + "/claim")).raise_for_status()
        for sender, body in [("caller", "Is my dryer visit booked?"), ("operator", "The proposal was closed before confirmation.")]:
            message = {"sender": sender, "body": body, "request_id": str(uuid4())}
            for _ in range(2):
                (await client.post(room + "/messages", json=message)).raise_for_status()
        (await client.post(room + "/resolve")).raise_for_status()
        ticket = (await client.get(room)).json()
        assert ticket["state"] == "resolved" and len(ticket["messages"]) == 2
        replay = (await client.get(f"/api/history/{sid}")).json()
        assert replay["ended_at"] and replay == (await client.get(f"/api/history/{sid}")).json()
        events = [e["event"] for e in replay["events"]]
        assert "handoff_requested" in events and "tool_finished" in events
        assert (await client.get("/api/operations")).json() == before
        result = {"passed": True, "session_id": sid, "events": len(events), "messages": len(ticket["messages"]),
                  "source": ticket["context"]["source"], "final_state": ticket["state"]}
        (OUTPUT / "report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main())
