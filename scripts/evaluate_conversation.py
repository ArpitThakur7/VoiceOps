"""Real-model WebRTC evaluation: barge-in, spoken correction, memory, and reconnect.

Run while VoiceOps is running. No real microphone or customer audio is used.
"""
import argparse
import asyncio
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import time

from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame, AudioResampler
import httpx
from kokoro_onnx import Kokoro
import numpy as np
from voiceops.evaluation import word_error_rate

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "runtime" / "evaluations"
REQUEST = "My washing machine is leaking. Please tell me what information you need."
CORRECTION = "Sorry, I meant my dishwasher, not my washing machine. Which appliance did I say?"
FOLLOW_UP = "What appliance are we discussing now?"
FRESH = "My oven is broken. What appliance am I asking about?"


def fixtures():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    model = None
    result = {}
    for text in (REQUEST, CORRECTION, FOLLOW_UP, FRESH):
        path = OUTPUT / (hashlib.sha256(("kokoro-v1-af_heart:" + text).encode()).hexdigest()[:20] + ".npy")
        if path.exists():
            result[text] = np.load(path)
            continue
        model = model or Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
        samples, rate = model.create(text, voice="af_heart", lang="en-us")
        samples = np.interp(np.arange(round(len(samples) * 48000 / rate)) * rate / 48000,
                            np.arange(len(samples)), samples)
        result[text] = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
        np.save(path, result[text])
    return result


@dataclass
class Utterance:
    samples: np.ndarray
    started: float | None = None
    ended: float | None = None
    offset: int = 0


class Microphone(AudioStreamTrack):
    def __init__(self):
        super().__init__()
        self.utterance = None
        self.timestamp = 0
        self.started = None

    def say(self, samples):
        assert self.utterance is None or self.utterance.ended, "Overlapping fixture inputs"
        self.utterance = Utterance(samples)
        return self.utterance

    async def recv(self):
        self.started = self.started or time.monotonic()
        await asyncio.sleep(max(0, self.started + self.timestamp / 48000 - time.monotonic()))
        chunk = np.zeros(960, dtype=np.int16)
        utterance = self.utterance
        if utterance and utterance.ended is None:
            utterance.started = utterance.started or time.monotonic()
            data = utterance.samples[utterance.offset:utterance.offset + 960]
            chunk[:len(data)] = data
            utterance.offset += len(data)
            if utterance.offset == len(utterance.samples):
                utterance.ended = time.monotonic()
        frame = AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
        frame.pts, frame.sample_rate, frame.time_base = self.timestamp, 48000, Fraction(1, 48000)
        self.timestamp += 960
        return frame


