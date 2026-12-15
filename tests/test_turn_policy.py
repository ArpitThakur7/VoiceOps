import asyncio

import pytest
from pipecat.frames.frames import TranscriptionFrame

from voiceops.turn_policy import SmartTurnTimeout, classify_turn_completion


def test_classify_turn_completion_distinguishes_incomplete_and_complete_clauses():
    assert classify_turn_completion("Actually, my dishwasher model is") == "incomplete"
    assert classify_turn_completion("मेरे पास") == "incomplete"
    assert classify_turn_completion("My oven is broken, and") == "incomplete"
    assert classify_turn_completion("Wait,") == "incomplete"
    assert classify_turn_completion("My Aster D100 shows E24.") == "complete"
    assert classify_turn_completion("मेरा फ्रिज ठंडा नहीं कर रहा है।") == "complete"
    assert classify_turn_completion("Confirm booking.") == "complete"
    assert classify_turn_completion("Aster D100") == "neutral"


def test_smart_turn_timeout_adapts_window_to_clause_completeness():
    strategy = SmartTurnTimeout(user_speech_timeout=0.65, complete_timeout=0.52, incomplete_timeout=1.15)
    assert strategy.effective_timeout() == 0.65
    strategy._text = "Actually my model is"
    assert strategy.effective_timeout() == 1.15
    strategy._text = "My Aster D100 shows E24."
    assert strategy.effective_timeout() == 0.52


@pytest.mark.asyncio
async def test_smart_turn_timeout_triggers_speculative_prefetch_on_transcript():
    seen = []

    async def prefetch(text: str):
        seen.append(text)

    strategy = SmartTurnTimeout(user_speech_timeout=0.65, on_transcript=prefetch)
    strategy._vad_user_speaking = True
    await strategy._handle_transcription(TranscriptionFrame("My fridge is warm.", "user", "now", finalized=True))
    await asyncio.sleep(0)
    assert seen == ["My fridge is warm."]
