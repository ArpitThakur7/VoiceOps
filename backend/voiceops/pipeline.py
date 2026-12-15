"""Pipecat speech pipeline and browser event bridge."""
import asyncio
from collections import deque
from contextlib import suppress
import gc
import inspect
import logging
import os
import re
import threading

import ctranslate2
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
import numpy as np
import onnxruntime as ort
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, ErrorFrame, InputAudioRawFrame,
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
from pipecat.utils.time import time_now_iso8601
from pipecat.utils.types import assert_given, is_given

from voiceops.config import ROOT, KOKORO_PATH, VOICES_PATH, WHISPER_PATH, MULTILINGUAL_WHISPER_PATH, LLM_URL, LLM_API_KEY, SYSTEM_PROMPT
from voiceops.dialogue import Dialogue
from voiceops.response_guards import OwnedLLM, OwnedKokoro, OutputGuard, SpokenTextAligner, attach_spoken_sync, RESPONSE_ID
from voiceops.turn_policy import SmartTurnTimeout
from voiceops.pronunciation import HindiEnglishTokenizer
from voiceops.audio_dsp import AudioDenoiserGate
from voiceops.booking_agent import BookingLLM
from voiceops.languages import clean_hindi_transcript, detect_turn_language

logger = logging.getLogger(__name__)
VOICE_VAD_PARAMS = VADParams(confidence=0.5, min_volume=0.20, start_secs=0.16, stop_secs=0.2)
_ALLOWED_TRANSCRIPT_CHARS_RE = re.compile(r"[^\x20-\x7E\u0900-\u097F—–‘’“”…₹]")
_MODEL_LOCK = threading.Lock()
_WHISPER_CACHE: dict[str, tuple[WhisperModel, str, str]] = {}
_KOKORO_SESSIONS: dict[str, ort.InferenceSession] = {}
_KOKORO_ENGINES: dict[bool, Kokoro] = {}
_DLL_HANDLES: list[object] = []


def _ensure_cuda_dlls():
    dll_dir = ROOT / "runtime" / "llama"
    if not dll_dir.is_dir():
        return
    dll_str = str(dll_dir)
    current_path = os.environ.get("PATH", "")
    if dll_str.lower() not in current_path.lower():
        os.environ["PATH"] = f"{dll_str};{current_path}" if current_path else dll_str
    if not _DLL_HANDLES and hasattr(os, "add_dll_directory"):
        with suppress(OSError):
            _DLL_HANDLES.append(os.add_dll_directory(dll_str))


def _get_whisper_engine(model_path: str, english: bool) -> tuple[WhisperModel, str, str]:
    with _MODEL_LOCK:
        cached = _WHISPER_CACHE.get(model_path)
        if cached is not None:
            return cached
        # Keep only one Whisper model resident on 6 GB GPUs so Qwen KV cache stays in VRAM.
        if _WHISPER_CACHE:
            _WHISPER_CACHE.clear()
            gc.collect()
        requested = os.environ.get("VOICEOPS_WHISPER_DEVICE", "auto").strip().lower()
        probe_lang = "en" if english else "hi"
        if requested in {"auto", "cuda"}:
            _ensure_cuda_dlls()
            if ctranslate2.get_cuda_device_count() > 0:
                try:
                    model = WhisperModel(model_path, device="cuda", compute_type="int8_float16")
                    list(model.transcribe(np.zeros(8000, dtype=np.float32), language=probe_lang)[0])
                    entry = (model, "cuda", "int8_float16")
                    _WHISPER_CACHE[model_path] = entry
                    logger.info("Loaded Whisper (%s) on CUDA int8_float16", model_path)
                    return entry
                except (RuntimeError, OSError, ValueError) as exc:
                    if requested == "cuda":
                        raise
                    logger.info("Whisper CUDA unavailable (%s); using CPU int8", exc)
        threads = min(8, os.cpu_count() or 4)
        model = WhisperModel(model_path, device="cpu", compute_type="int8", cpu_threads=threads)
        list(model.transcribe(np.zeros(8000, dtype=np.float32), language=probe_lang)[0])
        entry = (model, "cpu", "int8")
        _WHISPER_CACHE[model_path] = entry
        logger.info("Loaded Whisper (%s) on CPU int8 (%s threads)", model_path, threads)
        return entry


def _get_kokoro_engine(english: bool) -> Kokoro:
    with _MODEL_LOCK:
        cached = _KOKORO_ENGINES.get(english)
        if cached is not None:
            return cached
        model_key = str(KOKORO_PATH)
        session = _KOKORO_SESSIONS.get(model_key)
        if session is None:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = min(8, os.cpu_count() or 4)
            session = ort.InferenceSession(model_key, sess_options=opts, providers=["CPUExecutionProvider"])
            _KOKORO_SESSIONS[model_key] = session
        kokoro = Kokoro.from_session(session, str(VOICES_PATH))
        if not english:
            kokoro.tokenizer = HindiEnglishTokenizer(vocab=kokoro.tokenizer.vocab)
        kokoro.create("Ready.", voice="af_heart" if english else "hf_alpha", lang="en-us" if english else "hi")
        _KOKORO_ENGINES[english] = kokoro
        return kokoro


