import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from voiceops.pipeline import bounded_messages, BrowserEvents
from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame
from voiceops.server import SessionManager, app


@pytest.mark.asyncio
async def test_concurrent_session_admission():
    manager = SessionManager()
    results = await asyncio.gather(manager.reserve(), manager.reserve(), return_exceptions=True)
    assert sum(isinstance(result, str) for result in results) == 1
    rejected = next(result for result in results if isinstance(result, HTTPException))
    assert rejected.status_code == 409
    first = manager.session_id
    await manager.stop("stale-session")
    assert manager.session_id == first
    await manager.stop(first)
    assert await manager.reserve() != first


def test_context_preserves_system_and_latest_request_with_bounded_size():
    messages = [{"role": "system", "content": "Follow the current user request."}]
    messages.extend({"role": "user", "content": f"Turn {i} " + "word " * 500} for i in range(40))
    bounded = bounded_messages(messages)
    assert bounded[0] == messages[0]
    assert bounded[-1]["content"] == messages[-1]["content"][-1500:]
    assert sum(len(message["content"]) for message in bounded[1:]) <= 7000
    assert len(messages) == 41


def test_remote_origin_cannot_control_local_session():
    with TestClient(app) as client:
        response = client.delete("/api/sessions/anything", headers={"Origin": "https://example.com"})
        assert response.status_code == 403


def test_stage_timing_is_owned_by_the_current_reply_and_acknowledged_once():
    from voiceops.dialogue import Dialogue
    times = [0.0]
    events = []
    d = Dialogue(events.append, clock=lambda: times[0])
    d.user_started()
    d.speech_ended_at, d.recognized_at, d.quiet_window_ms = 1.0, 1.2, 200
    times[0] = 1.3
    rid = d.begin_response("check the oven")
    times[0] = 1.7
    d.token(rid, "One moment.")
    times[0] = 2.0
    d.output_audio(rid)
    times[0] = 2.1
    d.receiver_ack(rid - 1)
    d.receiver_ack(rid)
    d.receiver_ack(rid)
    assert [e["value_ms"] for e in events if e["event"] == "latency_stage"] == [200, 200, 100, 400, 300, 100]


def test_offer_requires_valid_sdp_shape():
    with TestClient(app) as client:
        response = client.post("/api/offer", json={"type": "answer", "sdp": "short"})
        assert response.status_code == 422


@pytest.mark.asyncio
async def test_speech_events_are_unique_across_pipeline_directions():
    events = []
    observer = BrowserEvents(SimpleNamespace(send_app_message=events.append))
    for frame in (BotStartedSpeakingFrame(), BotStartedSpeakingFrame(),
                  BotStoppedSpeakingFrame(), BotStoppedSpeakingFrame()):
        await observer.on_push_frame(SimpleNamespace(frame=frame))
    assert [event["event"] for event in events] == ["bot_started", "bot_stopped"]


def test_whisper_cache_keeps_single_model_on_language_switch(monkeypatch):
    from voiceops import pipeline
    loaded = []

    class FakeWhisper:
        def __init__(self, path, **kwargs):
            self.path = path
            self.supported_languages = {"en", "hi"}
            loaded.append(path)

        def transcribe(self, *args, **kwargs):
            return ([], None)

    monkeypatch.setattr(pipeline, "WhisperModel", FakeWhisper)
    monkeypatch.setattr(pipeline, "_WHISPER_CACHE", {})
    monkeypatch.setenv("VOICEOPS_WHISPER_DEVICE", "cpu")
    pipeline._get_whisper_engine("model-en", True)
    assert list(pipeline._WHISPER_CACHE) == ["model-en"]
    pipeline._get_whisper_engine("model-multi", False)
    assert list(pipeline._WHISPER_CACHE) == ["model-multi"]
    assert loaded == ["model-en", "model-multi"]


@pytest.mark.asyncio
async def test_session_manager_stop_clears_session_even_when_disconnect_errors():
    manager = SessionManager()
    sid = await manager.reserve()

    class BrokenConnection:
        async def disconnect(self):
            raise RuntimeError("transport failed")

    class BrokenWorkflow:
        dialogue = SimpleNamespace(emit=lambda *a, **kw: None)

        async def close(self):
            raise RuntimeError("workflow failed")

    manager.connection = BrokenConnection()
    manager.workflow = BrokenWorkflow()
    await manager.stop(sid)
    assert manager.session_id is None
    assert await manager.reserve() != sid


def test_label_photo_non_windows_raises_runtime_error(monkeypatch):
    from io import BytesIO
    from PIL import Image
    from voiceops import label_photo

    buf = BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="PNG")
    monkeypatch.setattr(label_photo.os, "name", "posix")
    with pytest.raises(RuntimeError, match="Windows OCR is unavailable"):
        label_photo.read_label(buf.getvalue())
