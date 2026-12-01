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

## Planned phases

1. Speech loop and a local start/stop interface.
2. Tuned interruptions, stale-response cancellation, and structured conversation state.
3. PostgreSQL-backed service coverage, policy lookup, availability, and confirmed booking.
4. Idempotent writes, timeout reconciliation, concurrent booking protection, and rescheduling.
5. Persisted event timelines, replay, and operator handoff.
6. Repeatable speech and workflow evaluations with held-out scenarios.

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