class _CachedWhisperSTT(WhisperSTTService):
    def __init__(self, *, cached_model=None, **kwargs):
        self._cached_model = cached_model
        super().__init__(**kwargs)

    def _load(self):
        if self._cached_model is not None:
            self._model = self._cached_model
            unsupported = self._unsupported_language()
            if unsupported:
                raise ValueError(unsupported)
            return
        super()._load()


def _clean_transcript_text(text: str) -> str:
    cleaned = _ALLOWED_TRANSCRIPT_CHARS_RE.sub("", text)
    return clean_hindi_transcript(" ".join(cleaned.split())).strip()


def _join_whisper_segments(segments, no_speech_prob):
    parts = []
    for segment in segments:
        seg_no_speech = getattr(segment, "no_speech_prob", 0.0)
        compression = getattr(segment, "compression_ratio", 0.0)
        has_logprob = hasattr(segment, "avg_logprob")
        avg_logprob = getattr(segment, "avg_logprob", 0.0)
        if seg_no_speech >= 0.80:
            continue
        if no_speech_prob is not None and seg_no_speech >= no_speech_prob:
            if not has_logprob or avg_logprob < -0.75:
                continue
        if compression > 2.4 or avg_logprob < -1.25:
            continue
        if no_speech_prob is not None and seg_no_speech >= 0.45 and has_logprob and avg_logprob < -0.9:
            continue
        text = _clean_transcript_text(segment.text)
        if text:
            parts.append(text)
    return " ".join(parts)


def _call_transcribe(model, audio_float, *, language, hotwords=None, initial_prompt=None, word_timestamps=False):
    kwargs = {"language": language, "hotwords": hotwords, "initial_prompt": initial_prompt}
    try:
        params = inspect.signature(model.transcribe).parameters
    except (TypeError, ValueError):
        params = {}
    if "condition_on_previous_text" in params:
        kwargs["condition_on_previous_text"] = False
    if word_timestamps and "word_timestamps" in params:
        kwargs["word_timestamps"] = True
    return model.transcribe(audio_float, **kwargs)


def _rescue_leading_english(model, audio_float, segments, text, *, hotwords=None, initial_prompt=None, no_speech_prob=0.55):
    if not segments or not text or not isinstance(audio_float, np.ndarray):
        return text
    first_start = float(getattr(segments[0], "start", 0.0) or 0.0)
    if first_start < 0.65:
        return text
    prefix_samples = min(len(audio_float), int(first_start * 16000))
    if prefix_samples < 4800:
        return text
    prefix = audio_float[:prefix_samples]
    if float(np.sqrt(np.mean(prefix * prefix))) < 0.015:
        return text
    prefix_segments, _ = _call_transcribe(
        model, prefix, language="en", hotwords=hotwords, initial_prompt=initial_prompt
    )
    prefix_text = _join_whisper_segments(list(prefix_segments), no_speech_prob)
    if not prefix_text:
        return text
    if text.casefold().startswith(prefix_text.casefold().rstrip(".!?")):
        return text
    return f"{prefix_text} {text}".strip()


def _transcribe_hindi(model, audio_float, *, hotwords=None, initial_prompt=None, no_speech_prob=0.55):
    """Transcribe Hindi/Hinglish speech cleanly with hallucination and English-prefix guards."""
    segments, _ = _call_transcribe(
        model,
        audio_float,
        language="hi",
        hotwords=hotwords,
        initial_prompt=initial_prompt,
        word_timestamps=True,
    )
    segment_list = list(segments)
    text = _join_whisper_segments(segment_list, no_speech_prob)
    if text:
        text = _rescue_leading_english(
            model,
            audio_float,
            segment_list,
            text,
            hotwords=hotwords,
            initial_prompt=initial_prompt,
            no_speech_prob=no_speech_prob,
        )
    return text, Language.HI


