"""Per-session turn ownership and observable interruption state (no persistence)."""
from collections.abc import Callable
from dataclasses import dataclass, field
import time
from voiceops.facts import update_appliance


@dataclass
class Response:
    id: int
    turn_id: int
    interrupted: bool = False
    generation_finished: bool = False
    text: str = ""
    first_token_at: float | None = None
    first_audio_at: float | None = None
    receiver_observed: bool = False
    sources: list[dict] = field(default_factory=list)
    on_first_text: Callable[[], None] | None = None

    def evidence(self):
        return {"sources": self.sources} if self.text and self.sources else {}


class Dialogue:
    def __init__(self, send, clock=time.monotonic, *, language="en"):
        self.send = send
        self.language = language
        self.reply_language = "hinglish" if language == "hinglish" else ("hi" if language == "hi" else "en")
        self.clock = clock
        self.started = clock()
        self.sequence = 0
        self.turn_id = 0
        self.response_counter = 0
        self.response: Response | None = None
        self.latest_user_text = ""
        self.paused = False
        self.appliance = None
        self.user_speaking = False
        self.speech_epoch = 0
        self.bot_speaking = False
        self.speech_ended_at = None
        self.recognized_at = None
        self.quiet_window_ms = None
        self.turn_ready_at = None
        self.interrupted_at = None
        self.interruptions = 0

    def emit(self, event, **payload):
        self.sequence += 1
        self.send({"type": "voiceops", "event": event, "sequence": self.sequence,
                   "turn_id": self.turn_id,
                   "elapsed_ms": round((self.clock() - self.started) * 1000), **payload})

    def snapshot(self):
        self.emit("conversation_state", revision=self.turn_id,
                  latest_user_text=self.latest_user_text, appliance=self.appliance,
                  interruptions=self.interruptions)

    def begin_response(self, text=None):
        if text is not None:
            self.turn_id += 1
            self.latest_user_text = text.strip()
            self.appliance = update_appliance(self.appliance, self.latest_user_text)
            self.emit("transcript", text=self.latest_user_text, role="user")
            self.turn_ready_at = self.clock()
            if self.speech_ended_at is not None and self.recognized_at is not None and self.recognized_at >= self.speech_ended_at:
                self.stage("Silence threshold (configured)", self.quiet_window_ms)
                self.stage("Final speech segment to Whisper result", round((self.recognized_at - self.speech_ended_at) * 1000))
                self.stage("Whisper result to turn ready", round((self.turn_ready_at - self.recognized_at) * 1000))
            self.snapshot()
        self.response_counter += 1
        self.response = Response(self.response_counter, self.turn_id)
        self.emit("response_started", response_id=self.response.id)
        return self.response.id

    def accepts(self, response_id):
        return bool(not self.paused and self.response and self.response.id == response_id and not self.response.interrupted)

    def interrupt(self, reason="user_speech"):
        response = self.response
        if not response or response.interrupted:
            return
        # A completed, silent response needs no cancellation notification.
        if response.generation_finished and not self.bot_speaking and response.first_audio_at is not None:
            response.interrupted = True
            return
        response.interrupted = True
        self.interrupted_at = self.clock()
        self.interruptions += 1
        self.emit("response_interrupted", response_id=response.id,
                  reason=reason, generated_text=response.text, **response.evidence())
        self.snapshot()

    def attach_sources(self, response_id, sources, on_first_text):
        if self.accepts(response_id) and not self.response.text:
            self.response.sources = [dict(source) for source in sources]
            self.response.on_first_text = on_first_text

    def mark_generation_started(self, response_id):
        """Record first-token synthesis readiness without exposing unspoken text yet."""
        if not self.accepts(response_id):
            return
        response = self.response
        if response.first_token_at is None:
            response.first_token_at = self.clock()
            if self.turn_ready_at is not None:
                self.stage("Decision and tools to first reply text", round((response.first_token_at - self.turn_ready_at) * 1000))
            self.timing("vad_stop_to_first_token_ms", response.first_token_at)

    def token(self, response_id, text):
        if not text or not self.accepts(response_id):
            return
        response = self.response
        first = not response.text
        self.mark_generation_started(response_id)
        response.text += text
        if first and response.on_first_text:
            response.on_first_text()
            response.on_first_text = None
        self.emit("response_delta", response_id=response_id, text=text, **(response.evidence() if first else {}))

    def finish_generation(self, response_id):
        if self.accepts(response_id):
            self.response.generation_finished = True
            self.emit("response_finished", response_id=response_id, text=self.response.text, **self.response.evidence())

    def output_audio(self, response_id):
        if self.accepts(response_id) and self.response.first_audio_at is None:
            self.response.first_audio_at = self.clock()
            if self.turn_id and self.response.first_token_at is not None:
                self.stage("Reply text to first synthesized audio", round((self.response.first_audio_at - self.response.first_token_at) * 1000))
            self.timing("vad_stop_to_output_audio_ms", self.response.first_audio_at)

    def stage(self, name, value_ms):
        if value_ms is not None and value_ms >= 0:
            self.emit("latency_stage", name=name, value_ms=value_ms)

    def receiver_ack(self, response_id):
        if not self.accepts(response_id) or not self.turn_id:
            return
        response = self.response
        if response.first_audio_at is not None and not response.receiver_observed:
            response.receiver_observed = True
            self.stage("Audio output to receiver acknowledgment", round((self.clock() - response.first_audio_at) * 1000))

    def timing(self, name, end):
        if self.speech_ended_at is not None and self.turn_id:
            self.emit("metric", name=name, value_ms=round((end - self.speech_ended_at) * 1000),
                      response_id=self.response.id)

    def user_started(self):
        if not self.user_speaking:
            self.user_speaking = True
            self.speech_epoch += 1
            self.recognized_at = self.speech_ended_at = None
            self.emit("user_started")
            self.interrupt()

    def user_stopped(self):
        if self.user_speaking:
            self.user_speaking = False
            self.emit("user_stopped")

    def bot_changed(self, speaking):
        if self.bot_speaking == speaking:
            return
        self.bot_speaking = speaking
        self.emit("bot_started" if speaking else "bot_stopped",
                  response_id=self.response.id if self.response else None)
        if not speaking and self.interrupted_at is not None:
            self.emit("metric", name="interruption_to_transport_stop_ms",
                      value_ms=round((self.clock() - self.interrupted_at) * 1000))
            self.interrupted_at = None
