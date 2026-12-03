"""Turn policy for local segmented Whisper, pinned to Pipecat 1.17."""
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy


class FinalizedSpeechTimeout(SpeechTimeoutUserTurnStopStrategy):
    async def _maybe_report_user_turn_stopped(self):
        # CPU Whisper may still have a second segment queued after the stock STT
        # latency timer expires. Answer only after its last segment is finalized.
        # Keep the upstream pause timer, VAD checks and aggregator watchdog.
        if self._transcript_finalized:
            await super()._maybe_report_user_turn_stopped()
