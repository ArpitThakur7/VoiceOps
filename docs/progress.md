# Progress

## Section 1 — project foundation

- Created a local-first Python package and documented phase boundaries.
- Selected Pipecat 1.17.0 from PyPI and confirmed Python 3.13 support in upstream metadata.
- Confirmed GitHub account access, 16 GB system RAM, and RTX 4050 6 GB GPU.
- Next section installs isolated dependencies and implements the voice runtime.

## Phase-one completion criteria

- [x] Isolated environment and reproducible dependency locks
- [x] Local model acquisition and launcher
- [x] WebRTC speech pipeline
- [x] Browser interface with transcript and readiness feedback
- [x] Automated checks and real model round trip
- [ ] Human microphone verification

## Section 2 — browser voice interface

- Added the responsive React voice workspace with readiness, microphone controls,
  generated-response transcript, a microphone waveform, and a pipeline event list.
- Added WebRTC negotiation, playback permission recovery, and session teardown.
- Production TypeScript/Vite build passes. Real audio integration is checked in the next section.

## Section 3 — local speech runtime (2026-12-02)

- Installed the isolated Python environment, pinned dependencies, models, and CUDA runtime.
- Implemented WebRTC admission, STT/LLM/TTS processing, bounded context, session limits,
  unique browser events, and explicit teardown. Local LLM access uses an ephemeral key.
- Disabled verbose pipeline logging that would otherwise include prompts/transcripts.
- Added model download verification, setup/start scripts, and a synthetic WebRTC test.
- Five automated checks pass; Python dependency consistency and the production web build pass.
- Two successful real-model audio runs transcribed the appliance request correctly and returned
  relevant speech. End-of-input to first-response-audio measurements were 3315 ms and 3217 ms.
- The final run also verified that a second concurrent session receives HTTP 409 and that
  ending a conversation releases the session. Runtime Hugging Face access was set offline.
- Browser inspection verified ready state, desktop layout, and no horizontal overflow at a
  narrow viewport. Human microphone, browser playback, and interruption quality remain unverified.
