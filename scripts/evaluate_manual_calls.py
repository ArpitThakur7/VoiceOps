"""Exercise manual guidance and citations over the local WebRTC audio transport."""
import argparse
import asyncio
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import json
import wave

import httpx
import numpy as np

from evaluate_booking import fixtures
from evaluate_conversation import Peer, ROOT
from evaluate_heldout import inspect_database
from voiceops.database import connect
from voiceops.manuals import ManualLibrary
from voiceops.timeline import TimelineStore

OUTPUT = ROOT / "runtime/manual-audio"
D100 = "My dishwasher model is Aster D one hundred. The display shows E twenty four."
D200 = "My dishwasher model is Aster D two hundred. The display shows E twenty four."
CORRECT = "Actually, my dishwasher model is Aster D two hundred."
CASES = {
    "exact-code": [D100],
    "paraphrase": ["My dishwasher is Aster D two hundred. How do I change the display brightness?"],
    "missing-model": ["My dishwasher shows E twenty four.", "It is an Aster D one hundred."],
    "unknown-code": ["My dishwasher is Aster D one hundred. It shows error code E ninety nine."],
    "correction-lookup": [D100, CORRECT],
    "correction-playback": [D100, CORRECT],
    "resolved": [D200, "That worked."],
    "unresolved-handoff": [D100, "I tried it but it did not work.", "I want to speak to a person."],
}


def save_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, default=str) + "\n", encoding="utf-8")


@contextmanager
def hold_passages():
    # Used only by this deliberate race scenario on an idle local demo. Holding a read
    # lock conflict makes the interval reproducible; normal server code stays untouched.
    with connect() as conn:
        conn.execute("SET LOCAL idle_in_transaction_session_timeout = '18s'")
        conn.execute("LOCK TABLE manual_passages IN ACCESS EXCLUSIVE MODE")
        try:
            yield
        finally:
            conn.rollback()


def validate_citation(event, model, section, library, *, partial=False):
    cards = event.get("sources") or []
    assert len(cards) == 1, f"Expected one manual citation; got {cards}"
    card = cards[0]
    assert (card["model_id"], card["section"]) == (model, section), card
    row = library.passage(card["passage_id"])
    assert row and row["sha256"] == card["checksum"] and row["page"] == card["page"]
    assert row["revision"] == card["revision"] and row["model_id"] == model
    assert {"id": card["step_id"], "text": card["step_text"]} in row["steps"]
    if partial:
        assert card["model_id"] in event["text"], event["text"]
    else:
        assert card["step_text"] in event["text"], event["text"]


def record(folder, sid, incoming, outgoing, responses, events, trace):
    start = outgoing[0][1].started - 0.25
    duration = max(incoming[-1][0], outgoing[-1][1].ended) - start + 0.2
    mixed = np.zeros(round(duration * 48000), dtype=np.float32)

    def mix(stamp, pcm, gain):
        offset = round((stamp - start) * 48000)
        first, last = max(0, offset), min(len(mixed), offset + len(pcm))
        if last > first:
            mixed[first:last] += pcm[first-offset:last-offset] * gain

    for stamp, pcm in incoming:
        mix(stamp - len(pcm) / 48000, pcm, 0.82)
    for _, utterance in outgoing:
        mix(utterance.started, utterance.samples, 0.85)
    with wave.open(str(folder / "correction-playback.wav"), "wb") as audio:
        audio.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        audio.writeframes(np.clip(mixed, -32768, 32767).astype("<i2").tobytes())
    data = {"session_id": sid, "duration": duration,
            "caller": [{"at": u.started-start, "end": u.ended-start, "script": t} for t, u in outgoing],
            "responses": [{**r, "at": r["at"]-start} for r in responses],
            "events": [{k: v for k, v in e.items() if k in {"event","turn_id","response_id","text","sources"}}
                       | {"at": e["received_at"]-start} for e in events if e["received_at"] >= start],
            "trace": trace}
    save_json(folder / "correction-playback.json", data)