class Peer:
    def __init__(self, audio_sink=None, *, language="en"):
        self.language = language
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.mic = Microphone()
        self.pc.addTrack(self.mic)
        self.channel = self.pc.createDataChannel("voiceops")
        self.events, self.audio_levels, self.tasks = [], [], []
        self.changed = asyncio.Event()
        self.client = httpx.AsyncClient(base_url="http://127.0.0.1:8080", timeout=90)
        self.session_id = None

        @self.channel.on("message")
        def receive(raw):
            event = json.loads(raw)
            if event.get("type") == "voiceops":
                self.events.append({**event, "received_at": time.monotonic()})
                if event["event"] in {"transcript", "response_interrupted", "bot_started", "bot_stopped", "error"}:
                    print(json.dumps(event), flush=True)
                self.changed.set()

        @self.pc.on("track")
        def track_received(track):
            async def consume():
                resampler = AudioResampler(format="s16", layout="mono", rate=48000)
                while True:
                    frame = await track.recv()
                    for converted in resampler.resample(frame):
                        samples = converted.to_ndarray().astype(np.float32)
                        rms = float(np.sqrt(np.mean(samples ** 2)))
                        received = time.monotonic()
                        self.audio_levels.append((received, rms))
                        if audio_sink is not None:
                            audio_sink(received, converted.to_ndarray().reshape(-1).copy())
                        self.changed.set()
            self.tasks.append(asyncio.create_task(consume()))

    async def wait(self, predicate, timeout=60):
        async with asyncio.timeout(timeout):
            while True:
                self.changed.clear()
                errors = [e for e in self.events if e["event"] == "error"]
                assert not errors, errors
                result = predicate()
                if result:
                    return result
                await self.changed.wait()

    async def event(self, name, after=0, **fields):
        return await self.wait(lambda: next((e for e in self.events[after:]
            if e["event"] == name and all(e.get(key) == value for key, value in fields.items())), None))

    async def __aenter__(self):
        try:
            await self.pc.setLocalDescription(await self.pc.createOffer())
            reply = await self.client.post("/api/offer", json={"sdp": self.pc.localDescription.sdp,
                                                              "type": "offer", "language": self.language})
            reply.raise_for_status()
            answer = reply.json()
            self.session_id = answer["session_id"]
            await self.pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))
            await self.event("bot_stopped", turn_id=0)
            return self
        except BaseException:
            await self.close()
            raise

    async def close(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / "last-session-events.json").write_text(json.dumps(self.events, indent=2), encoding="utf-8")
        try:
            if self.session_id:
                reply = await self.client.delete(f"/api/sessions/{self.session_id}")
                reply.raise_for_status()
                self.session_id = None
        finally:
            await self.pc.close()
            for task in self.tasks:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task
            status = (await self.client.get("/api/status")).json()
            await self.client.aclose()
            assert not status["busy"], "Server retained a closed session"

    async def __aexit__(self, *args):
        await self.close()

    def response(self, response_id):
        return "".join(e.get("text", "") for e in self.events
                       if e["event"] == "response_delta" and e.get("response_id") == response_id)

    async def finish_response(self, after, utterance):
        start = await self.event("response_started", after)
        response_id = start["response_id"]
        await self.event("response_finished", after, response_id=response_id)
        await self.event("bot_stopped", after, response_id=response_id)
        audible = [timestamp for timestamp, rms in self.audio_levels
                   if timestamp >= start["received_at"] and rms > 120]
        assert audible, "No decoded response audio"
        assert utterance.ended is not None
        latency = round((audible[0] - utterance.ended) * 1000)
        assert latency > 0, "Audio timing included an earlier response"
        return start, self.response(response_id), latency


