import asyncio

import pytest
from pipecat.frames.frames import LLMContextFrame, LLMTextFrame, TTSAudioRawFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.openai.llm import OpenAILLMService

from voiceops.dialogue import Dialogue
from voiceops.response_guards import OwnedKokoro, OwnedLLM, OutputGuard, RESPONSE_ID
from voiceops.turn_policy import FinalizedSpeechTimeout
from pipecat.frames.frames import TranscriptionFrame
from voiceops.evaluation import word_error_rate
from voiceops.facts import update_appliance


def test_interruption_invalidates_old_response_and_preserves_correction():
    events = []
    dialogue = Dialogue(events.append)
    first = dialogue.begin_response("My washing machine leaks.")
    dialogue.token(first, "Let us check the washing machine.")
    dialogue.user_started()
    dialogue.interrupt()  # The paired pipeline signal must be idempotent.
    second = dialogue.begin_response("Correction: it is a dishwasher.")
    dialogue.token(first, "This late text must be ignored.")
    dialogue.finish_generation(first)
    dialogue.token(second, "Understood, your dishwasher.")
    assert dialogue.turn_id == 2
    assert dialogue.latest_user_text == "Correction: it is a dishwasher."
    assert dialogue.appliance == "dishwasher"
    assert dialogue.interruptions == 1
    assert dialogue.response.text == "Understood, your dishwasher."
    assert not dialogue.response.generation_finished
    assert [e["event"] for e in events].count("response_interrupted") == 1
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))


def test_silent_completed_response_invalidated_without_false_interruption_metric():
    dialogue = Dialogue(lambda event: None)
    old = dialogue.begin_response("Hello")
    dialogue.output_audio(old)
    dialogue.finish_generation(old)
    dialogue.user_started()
    assert not dialogue.accepts(old)
    assert dialogue.interruptions == 0


@pytest.mark.asyncio
async def test_cancelled_llm_callback_cannot_acquire_new_response_identity(monkeypatch):
    dialogue = Dialogue(lambda event: None)
    old = dialogue.begin_response("Old request")
    service = OwnedLLM(dialogue, api_key="local")
    ready, release = asyncio.Event(), asyncio.Event()
    pushed = []

    async def delayed_provider(self, frame, direction):
        ready.set()
        await release.wait()
        await self.push_frame(LLMTextFrame("stale"))

    async def capture(self, frame, direction):
        pushed.append(frame)

    monkeypatch.setattr(OpenAILLMService, "process_frame", delayed_provider)
    monkeypatch.setattr(OpenAILLMService, "push_frame", capture)
    frame = LLMContextFrame(LLMContext([]))
    frame.metadata[RESPONSE_ID] = old
    task = asyncio.create_task(service.process_frame(frame, FrameDirection.DOWNSTREAM))
    await ready.wait()
    dialogue.interrupt()
    dialogue.begin_response("Correction")
    release.set()
    await task
    assert pushed == []
    await service._client.close()


@pytest.mark.asyncio
async def test_late_tts_result_is_discarded_and_generator_closed(monkeypatch):
    dialogue = Dialogue(lambda event: None)
    old = dialogue.begin_response("Old request")
    service = object.__new__(OwnedKokoro)  # No model is needed to exercise stream ownership.
    service.dialogue = dialogue
    ready, release = asyncio.Event(), asyncio.Event()
    closed = []

    async def delayed_audio(self, text, context_id):
        try:
            ready.set()
            await release.wait()
            yield TTSAudioRawFrame(b"\x01\x00" * 240, 24000, 1)
        finally:
            closed.append(True)

    monkeypatch.setattr(KokoroTTSService, "run_tts", delayed_audio)

    collected = []

    async def process(self, frame, direction):
        collected.extend([item async for item in self.run_tts(frame.text, "old-context")])

    monkeypatch.setattr(KokoroTTSService, "process_frame", process)
    frame = LLMTextFrame("old text")
    frame.metadata[RESPONSE_ID] = old

    task = asyncio.create_task(service.process_frame(frame, FrameDirection.DOWNSTREAM))
    await ready.wait()
    dialogue.interrupt()
    dialogue.begin_response("New request")
    release.set()
    await task
    assert collected == []
    assert closed == [True]


