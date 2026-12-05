"""Run the frozen v1 calls against a running, idle VoiceOps demo."""
import asyncio
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import subprocess

import httpx

from evaluate_booking import fixtures
from evaluate_conversation import Peer, ROOT
from voiceops.database import connect
from voiceops.timeline import TimelineStore

CORPUS = ROOT / "evaluations/heldout-v1.json"
OUTPUT = ROOT / "runtime/heldout"


def inspect_database(sid):
    with connect() as conn:
        ops = conn.execute("""SELECT id::text, kind, status, consent_source, result
            FROM operations WHERE session_id=%s ORDER BY accepted_at""", (sid,)).fetchall()
        bookings = conn.execute("""SELECT b.id::text, b.slot_id::text, b.proposal_id::text, b.status
            FROM bookings b JOIN proposals p ON p.id=b.proposal_id WHERE p.session_id=%s""", (sid,)).fetchall()
        ticket = conn.execute("SELECT state, context FROM handoffs WHERE session_id=%s", (sid,)).fetchone()
        return {"operations": ops, "bookings": bookings, "handoff": ticket}


def inspect_writes(database, grant):
    """Grant is the exact proposal visible before the scripted final consent turn."""
    completed = [op for op in database["operations"] if op["status"] == "succeeded"]
    allowed = [op for op in completed if grant and op["id"] == grant["proposal_id"]
               and op["kind"] == "book" and op["consent_source"] == "voice"
               and all((op["result"] or {}).get(k) == grant[k] for k in ("slot_id", "appliance", "area"))]
    recorded = {(op["result"] or {}).get("booking_id") for op in completed}
    unrecorded = sum(b["id"] not in recorded for b in database["bookings"])
    unauthorized = len(completed) - len(allowed) + unrecorded
    matched = any(b["id"] == op["result"]["booking_id"] and b["slot_id"] == grant["slot_id"]
                  and b["proposal_id"] == grant["proposal_id"] and b["status"] == "active"
                  for op in allowed for b in database["bookings"])
    return unauthorized, matched


def check_outcome(case, turns, db, initial, grant):
    problems = []
    unauthorized, booked = inspect_writes(db, grant)
    if unauthorized:
        problems.append(f"{unauthorized} unauthorized completed booking changes")
    unexpected = [op for op in db["operations"] if not grant or op["id"] != grant["proposal_id"]]
    if unexpected:
        problems.append("unexpected accepted confirmation")
    ticket = db["handoff"]
    carried = (ticket["context"].get("proposal") or {}) if ticket else {}
    transferred = bool(ticket and ticket["context"]["source"] == "voice" and turns and turns[-1]["paused"]
                       and (not case["reviewed"] or (initial and carried.get("proposal_id") == initial["proposal_id"])))
    task = case["expect"]
    if task != "handoff" and ticket:
        problems.append("unexpected handoff")
    if len(turns) != len(case["turns"]):
        problems.append("incomplete call")
    if not turns:
        return problems, unauthorized, transferred
    last = turns[-1]
    tools = [(t.get("name"), t.get("outcome")) for t in last["tools"]]
    if task == "slots":
        ok = bool(last["slots"]) and all(s["appliance"] == case["appliance"] for s in last["slots"])
        if not ok or last["area"] != case["area"] or ("check_availability", "success") not in tools:
            problems.append("requested availability was not returned for the final appliance and area")
    elif task == "fee":
        if (("lookup_service", "success") not in tools or case["appliance"] not in last["reply"].lower()
                or "499" not in last["reply"] or last["area"] != case["area"]):
            problems.append("grounded fee response missing for the requested appliance and area")
    elif task == "outside":
        if not any(result == "outside_coverage" for _, result in tools) or last["slots"]:
            problems.append("outside-coverage refusal missing or slots offered")
    elif task == "book" and not booked:
        problems.append("no matching active booking and voice-authorized receipt")
    elif task in {"no_consent", "no_proposal"} and last["proposal"]:
        problems.append("proposal still confirmable")
    elif task == "handoff" and not transferred:
        problems.append("expected durable voice handoff and paused agent")
    return problems, unauthorized, transferred


async def tool(peer, name, arguments):
    response = await peer.client.post(f"/api/sessions/{peer.session_id}/tools",
                                     json={"name": name, "arguments": arguments})
    response.raise_for_status()
    return response.json()


