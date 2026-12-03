# Architecture

## Phase one

Browser microphone -> local WebRTC -> Silero VAD -> faster-whisper -> conversation context ->
Qwen3-4B through llama.cpp -> Kokoro ONNX -> local WebRTC -> browser speaker.

FastAPI serves the compiled React interface, negotiates WebRTC offers, reports model readiness,
and enforces a single active session. Pipecat manages audio frames, turn aggregation, speech
generation, and connection cleanup. The frontend displays transcripts, connection state, and
measured pipeline events. Context is bounded to keep the 4B model within the laptop budget.

Whisper uses buffered utterances. Speech synthesis emits audio chunks. All inference uses local
model assets. Readiness fails clearly when assets or the local language-model server are missing.

```mermaid
flowchart LR
    Mic[Browser microphone] -->|WebRTC / Opus| In[Pipecat audio input]
    In --> STT[Whisper small.en / CPU int8]
    STT --> Turn[Silero VAD + turn aggregation]
    Turn --> Context[Bounded conversation context]
    Context -->|Local HTTP / streamed text| LLM[Qwen3 4B / llama.cpp / GPU]
    LLM --> TTS[Kokoro ONNX / CPU]
    TTS -->|WebRTC / Opus| Speaker[Browser playback]
    Turn -. transcript and turn events .-> UI[React conversation view]
    LLM -. generated text events .-> UI
    TTS -. speech state events .-> UI
```

### Session lifecycle

1. The launcher starts llama.cpp on loopback port 8081 with a fresh internal API key,
   waits for model health, then starts FastAPI on loopback port 8080.
2. The browser polls `/api/status`. Start is enabled only when speech assets exist and
   the model server is healthy. Speech services are loaded when a session is requested.
3. A user gesture requests microphone permission. The browser creates an audio track,
   a data channel, and an SDP offer; `/api/offer` reserves the single session atomically.
4. The server initializes local WebRTC, launches the pipeline, and returns its SDP answer
   and an opaque session ID. Another offer receives HTTP 409 while the reservation is held.
5. Audio enters the pipeline at 16 kHz. VAD tracks speech boundaries; Whisper recognizes
   buffered utterances. The user aggregator combines recognized text with turn state.
6. The context processor preserves the system instruction and a recent message window.
   Qwen generates at most 120 completion tokens with thinking disabled. The application
   uses a 4,096-token model context and bounds recent message characters before inference.
7. Kokoro synthesizes short text chunks at 24 kHz. The transport encodes outgoing audio;
   the browser plays it and receives transcript/state events over the same peer connection.
8. End conversation stops microphone tracks and sends `DELETE /api/sessions/{id}`.
   Disconnect, idle expiry (90 seconds), maximum duration (600 seconds), and pipeline
   completion trigger cleanup. The next session receives fresh in-memory conversation state.

### Responsibilities and failure handling

| Location | Responsibility |
| --- | --- |
| `apps/web/src/voice.ts` | Microphone, SDP exchange, playback recovery, and peer teardown |
| `apps/web/src/App.tsx` | Readiness, transcript, session state, timer, and event display |
| `backend/voiceops/server.py` | Origin/host checks, readiness, session admission, and cleanup |
| `backend/voiceops/pipeline.py` | Speech services, turn processing, context limits, and browser events |
| `scripts/setup_models.py` | Pinned asset acquisition, checksums, and guarded archive extraction |
| `scripts/run.py` | Process ownership, health waits, local configuration, and shutdown |
| `scripts/smoke_voice.py` | Repeatable real-model audio transport test and local measurement report |

Microphone denial is shown in the client. Playback restrictions expose an Enable audio button.
Missing assets/model health produce HTTP 503 before allocating a session. Speech errors appear
in the event stream; pipeline termination also reports the session ending. Provider debug logs
are disabled to avoid storing transcripts/prompts. Diagnostic logs remain local and ignored by Git.

The generated transcript can contain words that are interrupted before playback completes;
it is not an authoritative record of what a listener heard. Phase 2 labels interrupted replies
explicitly; exact word-level playout acknowledgments remain future work. No customer records
or real bookings exist yet.

## Phase two — implemented

