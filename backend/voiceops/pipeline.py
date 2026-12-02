"""Pipecat speech pipeline and browser event bridge."""
import asyncio
from collections import deque
import time

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, ErrorFrame,
    LLMContextFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame,
    LLMTextFrame, TranscriptionFrame, UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame, TTSSpeakFrame,
)
from pipecat.observers.base_observer import BaseObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker, PipelineParams
from pipecat.pipeline.runner import PipelineRunner
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair, LLMUserAggregatorParams
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from voiceops.config import KOKORO_PATH, VOICES_PATH, WHISPER_PATH, LLM_URL, LLM_API_KEY, SYSTEM_PROMPT


def bounded_messages(messages: list[dict]) -> list[dict]:
    """Keep the system prompt and a bounded recent conversational window."""
    recent = []
    remaining = 7000
    for message in reversed(messages[1:]):
        content = str(message.get("content", ""))[-1500:]
        if len(content) > remaining or len(recent) == 10:
            break
        recent.append({**message, "content": content})
        remaining -= len(content)
    return [messages[0], *reversed(recent)]


class ContextWindow(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame):
            context = frame.context
            context.set_messages(bounded_messages(context.get_messages()))
        await self.push_frame(frame, direction)


class BrowserEvents(BaseObserver):
    """Send unique speech events over the existing WebRTC data channel."""
    def __init__(self, connection):
        super().__init__()
        self.connection = connection
        self.seen = deque(maxlen=512)
        self.speaking = {"user": False, "bot": False}
        self.started = time.monotonic()

    def emit(self, event: str, **payload):
        self.connection.send_app_message({
            "type": "voiceops", "event": event,
            "elapsed_ms": round((time.monotonic() - self.started) * 1000), **payload,
        })

    async def on_push_frame(self, data):
        frame = data.frame
        events = {
            UserStartedSpeakingFrame: "user_started", UserStoppedSpeakingFrame: "user_stopped",
            BotStartedSpeakingFrame: "bot_started", BotStoppedSpeakingFrame: "bot_stopped",
            LLMFullResponseStartFrame: "response_started", LLMFullResponseEndFrame: "response_finished",
        }
        relevant = isinstance(frame, (TranscriptionFrame, LLMTextFrame, ErrorFrame)) or type(frame) in events
        if not relevant or frame.id in self.seen:
            return
        self.seen.append(frame.id)
        if isinstance(frame, TranscriptionFrame):
            self.emit("transcript", text=frame.text, role="user")
        elif isinstance(frame, LLMTextFrame):
            self.emit("response_delta", text=frame.text)
        elif isinstance(frame, ErrorFrame):
            self.emit("error", message=frame.error)
        else:
            event = events[type(frame)]
            if event in {"user_started", "user_stopped", "bot_started", "bot_stopped"}:
                speaker, action = event.split("_")
                speaking = action == "started"
                if self.speaking[speaker] == speaking:
                    return
                self.speaking[speaker] = speaking
            self.emit(event)


def load_speech_services():
    stt = WhisperSTTService(
        device="cpu", compute_type="int8",
        settings=WhisperSTTService.Settings(model=str(WHISPER_PATH), language=Language.EN),
    )
    tts = KokoroTTSService(
        model_path=str(KOKORO_PATH), voices_path=str(VOICES_PATH),
        settings=KokoroTTSService.Settings(voice="af_heart", language=Language.EN),
    )
    return stt, tts


async def run_voice_session(connection, speech_services):
    stt, tts = speech_services
    transport = SmallWebRTCTransport(connection, TransportParams(audio_in_enabled=True, audio_out_enabled=True))
    context = LLMContext([{"role": "system", "content": SYSTEM_PROMPT}])
    aggregators = LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(
        vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=0.4)),
        user_turn_strategies=UserTurnStrategies(stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.6)]),
    ))
    llm = OpenAILLMService(
        api_key=LLM_API_KEY, base_url=LLM_URL,
        settings=OpenAILLMService.Settings(model="voiceops", temperature=0.5, max_completion_tokens=160,
                                          extra={"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}),
    )
    observer = BrowserEvents(connection)
    worker = PipelineWorker(
        Pipeline([transport.input(), stt, aggregators.user(), ContextWindow(), llm, tts,
                  transport.output(), aggregators.assistant()]),
        params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=24000, enable_metrics=True),
        observers=[observer],
        enable_rtvi=False,
        idle_timeout_secs=90,
    )

    @transport.event_handler("on_client_connected")
    async def connected(transport, client):
        observer.emit("ready")
        await worker.queue_frame(TTSSpeakFrame("Hi, I'm VoiceOps. Tell me about your appliance problem."))

    @transport.event_handler("on_client_disconnected")
    async def disconnected(transport, client):
        await worker.cancel()

    try:
        async with asyncio.timeout(600):
            await PipelineRunner(handle_sigint=False).run(worker)
    finally:
        await worker.cancel()
