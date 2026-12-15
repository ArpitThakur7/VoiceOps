"""OpenTelemetry (OTLP/JSON v1) trace builder and optional file exporter for VoiceOps sessions."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re


def _to_unix_ns(value) -> int:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    elif isinstance(value, str) and value:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = datetime.now(timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def _hex_id(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:length]


def _attr(key: str, value) -> dict:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _stage_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "stage"


def build_otlp_trace(session: dict) -> dict:
    """Convert a TimelineStore session record into an OTLP/JSON v1 resourceSpans trace."""
    session_id = str(session["id"])
    events = list(session.get("events") or [])
    trace_id = _hex_id(f"voiceops:trace:{session_id}", 32)
    root_span_id = _hex_id(f"voiceops:root:{session_id}", 16)
    base_ns = _to_unix_ns(session.get("started_at"))
    max_elapsed_ms = max((int(e.get("elapsed_ms") or 0) for e in events), default=1)
    if session.get("ended_at"):
        end_ns = max(_to_unix_ns(session["ended_at"]), base_ns + max_elapsed_ms * 1_000_000)
    else:
        end_ns = base_ns + max(max_elapsed_ms, 1) * 1_000_000

    turns: dict[int, list[dict]] = defaultdict(list)
    for event in events:
        turns[int(event.get("turn_id") or 0)].append(event)

    spans = [{
        "traceId": trace_id,
        "spanId": root_span_id,
        "name": "voiceops.session",
        "kind": 1,
        "startTimeUnixNano": str(base_ns),
        "endTimeUnixNano": str(end_ns),
        "attributes": [
            _attr("voiceops.session_id", session_id),
            _attr("voiceops.event_count", len(events)),
            _attr("voiceops.turn_count", len(turns)),
        ],
        "status": {"code": 1},
    }]

    for turn_id in sorted(turns):
        turn_events = turns[turn_id]
        turn_span_id = _hex_id(f"voiceops:turn:{session_id}:{turn_id}", 16)
        turn_start_ms = min(int(e.get("elapsed_ms") or 0) for e in turn_events)
        turn_end_ms = max(int(e.get("elapsed_ms") or 0) for e in turn_events)
        turn_start_ns = base_ns + turn_start_ms * 1_000_000
        turn_end_ns = max(base_ns + turn_end_ms * 1_000_000, turn_start_ns + 1_000_000)
        turn_attrs = [_attr("voiceops.turn_id", turn_id)]
        turn_status = {"code": 1}
        turn_otel_events = []

        open_tools: dict[str, list[dict]] = defaultdict(list)
        child_spans = []
        for idx, item in enumerate(turn_events):
            ev = str(item.get("event") or "")
            detail = item.get("detail") or {}
            ev_ms = int(item.get("elapsed_ms") or 0)
            ev_ns = base_ns + ev_ms * 1_000_000
            seq = item.get("sequence", idx)

            if ev == "transcript" and detail.get("text"):
                turn_attrs.append(_attr("voiceops.user_transcript", detail["text"]))
            elif ev == "response_interrupted":
                turn_attrs.append(_attr("voiceops.interrupted", True))
                turn_otel_events.append({
                    "timeUnixNano": str(ev_ns),
                    "name": "response_interrupted",
                    "attributes": [_attr("voiceops.generated_text", detail.get("generated_text") or "")],
                })
            elif ev in {"error", "booking_error"}:
                turn_status = {"code": 2, "message": str(detail.get("message") or ev)}
            elif ev == "latency_stage" and detail.get("name") is not None:
                stage_name = str(detail["name"])
                value_ms = max(0, int(detail.get("value_ms") or 0))
                dur_ns = value_ms * 1_000_000
                span_start = max(base_ns, ev_ns - dur_ns)
                span_end = max(span_start + max(dur_ns, 1_000), ev_ns)
                child_spans.append({
                    "traceId": trace_id,
                    "spanId": _hex_id(f"voiceops:stage:{session_id}:{seq}", 16),
                    "parentSpanId": turn_span_id,
                    "name": f"voiceops.stage.{_stage_slug(stage_name)}",
                    "kind": 1,
                    "startTimeUnixNano": str(span_start),
                    "endTimeUnixNano": str(span_end),
                    "attributes": [
                        _attr("voiceops.stage.name", stage_name),
                        _attr("voiceops.stage.value_ms", value_ms),
                    ],
                    "status": {"code": 1},
                })
            elif ev == "tool_started":
                open_tools[str(detail.get("name") or "tool")].append(item)
            elif ev == "tool_finished":
                tool_name = str(detail.get("name") or "tool")
                started = open_tools[tool_name].pop(0) if open_tools[tool_name] else None
                t_start_ms = int(started.get("elapsed_ms") or ev_ms) if started else ev_ms
                t_start_ns = base_ns + t_start_ms * 1_000_000
                t_end_ns = max(ev_ns, t_start_ns + 1_000)
                outcome = str(detail.get("outcome") or "ok")
                child_spans.append({
                    "traceId": trace_id,
                    "spanId": _hex_id(f"voiceops:tool:{session_id}:{seq}", 16),
                    "parentSpanId": turn_span_id,
                    "name": f"voiceops.tool.{_stage_slug(tool_name)}",
                    "kind": 1,
                    "startTimeUnixNano": str(t_start_ns),
                    "endTimeUnixNano": str(t_end_ns),
                    "attributes": [
                        _attr("voiceops.tool.name", tool_name),
                        _attr("voiceops.tool.outcome", outcome),
                        _attr("voiceops.tool.message", detail.get("message") or ""),
                    ],
                    "status": {"code": 2 if outcome == "error" else 1},
                })
            elif ev == "handoff_requested":
                child_spans.append({
                    "traceId": trace_id,
                    "spanId": _hex_id(f"voiceops:handoff:{session_id}:{seq}", 16),
                    "parentSpanId": turn_span_id,
                    "name": "voiceops.handoff",
                    "kind": 1,
                    "startTimeUnixNano": str(ev_ns),
                    "endTimeUnixNano": str(ev_ns + 1_000_000),
                    "attributes": [_attr("voiceops.handoff.reason", detail.get("reason") or detail.get("message") or "")],
                    "status": {"code": 1},
                })

        if child_spans:
            turn_start_ns = min(turn_start_ns, *(int(span["startTimeUnixNano"]) for span in child_spans))
            turn_end_ns = max(turn_end_ns, *(int(span["endTimeUnixNano"]) for span in child_spans))
        turn_span = {
            "traceId": trace_id,
            "spanId": turn_span_id,
            "parentSpanId": root_span_id,
            "name": "voiceops.greeting" if turn_id == 0 else "voiceops.turn",
            "kind": 1,
            "startTimeUnixNano": str(turn_start_ns),
            "endTimeUnixNano": str(turn_end_ns),
            "attributes": turn_attrs,
            "status": turn_status,
        }
        if turn_otel_events:
            turn_span["events"] = turn_otel_events
        spans.append(turn_span)
        spans.extend(child_spans)

    if len(spans) > 1:
        max_child_end = max(int(span["endTimeUnixNano"]) for span in spans[1:])
        spans[0]["endTimeUnixNano"] = str(max(int(spans[0]["endTimeUnixNano"]), max_child_end))

    return {
        "resourceSpans": [{
            "resource": {
                "attributes": [
                    _attr("service.name", "voiceops"),
                    _attr("service.version", "0.1.0"),
                    _attr("deployment.environment", "local"),
                ],
            },
            "scopeSpans": [{
                "scope": {"name": "voiceops.pipeline", "version": "1.0.0"},
                "spans": spans,
            }],
        }]
    }


def export_session_trace(session: dict, trace_dir: str | Path | None = None) -> Path | None:
    """Write an OTLP/JSON trace file when VOICEOPS_TRACE_DIR or trace_dir is provided."""
    target_dir = trace_dir or os.environ.get("VOICEOPS_TRACE_DIR", "").strip()
    if not target_dir or not session:
        return None
    out_dir = Path(target_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{session['id']}.otel.json"
    out_file.write_text(json.dumps(build_otlp_trace(session), indent=2) + "\n", encoding="utf-8")
    return out_file