async def trial(samples, index):
    async with Peer() as peer:
        before_noise = len(peer.events)
        peer.mic.say(samples[REQUEST][:3840])  # 80 ms speech burst, below VAD start threshold.
        await asyncio.sleep(0.8)
        assert not [e for e in peer.events[before_noise:] if e["event"] == "user_started"], "Short burst triggered a turn"
        after = len(peer.events)
        peer.mic.say(samples[REQUEST])
        started = await peer.event("response_started", after)
        old_id = started["response_id"]
        await peer.event("bot_started", after, response_id=old_id)
        await peer.wait(lambda: any(t >= started["received_at"] and rms > 120 for t, rms in peer.audio_levels))
        await asyncio.sleep(0.35)
        before_correction = len(peer.events)
        correction = peer.mic.say(samples[CORRECTION])
        interrupted = await peer.event("response_interrupted", before_correction, response_id=old_id)
        corrected, reply, correction_latency = await peer.finish_response(before_correction, correction)
        assert corrected["turn_id"] == 2, "A sentence pause split a single intended utterance"
        assert "dishwasher" in reply.lower(), f"Correction not reflected: {reply}"
        assert "let me check" not in reply.lower(), f"Unsupported action implied: {reply}"
        assert not [e for e in peer.events if e["sequence"] > interrupted["sequence"]
                    and e.get("response_id") == old_id and e["event"] == "response_delta"], "Stale text after interruption"
        old_audio = [t for t, rms in peer.audio_levels
                     if correction.started <= t < corrected["received_at"] and rms > 120]
        silence_start = max(old_audio, default=correction.started)
        stop_ms = round((silence_start - correction.started) * 1000)
        assert stop_ms < 1000, f"Old audio persisted for {stop_ms} ms"
        assert corrected["received_at"] - silence_start > 0.3, "No sustained silence after interruption"
        # A follow-up must retain the corrected detail rather than reverting to the first request.
        after = len(peer.events)
        follow_up = peer.mic.say(samples[FOLLOW_UP])
        _, memory_reply, follow_up_latency = await peer.finish_response(after, follow_up)
        assert "dishwasher" in memory_reply.lower(), f"Corrected detail was lost: {memory_reply}"
        assert "let me check" not in memory_reply.lower(), f"Unsupported action implied: {memory_reply}"
        transcripts = [e["text"] for e in peer.events if e["event"] == "transcript"]
        assert len(transcripts) == 3, transcripts
        errors = [word_error_rate(reference, actual) for reference, actual
                  in zip((REQUEST, CORRECTION, FOLLOW_UP), transcripts)]
        assert max(errors) <= 0.2, f"Transcription errors: {errors}"
        report = {"trial": index, "barge_in_to_last_old_audio_ms": stop_ms,
                  "correction_response_ms": correction_latency, "follow_up_response_ms": follow_up_latency,
                  "correction_reply": reply, "follow_up_reply": memory_reply,
                  "transcript_word_error_rates": errors, "short_burst_ignored": True,
                  "passed": True}
        (OUTPUT / f"trial-{index}-events.json").write_text(json.dumps(peer.events, indent=2), encoding="utf-8")
        return report


async def reconnect_check(samples):
    async with Peer() as peer:
        after = len(peer.events)
        peer.mic.say(samples[REQUEST])
        await peer.event("response_started", after)
        # Close while response generation or synthesis is active.
    async with Peer() as peer:
        after = len(peer.events)
        utterance = peer.mic.say(samples[FRESH])
        start, reply, latency = await peer.finish_response(after, utterance)
        assert start["turn_id"] == 1, "New session inherited old turns"
        assert "oven" in reply.lower() and "dishwasher" not in reply.lower(), reply
        state = [e for e in peer.events if e["event"] == "conversation_state"][-1]
        assert state["appliance"] == "oven"
        return {"passed": True, "new_session_reply": reply, "response_ms": latency}


async def main(repeats):
    samples = await asyncio.to_thread(fixtures)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "trials": [], "passed": False,
              "conditions": "Windows, RTX 4050 6 GB, 16 GB RAM; synthetic af_heart inputs; local aiortc WebRTC; PCM RMS > 120",
              "limitations": "Small development suite; not human microphone, accent/noise coverage, browser playback, or production benchmarks"}
    try:
        for i in range(1, repeats + 1):
            result = await trial(samples, i)
            report["trials"].append(result)
            print(json.dumps(result), flush=True)
        report["reconnect"] = await reconnect_check(samples)
        latencies = [trial[key] for trial in report["trials"] for key in ("correction_response_ms", "follow_up_response_ms")]
        stop_times = [trial["barge_in_to_last_old_audio_ms"] for trial in report["trials"]]
        report["summary"] = {"response_samples": len(latencies), "response_p50_ms": round(float(np.percentile(latencies, 50))),
                             "response_p95_ms": round(float(np.percentile(latencies, 95))),
                             "interruption_samples": len(stop_times), "interruption_max_ms": max(stop_times)}
        report["summary"]["mean_utterance_wer"] = float(np.mean([value for trial in report["trials"]
                                                               for value in trial["transcript_word_error_rates"]]))
        report["passed"] = True
    except BaseException as error:
        report["failure"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        (OUTPUT / "phase2-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 11))
    asyncio.run(main(parser.parse_args().repeats))