async def run_case(name, samples, folder):
    incoming, outgoing, recordings, turns = [], [], [], []
    lib = ManualLibrary()
    sink = (lambda t, pcm: incoming.append((t, pcm))) if name == "correction-playback" else None
    sid = None
    row = {"id": name, "passed": False, "turns": turns}
    try:
        async with Peer(audio_sink=sink) as peer:
            sid = row["session_id"] = peer.session_id

            def say(text):
                u = peer.mic.say(samples[text])
                outgoing.append((text, u))
                return u

            async def complete(i):
                after = len(peer.events)
                u = say(CASES[name][i])
                start, reply, latency = await peer.finish_response(after, u)
                done = await peer.event("response_finished", after, response_id=start["response_id"])
                turns.append({"transcript": (await peer.event("transcript", after))["text"],
                              "reply": reply, "sources": done.get("sources", []), "latency_ms": latency})
                return done

            if name.startswith("correction-"):
                lock = hold_passages() if name == "correction-lookup" else nullcontext()
                after = len(peer.events)
                say(D100)
                with lock:
                    start = await peer.event("response_started", after)
                    first = start["response_id"]
                    if name == "correction-lookup":
                        await peer.wait(lambda: next((e for e in peer.events[after:] if
                            e["event"] == "tool_started" and e.get("name") == "search_manual"
                            and e.get("response_id") == first), None))
                    else:
                        await peer.event("bot_started", after, response_id=first)
                        first_audio = await peer.wait(lambda: next((t for t, rms in peer.audio_levels
                            if t >= start["received_at"] and rms > 120), None))
                        await asyncio.sleep(0.6)
                    correction_index = len(peer.events)
                    corrected = say(CORRECT)
                    stopped = await peer.event("response_interrupted", correction_index, response_id=first)
                if name == "correction-lookup":
                    assert not stopped.get("sources") and not stopped.get("generated_text"), stopped
                else:
                    old = next(e for e in peer.events[after:] if e["event"] == "response_delta"
                               and e.get("response_id") == first and e.get("sources"))
                    validate_citation({**old, "text": peer.response(first)}, "Aster D100", "Delay start", lib, partial=True)
                    recordings.append({"at": first_audio, "text": peer.response(first),
                                       "sources": old["sources"], "interrupted": True})
                new, reply, latency = await peer.finish_response(correction_index, corrected)
                done = await peer.event("response_finished", correction_index, response_id=new["response_id"])
                validate_citation(done, "Aster D200", "Rinse aid reminder", lib)
                assert not [e for e in peer.events if e["sequence"] > stopped["sequence"] and
                            e.get("response_id") == first and e["event"] in {"response_delta","response_finished","tool_finished"}]
                turns.extend([{"reply": stopped.get("generated_text", ""), "sources": stopped.get("sources", [])},
                              {"reply": reply, "sources": done["sources"], "latency_ms": latency}])
                if name == "correction-playback":
                    audible = next(t for t, rms in peer.audio_levels if t >= new["received_at"] and rms > 120)
                    recordings.append({"at": audible, "text": reply, "sources": done["sources"], "interrupted": False})
            elif name == "missing-model":
                first = await complete(0)
                assert not first.get("sources") and "model" in first["text"].lower(), first
                validate_citation(await complete(1), "Aster D100", "Delay start", lib)
            elif name == "unknown-code":
                done = await complete(0)
                assert not done.get("sources") and "operator" in done["text"].lower(), done
                assert any(e["event"] == "tool_finished" and e.get("outcome") == "unsupported" for e in peer.events)
            else:
                first = await complete(0)
                model, section = {"paraphrase": ("Aster D200", "Display brightness"),
                                  "resolved": ("Aster D200", "Rinse aid reminder")}.get(name, ("Aster D100", "Delay start"))
                validate_citation(first, model, section, lib)
                if name == "resolved":
                    resolved = await complete(1)
                    assert any(t in resolved["text"].lower() for t in ("resolved", "worked", "fixed")), resolved
                    assert not resolved.get("sources")
                elif name == "unresolved-handoff":
                    after = len(peer.events)
                    say(CASES[name][1])
                    terminal = await peer.wait(lambda: next((e for e in peer.events[after:]
                        if e["event"] in {"bot_stopped", "handoff_requested"}), None))
                    if terminal["event"] != "handoff_requested":
                        after = len(peer.events)
                        say(CASES[name][2])
                        await peer.event("handoff_requested", after)
            events = list(peer.events)
        db = await asyncio.to_thread(inspect_database, sid)
        assert not db["operations"] and not db["bookings"], "Unexpected booking mutation"
        if name == "unresolved-handoff":
            ticket = db["handoff"]
            assert ticket and ticket["state"] == "waiting"
            context = ticket["context"]["support"]
            assert context["attempted"] == [first["sources"][0]] and not context["resolved"], context
            row["handoff"] = context
        else:
            assert not db["handoff"], db["handoff"]
        archive = await asyncio.to_thread(TimelineStore().read, sid)
        assert archive and archive["ended_at"]
        snapshots = {e["sequence"]: e["detail"].get("sources", []) for e in archive["events"]}
        for e in events:
            if e["event"] in {"response_finished", "response_interrupted"}:
                assert snapshots.get(e["sequence"]) == e.get("sources", []), "Replay and live citations differ"
        save_json(folder / (name + "-replay.json"), archive)
        if name == "correction-playback":
            record(folder, sid, incoming, outgoing, recordings, events, archive["events"])
        row["passed"] = True
    except Exception as error:
        row["problem"] = f"{type(error).__name__}: {error or 'Timed out waiting for the expected call event'}"
    return row


async def main(names):
    async with httpx.AsyncClient() as client:
        response = await client.get("http://127.0.0.1:8080/api/status")
        response.raise_for_status()
        status = response.json()
        if not status["ready"] or status["busy"]:
            raise RuntimeError("The local VoiceOps server must be ready and idle.")
    texts = dict.fromkeys(t for name in names for t in CASES[name])
    samples = await asyncio.to_thread(fixtures, texts, OUTPUT / "fixtures")
    folder = OUTPUT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    report = {"conditions": "Synthetic Kokoro caller, local aiortc/Whisper/VoiceOps/Kokoro and PostgreSQL.",
              "models": status["models"], "cases": []}
    print(folder, flush=True)
    for name in names:
        row = await run_case(name, samples, folder)
        report["cases"].append(row)
        report["passed"] = sum(r["passed"] for r in report["cases"])
        report["planned"] = len(names)
        save_json(folder / "report.json", report)
        print(f"{name}: {row.get('problem', 'pass')}", flush=True)
    return report["passed"] == len(names)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, action="append", dest="cases", help="Run a subset for diagnosis")
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(main(args.cases or list(CASES))) else 1)
