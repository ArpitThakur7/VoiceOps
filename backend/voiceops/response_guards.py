"""Preserve response ownership across asynchronous generation and audio queues."""
from contextlib import aclosing
from contextvars import ContextVar
from dataclasses import dataclass
import re

import numpy as np
from pipecat.frames.frames import (
    DataFrame, InterruptionFrame, LLMContextFrame, LLMFullResponseStartFrame,
    LLMFullResponseEndFrame, LLMTextFrame, TTSAudioRawFrame, TTSSpeakFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.tts_service import TTSService
from pipecat.transcriptions.language import Language

from voiceops.languages import detect_turn_language

RESPONSE_ID = "voiceops_response_id"
SPOKEN_TEXT = "voiceops_spoken_text"
_response_scope = ContextVar("voiceops_response", default=None)


@dataclass
class SpokenDeltaFrame(DataFrame):
    """Word-level text reveal synced inside the transport output audio queue."""
    text: str = ""
    response_id: int | None = None


@dataclass
class SpokenEndFrame(DataFrame):
    """Marks the end of spoken output after the final audio chunk plays."""
    response_id: int | None = None


def _spoken_weight(token: str) -> tuple[float, float]:
    spoken_chars = sum(1 for ch in token if ch.isalnum() or "\u0900" <= ch <= "\u097f")
    base = max(2.0, float(spoken_chars))
    trimmed = token.rstrip()
    if trimmed.endswith((".", "!", "?", "।")):
        pause = 4.0
    elif trimmed.endswith((",", ";", ":")):
        pause = 2.5
    else:
        pause = 0.0
    return base, pause


def align_spoken_slices(
    text: str,
    audio: bytes,
    sample_rate: int,
    num_channels: int = 1,
    *,
    lead_chunks: int = 3,
) -> list[tuple[bytes, str | None]]:
    """Slice PCM audio at 40ms boundaries and bind each word to its voice onset."""
    tokens = re.findall(r"\s*\S+\s*", text)
    if not tokens:
        return [(audio, None)] if audio else []
    if not audio or sample_rate <= 0:
        return [(b"", tok) for tok in tokens]

    chunk_samples = max(1, sample_rate // 25)
    chunk_bytes = chunk_samples * max(1, num_channels) * 2
    rem = len(audio) % chunk_bytes
    padded = audio + (b"\x00" * (chunk_bytes - rem) if rem else b"")
    n_chunks = len(padded) // chunk_bytes
    if n_chunks <= 1:
        return [(padded, None), *[(b"", tok) for tok in tokens]]

    pcm = np.frombuffer(padded, dtype=np.int16).reshape(n_chunks, -1).astype(np.float32)
    rms = np.sqrt(np.mean(pcm * pcm, axis=1))
    peak = float(np.max(rms))
    floor = max(140.0, peak * 0.04)
    voiced = np.flatnonzero(rms >= floor)
    onset = int(voiced[0]) if len(voiced) else 0
    last_voiced = int(voiced[-1]) if len(voiced) else (n_chunks - 1)
    effective_lead = min(lead_chunks, max(1, n_chunks // 3))
    start_chunk = min(max(effective_lead, onset), n_chunks - 1)
    end_chunk = max(start_chunk, min(last_voiced, n_chunks - 1))

    weights = [_spoken_weight(tok) for tok in tokens]
    cum_starts: list[float] = []
    acc = 0.0
    for base, pause in weights:
        cum_starts.append(acc)
        acc += base + pause
    total_weight = max(acc, 1.0)

    active_rms = np.maximum(rms[start_chunk : end_chunk + 1], max(floor, peak * 0.08))
    cdf = np.concatenate(([0.0], np.cumsum(active_rms)))
    cdf = cdf / cdf[-1]
    span = end_chunk - start_chunk + 1

    token_map: dict[int, list[str]] = {}
    prev_chunk = start_chunk - 1
    for idx, (tok, w_start) in enumerate(zip(tokens, cum_starts)):
        frac = w_start / total_weight
        rel = int(np.searchsorted(cdf[:-1], frac, side="right")) - 1
        rel = max(0, min(span - 1, rel))
        target = start_chunk if idx == 0 else start_chunk + rel
        if idx > 0 and target <= prev_chunk:
            remaining_tokens = len(tokens) - idx
            if prev_chunk + 1 <= end_chunk and (end_chunk - (prev_chunk + 1)) >= (remaining_tokens - 1):
                target = prev_chunk + 1
            else:
                target = prev_chunk
        prev_chunk = target
        token_map.setdefault(target, []).append(tok)

    slices: list[tuple[bytes, str | None]] = []
    ordered = sorted(token_map)
    cursor = 0
    for pos, c_idx in enumerate(ordered):
        if c_idx > cursor:
            slices.append((padded[cursor * chunk_bytes : c_idx * chunk_bytes], None))
            cursor = c_idx
        toks = token_map[c_idx]
        for tok in toks[:-1]:
            slices.append((b"", tok))
        until = ordered[pos + 1] if pos + 1 < len(ordered) else n_chunks
        slices.append((padded[c_idx * chunk_bytes : until * chunk_bytes], toks[-1]))
        cursor = until
    if cursor < n_chunks:
        slices.append((padded[cursor * chunk_bytes :], None))
    return slices


def _split_sentences(text: str) -> list[str]:
    """Split multi-sentence replies so sentence 1 synthesizes before later sentences."""
    stripped = " ".join(text.split())
    if not stripped:
        return []
    parts = re.split(r"(?<=[!?।]|\.(?!\d))\s+(?=\S)", stripped)
    chunks: list[str] = []
    for part in parts:
        if chunks and (len(chunks[-1]) < 14 or re.search(r"\b(?:Rev|No|Dr|Rs)\.$", chunks[-1], re.I)):
            chunks[-1] = f"{chunks[-1]} {part}"
        else:
            chunks.append(part)
    return chunks or [stripped]


class OwnedLLM(OpenAILLMService):
    def __init__(self, dialogue, **kwargs):
        super().__init__(**kwargs)
        self.dialogue = dialogue

    async def process_frame(self, frame, direction):
        if isinstance(frame, LLMContextFrame):
            token = _response_scope.set(frame.metadata[RESPONSE_ID])
            try:
                await super().process_frame(frame, direction)
            finally:
                _response_scope.reset(token)
        else:
            await super().process_frame(frame, direction)

    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        if isinstance(frame, (LLMTextFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame)):
            response_id = _response_scope.get()
            if not self.dialogue.accepts(response_id):
                return
            frame.metadata[RESPONSE_ID] = response_id
        await super().push_frame(frame, direction)


class OwnedKokoro(KokoroTTSService):
    dialogue = None

    def __init__(self, *, cached_kokoro=None, settings=None, **kwargs):
        if cached_kokoro is None:
            super().__init__(settings=settings, **kwargs)
            return
        default_settings = self.Settings(model=None, voice=None, language=Language.EN, speed=1.0)
        if settings is not None:
            default_settings.apply_update(settings)
        TTSService.__init__(self, push_start_frame=True, push_stop_frames=True, settings=default_settings, **kwargs)
        self._kokoro = cached_kokoro
        if self._settings.voice not in self._kokoro.voices:
            raise ValueError(f"Kokoro TTS voice '{self._settings.voice}' is not in the voices file")

    async def process_frame(self, frame, direction):
        if isinstance(frame, (LLMTextFrame, LLMFullResponseStartFrame,
                              LLMFullResponseEndFrame, TTSSpeakFrame)):
            response_id = frame.metadata.get(RESPONSE_ID)
            if not self.dialogue.accepts(response_id):
                return
            token = _response_scope.set(response_id)
            try:
                await super().process_frame(frame, direction)
            finally:
                _response_scope.reset(token)
        else:
            await super().process_frame(frame, direction)

    def _started_contexts(self) -> set[str]:
        contexts = getattr(self, "_spoken_contexts", None)
        if contexts is None:
            contexts = set()
            self._spoken_contexts = contexts
        return contexts

    async def on_audio_context_completed(self, context_id: str):
        self._started_contexts().discard(context_id)
        await super().on_audio_context_completed(context_id)

    async def on_audio_context_interrupted(self, context_id: str):
        self._started_contexts().discard(context_id)
        await super().on_audio_context_interrupted(context_id)

    async def run_tts(self, text, context_id):
        # Ownership comes from the input frame, not whichever turn is now active.
        response_id = _response_scope.get()
        started = self._started_contexts()
        for chunk in _split_sentences(text):
            if not self.dialogue.accepts(response_id):
                return
            display_text = f" {chunk}" if context_id in started else chunk
            tagged = False
            settings = getattr(self, "_settings", None)
            saved_voice_lang = None
            if settings is not None and self.dialogue.language == "hinglish":
                saved_voice_lang = (settings.voice, settings.language)
                if re.search(r"[\u0900-\u097F]", chunk) or detect_turn_language(chunk) == "hinglish":
                    settings.voice = "hf_alpha"
                    settings.language = "hi"
                else:
                    settings.voice = "af_heart"
                    settings.language = "en-us"
            try:
                async with aclosing(super().run_tts(chunk, context_id)) as stream:
                    async for frame in stream:
                        if not self.dialogue.accepts(response_id):
                            return
                        frame.metadata[RESPONSE_ID] = response_id
                        if isinstance(frame, TTSAudioRawFrame) and not tagged:
                            frame.metadata[SPOKEN_TEXT] = display_text
                            started.add(context_id)
                            tagged = True
                        yield frame
            finally:
                if saved_voice_lang is not None:
                    settings.voice, settings.language = saved_voice_lang


class OutputGuard(FrameProcessor):
    def __init__(self, dialogue):
        super().__init__()
        self.dialogue = dialogue

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSAudioRawFrame):
            response_id = frame.metadata.get(RESPONSE_ID)
            if not self.dialogue.accepts(response_id):
                return
            self.dialogue.output_audio(response_id)
        await self.push_frame(frame, direction)


class SpokenTextAligner(FrameProcessor):
    """Interleave word reveal frames with audio slices ahead of transport output."""
    def __init__(self, dialogue):
        super().__init__()
        self.dialogue = dialogue
        self._pending_response_id: int | None = None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            self._pending_response_id = None
            await self.push_frame(frame, direction)
            return
        if isinstance(frame, TTSAudioRawFrame):
            response_id = frame.metadata.get(RESPONSE_ID)
            if not self.dialogue.accepts(response_id):
                return
            self._pending_response_id = response_id
            chunk_text = frame.metadata.get(SPOKEN_TEXT)
            if chunk_text:
                slices = align_spoken_slices(
                    chunk_text, frame.audio, frame.sample_rate, frame.num_channels
                )
                for audio_bytes, token in slices:
                    if token:
                        delta = SpokenDeltaFrame(text=token, response_id=response_id)
                        delta.metadata[RESPONSE_ID] = response_id
                        await self.push_frame(delta, direction)
                    if audio_bytes:
                        part = TTSAudioRawFrame(
                            audio=audio_bytes,
                            sample_rate=frame.sample_rate,
                            num_channels=frame.num_channels,
                            context_id=getattr(frame, "context_id", None),
                        )
                        part.metadata[RESPONSE_ID] = response_id
                        part.transport_destination = frame.transport_destination
                        part.interruptible = frame.interruptible
                        await self.push_frame(part, direction)
                return
        elif isinstance(frame, TTSStoppedFrame):
            rid = self._pending_response_id
            self._pending_response_id = None
            if rid is not None and self.dialogue.accepts(rid):
                end = SpokenEndFrame(response_id=rid)
                end.metadata[RESPONSE_ID] = rid
                await self.push_frame(end, direction)
        await self.push_frame(frame, direction)


def attach_spoken_sync(output_transport, dialogue) -> None:
    """Emit spoken word and completion events only as output transport drains audio."""
    original_write = output_transport.write_transport_frame

    async def write_transport_frame(frame):
        if isinstance(frame, SpokenDeltaFrame):
            dialogue.token(frame.response_id, frame.text)
            return
        if isinstance(frame, SpokenEndFrame):
            dialogue.finish_generation(frame.response_id)
            return
        await original_write(frame)

    output_transport.write_transport_frame = write_transport_frame