Each session owns a `Dialogue` with monotonically increasing turn and response IDs. The
conversation state records its revision, latest user text, currently mentioned appliance,
interruption count, and active response. It is discarded when the session ends.

```mermaid
sequenceDiagram
    participant U as User audio
    participant P as Pipecat turn pipeline
    participant D as Dialogue state
    participant G as LLM and TTS guards
    participant B as Browser
    U->>P: Speech while agent is responding
    P->>D: User started / interruption
    D->>D: Invalidate old response ID
    D->>B: response_interrupted
    P->>G: Cancel generation and flush output queues
    B->>B: Mute buffered playback; mark old reply interrupted
    U->>P: Correction finishes
    P->>P: Wait for final Whisper segment and quiet interval
    P->>D: Commit corrected turn and appliance state
    D->>G: New response ID
    G->>G: Tag text and audio with originating response
    G->>B: Valid new response text/audio
    B->>B: Resume playback for new response only
```

`OwnedLLM` carries response identity through asynchronous completion with a context variable.
`OwnedKokoro` takes identity from the input frame and preserves it through synthesis. A late
CPU result cannot acquire the identity of a newer turn. `OutputGuard` checks audio ownership
again immediately before transport. Pipecat remains responsible for cancelling its tasks and
flushing queued playback; the application guards reject late results around that machinery.

`FinalizedSpeechTimeout` fixes a local Whisper edge case: the default latency timer can expire
while another sentence is still in the transcription queue. A turn now requires the final-segment
signal as well as the normal quiet interval. This subclass uses one internal hook from pinned
Pipecat 1.17.0; review it and rerun the delayed-transcription regression test before upgrading.
The aggregator watchdog still bounds stalled turns to 10 seconds.

Appliance state is a small rule-based English parser covering washing machines, dishwashers,
refrigerators/fridges, microwaves, ovens, and dryers. One positive mention updates it; simple
preceding negation excludes a mention; multiple positive candidates make it unknown. This
is limited mention tracking, not verification of ownership or general semantic extraction.
Only the canonical enum enters the system instruction; raw utterances stay user messages.

The browser reducer rejects duplicate/out-of-order sequence numbers and deltas belonging to
an interrupted or superseded response. The connection also checks event ordering, bounds
negotiation time, and releases microphone tracks on exit. The activity panel distinguishes
server timings from the decoded-audio measurements in [the evaluation report](phase2-evaluation.md).

## Roadmap

1. Implemented: speech loop and a local start/stop interface.
2. Implemented: tuned interruptions, stale-response cancellation, and structured conversation state.
3. PostgreSQL-backed service coverage, policy lookup, availability, and confirmed booking.
4. Idempotent writes, timeout reconciliation, concurrent booking protection, and rescheduling.
5. Persisted event timelines, replay, and operator handoff.
6. Repeatable speech and workflow evaluations with held-out scenarios.

### Phase two acceptance checks

- Speak over a response and measure time until audible output stops.
- Correct a detail mid-turn and verify the next answer uses the corrected state.
- Reconnect after interrupted generation and check for stale text/audio or leaked sessions.
- Repeat a fixed set of utterances and report latency percentiles, transcription errors,
  and interruption success with hardware and test conditions attached.

These synthetic checks are implemented in `scripts/evaluate_conversation.py`. Physical browser
audio checks remain manual. Phase three adds actual service/availability tools and confirmed
booking, with database changes kept behind explicit user confirmation and validated proposals.

## Business workflow

Collect details -> check options -> offer a slot -> confirm a versioned proposal -> execute ->
verify completion. Corrections invalidate prior proposals. Uncertain writes are reconciled by
operation ID before retrying. Customer identity comes from the authenticated session.

## Future data model

Customers, services, slots, bookings, proposals, operations, sessions, turns, events, tool calls,
policy documents/chunks, handoffs, and evaluation runs. Audio retention is opt-in.

## Verification

Check setup and readiness, resource cleanup, single-session admission, microphone permissions,
transcription, model output, speech output, and a browser round trip. Synthetic audio can validate
the transport and models. A human microphone conversation is recorded as verified only after
observing it. Report timing measurements with their boundaries and test conditions.
