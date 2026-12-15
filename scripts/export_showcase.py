"""Export anonymized showcase conversations and OTLP traces for the static Replay UI."""
from __future__ import annotations

import json
from pathlib import Path

from voiceops.config import ROOT
from voiceops.database import start_database, stop_database
from voiceops.telemetry import build_otlp_trace
from voiceops.timeline import TimelineStore

SHOWCASE_DIR = ROOT / "apps/web/public/showcase"

CURATED = [
    ("cf3432006633454589481faca5c07f72", "Booking flow · Oven diagnostic confirmation (EN)"),
    ("6aaef02a383e4c9c817503620784519a", "Manual citation & operator handoff · Aster D100 (EN)"),
    ("2fc584e00e2d4333a5571b9e49073999", "Bilingual Hindi/Hinglish diagnostic & slot lookup (HI)"),
]


def serialize_session(row: dict, label: str) -> dict:
    return {
        "id": row["id"],
        "label": label,
        "started_at": row["started_at"].isoformat() if hasattr(row["started_at"], "isoformat") else row["started_at"],
        "ended_at": row["ended_at"].isoformat() if hasattr(row["ended_at"], "isoformat") else row["ended_at"],
        "events": row["events"],
    }


def main():
    started = start_database()
    try:
        store = TimelineStore()
        SHOWCASE_DIR.mkdir(parents=True, exist_ok=True)
        index = []
        for session_id, label in CURATED:
            saved = store.read(session_id)
            if not saved:
                raise RuntimeError(f"Showcase session {session_id} not found in timeline store.")
            payload = serialize_session(saved, label)
            trace = build_otlp_trace(payload)
            (SHOWCASE_DIR / f"{session_id}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            (SHOWCASE_DIR / f"{session_id}.otel.json").write_text(json.dumps(trace, indent=2) + "\n", encoding="utf-8")
            index.append({
                "id": payload["id"],
                "label": label,
                "started_at": payload["started_at"],
                "ended_at": payload["ended_at"],
            })
        (SHOWCASE_DIR / "index.json").write_text(json.dumps({"sessions": index}, indent=2) + "\n", encoding="utf-8")
        print(f"Exported {len(index)} showcase sessions to {SHOWCASE_DIR}")
    finally:
        if started:
            stop_database()


if __name__ == "__main__":
    main()
