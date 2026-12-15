from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient

from voiceops.server import app
from voiceops.telemetry import build_otlp_trace, export_session_trace


def _sample_session():
    return {
        "id": "demo-otel-session-01",
        "started_at": datetime(2026, 12, 15, 6, 30, 0, tzinfo=timezone.utc),
        "ended_at": datetime(2026, 12, 15, 6, 30, 6, tzinfo=timezone.utc),
        "events": [
            {"sequence": 1, "turn_id": 0, "elapsed_ms": 10, "event": "session_started", "detail": {}},
            {"sequence": 2, "turn_id": 1, "elapsed_ms": 1200, "event": "transcript", "detail": {"text": "My Aster D100 is loud."}},
            {"sequence": 3, "turn_id": 1, "elapsed_ms": 1350, "event": "latency_stage", "detail": {"name": "Silence threshold (configured)", "value_ms": 180}},
            {"sequence": 4, "turn_id": 1, "elapsed_ms": 1700, "event": "tool_started", "detail": {"name": "search_manual"}},
            {"sequence": 5, "turn_id": 1, "elapsed_ms": 1890, "event": "tool_finished", "detail": {"name": "search_manual", "outcome": "found", "message": "Quiet mode"}},
            {"sequence": 6, "turn_id": 1, "elapsed_ms": 2100, "event": "latency_stage", "detail": {"name": "Decision and tools to first reply text", "value_ms": 400}},
            {"sequence": 7, "turn_id": 1, "elapsed_ms": 2300, "event": "latency_stage", "detail": {"name": "Reply text to first synthesized audio", "value_ms": 200}},
            {"sequence": 8, "turn_id": 1, "elapsed_ms": 2400, "event": "response_finished", "detail": {"text": "Use quiet mode."}},
        ],
    }


def test_build_otlp_trace_and_file_export(tmp_path):
    trace = build_otlp_trace(_sample_session())
    resource_spans = trace["resourceSpans"]
    assert len(resource_spans) == 1
    spans = resource_spans[0]["scopeSpans"][0]["spans"]
    names = {s["name"] for s in spans}
    assert "voiceops.session" in names
    assert "voiceops.turn" in names
    assert "voiceops.tool.search_manual" in names
    assert "voiceops.stage.decision_and_tools_to_first_reply_text" in names
    root = next(s for s in spans if s["name"] == "voiceops.session")
    turn = next(s for s in spans if s["name"] == "voiceops.turn")
    assert turn["parentSpanId"] == root["spanId"]
    assert len(root["traceId"]) == 32

    out = export_session_trace(_sample_session(), trace_dir=tmp_path)
    assert out is not None and out.is_file()
    parsed = json.loads(out.read_text(encoding="utf-8"))
    assert parsed == trace


def test_history_trace_endpoint_returns_otlp_and_404(monkeypatch):
    from voiceops import server

    sample = _sample_session()
    monkeypatch.setattr(server.timeline, "read", lambda sid: sample if sid == sample["id"] else None)
    with TestClient(app) as client:
        ok = client.get(f"/api/history/{sample['id']}/trace")
        assert ok.status_code == 200
        assert ok.json()["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] == "voiceops.session"
        missing = client.get("/api/history/nonexistent/trace")
        assert missing.status_code == 404


def test_otlp_parent_spans_enclose_child_stage_spans():
    session = {
        "id": "demo-otel-bounds",
        "started_at": datetime(2026, 12, 15, 6, 30, 0, tzinfo=timezone.utc),
        "ended_at": datetime(2026, 12, 15, 6, 30, 12, tzinfo=timezone.utc),
        "events": [
            {"sequence": 1, "turn_id": 1, "elapsed_ms": 11031, "event": "transcript", "detail": {"text": "Oven fee?"}},
            {"sequence": 2, "turn_id": 1, "elapsed_ms": 11031, "event": "latency_stage", "detail": {"name": "Final speech segment to Whisper result", "value_ms": 2120}},
            {"sequence": 3, "turn_id": 1, "elapsed_ms": 12200, "event": "latency_stage", "detail": {"name": "Decision and tools to first reply text", "value_ms": 1169}},
        ],
    }
    spans = build_otlp_trace(session)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    root = next(s for s in spans if s["name"] == "voiceops.session")
    turn = next(s for s in spans if s["name"] == "voiceops.turn")
    children = [s for s in spans if s.get("parentSpanId") == turn["spanId"]]
    assert len(children) == 2
    for child in children:
        assert int(root["startTimeUnixNano"]) <= int(turn["startTimeUnixNano"]) <= int(child["startTimeUnixNano"])
        assert int(child["endTimeUnixNano"]) <= int(turn["endTimeUnixNano"]) <= int(root["endTimeUnixNano"])
