# Phase 2 verification — 2026-12-03

Phase 2 implements interruptible conversations, response ownership across LLM/TTS queues,
explicit appliance correction state, and repeatable local WebRTC evaluation. No model API
subscription or new cloud resource was added.

## Verified behavior

| Check | Result |
| --- | --- |
| Python regression suite | 19 passed |
| Browser event reducer tests | 3 passed |
| TypeScript/Vite production build | Passed |
| Python dependency consistency | Passed |
| Real audio interruption/correction trials | 3 of 3 passed |
| Brief 80 ms synthetic speech burst | Ignored in all 3 trials |
| Follow-up retains corrected appliance | 3 of 3 passed |
| Close during generation and reconnect | Passed; new conversation starts at turn 1 |
| Browser inspection | Phase 2 copy, busy-session control, activity disclosure; no console errors |

## Final measured run

Windows laptop, RTX 4050 6 GB, 16 GB RAM. Whisper small.en runs on CPU int8, Qwen3 4B
Q4_K_M on the GPU, and Kokoro ONNX on CPU. The client is an aiortc WebRTC peer sending
synthetic Kokoro `af_heart` speech, with no microphone or speaker involved.

| Measurement | Result | Samples |
| --- | --- | --- |
| Maximum interruption-input start to last old decoded audio | 644 ms | 3 interruptions |
| Median input-end to first decoded response audio | 3654 ms | 6 replies |
| 95th percentile input-end to first decoded response audio | 4178 ms | 6 replies |
| Mean per-utterance word error rate | 0.0 | 9 utterances |
| Fresh-session reply latency after reconnect | 3191 ms | 1 reply |

Percentiles use NumPy's default linear interpolation. They describe this small run only.
The nine utterances repeat three fixed phrases; zero error here does not establish general
recognition accuracy. Results vary with laptop load. Earlier development runs produced
different timings; this table uses the final checked implementation and is not a speedup claim.

## Test sequence and measurement boundaries

1. Connect a real WebRTC peer and wait for the spoken greeting to finish.
2. Send an 80 ms prefix of a speech fixture and confirm that it does not start a turn.
3. Say: "My washing machine is leaking. Please tell me what information you need."
   The sentence pause must not create two turns while Whisper still has queued transcription.
4. After receiving decoded assistant speech, begin: "Sorry, I meant my dishwasher, not my
   washing machine. Which appliance did I say?"
5. Require an interruption event for the old response, no later text for that response,
   and old audio stopping in under one second. Require over 300 ms of sustained silence
   before the new response begins. Then require the answer to mention the dishwasher.
6. Ask: "What appliance are we discussing now?" Require the corrected detail to persist.
7. Repeat three times, then close a session during generation. Reconnect and ask about an
   oven; require a fresh turn counter, oven state, an appropriate answer, and released sessions.

Audio activity is measured from decoded 48 kHz mono PCM frames with RMS above 120 in int16
units. Timestamps are taken at frame receipt, so network buffering and frame granularity are
included. The interruption measure is not the server's cancellation time and is not physical
speaker latency. The UI's server metrics have separate, explicit boundaries: VAD stop to first
token, VAD stop to output audio, and interruption to transport stop.

Word error rate is edit distance divided by reference word count after lowercasing and
punctuation removal. Semantic checks cover named appliances and one unsupported-action phrase;
they are not a general judge of model truthfulness or conversation quality.

## Reproduce

Start VoiceOps, ensure no other conversation is active, then run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts\evaluate_conversation.py --repeats 3
```

The script exits nonzero on failure and writes a report even when a scenario fails. Generated
fixtures, synthetic event transcripts and the full report stay under ignored `runtime/evaluations/`.
`scripts/smoke_voice.py` remains a smaller one-turn test; its timing now explicitly excludes
the greeting, which has its own response ID.

## Remaining manual checks and limits

Use headphones, start a browser conversation, interrupt mid-sentence, correct the appliance,
and check that the old speech stops and the next reply uses the correction. Test mute/unmute,
End session, and that the browser microphone indicator clears. Repeat without headphones to
assess echo. These physical-device checks have not been claimed as completed.

Accents, background noise, long pauses, adversarial phrasing, weak hardware, and longer
conversations are not covered by this small suite. Appliance extraction deliberately supports
only simple English mentions and preceding negation; unsupported wording may require clarification.
Generated transcript text is not an exact record of words a listener heard before interruption.
Booking/database tools and persisted replay remain later phases.
