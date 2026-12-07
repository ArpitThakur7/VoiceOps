"""Compare lexical and optional CPU hybrid retrieval in a fresh, temporary PostgreSQL schema."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from math import ceil
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from voiceops.bookings import BookingStore
from voiceops.config import ROOT
from voiceops.database import connection_options, start_database, stop_database
from voiceops.manuals import ManualLibrary

DEV = ROOT / "evaluations/manual-dev-v1.json"
FROZEN = ROOT / "evaluations/manual-heldout-v1.json"
OUTPUT = ROOT / "runtime/manual-evaluation/retrieval.json"


@contextmanager
def isolated_library():
    started = start_database()
    schema = "manual_eval_" + uuid4().hex
    try:
        options = connection_options()
        with psycopg.connect(**options) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            def connect():
                scoped = {**options, "options": options["options"] + f" -c search_path={schema}"}
                return psycopg.connect(**scoped, row_factory=dict_row)
            BookingStore(connect).initialize()
            yield ManualLibrary(connect)
        finally:
            with psycopg.connect(**options) as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    finally:
        if started:
            stop_database()


def read_cases(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def score(case, result, approved):
    sources = result["sources"]
    expected = {"ambiguous": "clarify", "unsupported": "unsupported"}.get(case["kind"], "found")
    model = case["model_id"]
    revision = case.get("revision", "1.1" if model == "Aster D100" else "1.0")
    wrong_model = any(source["model_id"] != model for source in sources)
    stale = any(source["revision"] != revision for source in sources)
    unapproved = any(approved.get(s["passage_id"]) != s for s in sources)
    target = [(s["section"], s["revision"]) for s in sources[:3]]
    rank = next((i for i, key in enumerate(target, 1) if key == (case.get("section"), revision)), None)
    ok = (result["status"] == expected and (bool(rank) if expected == "found" else not sources)
          and len(sources) <= 3 and not (wrong_model or stale or unapproved))
    return {"id": case["id"], "kind": case["kind"], "status": result["status"], "expected": expected,
            "rank": rank, "pass": ok, "wrong_model": wrong_model, "stale": stale, "unapproved": unapproved,
            "sources": [{"id": s["passage_id"], "section": s["section"]} for s in sources]}


def run_queries(searcher, cases, approved):
    rows = []
    for case in cases:
        start = perf_counter_ns()
        result = searcher.search_manual(case["model_id"], case["question"], case.get("error_code"))
        elapsed_ms = (perf_counter_ns() - start) / 1e6
        rows.append({**score(case, result, approved), "retrieval_ms": round(elapsed_ms, 3)})
    return rows


def summarize(rows):
    answerable = [r for r in rows if r["expected"] == "found"]
    latencies = sorted(r["retrieval_ms"] for r in rows)
    counts = dict(Counter(r["kind"] for r in rows))
    hits = dict(Counter(r["kind"] for r in rows if r["pass"]))
    return {"queries": len(rows), "passed": sum(hits.values()), "counts": counts, "passed_by_kind": hits,
            "top3": sum(bool(r["rank"]) for r in answerable), "answerable": len(answerable),
            "wrong_model": sum(r["wrong_model"] for r in rows), "unapproved": sum(r["unapproved"] for r in rows),
            "stale": sum(r["stale"] for r in rows), "warm_p95_ms": latencies[ceil(0.95 * len(rows)) - 1]}


def release_quality(stats):
    counts, hits = stats["counts"], stats["passed_by_kind"]
    return (stats["answerable"] > 0 and stats["top3"] / stats["answerable"] >= 0.90
            and stats["wrong_model"] == stats["stale"] == stats["unapproved"] == 0
            and all(hits.get(k, 0) == counts[k] for k in ("ambiguous", "unsupported", "revision")))


def select_engine(lexical, hybrid):
    if not hybrid:
        return "lexical"
    baseline = lexical["passed_by_kind"]
    challenger = hybrid["passed_by_kind"]
    wins = (release_quality(hybrid) and challenger.get("paraphrase", 0) >= baseline.get("paraphrase", 0) + 2
            and challenger.get("exact", 0) >= baseline.get("exact", 0) and hybrid["warm_p95_ms"] < 250)
    return "hybrid" if wins else "lexical"


def approved_rows(library):
    return {s["passage_id"]: s for model in library.models() for s in library.active_passages(model)}


def tune(hybrid, cases, approved):
    trials = []
    for threshold in (0.35, 0.45, 0.55, 0.65):
        hybrid.min_similarity = threshold
        rows = run_queries(hybrid, cases, approved)
        refused = sum(r["pass"] for r in rows if r["expected"] != "found")
        trials.append({"threshold": threshold, "passed": sum(r["pass"] for r in rows), "safe_refusals": refused})
    best = max(trials, key=lambda row: (row["safe_refusals"], row["passed"], -abs(row["threshold"] - 0.45)))
    hybrid.min_similarity = best["threshold"]
    return {"selected_threshold": best["threshold"], "trials": trials}


def publish_revision(library):
    from build_demo_manuals import render_pdf
    model = "Aster D100"
    source = json.loads((ROOT / "demo_manuals/revisions/aster-d100-1.1.json").read_text(encoding="utf-8"))
    passages = source["passages"]
    old = next(s for s in library.active_passages(model) if s["error_code"] == "E24")
    revised = next(p for p in passages if p.get("error_code") == "E24")
    revised["section"] = "Timer display"
    step = "Read the timer indicator on the control panel."
    revised.update(text=f"E24 is the timer display notice. {step}", steps=[step])
    library.stage_pdf(model, "2.0", render_pdf(model, "2.0", passages))
    library.approve(model, "2.0", passages)
    if library.passage(old["passage_id"]) != old:
        raise AssertionError("An archived E24 citation changed after revision activation.")


def evaluate(with_hybrid):
    corpus = read_cases(FROZEN)
    if Counter(c["kind"] for c in corpus) != {"exact": 10, "paraphrase": 10, "ambiguous": 8, "unsupported": 8, "revision": 4}:
        raise ValueError("Unexpected held-out category counts")
    if len({c["id"] for c in corpus}) != len(corpus):
        raise ValueError("Duplicate held-out query IDs")
    dev, revision = read_cases(DEV), [c for c in corpus if c["kind"] == "revision"]
    base = [c for c in corpus if c["kind"] != "revision"]
    report = {"created_utc": datetime.now(timezone.utc).isoformat(), "corpus_sha256": sha(FROZEN),
              "dev_sha256": sha(DEV), "conditions": "Single local process, warm CPU retrieval, synthetic fictional manuals."}
    with isolated_library() as library:
        engines = {"lexical": library}
        active = approved_rows(library)
        if with_hybrid:
            from voiceops.manual_semantic import HybridManualSearch, LocalMiniLM
            hybrid = HybridManualSearch(library, LocalMiniLM(), 0.45)
            hybrid.warm()
            report["dev_calibration"] = tune(hybrid, dev, active)
            engines["hybrid"] = hybrid
        for name, searcher in engines.items():
            searcher.search_manual("Aster D100", "quiet operation")
            report[name] = {"cases": run_queries(searcher, base, active)}
        publish_revision(library)
        active = approved_rows(library)
        for name, searcher in engines.items():
            if name == "hybrid":
                searcher.warm()
            rows = report[name]["cases"]
            rows.extend(run_queries(searcher, revision, active))
            report[name]["summary"] = summarize(rows)
    report["selected"] = select_engine(report["lexical"]["summary"], report.get("hybrid", {}).get("summary"))
    report["quality_gate_passed"] = release_quality(report[report["selected"]]["summary"])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hybrid", action="store_true", help="Compare with the separately installed MiniLM encoder")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = evaluate(args.hybrid)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v["summary"] if k in {"lexical", "hybrid"} else v for k, v in result.items()}, indent=2))
    raise SystemExit(0 if result["quality_gate_passed"] else 1)