def _transcribe_bilingual(model, audio_float, *, hotwords=None, initial_prompt=None, no_speech_prob=0.55):
    """Auto-detect English vs Hindi/Hinglish and preserve mixed-language utterances."""
    segments, info = _call_transcribe(
        model,
        audio_float,
        language=None,
        hotwords=hotwords,
        initial_prompt=initial_prompt,
        word_timestamps=True,
    )
    segment_list = list(segments)
    raw_joined = " ".join(s.text.strip() for s in segment_list if s.text.strip())
    text = _join_whisper_segments(segment_list, no_speech_prob)
    has_urdu = bool(re.search(r"[\u0600-\u06FF]", raw_joined))
    has_voiced = bool(text) or (
        bool(raw_joined)
        and min(getattr(s, "no_speech_prob", 0.0) for s in segment_list if s.text.strip()) < 0.70
    )
    if not has_voiced:
        return "", Language.HI

    detected = getattr(info, "language", None)
    prob = float(getattr(info, "language_probability", 0.0) or 0.0)
    all_probs = dict(getattr(info, "all_language_probs", None) or ())
    hi_prob = float(all_probs.get("hi", 0.0)) + float(all_probs.get("ur", 0.0))
    needs_hi_retry = (
        not text
        or detected not in {"en", "hi"}
        or has_urdu
        or (detected == "en" and (prob < 0.72 or hi_prob >= 0.10))
    )
    if needs_hi_retry and segment_list:
        hi_segments, _ = _call_transcribe(
            model,
            audio_float,
            language="hi",
            hotwords=hotwords,
            initial_prompt=initial_prompt,
            word_timestamps=True,
        )
        hi_list = list(hi_segments)
        cleaned_hi = _join_whisper_segments(hi_list, no_speech_prob)
        if cleaned_hi:
            if (
                detected == "en"
                and not has_urdu
                and text
                and len(text.split()) >= len(cleaned_hi.split()) + 2
                and detect_turn_language(text) == "hinglish"
            ):
                return text, Language.HI
            cleaned_hi = _rescue_leading_english(
                model,
                audio_float,
                hi_list,
                cleaned_hi,
                hotwords=hotwords,
                initial_prompt=initial_prompt,
                no_speech_prob=no_speech_prob,
            )
            return cleaned_hi, Language.HI
        if detected != "en":
            return "", Language.HI

    if detected == "hi" and text:
        text = _rescue_leading_english(
            model,
            audio_float,
            segment_list,
            text,
            hotwords=hotwords,
            initial_prompt=initial_prompt,
            no_speech_prob=no_speech_prob,
        )
    resolved = Language.EN if (detected == "en" and detect_turn_language(text) != "hinglish") else Language.HI
    return text, resolved


class _BilingualWhisperSTT(_CachedWhisperSTT):
    """Hardened Whisper STT for Hindi and mixed English + Hindi/Hinglish sessions."""

    def __init__(self, *, bilingual=True, **kwargs):
        self._bilingual = bilingual
        super().__init__(**kwargs)

    async def run_stt(self, audio: bytes):
        if not self._model:
            yield ErrorFrame("Whisper model not available")
            return
        await self.start_processing_metrics()
        audio_float = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        transcribe_fn = _transcribe_bilingual if self._bilingual else _transcribe_hindi
        hotwords = self._settings.hotwords if is_given(self._settings.hotwords) else None
        initial_prompt = self._settings.initial_prompt if is_given(self._settings.initial_prompt) else None
        text, resolved = await asyncio.to_thread(
            transcribe_fn,
            self._model,
            audio_float,
            hotwords=hotwords or None,
            initial_prompt=initial_prompt or None,
            no_speech_prob=assert_given(self._settings.no_speech_prob),
        )
        await self.stop_processing_metrics()
        if text:
            await self._handle_transcription(text, True, resolved)
            logger.debug(f"Whisper transcription ({resolved}): [{text}]")
            yield TranscriptionFrame(text, self._user_id, time_now_iso8601(), resolved)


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
                user_text = str(latest["content"])
                if self.dialogue.language != "en":
                    user_text = clean_hindi_transcript(user_text)
                frame.metadata[RESPONSE_ID] = self.dialogue.begin_response(user_text)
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
        self._audio_verified = False
        self._audio_frames = 0

    def emit(self, event: str, **payload):
        self.dialogue.emit(event, **payload)

    async def on_push_frame(self, data):
        frame = data.frame
        if not self._audio_verified and isinstance(frame, InputAudioRawFrame):
            self._audio_frames += 1
            if np.any(np.frombuffer(frame.audio, dtype=np.int16)):
                self._audio_verified = True
            elif self._audio_frames == 150:
                logger.warning("Browser audio track is active but sending silence for the first 3s")
            return
        events = {
            UserStartedSpeakingFrame: "user_started", UserStoppedSpeakingFrame: "user_stopped",
            BotStartedSpeakingFrame: "bot_started", BotStoppedSpeakingFrame: "bot_stopped",
            LLMFullResponseStartFrame: "response_started",
        }
        relevant = isinstance(frame, (LLMTextFrame, TranscriptionFrame, ErrorFrame, InterruptionFrame, VADUserStoppedSpeakingFrame)) or type(frame) in events
        frame_key = min(frame.id, frame.broadcast_sibling_id or frame.id)
        if not relevant or frame_key in self.seen:
            return
        self.seen.append(frame_key)
        response_id = frame.metadata.get(RESPONSE_ID)
        if isinstance(frame, LLMTextFrame):
            self.dialogue.mark_generation_started(response_id)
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


