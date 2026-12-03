"""Exercise real STT -> LLM -> TTS over WebRTC, without a microphone.

Start VoiceOps first. Generated input, received audio and the report stay in runtime/.
"""
import asyncio
from contextlib import suppress
from fractions import Fraction
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import wave

from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame, AudioResampler
import httpx
from kokoro_onnx import Kokoro
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "runtime" / "checks"
PHRASE = "Hello, my washing machine is leaking. Can you help me?"


class FixtureTrack(AudioStreamTrack):
    def __init__(self, samples):
        super().__init__()
        self.samples = samples
        self.position = 0
        self.timestamp = 0
        self.started = None
        self.speak = asyncio.Event()
        self.finished_at = None

    async def recv(self):
        if self.started is None:
            self.started = time.monotonic()
        await asyncio.sleep(max(0, self.started + self.timestamp / 48000 - time.monotonic()))
        data = np.zeros(960, dtype=np.int16)
        if self.speak.is_set() and self.position < len(self.samples):
            chunk = self.samples[self.position:self.position + 960]
            data[:len(chunk)] = chunk
            self.position += len(chunk)
            if self.position == len(self.samples):
                self.finished_at = time.monotonic()
        frame = AudioFrame.from_ndarray(data.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = 48000
        frame.pts = self.timestamp
        frame.time_base = Fraction(1, 48000)
        self.timestamp += 960
        return frame


def make_fixture():
    model = Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
    samples, rate = model.create(PHRASE, voice="af_heart", lang="en-us")
    samples = np.interp(np.arange(round(len(samples) * 48000 / rate)) * rate / 48000,
                        np.arange(len(samples)), samples)
    return (np.clip(samples, -1, 1) * 32767).astype(np.int16)


def save_wav(path, chunks, rate=48000):
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(b"".join(chunks))


async def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    samples = await asyncio.to_thread(make_fixture)
    save_wav(OUTPUT / "input.wav", [samples.tobytes()])
    microphone = FixtureTrack(samples)
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    peer.addTrack(microphone)
    channel = peer.createDataChannel("voiceops")
    events, audio, receive_tasks = [], [], []
    greeting_done = asyncio.Event()
    reply_done = asyncio.Event()
    reply_started_at = None
    response_audio_at = None
    session_id = None

    @channel.on("message")
    def message(raw):
        nonlocal reply_started_at
        event = json.loads(raw)
        if event.get("type") != "voiceops":
            return
        events.append(event)
        name = event.get("event")
        if name != "response_delta":
            print(json.dumps(event), flush=True)
        if name == "error":
            greeting_done.set()
            reply_done.set()
        if name == "response_started" and event.get("turn_id", 0) > 0:
            reply_started_at = time.monotonic()
        if name == "bot_stopped":
            if microphone.speak.is_set() and reply_started_at:
                reply_done.set()
            else:
                greeting_done.set()

    @peer.on("track")
    def track_received(track):
        async def consume():
            nonlocal response_audio_at
            resampler = AudioResampler(format="s16", layout="mono", rate=48000)
            while True:
                frame = await track.recv()
                for converted in resampler.resample(frame):
                    chunk = converted.to_ndarray().flatten()
                    audio.append(chunk.tobytes())
                    if reply_started_at and response_audio_at is None and np.max(np.abs(chunk.astype(np.int32))) > 500:
                        response_audio_at = time.monotonic()
        receive_tasks.append(asyncio.create_task(consume()))

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8080", timeout=120) as client:
        try:
            await peer.setLocalDescription(await peer.createOffer())
            response = await client.post("/api/offer", json={"sdp": peer.localDescription.sdp, "type": "offer"})
            response.raise_for_status()
            answer = response.json()
            session_id = answer["session_id"]
            duplicate = await client.post("/api/offer", json={"sdp": peer.localDescription.sdp, "type": "offer"})
            assert duplicate.status_code == 409, "A second session was admitted"
            await peer.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))
            await asyncio.wait_for(greeting_done.wait(), 45)
            microphone.speak.set()
            await asyncio.wait_for(reply_done.wait(), 90)
            await asyncio.sleep(0.3)
            transcript = " ".join(e.get("text", "") for e in events if e["event"] == "transcript")
            reply = "".join(e.get("text", "") for e in events if e["event"] == "response_delta")
            assert "washing" in transcript.lower() and "leaking" in transcript.lower(), transcript
            assert len(reply.strip()) > 10, reply
            assert response_audio_at is not None, "No audible response received"
            assert response_audio_at > microphone.finished_at, "Response audio timing included the greeting"
            assert not [e for e in events if e["event"] == "error"], events
            report = {"checked_at": datetime.now(timezone.utc).isoformat(),
                      "input": PHRASE, "transcript": transcript, "response": reply,
                      "end_of_input_to_first_response_audio_ms": round((response_audio_at - microphone.finished_at) * 1000),
                      "received_audio_seconds": sum(len(chunk) for chunk in audio) / 96000,
                      "passed": True, "method": "Synthetic Kokoro input via aiortc; real local models"}
            (OUTPUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2), flush=True)
        finally:
            if session_id:
                response = await client.delete(f"/api/sessions/{session_id}")
                response.raise_for_status()
            await peer.close()
            for task in receive_tasks:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task
            if audio:
                save_wav(OUTPUT / "received.wav", audio)
            status = (await client.get("/api/status")).json()
            assert not status["busy"], "Session was not released"


if __name__ == "__main__":
    asyncio.run(main())
