"""Preserve response ownership across asynchronous generation and audio queues."""
from contextlib import aclosing
from contextvars import ContextVar
import re

from pipecat.frames.frames import (
    LLMContextFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame,
    LLMTextFrame, TTSAudioRawFrame, TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.tts_service import TTSService
from pipecat.transcriptions.language import Language

RESPONSE_ID = "voiceops_response_id"
_response_scope = ContextVar("voiceops_response", default=None)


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

    async def run_tts(self, text, context_id):
        # Ownership comes from the input frame, not whichever turn is now active.
        response_id = _response_scope.get()
        for chunk in _split_sentences(text):
            if not self.dialogue.accepts(response_id):
                return
            async with aclosing(super().run_tts(chunk, context_id)) as stream:
                async for frame in stream:
                    if not self.dialogue.accepts(response_id):
                        return
                    frame.metadata[RESPONSE_ID] = response_id
                    yield frame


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