def warm_speech_services(language="en"):
    """Pre-load and warm Whisper and Kokoro engines into process memory."""
    english = language == "en"
    model_path = str(WHISPER_PATH if english else MULTILINGUAL_WHISPER_PATH)
    _get_whisper_engine(model_path, english)
    _get_kokoro_engine(english)
    SileroVADAnalyzer()


def warm_bilingual_tts():
    """Pre-warm CPU Hindi/Hinglish Kokoro tokenizer and voices without extra GPU VRAM."""
    _get_kokoro_engine(False)


def load_speech_services(language="en"):
    english = language == "en"
    bilingual = language == "hinglish"
    recognition_language = Language.EN if english else (None if bilingual else Language.HI)
    model_path = str(WHISPER_PATH if english else MULTILINGUAL_WHISPER_PATH)
    whisper_model, device, compute_type = _get_whisper_engine(model_path, english)
    stt_cls = _CachedWhisperSTT if english else _BilingualWhisperSTT
    extra_stt = {} if english else {"bilingual": bilingual}
    stt = stt_cls(
        **extra_stt,
        cached_model=whisper_model,
        device=device,
        compute_type=compute_type,
        ttfs_p99_latency=(0.45 if english else 0.75) if device == "cuda" else 1.5,
        settings=WhisperSTTService.Settings(
            model=model_path,
            language=recognition_language,
            no_speech_prob=0.55,
            hotwords=None,
        ),
    )
    kokoro_engine = _get_kokoro_engine(english)
    tts = OwnedKokoro(
        cached_kokoro=kokoro_engine,
        # Cold CPU synthesis can exceed Pipecat's three-second audio queue timeout.
        # OwnedKokoro still cancels frames immediately when the caller interrupts.
        stop_frame_timeout_s=15.0,
        settings=KokoroTTSService.Settings(voice="af_heart" if english else "hf_alpha",
                                          language=Language.EN if english else Language.HI),
    )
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
    speech_timeout = 0.65 if dialogue.language == "en" else 0.85
    vad_params = (
        VOICE_VAD_PARAMS
        if dialogue.language == "en"
        else VADParams(confidence=0.5, min_volume=0.20, start_secs=0.16, stop_secs=0.35)
    )

    async def _speculative_prefetch(partial_text: str):
        with suppress(Exception):
            if re.search(r"\b(?:aster|d\s*100|d\s*200)\b|डी\s*100|डी\s*200|एक\s*सौ|दो\s*सौ", partial_text, re.I):
                models = await asyncio.to_thread(workflow.support.library.resolve_models, partial_text)
                if len(models) == 1:
                    await asyncio.to_thread(workflow.support.library.active_passages, models[0])
            elif re.search(r"\b(?:fee|price|slot|book|availability)\b|फीस|सरविस|स्लॉट|सलोट|बुकिंग", partial_text, re.I):
                await asyncio.to_thread(workflow.store.services)

    aggregators = LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(
        vad_analyzer=SileroVADAnalyzer(params=vad_params),
        user_turn_strategies=UserTurnStrategies(stop=[SmartTurnTimeout(
            user_speech_timeout=speech_timeout,
            complete_timeout=0.55 if dialogue.language == "en" else 0.70,
            incomplete_timeout=1.15 if dialogue.language == "en" else 1.35,
            on_transcript=_speculative_prefetch,
        )]),
        user_turn_stop_timeout=10.0,
    ))
    llm = BookingLLM(dialogue, workflow,
        api_key=LLM_API_KEY, base_url=LLM_URL,
        settings=OpenAILLMService.Settings(model="voiceops", temperature=0.2, max_completion_tokens=120,
                                          extra={"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}),
    )
    observer = BrowserEvents(connection, dialogue)
    output_transport = transport.output()
    attach_spoken_sync(output_transport, dialogue)
    worker = PipelineWorker(
        Pipeline([transport.input(), AudioDenoiserGate(dialogue), stt, aggregators.user(), ContextWindow(dialogue), llm, tts,
                  OutputGuard(dialogue), SpokenTextAligner(dialogue), output_transport,
                  aggregators.assistant()]),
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
        if dialogue.language == "hi":
            greeting_text = "नमस्ते! आपके उपकरण में क्या दिक्कत आ रही है? आप हिंदी या इंग्लिश में बता सकते हैं।"
        elif dialogue.language == "hinglish":
            greeting_text = (
                "Hi, I'm VoiceOps! आप English, Hindi, या Hinglish में बात कर सकते हैं। "
                "बताइए, आपके appliance में क्या issue आ रहा है?"
            )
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