@pytest.mark.asyncio
async def test_queued_audio_is_rechecked_at_transport_boundary(monkeypatch):
    dialogue = Dialogue(lambda event: None)
    old = dialogue.begin_response("Old request")
    frame = TTSAudioRawFrame(b"\x01\x00" * 240, 24000, 1)
    frame.metadata[RESPONSE_ID] = old
    guard = OutputGuard(dialogue)
    pushed = []

    async def no_op(*args):
        pass

    async def capture(frame, direction):
        pushed.append(frame)

    monkeypatch.setattr(FrameProcessor, "process_frame", no_op)
    monkeypatch.setattr(guard, "push_frame", capture)
    dialogue.interrupt()
    dialogue.begin_response("New request")
    await guard.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert pushed == []


def test_new_session_has_no_prior_conversation_or_response_ownership():
    first = Dialogue(lambda event: None)
    first.begin_response("Private old conversation")
    second = Dialogue(lambda event: None)
    assert second.latest_user_text == ""
    assert second.response is None
    assert second.turn_id == 0
    assert second.appliance is None


@pytest.mark.asyncio
async def test_whisper_queue_must_finalize_before_answering_after_a_pause():
    strategy = FinalizedSpeechTimeout(user_speech_timeout=0.65)
    ended = []

    @strategy.event_handler("on_user_turn_stopped")
    async def stopped(*args):
        ended.append(True)

    # Reproduce a slow CPU transcription: both timer budgets have expired,
    # but the first sentence is followed by another segment still in the queue.
    strategy._user_speech_wait_done = True
    strategy._stt_wait_done = True
    strategy._vad_user_speaking = False
    strategy._vad_stopped = True
    await strategy.process_frame(TranscriptionFrame("My washing machine leaks.", "user", "now", finalized=False))
    assert ended == []
    await strategy.process_frame(TranscriptionFrame("Please help me.", "user", "now", finalized=True))
    assert ended == [True]


def test_reported_word_error_rate_counts_edits_and_normalizes_punctuation():
    assert word_error_rate("My dishwasher leaks.", "my dishwasher leaks") == 0
    assert word_error_rate("my dishwasher leaks", "my washer leaks") == pytest.approx(1 / 3)
    assert word_error_rate("my dishwasher leaks", "dishwasher really leaks") == pytest.approx(2 / 3)
    assert word_error_rate("hello", "") == 1
    with pytest.raises(ValueError):
        word_error_rate("", "hello")


@pytest.mark.parametrize("previous,text,expected", [
    (None, "My oven is broken.", "oven"),
    ("washing machine", "Sorry, my dishwasher, not my washing machine.", "dishwasher"),
    ("oven", "It is not an oven.", None),
    ("oven", "It is either the oven or the dryer.", None),
    ("dishwasher", "What appliance did I mention?", "dishwasher"),
    ("dishwasher", "I want an oven instead of my dishwasher.", "oven"),
    ("dishwasher", "Rather than the dishwasher, check my dryer.", "dryer"),
    (None, "The fridge is warm.", "refrigerator"),
])
def test_appliance_corrections_negation_and_ambiguity(previous, text, expected):
    assert update_appliance(previous, text) == expected


def test_tts_sentence_splitter_streams_clean_chunks_without_breaking_decimals():
    from voiceops.response_guards import _split_sentences
    assert _split_sentences("") == []
    assert _split_sentences("For Aster D100, page 2. E24 means delay start is enabled. Did that help?") == [
        "For Aster D100, page 2.",
        "E24 means delay start is enabled.",
        "Did that help?",
    ]
    assert _split_sentences("Aster D100 Rev. 1.1 costs Rs. 500. Book tomorrow?") == [
        "Aster D100 Rev. 1.1 costs Rs. 500.",
        "Book tomorrow?",
    ]
    assert _split_sentences("नमस्ते। यह पहली जाँच है।") == ["नमस्ते। यह पहली जाँच है।"]
    assert _split_sentences("नमस्ते! आपके उपकरण में क्या दिक्कत आ रही है? आप बता सकते हैं।") == [
        "नमस्ते! आपके उपकरण में क्या दिक्कत आ रही है?",
        "आप बता सकते हैं।",
    ]


