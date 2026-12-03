"""Preserve response ownership across asynchronous generation and audio queues."""
from contextlib import aclosing
from contextvars import ContextVar

from pipecat.frames.frames import (
    LLMContextFrame, LLMFullResponseStartFrame, LLMFullResponseEndFrame,
    LLMTextFrame, TTSAudioRawFrame, TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.kokoro.tts import KokoroTTSService

RESPONSE_ID = "voiceops_response_id"
_response_scope = ContextVar("voiceops_response", default=None)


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
        if not self.dialogue.accepts(response_id):
            return
        async with aclosing(super().run_tts(text, context_id)) as stream:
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