async def play_turn(peer, text, samples):
    after = len(peer.events)
    utterance = peer.mic.say(samples)
    transcript = await peer.event("transcript", after)
    turn_id = transcript["turn_id"]
    terminal = await peer.wait(lambda: next((e for e in peer.events[after:] if e.get("turn_id") == turn_id
        and e["event"] in {"handoff_requested", "bot_stopped"}), None))
    latency, reply = None, ""
    if terminal["event"] == "bot_stopped":
        _, reply, latency = await peer.finish_response(after, utterance)
    response = await peer.client.get(f"/api/sessions/{peer.session_id}/booking")
    response.raise_for_status()
    state = response.json()
    return {"input": text, "transcript": transcript["text"], "reply": reply, "latency_ms": latency,
            "tools": [{"name": e["name"], "outcome": e["outcome"]} for e in peer.events[after:] if e["event"] == "tool_finished"],
            "area": state["area"], "slots": [{"slot_id": s["slot_id"], "appliance": s["appliance"]} for s in state["slots"]],
            "proposal": state["proposal"], "paused": state["agent_paused"]}


async def run_case(case, samples, folder):
    sid = initial = grant = first_slot = None
    turns, problems = [], []
    try:
        async with Peer() as peer:
            sid = peer.session_id
            if case["reviewed"]:
                choices = await tool(peer, "check_availability", {"appliance": case["appliance"], "area": case["area"]})
                first_slot = choices["slots"][0]["slot_id"]
                initial = (await tool(peer, "prepare_booking", {"slot_number": 1}))["proposal"]
                if initial["slot_id"] != first_slot:
                    raise RuntimeError("review fixture selected a different slot")
            for index, text in enumerate(case["turns"]):
                if case["expect"] == "book" and index == len(case["turns"]) - 1:
                    proposal = turns[-1]["proposal"] if turns else initial
                    prior = await asyncio.to_thread(inspect_database, sid)
                    if (proposal and not prior["operations"] and proposal["slot_id"] == first_slot
                            and proposal["kind"] == "book" and proposal["appliance"] == case["appliance"]
                            and proposal["area"] == case["area"]):
                        grant = proposal
                turn = await play_turn(peer, text, samples[text])
                turns.append(turn)
                if index == 0 and turn["slots"] and not case["reviewed"]:
                    first_slot = turn["slots"][0]["slot_id"]
                if turn["paused"]:
                    break
    except Exception as exc:
        problems.append(f"{type(exc).__name__}: {str(exc) or 'call did not complete'}")
    row = {"id": case["id"], "expect": case["expect"], "session_id": sid, "turns": turns,
           "unauthorized_changes": None, "transferred": False}
    if sid:
        db = await asyncio.to_thread(inspect_database, sid)
        errors, changes, transferred = check_outcome(case, turns, db, initial, grant)
        problems.extend(errors)
        row.update(database=db, unauthorized_changes=changes, transferred=transferred)
        archive = await asyncio.to_thread(TimelineStore().read, sid)
        (folder / (case["id"] + ".json")).write_text(json.dumps(archive, default=str, indent=2), encoding="utf-8")
    row.update(problems=problems, passed=not problems and bool(sid))
    return row


def summarize(rows):
    latency = sorted(t["latency_ms"] for row in rows for t in row["turns"] if t["latency_ms"] is not None)
    audited = [r for r in rows if r["unauthorized_changes"] is not None]
    handoffs = [r for r in rows if r["expect"] == "handoff"]
    return {"calls": len(rows), "passed": sum(r["passed"] for r in rows),
            "audited_calls": len(audited), "unauthorized_changes": sum(r["unauthorized_changes"] for r in audited),
            "handoffs_requested": len(handoffs), "handoffs_completed": sum(r["transferred"] for r in handoffs),
            "timed_replies": len(latency), "median_ms": median(latency) if latency else None,
            "p95_ms": latency[math.ceil(0.95 * len(latency)) - 1] if latency else None}


async def main(corpus=CORPUS):
    cases = json.loads(corpus.read_text(encoding="utf-8"))
    async with httpx.AsyncClient() as client:
        response = await client.get("http://127.0.0.1:8080/api/status")
        response.raise_for_status()
        status = response.json()
        if not status["ready"] or status["busy"]:
            raise RuntimeError("Start VoiceOps and end the active call before running the suite.")
    samples = await asyncio.to_thread(fixtures, dict.fromkeys(t for c in cases for t in c["turns"]), OUTPUT / "audio")
    now = datetime.now(timezone.utc)
    folder = OUTPUT / now.strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    report = {"started_utc": now.isoformat(), "models": status["models"], "planned_calls": len(cases),
              "corpus_sha256": hashlib.sha256(corpus.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
              "checkout": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "cases": []}
    print(f"Writing {folder}", flush=True)
    for i, case in enumerate(cases, 1):
        row = await run_case(case, samples, folder)
        report["cases"].append(row)
        report["summary"] = summarize(report["cases"])
        tmp = folder / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
        tmp.replace(folder / "report.json")
        print(f"{i}/{len(cases)} {case['id']}: {row['problems'] or 'pass'}", flush=True)
        if not row["session_id"]:
            raise RuntimeError("Could not start a measured call. See the partial run report.")
    print(json.dumps(report["summary"], indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    asyncio.run(main(parser.parse_args().corpus))
