import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import microphone_trials as trial


def test_only_completed_unique_trials_are_scored_and_missing_audio_is_excluded(tmp_path, monkeypatch, capsys):
    sid = "a" * 32
    monkeypatch.setattr(trial, "OUTPUT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["trial", "record", "--session", sid, "--device", "headset",
                                      "--task", "handoff", "--outcome", "pass"])
    data = {"ended_at": None, "events": [{"event": "transcript"}]}
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(200, json=data, request=httpx.Request("GET", url)))
    with pytest.raises(SystemExit):
        trial.main()
    assert not list(tmp_path.iterdir())
    data["ended_at"] = "2026-01-01"
    trial.main()
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(r["device"], r["calls"]) for r in rows] == [("laptop", 0), ("headset", 1)]
    assert rows[1]["physically_timed"] == 0 and rows[1]["median_physical_gap_ms"] is None
    with pytest.raises(SystemExit):
        trial.main()
