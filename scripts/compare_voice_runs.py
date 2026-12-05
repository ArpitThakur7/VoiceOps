"""Compare scored runs of the same frozen corpus and export only compact evidence."""
import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median


def timings(samples):
    if not samples:
        return {"n": 0, "median_ms": None, "p95_ms": None}
    values = sorted(samples)
    return {"n": len(values), "median_ms": median(values), "p95_ms": values[ceil(.95 * len(values)) - 1]}


def compare(baseline, candidate):
    if baseline["corpus_sha256"] != candidate["corpus_sha256"] or baseline["models"] != candidate["models"]:
        raise ValueError("Comparison requires the same corpus and configured models.")
    previous = {c["id"]: c for c in baseline["cases"]}
    rows = candidate["cases"]
    if len(rows) != len(previous) or {c["id"] for c in rows} != set(previous):
        raise ValueError("Comparison requires a complete set of unique calls.")
    cases, before, after = [], [], []
    for row in rows:
        prior = previous[row["id"]]["measured_ms"]
        latency = [t["latency_ms"] for t in row["turns"] if t["latency_ms"] is not None]
        # Keep the same set of spoken turns; a correct silent transfer has no reply latency.
        if len(prior) == len(latency) and len(row["turns"]) and row["passed"] and previous[row["id"]]["passed"]:
            before.extend(prior)
            after.extend(latency)
        cases.append({"id": row["id"], "passed": row["passed"], "problems": row["problems"], "measured_ms": latency})
    return {"corpus_sha256": candidate["corpus_sha256"], "models": candidate["models"],
            "started_utc": candidate["started_utc"], "baseline": baseline["summary"], "candidate": candidate["summary"],
            "matched_successful_spoken_turns": {"baseline": timings(before), "candidate": timings(after)}, "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = compare(*(json.loads(p.read_text(encoding="utf-8")) for p in (args.baseline, args.candidate)))
    if args.out:
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("baseline", "candidate", "matched_successful_spoken_turns")}, indent=2))