@pytest.mark.asyncio
async def test_owned_kokoro_streams_sentences_and_cancels_remaining_on_interrupt(monkeypatch):
    dialogue = Dialogue(lambda event: None)
    rid = dialogue.begin_response("My D100 shows E24")
    service = object.__new__(OwnedKokoro)
    service.dialogue = dialogue
    synthesized = []

    async def fake_run_tts(self, chunk, context_id):
        synthesized.append(chunk)
        yield TTSAudioRawFrame(b"\x01\x00" * 120, 24000, 1)
        dialogue.interrupt()

    monkeypatch.setattr(KokoroTTSService, "run_tts", fake_run_tts)

    from voiceops.response_guards import _response_scope
    token = _response_scope.set(rid)
    try:
        frames = [item async for item in service.run_tts("First complete sentence. Second sentence never runs.", "ctx")]
    finally:
        _response_scope.reset(token)
    assert len(frames) == 1
    assert synthesized == ["First complete sentence."]


@pytest.mark.asyncio
async def test_single_exact_error_code_step_skips_redundant_llm_choice():
    from voiceops.booking_agent import BookingLLM
    agent = object.__new__(BookingLLM)
    calls = []

    async def fail_if_called(*args, **kwargs):
        calls.append(args)
        return "chosen-by-llm"

    agent._choose_option = fail_if_called
    single = [{"step_id": "s1", "section": "Delay start", "step_text": "E24 means delay start."}]
    assert await agent._choose_manual_step("My Aster D100 shows E24", single) == "s1"
    assert calls == []

    # Without an explicit error code or when multiple candidates exist, still consult LLM.
    assert await agent._choose_manual_step("The display shows delay", single) == "chosen-by-llm"
    assert await agent._choose_manual_step("E24 error", single * 2) == "chosen-by-llm"
    assert len(calls) == 2


def test_vad_detects_quiet_microphone_speech_and_rejects_background_noise():
    import numpy as np
    from kokoro_onnx import Kokoro
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADState
    from voiceops.config import KOKORO_PATH, VOICES_PATH
    from voiceops.pipeline import VOICE_VAD_PARAMS

    if not KOKORO_PATH.is_file():
        pytest.skip("Kokoro model assets are not installed")
    kokoro = Kokoro(str(KOKORO_PATH), str(VOICES_PATH))
    samples, rate = kokoro.create("My Aster D100 dishwasher shows E24.", voice="af_heart", lang="en-us")
    s16k = np.interp(np.linspace(0, len(samples) - 1, int(len(samples) * 16000 / rate)), np.arange(len(samples)), samples)
    s16k = s16k / (np.max(np.abs(s16k)) + 1e-6)

    quiet_vad = SileroVADAnalyzer(params=VOICE_VAD_PARAMS)
    quiet_vad.set_sample_rate(16000)
    quiet_pcm = (np.clip(s16k * 0.02, -1, 1) * 32767).astype(np.int16).tobytes()
    quiet_states = [quiet_vad._run_analyzer(quiet_pcm[i:i + 1024]) for i in range(0, len(quiet_pcm) - 1024, 1024)]
    assert VADState.SPEAKING in quiet_states

    noise_vad = SileroVADAnalyzer(params=VOICE_VAD_PARAMS)
    noise_vad.set_sample_rate(16000)
    noise_pcm = (np.clip(np.random.default_rng(0).normal(0, 0.004, len(s16k)), -1, 1) * 32767).astype(np.int16).tobytes()
    noise_states = [noise_vad._run_analyzer(noise_pcm[i:i + 1024]) for i in range(0, len(noise_pcm) - 1024, 1024)]
    assert VADState.SPEAKING not in noise_states


