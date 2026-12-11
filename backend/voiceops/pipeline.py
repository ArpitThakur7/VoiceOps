"""Pipecat speech pipeline and browser event bridge."""
import asyncio
from collections import deque

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, ErrorFrame,
    LLMContextFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame,
    LLMTextFrame, UserStartedSpeakingFrame, TranscriptionFrame,
    UserStoppedSpeakingFrame, TTSSpeakFrame, InterruptionFrame, VADUserStoppedSpeakingFrame,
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
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from voiceops.config import KOKORO_PATH, VOICES_PATH, WHISPER_PATH, MULTILINGUAL_WHISPER_PATH, LLM_URL, LLM_API_KEY, SYSTEM_PROMPT
from voiceops.dialogue import Dialogue
from voiceops.response_guards import OwnedLLM, OwnedKokoro, OutputGuard, RESPONSE_ID
from voiceops.turn_policy import FinalizedSpeechTimeout
from voiceops.pronunciation import HindiEnglishTokenizer
from voiceops.booking_agent import BookingLLM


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
    def __init__(self, dialogue):
        super().__init__()
        self.dialogue = dialogue

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame):
            if self.dialogue.paused:
                return
            context = frame.context
            context.set_messages(bounded_messages(context.get_messages()))
            latest = next((message for message in reversed(context.get_messages())
                           if message.get("role") == "user"), None)
            if latest:
                frame.metadata[RESPONSE_ID] = self.dialogue.begin_response(str(latest["content"]))
                # Only a validated enum enters the system instruction. Raw customer
                # utterances remain user messages, never instructions from the app.
                fact = self.dialogue.appliance or "unknown; ask a short clarification if needed"
                messages = context.get_messages()
                messages[0] = {"role": "system", "content": SYSTEM_PROMPT +
                               f" Current appliance from customer statements: {fact}. "
                               "Use the current appliance when asked which one we are discussing."}
        await self.push_frame(frame, direction)


class BrowserEvents(BaseObserver):
    """Send unique speech events over the existing WebRTC data channel."""
    def __init__(self, connection, dialogue=None):
        super().__init__()
        self.connection = connection
        self.seen = deque(maxlen=512)
        self.dialogue = dialogue or Dialogue(connection.send_app_message)

    def emit(self, event: str, **payload):
        self.dialogue.emit(event, **payload)

    async def on_push_frame(self, data):
        frame = data.frame
        events = {
            UserStartedSpeakingFrame: "user_started", UserStoppedSpeakingFrame: "user_stopped",
            BotStartedSpeakingFrame: "bot_started", BotStoppedSpeakingFrame: "bot_stopped",
            LLMFullResponseStartFrame: "response_started", LLMFullResponseEndFrame: "response_finished",
        }
        relevant = isinstance(frame, (LLMTextFrame, TranscriptionFrame, ErrorFrame, InterruptionFrame, VADUserStoppedSpeakingFrame)) or type(frame) in events
        frame_key = min(frame.id, frame.broadcast_sibling_id or frame.id)
        if not relevant or frame_key in self.seen:
            return
        self.seen.append(frame_key)
        response_id = frame.metadata.get(RESPONSE_ID)
        if isinstance(frame, LLMTextFrame):
            self.dialogue.token(response_id, frame.text)
        elif isinstance(frame, ErrorFrame):
            self.emit("error", message=frame.error)
        elif isinstance(frame, UserStartedSpeakingFrame):
            self.dialogue.user_started()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self.dialogue.user_stopped()
        elif isinstance(frame, InterruptionFrame):
            self.dialogue.interrupt()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self.dialogue.speech_ended_at = self.dialogue.clock()
            self.dialogue.quiet_window_ms = round(frame.stop_secs * 1000)
        elif isinstance(frame, TranscriptionFrame):
            self.dialogue.recognized_at = self.dialogue.clock()
        elif isinstance(frame, BotStartedSpeakingFrame):
            self.dialogue.bot_changed(True)
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self.dialogue.bot_changed(False)
        elif isinstance(frame, LLMFullResponseEndFrame):
            self.dialogue.finish_generation(response_id)


def load_speech_services(language="en"):
    english = language == "en"
    recognition_language = {"en": Language.EN, "hi": Language.HI, "hinglish": None}[language]
    stt = WhisperSTTService(
        device="cpu", compute_type="int8",
        settings=WhisperSTTService.Settings(model=str(WHISPER_PATH if english else MULTILINGUAL_WHISPER_PATH),
                                            language=recognition_language),
    )
    tts = OwnedKokoro(
        model_path=str(KOKORO_PATH), voices_path=str(VOICES_PATH),
        # Cold CPU synthesis can exceed Pipecat's three-second audio queue timeout.
        # OwnedKokoro still cancels frames immediately when the caller interrupts.
        stop_frame_timeout_s=15.0,
        settings=KokoroTTSService.Settings(voice="af_heart" if english else "hf_alpha",
                                          language=Language.EN if english else Language.HI),
    )
    if not english:
        tts._kokoro.tokenizer = HindiEnglishTokenizer(vocab=tts._kokoro.tokenizer.vocab)
    return stt, tts


async def run_voice_session(connection, speech_services, dialogue=None, workflow=None):
    stt, tts = speech_services
    dialogue = dialogue or Dialogue(connection.send_app_message)
    if workflow is None:
        from voiceops.workflow import BookingWorkflow
        import uuid
        workflow = BookingWorkflow(uuid.uuid4().hex, dialogue)
    tts.dialogue = dialogue
    transport = SmallWebRTCTransport(connection, TransportParams(audio_in_enabled=True, audio_out_enabled=True))
    context = LLMContext([{"role": "system", "content": SYSTEM_PROMPT}])
    aggregators = LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(
        vad_analyzer=SileroVADAnalyzer(params=VADParams(start_secs=0.18, stop_secs=0.2)),
        user_turn_strategies=UserTurnStrategies(stop=[FinalizedSpeechTimeout(user_speech_timeout=0.65)]),
        user_turn_stop_timeout=10.0,
    ))
    llm = BookingLLM(dialogue, workflow,
        api_key=LLM_API_KEY, base_url=LLM_URL,
        settings=OpenAILLMService.Settings(model="voiceops", temperature=0.2, max_completion_tokens=120,
                                          extra={"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}),
    )
    observer = BrowserEvents(connection, dialogue)
    worker = PipelineWorker(
        Pipeline([transport.input(), stt, aggregators.user(), ContextWindow(dialogue), llm, tts, OutputGuard(dialogue),
                  transport.output(), aggregators.assistant()]),
        params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=24000, enable_metrics=True),
        observers=[observer],
        enable_rtvi=False,
        idle_timeout_secs=90,
    )

    @transport.event_handler("on_client_connected")
    async def connected(transport, client):
        observer.emit("ready")
        workflow.publish()
        response_id = dialogue.begin_response()
        greeting_text = "Hi, I'm VoiceOps. Tell me about your appliance problem."
        if dialogue.language != "en":
            greeting_text = "नमस्ते! आपके उपकरण में क्या दिक्कत आ रही है? आप हिंदी या इंग्लिश में बता सकते हैं।"
        dialogue.token(response_id, greeting_text)
        dialogue.finish_generation(response_id)
        greeting = TTSSpeakFrame(greeting_text)
        greeting.metadata[RESPONSE_ID] = response_id
        await worker.queue_frame(greeting)

    @transport.event_handler("on_client_disconnected")
    async def disconnected(transport, client):
        await worker.cancel()

    try:
        async with asyncio.timeout(600):
            await PipelineRunner(handle_sigint=False).run(worker)
    finally:
        await worker.cancel()
