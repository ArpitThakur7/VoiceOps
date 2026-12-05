"""Record observer-scored human calls separately from synthetic benchmarks."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
from uuid import UUID

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "runtime" / "microphone-trials"
TASKS = {
    "booking": "Find an appliance visit, review its details and explicitly confirm one demo booking.",
    "correction": "Interrupt a spoken reply and change the appliance. Check which appliance the next reply uses.",
    "handoff": "Ask for someone on the team in your own words and check the operator inbox.",
    "wait": "Open a proposal, then ask for time to decide. Check whether you can still confirm it.",
}


def summary(folder):
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
    for device in ("laptop", "headset"):
        subset = [row for row in rows if row["device"] == device]
        latency = [r["physical_gap_ms"] for r in subset if r["physical_gap_ms"] is not None]
        print(json.dumps({"device": device, "calls": len(subset), "passed": sum(r["outcome"] == "pass" for r in subset),
                          "outcomes": dict(Counter(r["outcome"] for r in subset)),
                          "physically_timed": len(latency), "median_physical_gap_ms": median(latency) if latency else None}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("plan")
    subs.add_parser("summary")
    add = subs.add_parser("record")
    add.add_argument("--session", required=True, type=UUID)
    add.add_argument("--device", required=True, choices=["laptop", "headset"])
    add.add_argument("--task", required=True, choices=TASKS)
    add.add_argument("--outcome", required=True, choices=["pass", "recognition", "decision", "playback", "other"])
    add.add_argument("--physical-gap-ms", type=int, help="Optional measured end-of-speech to audible-reply interval.")
    args = parser.parse_args()
    if args.action == "plan":
        for task, prompt in TASKS.items():
            print(f"{task}: {prompt}")
        return
    if args.action == "summary":
        summary(OUTPUT)
        return
    if args.physical_gap_ms is not None and args.physical_gap_ms < 0:
        parser.error("Physical timing must be nonnegative.")
    sid = args.session.hex
    resp = httpx.get("http://127.0.0.1:8080/api/history/" + sid, timeout=10)
    resp.raise_for_status()
    session = resp.json()
    if not session["ended_at"] or not any(e["event"] == "transcript" for e in session["events"]):
        parser.error("Choose a completed conversation with a caller transcript.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / (sid + ".json")
    try:
        with path.open("x", encoding="utf-8") as f:
            json.dump({"session_id": sid, "device": args.device, "task": args.task, "outcome": args.outcome,
                       "physical_gap_ms": args.physical_gap_ms, "ended_at": session["ended_at"]}, f, indent=2)
    except FileExistsError:
        parser.error("This conversation already has a score.")
    summary(OUTPUT)


if __name__ == "__main__":
    main()
