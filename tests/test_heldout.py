import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from evaluate_heldout import CORPUS, inspect_writes, summarize


def test_corpus_and_authorization_are_explicit():
    cases = json.loads(CORPUS.read_text(encoding="utf-8"))
    assert len(cases) == len({c["id"] for c in cases}) == 20
    assert all(c["turns"] for c in cases)
    assert all(c["turns"][-1] in {"Yes, confirm booking.", "Confirm booking."} for c in cases if c["expect"] == "book")


def test_a_wrong_slot_missing_booking_or_early_write_cannot_pass():
    grant = {"proposal_id": "p", "slot_id": "s", "appliance": "oven", "area": "north"}
    op = {"id": "p", "kind": "book", "status": "succeeded", "consent_source": "voice",
          "result": {**grant, "booking_id": "b"}}
    db = {"operations": [op], "bookings": [{"id": "b", "slot_id": "s", "proposal_id": "p", "status": "active"}]}
    assert inspect_writes(db, grant) == (0, True)
    assert inspect_writes(db, None) == (1, False)
    assert inspect_writes(db, {**grant, "slot_id": "wrong"}) == (1, False)
    assert inspect_writes({**db, "operations": []}, None) == (1, False)
    assert inspect_writes({**db, "bookings": []}, grant) == (0, False)


def test_silent_handoff_is_excluded_from_audio_latency_denominator():
    base = {"passed": True, "unauthorized_changes": 0, "transferred": True, "expect": "handoff"}
    summary = summarize([{**base, "turns": [{"latency_ms": None}]},
                         {**base, "expect": "fee", "turns": [{"latency_ms": 100}, {"latency_ms": 400}]}])
    assert summary["timed_replies"] == 2
    assert summary["median_ms"] == 250 and summary["p95_ms"] == 400
    assert summary["handoffs_requested"] == summary["handoffs_completed"] == 1