def test_align_spoken_slices_places_leading_audio_before_first_word_and_preserves_text():
    import numpy as np
    from voiceops.response_guards import align_spoken_slices

    rate = 24000
    chunk_samples = rate // 25  # 960 samples = 40ms
    quiet = np.zeros(chunk_samples * 3, dtype=np.int16)
    voiced = (np.sin(np.linspace(0, 40 * np.pi, chunk_samples * 20)) * 8000).astype(np.int16)
    trailing = np.zeros(chunk_samples * 2, dtype=np.int16)
    pcm = np.concatenate([quiet, voiced, trailing]).tobytes()

    for text in (
        "Hi, I'm VoiceOps. Check E24.",
        " नमस्ते! आपके उपकरण में क्या दिक्कत है?",
    ):
        slices = align_spoken_slices(text, pcm, rate, 1)
        assert slices[0][1] is None
        assert len(slices[0][0]) >= chunk_samples * 2 * 3  # Leading silence precedes first word
        assert "".join(tok for _, tok in slices if tok) == text
        for audio_part, _ in slices:
            if audio_part:
                assert len(audio_part) % (chunk_samples * 2) == 0


@pytest.mark.asyncio
async def test_spoken_aligner_and_sync_emit_words_in_order_and_drop_unspoken_on_interrupt():
    import numpy as np
    from types import SimpleNamespace
    from pipecat.frames.frames import TTSStoppedFrame
    from voiceops.response_guards import (
        SPOKEN_TEXT,
        SpokenDeltaFrame,
        SpokenEndFrame,
        SpokenTextAligner,
        attach_spoken_sync,
    )

    events = []
    dialogue = Dialogue(events.append)
    rid = dialogue.begin_response("My D100 shows E24")
    dialogue.attach_sources(rid, [{"passage_id": "delay-start", "model_id": "Aster D100"}], None)
    dialogue.mark_generation_started(rid)
    assert [e for e in events if e["event"] == "response_delta"] == []

    rate = 24000
    samples = (np.sin(np.linspace(0, 60 * np.pi, rate)) * 6000).astype(np.int16).tobytes()
    audio_frame = TTSAudioRawFrame(samples, rate, 1)
    audio_frame.metadata[RESPONSE_ID] = rid
    audio_frame.metadata[SPOKEN_TEXT] = "Delay start is enabled."

    aligner = SpokenTextAligner(dialogue)
    fallback_calls = []

    async def original_write(frame):
        fallback_calls.append(frame)

    transport_out = SimpleNamespace(write_transport_frame=original_write)
    attach_spoken_sync(transport_out, dialogue)
    queued = []

    async def capture_aligner(frame, direction):
        queued.append(frame)

    aligner.push_frame = capture_aligner

    await aligner.process_frame(audio_frame, FrameDirection.DOWNSTREAM)
    await aligner.process_frame(TTSStoppedFrame(), FrameDirection.DOWNSTREAM)

    assert isinstance(queued[0], TTSAudioRawFrame)
    assert any(isinstance(f, SpokenDeltaFrame) for f in queued)
    assert isinstance(queued[-2], SpokenEndFrame)
    assert isinstance(queued[-1], TTSStoppedFrame)

    # Simulate partial playback: deliver first two words, then interrupt before remaining words play.
    spoken_count = 0
    for item in queued:
        if isinstance(item, SpokenDeltaFrame):
            await transport_out.write_transport_frame(item)
            spoken_count += 1
            if spoken_count == 2:
                dialogue.interrupt()
        elif isinstance(item, SpokenEndFrame):
            await transport_out.write_transport_frame(item)

    deltas = [e for e in events if e["event"] == "response_delta"]
    assert "".join(e["text"] for e in deltas) == "Delay start "
    assert deltas[0]["sources"][0]["passage_id"] == "delay-start"
    interrupted = next(e for e in events if e["event"] == "response_interrupted")
    assert interrupted["generated_text"] == "Delay start "
    assert [e for e in events if e["event"] == "response_finished"] == []
    assert fallback_calls == []
