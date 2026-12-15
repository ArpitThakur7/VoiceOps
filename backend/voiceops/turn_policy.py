"""Semantic smart-turn endpointing and speculative prefetch hooks for Pipecat 1.17."""
import asyncio
from collections.abc import Awaitable, Callable
import inspect
import re

from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy

_INCOMPLETE_TAILS = frozenset({
    "a", "an", "and", "or", "but", "so", "because", "if", "when", "while",
    "to", "for", "with", "of", "in", "on", "at", "from", "by", "about",
    "my", "your", "the", "this", "that", "is", "are", "was", "were", "am",
    "not", "model", "actually", "sorry",
    "और", "या", "लेकिन", "मगर", "तो", "कि", "की", "के", "का", "को",
    "से", "में", "पर", "मेरा", "मेरी", "मेरे", "अपने", "अपनी", "अपना", "पास", "अगर", "जब", "क्योंकि",
})
_COMPLETE_SINGLE_WORDS = frozenset({
    "yes", "yeah", "no", "nope", "hello", "hi", "hey", "thanks", "skip",
    "repeat", "operator", "namaste", "नमस्ते", "हाँ", "हां", "नहीं", "ठीक",
})


def classify_turn_completion(text: str) -> str:
    """Classify partial transcript as 'incomplete', 'complete', or 'neutral'."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return "neutral"
    if cleaned.endswith((",", ";", ":", "-", "—", "...")):
        return "incomplete"
    stripped = re.sub(r"[.!?।॥…\"'’”)]+$", "", cleaned).strip()
    if not stripped:
        return "neutral"
    tokens = stripped.casefold().split()
    last = tokens[-1]
    if last in _INCOMPLETE_TAILS:
        return "incomplete"
    if cleaned.endswith((".", "!", "?", "।", "॥")) and (len(tokens) >= 2 or last in _COMPLETE_SINGLE_WORDS):
        return "complete"
    if len(tokens) == 1 and last in _COMPLETE_SINGLE_WORDS:
        return "complete"
    return "neutral"


class FinalizedSpeechTimeout(SpeechTimeoutUserTurnStopStrategy):
    async def _maybe_report_user_turn_stopped(self):
        # CPU Whisper may still have a second segment queued after the stock STT
        # latency timer expires. Answer only after its last segment is finalized.
        # Keep the upstream pause timer, VAD checks and aggregator watchdog.
        if self._transcript_finalized:
            await super()._maybe_report_user_turn_stopped()


class SmartTurnTimeout(FinalizedSpeechTimeout):
    """Adaptive turn timeout that waits longer on incomplete clauses and prefetches hot reads."""

    def __init__(
        self,
        *,
        user_speech_timeout: float = 0.65,
        complete_timeout: float | None = None,
        incomplete_timeout: float | None = None,
        on_transcript: Callable[[str], Awaitable[None] | None] | None = None,
        **kwargs,
    ):
        super().__init__(user_speech_timeout=user_speech_timeout, **kwargs)
        self._base_timeout = user_speech_timeout
        self._complete_timeout = complete_timeout if complete_timeout is not None else max(0.45, user_speech_timeout - 0.12)
        self._incomplete_timeout = incomplete_timeout if incomplete_timeout is not None else min(1.5, user_speech_timeout + 0.50)
        self._on_transcript = on_transcript
        self._prefetch_tasks: set[asyncio.Task] = set()

    def effective_timeout(self) -> float:
        kind = classify_turn_completion(self._text)
        if kind == "incomplete":
            return self._incomplete_timeout
        if kind == "complete":
            return self._complete_timeout
        return self._base_timeout

    async def _handle_transcription(self, frame):
        if self._on_transcript and getattr(frame, "text", "").strip():
            result = self._on_transcript(frame.text)
            if inspect.isawaitable(result):
                task = asyncio.create_task(result)
                self._prefetch_tasks.add(task)
                task.add_done_callback(self._prefetch_tasks.discard)
        await super()._handle_transcription(frame)

    async def _restart_user_speech_timer(self):
        self._user_speech_timeout = self.effective_timeout()
        await super()._restart_user_speech_timer()
