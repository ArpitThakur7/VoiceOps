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

## Section 4 — setup verification and handoff (2026-12-02)

- Reran the complete setup script successfully: locked dependencies, model/runtime verification,
  editable package installation, npm clean installation, and the production build completed.
- Added installation, launch, verification, troubleshooting, model-source, and lifecycle documentation.
- GitHub synchronization recovered after a temporary certificate-trust failure. The repository
  remains private; milestones are separate commits in the same repository.
- Stopped test-owned model and application processes. Start the installed project with `start.ps1`.
- Next manual check: start a conversation in the browser, allow microphone access, speak a request,
  hear the response, then end the conversation and confirm the browser microphone indicator clears.
- Next implementation section: phase-two interruption handling and evaluation; booking actions are
  deliberately outside this first implementation.

## Section 5 — Phase 2 turn handling and response ownership (2026-12-03)

- Added per-session turn revisions, response IDs, ordered events, interruption state, and timing events.
- Bound streamed LLM output and TTS synthesis to their original response; cancelled or stale text and
  audio are rejected before playback. Pipecat cancels its generation tasks and queued output.
- Fixed premature replies between sentences: local Whisper must finalize its last queued segment
  before the turn ends. The pause policy uses 180 ms voice-start detection, 200 ms voice-stop
  detection, a 650 ms quiet interval, and the aggregator's 10-second watchdog.
- Added explicit appliance state with aliases, simple negation and ambiguity handling. New sessions
  clear it; corrections update it before model generation. This is a limited English demo parser.
- Nineteen Python regression checks pass, including delayed transcription, late generation callbacks,
  stale queued audio, correction/negation, admission, origin checks, and evaluation metrics.
- Real-model interruption, correction, follow-up memory, and reconnect tests pass on the implementation;
  the final repeated evaluation and browser checkpoint are recorded in the following sections.

## Section 6 — interruption-aware browser client (2026-12-03)

- Added a typed session reducer that rejects duplicate/out-of-order events and stale response deltas.
- Interrupted replies retain their generated text with an explicit interrupted label. The UI states
  that generated text is not proof of full playback, and displays the currently mentioned appliance.
- Browser playback mutes on an interruption and resumes for the next valid response. Added a
  connection timeout, bounded teardown request, and microphone/session cleanup on page exit.
- Added turn/interrupt counts and measured server timing events to the expandable activity panel.
- Three client regression checks and the production TypeScript/Vite build pass. Browser inspection
  confirmed the Phase 2 interface, single-session busy state, activity disclosure, and no console errors.
- Physical microphone, browser audio output, acoustic echo, and diverse accents still require manual
  testing. Server audio validation uses a synthetic aiortc peer, not a physical audio device.

## Section 7 — repeatable audio evaluation and Phase 2 handoff (2026-12-03)

- Added the three-trial evaluation command and explicit measurement boundaries. It checks short
  speech bursts, sentence pauses, real mid-response interruption, corrected follow-up memory,
  stale text rejection, transcription error rate, session cleanup, and reconnect during generation.
- The final implementation passed all three trials and reconnect. Maximum old-audio stop time:
  644 ms. Six reply measurements: median 3654 ms and p95 4178 ms. Nine repeated fixture utterances:
  mean per-utterance word error rate 0.0. These are small synthetic development measurements.
- The one-turn smoke command also passes; greeting audio is now excluded from response latency.
- Added the Phase 2 architecture, usage instructions, evaluation report, and remaining manual checks.
- Final automatic checks: 19 Python tests, 3 browser reducer tests, production build, dependency
  consistency, and real-model audio evaluation pass. Model assets and synthetic recordings remain
  local and ignored by Git. No new paid dependency or hosted service was introduced.
- Phase 2 implementation is ready. The next implementation phase is database-backed service lookup,
  availability, and confirmed booking. Human microphone/speaker and acoustic echo checks are pending.

## Section 8 — Phase 3 PostgreSQL booking foundation (2026-12-03)

- Added an isolated SCRAM-authenticated PostgreSQL 18 cluster on loopback port 55432 using
  the already installed PostgreSQL 18.4 binaries. System database services remain unchanged.
- Added six demo service policies, coverage checks, seven-day availability, expiring proposals,
  and persistent booking receipts. Parameters, transactions, and unique constraints protect writes.
- Confirmation retries return the original receipt; concurrent claims cannot double-book a slot.
- Ten real PostgreSQL tests pass in isolated schemas, covering rejected confirmations and persistence.
- Setup and launch manage the project database. Fixed Windows daemon handle inheritance that could
  otherwise keep a database startup command waiting after PostgreSQL was ready.
- The next section connects these operations to the voice agent and browser confirmation flow.

## Section 9 — Phase 3 voice tools and explicit confirmation (2026-12-03)

- Added validated service/policy, availability and proposal tools using the installed local Qwen model.
- The model cannot invoke booking writes. The application accepts a standalone explicit voice
  confirmation or a matching on-screen proposal ID/revision, then reads the committed receipt.
- New utterances invalidate old proposals; speech immediately blocks stale screen confirmation.
  Correcting the appliance clears previous slots. Interrupted lookup results cannot repopulate them.
- Added local API endpoints, database readiness, tool events and versioned booking snapshots.
- Regression checks cover ambiguous/negated consent, wrong sessions, corrected speech, late tools,
  cancellation after accepted consent, duplicate acknowledgments and unsupported model claims.
- Live-model testing caught Qwen describing a proposal without a tool call. Explicit booking
  commands now require the appropriate tool, and missing tool execution fails visibly without a write.

## Section 10 — Phase 3 review interface and end-to-end verification (2026-12-03)

- Added the booking panel: appliance/area controls, service policy, four available slots, full
  proposal review, explicit confirmation, expiry feedback, and persistent receipt/history display.
- Added versioned HTTP reconciliation alongside data-channel events, plus client regression tests
  preventing stale snapshots or old response completions from re-enabling confirmation.
- All 43 Python checks and 5 client checks pass; the production build and dependency check pass.
- The real-model eight-turn booking scenario passed, including correction, ambiguous-consent
  rejection, exact confirmation, duplicate receipt and persistence after reconnecting.
- Real-model interruption/correction/reconnect regression passed; old decoded audio stopped
  within 674 ms in the single new trial. Measurements and limits are recorded in docs/phase3.md.
- Browser inspection verified the narrow layout and saved demo receipt, with no console errors.
  Physical microphone/browser playback remains a manual check; no real appointments were created.
- Phase 3 is implemented. Next: Phase 4 durable operation recovery, timeout reconciliation and
  rescheduling. Baseline idempotency and slot uniqueness already protect this local booking flow.

## Section 11 — Phase 4 durable operations and atomic changes (2026-12-03)

- Added a transactional versioned migration preserving Phase 3 bookings and original retry receipts.
- Explicit confirmations can now be durably accepted before execution. The operation ledger and
  business mutation commit together; duplicate workers return the same terminal result.
- Added cancellation with retained history and atomic rescheduling of the same booking ID.
  Active-only slot uniqueness and booking revisions reject conflicting changes.
- Database checks cover accepted work after expiry/session end, unconfirmed work exclusion,
  injected connection loss, competing operations, replacement conflicts and migration preservation.
- Next section connects durable recovery and change proposals to the application and voice interface.

## Section 12 — voice consent and operation recovery (2026-12-03)

- Added voice and HTTP workflows to list appointments, review a cancellation, or choose a new
  slot for the same booking. Checking availability again preserves the selected appointment.
- Each proposed action has its own confirmation phrase. Qualifiers and numbers prevent a
  phrase from authorizing a change. The database records whether consent came from voice or screen.
- The app resumes accepted operations on startup and checks again every five seconds. Callers
  can check an operation after disconnecting and recover it using the same ID. The API reports
  an unknown outcome separately from a request whose acceptance was recorded.
- The process-crash evaluation passed all five cases, including a lost response after commit.
  Tests cover changed terms, concurrent confirmations, database outages and consent wording.

## Section 13 — Phase 4 booking controls and end-to-end verification (2026-12-04)

- Added screen controls to review and confirm a reschedule or cancellation. Saved visits show
  the current appointment state. Confirmation status can be checked after a browser reload.
- Verified the nine-turn synthetic speech workflow and all five process-crash scenarios.
  Booking, rescheduling and cancellation kept one booking ID, and retries returned each
  action's original result. See [Phase 4 verification](phase4.md#verification).
- The verification run passed 67 backend checks, 8 client checks, the web production build
  and the Python dependency check. Browser inspection covered saved visits and completed actions.
- Phase 4 is complete for the local demo. Physical microphone input and speaker playback
  still require a manual check.

## Section 14 — persisted conversation events (2026-12-04)

- Added a PostgreSQL session archive with ordered caller transcripts, completed or interrupted
  generated replies, tool outcomes, confirmation sources and operation receipts.
- Writes run off the speech loop. Duplicate batch delivery is idempotent and normal shutdown
  drains pending events. A hard process exit can lose events still in memory. The booking ledger
  remains authoritative for accepted confirmations.
- Tested archive isolation, retry deduplication, event order and reopening through a fresh store.
  The browser discloses local transcript storage before requesting the microphone.

## Section 15 — read-only conversation replay (2026-12-04)

- Added a session picker for the 50 most recent calls and a text replay with timestamps,
  turn numbers, previous/next controls and automatic stepping.
- Replay loads a snapshot through GET requests. Navigating events happens in the browser.
  An HTTP regression check reads a confirmed booking twice and verifies that the operation
  and booking receipt stay identical.

## Section 16 — local operator takeover (2026-12-04)

- Added spoken and on-screen transfer, a persistent operator inbox and two-way text messages.
  The agent pauses, outstanding proposals close, and the operator receives the caller's request,
  follow-up and booking state. An operator can claim and resolve the conversation.
- The real-model WebRTC check transferred a call by voice, rejected confirmation of its draft,
  exchanged two messages after disconnect, and resolved the case. Duplicate sends produced one
  copy each. Replaying the timeline preserved the operation ledger.
- After restarting the app, a Chromium check reopened the saved timeline and human messages,
  stepped and played through events, then exercised screen handoff, caller reload, two-tab
  messaging and resolution. The narrow viewport fit and the browser reported no page errors.
- All 72 backend tests and 8 client tests passed, along with the production build and dependency
  check. Physical microphone and speaker validation remains manual. The next roadmap section is
  Phase 6, held-out speech and workflow evaluations.

## Section 17 — freeze the held-out calls (2026-12-04)

- Added 20 independently scored calls, including booking, fee and coverage questions,
  corrections, withheld consent and operator requests. Each specifies its setup and
  expected outcome. Freeze point for the agent is `cc8cbc4`.

## Section 18 — local evaluation runner (2026-12-04)

- Added synthetic WebRTC calls, per-session database verification, decoded-audio timing,
  per-case replay files and a checkpointed report. Tested the write authorization checks
  and latency denominators, including silent operator transfers.

## Section 19 — measured Phase 6 baseline (2026-12-04)

- Published the README scorecard, per-case measurements and a recorded failure timeline.
  The unchanged Phase 5 agent passed 17/20 workflows. Both authorized bookings matched
  their grants. All 20 session database audits found zero unauthorized booking changes.
- The agent completed two of four requested transfers. One case kept a confirmable proposal
  after the caller asked to wait. Across 21 spoken replies, median latency was 5,405 ms and
  nearest-rank P95 was 6,941 ms. Tests used one synthetic caller on local WebRTC.
- The run resumed from nine checkpointed cases. An interrupted attempt at the tenth case
  was excluded after checking its session had no booking, operation or handoff records.
- Verified the published per-case values against the local run report and independently
  recomputed the percentiles. All 75 backend regression tests and eight client tests passed.

## Section 20 — voice studio redesign (2026-12-04)

- Redesigned the studio, transcript, booking controls, operator inbox and replay around a
  warm light workspace and a dark session console. Added direct navigation to each workflow.
- Built a local animated ribbon that responds to microphone energy. It pauses when offscreen
  or hidden, offers a pause button, and stays static with reduced motion enabled.
- The production build and all eight client tests passed. Chromium checks covered desktop
  and mobile layouts, motion controls, simulated microphone start/mute/end, history replay,
  and two-tab operator handoff through resolution.

## Section 21 — studio backdrop and opening motion

- Matched the reference's navy base, cream panels, coral light and vertical glass texture
  with local CSS gradients. On entry, the light moves across the backdrop, the title
  rises into place, and the console ribbon and workspace panels appear in sequence.
- Verified the production build, eight client tests, desktop and mobile layout, and
  one-shot entry animations in Chromium. Reduced-motion mode opens directly on the final view.

## Section 22 — interactive studio effects

- The opening combines a short tunnel of light, a 3D entrance for the workspace and
  a clipped waveform reveal. On desktop, a translucent lens follows the pointer across the title.
- The inference pipeline now rotates through Whisper, Qwen and Kokoro. Select a stage
  for a spring animation, then click the model card or press Enter to flip it for details.
- Bookings unfolds as it enters view in browsers with scroll-driven CSS animations.
  During a call, actual turn events illuminate Input, Transcript, Response and Audio.
  Ending a call disperses pixels sampled from the waveform. Reduced motion keeps these
  controls and status changes available without the animations.
- The production build and eight frontend tests passed. Browser checks covered the
  one-time entrance, navigation, hover, keyboard flip, carousel wrap, mobile layout and
  reduced motion. A simulated microphone call exercised mute and end-session effects.
  Injected data-channel events verified all four turn indicators.

## Section 23 — orbit visualizer and live transcript feedback

- Added a selectable microphone-reactive Orbit alongside the original Ribbon. Both
  support keyboard selection, pause and static rendering under reduced motion.
- Listening, thinking and speaking each have a distinct status animation. The console
  shows when the microphone is muted, and a caret marks the reply currently streaming.
- Scrolling back in the transcript holds the reader's position while new text arrives.
  Jump to latest resumes automatic following and returns keyboard focus to the messages.
- The production build and eight frontend tests passed. Chromium checks covered waveform
  selection, pause, reduced motion at mobile width and a simulated microphone call.
  Injected events exercised phase changes, reply interruption and transcript scrolling.

## Section 24 — deferred consent and indirect transfers

- Recognize polite and indirect transfer requests before the booking model runs. A
  request to wait clears the active proposal and bypasses slot selection. Ambiguous
  agreement to a displayed slot prompts a clarification.
- The handoff and booking workflow suites passed all 21 tests, including negative
  transfer wording, the flatmate replay, fresh paraphrases and stale confirmation.

## Section 25 — measured turn latency in Replay

- Captured the VAD silence setting, final-segment recognition, turn aggregation,
  application response and synthesis stages on the server clock. Browser receivers
  can acknowledge observed inbound audio. Replay labels that round trip separately.
- An earlier recorded availability turn spent 2,848 ms between grounded reply text and
  first synthesized audio. Split the spoken availability result at a shorter first
  sentence so Kokoro can begin speaking while the detailed slot follows.
- A production build, eight client tests and timing regression tests passed. Chromium
  reopened a measured call and displayed the archived values for a selected turn.

## Section 26 — physical microphone trial kit

- Added four observer-scored scenarios for laptop and headset calls. The CLI links
  each score to an ended session with a transcript, rejects duplicate scores, and
  summarizes observed failure causes and optional acoustic measurements by device.
- Verified both device summaries are empty before collection, and tested missing
  timing and duplicate handling with an isolated temporary fixture. Volunteers will
  run the physical trials later.

## Section 27 — benchmark comparison and follow-up calls

- On the same frozen 20 synthetic calls, completion rose from 17 to 20 and
  requested transfers from two to four. Both audits found zero unauthorized changes.
- Median time from the caller finishing to decoded reply audio fell from 5,405 to
  4,203 ms. P95 fell from 6,941 to 6,728 ms. Two corrected transfers now complete
  silently, so the candidate has 19 timed replies. The matched 18 spoken turns
  moved from 5,335 to 4,301.5 ms median. The 4-second target remains open.
- Four separately scored paraphrases passed with zero unauthorized changes.
  Saved the per-case outcomes and the original and corrected flatmate decisions.
  All 81 backend and eight frontend tests passed.

## Section 28 — verified portfolio walkthrough

- Recorded a synthetic caller interrupting a real agent reply, correcting an oven
  to a dishwasher in North, then requesting a person. Verified the operator received
  the reviewed proposal, the active proposal closed and no booking or operation was saved.
- Rendered the captured caller and decoded agent audio, Replay screenshots and database
  evidence to a standalone 90-second 1280×720 H.264/AAC video. Verified both stream
  durations and decoded the full file. Source audio and runtime recordings stay outside Git.
- Chromium also sent a synthetic spoken request and reopened the same session's
  persisted audio receiver acknowledgment in Replay.

## Section 29 — project README

- Reorganized the introduction around the recorded call, studio screenshot, first-run
  instructions, architecture and measured results. Linked the detailed workflow guides.
- Checked local documentation links and anchors, the demo release asset, setup and test
  entry points, and the reported results against the saved evaluation data.

## Section 30 — final benchmark scorecard

- Published a single results table for the 20 regression calls. Checked workflow,
  handoff, database audit and latency figures against the measured run and reported
  the four additional phrasing cases separately.

## Section 31 — reviewed manual library and model-scoped retrieval

- Added a versioned PDF library, two fictional dishwasher manuals and local import, preview and approval commands. PostgreSQL searches only the selected model and active revision.
- Verified idempotent approval, historical PDF retrieval, exact-code isolation and rejection of unreviewed steps in isolated database tests.

## Section 32 — guided voice support and operator handoff

- Routed troubleshooting through a model-specific lookup and validated Qwen step selection. A caller can ask for a repeat, skip, report an attempt, report resolution or transfer to a person.
- Bound reviewed evidence to the response that actually emitted it and distinguished earlier model histories at handoff. Verified corrections, interrupted selection and step outcomes. All 86 backend tests passed.
- The database launcher recognizes an authenticated project cluster already running in another process.

## Section 33 — inspectable citations in the studio

- Added source cards to live and replayed replies, including interrupted ones. Cards open the archived passage and its original physical PDF page. Operators can inspect the model and recorded outcome of each step.
- Verified all nine frontend tests and the production build. Chromium reopened an actual archived Aster D200 reply, displayed the reviewed quote, and downloaded the PDF with the recorded SHA-256 checksum.

## Section 34 — measured retrieval comparison

- Ran both retrievers on the frozen 40-query fixture, using a separate development set to choose the local MiniLM similarity threshold. The temporary schema exercised revision changes without editing the operator's corpus.
- PostgreSQL passed 39/40, including 23/24 answerable cases in the top three. The hybrid passed 40/40. Both had zero wrong-model, stale or unapproved passages. Warm P95 was 137 ms for PostgreSQL and 185 ms for hybrid.
- Retained PostgreSQL as the live retriever under the two-additional-paraphrases adoption rule. Added setup and reproduction commands and published per-query results.

## Section 35 — recorded manual-support calls

- Passed all eight synthetic WebRTC scenarios including interruptions during retrieval and audio playback, a model clarification, an unknown code, successful resolution and a handoff. Compared each archived citation with the live event and checked for unexpected booking writes.
- Chromium verified the recorded attempt on the transferred ticket. Rendered the recorded playback correction and its actual citations to a 1280×720 H.264/AAC demo. Verified both streams and decoded the file end to end.

## Section 36 — keep scheduling requests in the booking workflow

- A synthetic booking regression exposed a request for open times being mistaken for troubleshooting. Restricted entry to an issue or model signal and routed open times and openings to availability. Added scheduling regression coverage.
- All 87 backend tests passed. Published the 32-second synthetic correction recording separately on GitHub and linked both voice demos from the README.

## Section 37 — local speech startup timeout

- Audited 20 booking calls over two runs at the same revision and four alternate phrasings. Nineteen booking calls and all four additional calls passed, including every requested handoff. No unauthorized booking changes were recorded.
- One proposal produced text but timed out waiting for synthesized audio. Raised the local TTS queue timeout from three to 15 seconds. The queue delivered a test frame delayed by 3.4 seconds and all 87 backend tests passed.

## Section 38 — final voice regression scorecard

- Reran all 20 frozen booking calls and four additional phrasings on commit 58436cb. All 24 calls passed, all six requested handoffs completed, and the per-call database audits counted zero unauthorized changes.
- The 19 spoken replies in the booking suite had a median of 3,962 ms and P95 of 6,105 ms to first decoded audio. Published the per-case observations and updated the README scorecard.
- Replayed the D100-to-D200 correction during audible playback on the same commit. The new response and archived citation both identified the D200 manual.

## Section 39 — support cases across calls

- Added case snapshots, event history and call membership in PostgreSQL. An explicit resume request restores the selected case, including the outstanding reviewed branch and the distinction between offered and attempted steps.
- Added bounded next-action selection, symptom follow-ups and case-linked proposals. A confirmed visit keeps its technician brief across later reschedules or cancellations. Booking confirmation still uses the existing consent path.
- Verified a two-session integration scenario from an unanswered noise question through the caller reporting a step attempt and explicitly confirming a visit. The stored brief and case timeline matched both sessions.

## Section 40 — case workspace and local label photos

- Added a case selector, cross-call event timeline, proposal brief and confirmed-visit brief to the studio. Callers can select an open case by voice or from the case workspace.
- Added opt-in JPEG and PNG reading through Windows OCR. A recognized model and optional error code are staged until the caller says “Use that label.” Source images stay in memory.
- Read a generated sample label as “Aster D100 E24” with the installed Windows OCR engine. The production studio build and nine frontend tests passed. The backend suite passed 88 tests, including the two-call case workflow; reran the continuity test after wiring screen selection. Physical voice and camera trials remain for later.

## Section 41 — continuing a case by voice

- A caller can resume a dishwasher case and report that the code persists in one utterance. The agent offers the next cited step when the caller previously reported trying the current one. Otherwise it asks whether the caller tried it.
- A resumed case announces the time of its most recent active visit. The case timeline distinguishes reported attempts from offers.
- Three PostgreSQL integration tests passed, covering both versions of the two-call E24 scenario and a linked visit carried into a later call.

## Section 42 — reviewed display branches

- Aster D100 demo manual 1.1 adds a blank-screen check on page 7 and a clock-icon check on page 8. The agent asks what the caller sees and cites the matching passage. Seeing a clock alone does not establish a fault code.
- The migration archives the bundled 1.0 revision and keeps its PDFs available for historical citations. Installations with a custom active revision or an existing 1.1 keep their manual selection.
- All ten focused case and manual tests passed. Lexical retrieval passed 39 of the 40 frozen questions, with one missed paraphrase and zero wrong-model, stale or unapproved sources.

## Section 43 — control-panel photos

- Windows OCR accepts a close crop of a single display code as well as a model label. The caller sees the reading and confirms it by voice. A code-only reading still requires an identified model before retrieval. Competing readings prompt a new photo.
- Verified native OCR on a generated E24 image. The API and voice workflow test confirms an unknown model stays unassigned until supplied, then retrieves the D200 passage and can find a visit. The test also checks that a slot search creates no booking.
- The backend suite passed 93 tests. After connecting the case appliance to the spoken booking path, all 22 booking-workflow and case tests passed again. Nine frontend tests and the production build passed. Physical microphone and camera trials are deferred.

## Section 44 — selecting a case after reporting a persistent symptom

- A caller can say “Continue my dishwasher case. No change,” then choose between two open dishwasher cases. The agent carries the symptom report into the selected case and asks whether the caller tried the last step if its history only records an offer.
- The final backend run passed all 94 tests, including the two-case selection and the two-call E24 workflow.

## Section 45 — repository README

- The README opens with the recorded demo, studio screenshot, and a two-call walkthrough. A voice pipeline diagram, linked benchmark results, and Windows quickstart give readers paths into the implementation.
- Checked the local file links, section anchors, screenshot, and both GitHub releases with their MP4 assets.

## Section 46 — retrieval evaluation and language coverage

- Published the three-outcome confusion matrix from the 40 recorded English manual queries and identified the missed Quiet mode paraphrase. Documented the English speech configuration and the scope of the voice evaluations.

## Section 47 — Hindi and Hinglish speech support

- Added a call language selector (`en`, `hi`, `hinglish`), pinned multilingual `whisper-small` asset setup, `Kokoro` `hf_alpha` synthesis with `HindiEnglishTokenizer` for mixed Hindi-English pronunciation, and bounded Qwen translation back into the English workflow.
- Consent verification still inspects the original untranslated caller transcript so mistranslations or qualifiers cannot authorize a booking mutation. Added phonetic Devanagari term normalization, missing Hindi fallback replies, and regression tests covering bilingual manuals and consent gating.
- Verified all 103 backend checks, 9 frontend checks, the production web build, `pip check`, and all three synthetic Hindi/Hinglish WebRTC calls (`4,467 ms`, `8,198 ms`, and `7,871 ms` to first decoded audio). Custom imported manual steps and human Hindi/Hinglish microphone trials remain unverified.

## Section 48 — Open Knowledge Format (OKF) bundle and declarative branches

- Added a Git-versioned Open Knowledge Format bundle under `knowledge/` (`index.md`, `log.md`, `policies/diagnostic-visit.md`, `appliances/aster-d100/`, and `appliances/aster-d200/`) with YAML frontmatter, verbatim PDF passages, numbered English steps, 1:1 Hindi step translations, and declarative clarification branches.
- Implemented `backend/voiceops/okf.py` and schema migration 10 (`okf_documents`, `manual_branches`, `manual_step_translations`, and `manual_revisions.appliance`) so `BookingStore.initialize()` and `scripts/manual_library.py` (`validate-okf` and `sync-okf`) validate bundle links and PDF SHA-256 provenance before syncing into PostgreSQL.
- Replaced hardcoded Aster D100/D200 clarification trees and appliance mappings in `ManualSupport` and dynamic step translation lookups in `BookingLLM` with OKF-synced database records, added read-only `/api/knowledge` endpoints, and added the studio `Knowledge base (OKF)` inspector panel.
- Verified `validate-okf` (20 documents, 2 manuals, 3 branches, 1 policy), `evaluate_manuals.py` (39/40 lexical retrieval, `quality_gate_passed: true`, zero wrong-model/stale/unapproved results), all 106 backend tests (including isolated OKF bundle/branch/Hindi tests), 9 frontend tests, the production web build, and `pip check`. Human microphone and physical speaker trials remain pending.

## Section 49 — redesigned project README

- Redesigned `README.md` with visual capability badges, quick navigation links, capability highlights, an updated end-to-end Mermaid pipeline diagram, local hardware/stack breakdown, the Open Knowledge Format (`knowledge/`) layout, a unified evaluation scorecard (including Hindi/Hinglish calls and automated test counts), and a collapsible developer/documentation reference.
- Verified every local file reference and Markdown section anchor programmatically; physical human microphone trials remain pending.

## Section 50 — kill-test hardening and crash resilience

- Rejected question-form English confirmations (`"Confirm booking?"`) in `BookingWorkflow.begin_turn` so inquisitive utterances invalidate proposals instead of committing bookings, matching Hindi/Hinglish consent gating.
- Prioritized direct appliance-identification replies ahead of speculative-availability guards in `BookingLLM._process_context`, fixing a `reconnect_check` regression in `scripts/evaluate_conversation.py`.
- Added `"instead of"` and `"rather than"` appliance negation support in `facts.update_appliance`, caught `openai.APIError` gracefully in `BookingLLM._process_context`, and added bounded `llama-server` auto-restart supervision in `scripts/run.py` so GPU server crashes do not terminate FastAPI or active handoffs/recovery.
- Verified `scripts/evaluate_recovery.py` (5/5 crash recovery checks), `scripts/evaluate_manual_calls.py` (`correction-lookup` lock race and `correction-playback`), `scripts/evaluate_conversation.py --repeats 1` (`626 ms` barge-in stop, `0.0` WER, `reconnect` passed), live mid-session `llama-server` kill and automatic restart recovery, all 111 backend tests, 9 frontend tests, and `pip check`. Physical microphone trials remain pending.

## Section 51 — lively and functional studio workspace

- Enriched `/api/status` in `backend/voiceops/server.py` with `multilingual_ready` and live `okf_documents` counts (safely falling back to `0` when PostgreSQL is unavailable), and replaced the static topbar indicator in `apps/web/src/App.tsx` with an interactive health popover covering English speech, Hindi/Hinglish Whisper, local LLM, PostgreSQL, and OKF docs plus multilingual readiness gating when Hindi/Hinglish assets are missing.
- Updated `VoiceConnection` (`apps/web/src/voice.ts`) and `VoiceVisual` (`apps/web/src/VoiceVisual.tsx`) to expose `remoteStream` from `peer.ontrack` alongside the caller microphone so Ribbon and Orbit canvases animate to both inbound VoiceOps audio and caller speech, paired with phase-reactive radial studio motion and hover/focus polish in `apps/web/src/motion.css` and `apps/web/src/style.css` (strictly respecting `[data-motion="off"]` and `prefers-reduced-motion: reduce`).
- Added live `latency_stage` turn-breakdown tracking in `apps/web/src/session.ts` with a live telemetry strip, one-click `Copy transcript`, keyboard `M` mute toggle, and interactive quick-scenario prompt chips (`Aster D100 · E24`, `Switch to D200`, `Display unusual`, `Book Central`, `Hinglish fee`) in `apps/web/src/App.tsx`.
- Upgraded `apps/web/src/KnowledgePanel.tsx` and workspace navigation (`Knowledge` nav link) into an interactive OKF explorer featuring search filtering, `doc_type` filter chips, structured metadata pills, safe React Markdown rendering with internal OKF cross-links, and one-click `"Try prompt in studio"` actions.
- Verified `npm.cmd run build --prefix apps/web`, `npm.cmd test --prefix apps/web` (10/10 passing, including `latency_stage` tracking/stale-turn coverage), all 111 backend tests (including OKF and `/api/status` assertions), and `pip check`. Live browser microphone and speaker interaction remain to be verified by the user.

## Section 52 — startup pre-warming, CUDA Whisper STT, and streaming TTS speedup

- Updated `backend/voiceops/pipeline.py` and `backend/voiceops/server.py` to cache and pre-warm `WhisperModel` and `Kokoro` ONNX sessions (shared `InferenceSession` with `intra_op_num_threads <= 8`, keyed by language tokenizer) during server startup, eliminating cold ~11s WebRTC session connect waits while preserving per-session Pipecat processor isolation.
- Added automatic CUDA acceleration for `faster-whisper` (`device="cuda"`, `compute_type="int8_float16"`) using the repository's bundled `runtime/llama` CUDA 12 DLLs with a warmup probe and safe CPU `int8` fallback (overridable via `VOICEOPS_WHISPER_DEVICE`), cutting Whisper transcription stage latency from ~1.4–1.6s to ~175–329 ms.
- Added non-decimal sentence splitting in `OwnedKokoro.run_tts` (`backend/voiceops/response_guards.py`) so multi-sentence responses play sentence 1 immediately while preserving interruption cancellation, added a single-candidate exact-error-code fast path in `BookingLLM._choose_manual_step` (`backend/voiceops/booking_agent.py`), and added a 150 ms host-candidate ICE gather settle timer in `apps/web/src/voice.ts`.
- Verified with `scripts/evaluate_conversation.py --repeats 1` against the restarted server (`barge_in_to_last_old_audio_ms: 642`, `follow_up_response_ms: 1853`, `correction_response_ms: 2561`, `reconnect: 2358 ms`, `mean_utterance_wer: 0.0`, session connect under 1s), plus unit tests for sentence splitting, Kokoro mid-stream cancellation, and exact-code routing. Physical human microphone trials remain pending.

## Section 53 — laptop microphone VAD calibration and browser input diagnostics

- Diagnosed why real browser calls played the opening greeting and streamed silence/no-turn events (`b0e259...`, `02d84b...`): Pipecat's default `VADParams` (`confidence=0.7`, `min_volume=0.6`) rejected normal laptop microphone speech levels (`-40` to `-26 dBFS`, LUFS volume `0.42–0.56`) even when Silero neural voice confidence was `0.98–1.00`.
- Added calibrated `VOICE_VAD_PARAMS` (`confidence=0.5`, `min_volume=0.20`, `start_secs=0.16`, `stop_secs=0.2`) and `no_speech_prob=0.55` in `backend/voiceops/pipeline.py`, plus a one-shot 3-second silent-track warning on `InputAudioRawFrame` in `BrowserEvents` without logging transcripts.
- Added browser microphone device enumeration and selection (`VoiceConnection.connect(language, deviceId)` in `apps/web/src/voice.ts`), plus a live time-domain microphone input meter and low-signal diagnostic banner (`VoiceVisual` `onMicLevel` + `App.tsx`).
- Verified `tests/test_interruptions.py` quiet-speech vs noise VAD regression test, `npm.cmd run build --prefix apps/web`, frontend tests, full `pytest -q`, `scripts/evaluate_conversation.py --repeats 1` on the restarted live server, and `pip check`. Live confirmation with the user's physical microphone in Chrome remains pending.

## Section 54 — audio-synced word streaming and voice-reactive studio animations

- Eliminated premature transcript rendering (where `Dialogue.token` and `finish_generation` previously fired on the greeting and `LLMTextFrame` upstream of Kokoro) by adding `Dialogue.mark_generation_started` (`backend/voiceops/dialogue.py`) for LLM latency tracking, `align_spoken_slices` and `SpokenTextAligner` + `attach_spoken_sync` (`backend/voiceops/response_guards.py`), and wiring `SpokenTextAligner` ahead of `transport.output()` in `backend/voiceops/pipeline.py` so `response_delta` words and `response_finished` fire in lockstep with `SmallWebRTCOutputTransport`'s real-time audio drain (`write_transport_frame`) after a 120 ms onset buffer.
- Added monotonic `chunks` tracking in `apps/web/src/session.ts` and built per-word kinetic typography animations, a live 4-bar equalizer badge, a voice-reactive plasma caret, a morphing `Preparing voice` shimmer state, and `--voice-energy`-driven panel glows in `apps/web/src/App.tsx` and `apps/web/src/motion.css`, alongside upgraded multi-band audio-reactive `Ribbon`, `Orbit`, and `Aurora` canvas modes (`apps/web/src/VoiceVisual.tsx`), enhanced `disperseRibbon` particle embers (`apps/web/src/StudioMotion.tsx`), and active scenario-chip hover contrast fixes (`apps/web/src/style.css`). All animations respect `[data-motion="off"]` and `prefers-reduced-motion: reduce`.
- Updated `scripts/evaluate_manual_calls.py` (`correction-playback`) to verify partial spoken-prefix citation attachment when interrupted 0.6 s into playback rather than expecting unspoken step text ahead of audio, and added unit coverage in `tests/test_interruptions.py` and `apps/web/tests/session.test.mjs`.
- Verified `pytest -q` (`117 passed`), `pip check`, `npm.cmd test --prefix apps/web` (`11/11`), `npm.cmd run build --prefix apps/web`, live WebRTC sync timing + `scripts/smoke_voice.py` + `scripts/evaluate_conversation.py --repeats 1` (`463 ms` barge-in stop, `0.0` WER, `reconnect` passed) + `scripts/evaluate_manual_calls.py` (`correction-lookup`, `correction-playback`), and live browser inspection of `http://127.0.0.1:8080` (`Ribbon`, `Orbit`, `Aurora`, health popover, scenario chips, desktop/mobile responsiveness, zero console errors). Physical human microphone and speaker trials remain pending.

## Section 55 — Hindi and Hinglish speech clarity, VRAM eviction, and language guidance

- Diagnosed three bottlenecks hurting Hindi and Hinglish accuracy and speed: (1) keeping both `whisper-small.en` and multilingual `whisper-small` resident in `_WHISPER_CACHE` exceeded 6 GB RTX 4050 VRAM alongside Qwen, paging `llama-server` down to `0.48 tok/s` and timing out `BookingLLM._english_request`; (2) `hinglish` (`language=None`) switched unpredictably to Urdu Arabic script or truncated clauses; and (3) `normalize_identifiers` and `BookingLLM._english_request` missed conjunct Devanagari variants (`दिष्वाशर`, `दिष्वाश्या`, `दिसपले`, `आस्तर`, `आपर एर`) and rejected spoken model resolutions (`"D one hundred"` -> `"D100"`).
- Updated `backend/voiceops/pipeline.py` and `backend/voiceops/server.py` to keep at most one Whisper model cached in VRAM (`gc.collect()` on switch), run both `hi` and `hinglish` with `Language.HI` plus `HINGLISH_HOTWORDS` and a `0.9 s` turn pause timeout, collapse repeated Devanagari diacritics (`clean_hindi_transcript`), and pre-warm the CPU Hindi/Hinglish Kokoro engine at startup.
- Expanded phonetic Devanagari normalizations in `backend/voiceops/languages.py` and added `_grounded_translation` plus phonetic Hinglish examples and ASCII fallback in `backend/voiceops/booking_agent.py`. Updated `apps/web/src/App.tsx` and `apps/web/src/style.css` to label English explicitly as `English (English only)` and provide a one-click `Switch to Hinglish` prompt below the call controls.
- Verified `pytest -q` (`119 passed`), `pip check`, `npm.cmd test --prefix apps/web` (`11/11`), `npm.cmd run build --prefix apps/web`, `scripts/evaluate_languages.py` (all 3 Hindi/Hinglish cases passed in `2,588 ms`, `2,704 ms`, and `4,579 ms`), `scripts/evaluate_conversation.py --repeats 1` (`465 ms` barge-in stop, `1,862 ms` correction, `1,571 ms` follow-up, `0.0` WER, `reconnect` passed), and browser verification of `Switch to Hinglish` at `http://127.0.0.1:8080`. Physical human Hindi/Hinglish microphone testing in Chrome remains for the user.

## Section 56 — natural bilingual Hindi/Hinglish conversation and adaptive voice switching

- Upgraded `hinglish` mode (`backend/voiceops/pipeline.py`, `backend/voiceops/dialogue.py`, `backend/voiceops/languages.py`) with `_BilingualWhisperSTT` / `_transcribe_bilingual` (auto-detecting English vs Hindi/Hinglish and falling back to forced `language="hi"` when probability is `< 0.72`, a non-EN/HI language is detected, or Urdu script appears), per-turn `detect_turn_language` (`Dialogue.reply_language`), and `HINGLISH_REPLIES` / `HINGLISH_PATTERNS` (`hinglish_reply`) so English turns stay crisp English while Hindi and mixed Hinglish turns receive natural conversational Devanagari+English replies without losing reviewed safety rules or `"लेबल"` / `"499 रुपये"` policy facts.
- Updated `OwnedKokoro.run_tts` (`backend/voiceops/response_guards.py`) so `hinglish` sessions switch voices dynamically per sentence (`af_heart` with `"en-us"` for pure English sentences and `hf_alpha` with `"hi"` via `HindiEnglishTokenizer` for Devanagari/Hinglish sentences).
- Updated `BookingLLM` (`backend/voiceops/booking_agent.py`) to skip redundant translation on pure English turns in `hinglish` mode, route greetings/general conversation and language-switch requests naturally past `ManualSupport` when no appliance/code/fault signal is present, guard against unreviewed DIY hardware instructions (`_UNREVIEWED_REPAIR_RE`) and unverified price/date/slot claims (`_UNVERIFIED_OFFER_RE`) while allowing normal conversational replies, keep short model replies sticky to the active conversation language, and apply Hinglish reply instructions only when `choice == "auto"` so required booking tool calls stay deterministic.
- Defaulted the studio UI (`apps/web/src/App.tsx`) to `hinglish` (`Auto · English + Hindi / Hinglish`) whenever `/api/status` reports `multilingual_ready: true`, showing `Whisper small · bilingual` and `Kokoro 82M · EN + HI`.
- Verified `npm.cmd test --prefix apps/web` (`11/11`), `npm.cmd run build --prefix apps/web`, `pytest -q` (`123 passed`, including new unit coverage for `detect_turn_language`, adaptive Hinglish conversation + unsafe DIY guard, `_transcribe_bilingual`, and per-sentence `OwnedKokoro` voice switching), `pip check`, `scripts/evaluate_languages.py` (`3/3` passed in `2,733 ms`, `2,785 ms`, and `4,395 ms`), `scripts/evaluate_conversation.py --repeats 1` (`506 ms` barge-in stop, `1,870 ms` correction, `1,552 ms` follow-up, `0.0` WER, `reconnect` passed), a 4-turn live mixed-language WebRTC call (`2,398 ms` English greeting reply, `2,937 ms` bilingual Hinglish reply, `2,676 ms` `Aster D100` `E24` grounded reply, and `3,839 ms` English fee reply), and headless Chromium verification at `http://127.0.0.1:8080` (`0` console errors). Human Chrome microphone/speaker trials remain with the user.

## Section 57 — eliminate Whisper hotword hallucinations and harden bilingual Hindi/Hinglish understanding (2026-12-15)

- Diagnosed why Hindi speech could inject phantom dishwasher and `Aster D100`/`D200` model names (reproduced in a live call transcript and noise tests): passing `HINGLISH_HOTWORDS` into `faster-whisper` (`sot_prev`) caused Whisper to echo `"Aster D100 Aster D200 E24 E11 dishwasher..."` on uncertain/noisy audio and retry silent/noisy segments (`no_speech_prob >= 0.55`) into `language="hi"`, while missing Devanagari phonetic normalizations (`द्रायर`, `अवन`, `प्रिज`) and a `dishwasher` few-shot bias in `BookingLLM._english_request` also caused `"द्रायर"` (`dryer`) to translate into `"dishwasher"`.
- Removed `HINGLISH_HOTWORDS` (`hotwords=None`) across `hi` and `hinglish` sessions (`backend/voiceops/pipeline.py`), disabled `condition_on_previous_text`, enabled `word_timestamps=True` for mixed-language prefix alignment, filtered high-`compression_ratio`, low-`avg_logprob`, and non-EN/HI script segments (`_join_whisper_segments`), skipped `hi` retries on unvoiced noise/silence, added `_rescue_leading_english` when Hindi decoding skips a leading English clause, preserved mixed English+Hindi utterances (`"Book a slot. KAL SUBHA KILIye"`) when `hi` drops the English prefix, applied `_transcribe_hindi` to `hi` mode as well, and raised Hindi/Hinglish VAD `stop_secs` to `0.35`.
- Expanded phonetic normalization (`अवन`, `द्रायर`, `प्रिज`, `वाशिँ मशीन`, `दिस्पलेई`, `सरविस्वी`/`सरविस्टी`/`सरविस भी`, `सलोट`/`अवेलिबल`, `लाइद`, `आपरेरेर`) and Romanized Hinglish detection (`HINGLISH_WORDS` and `_HINGLISH_PHRASES_RE`) in `backend/voiceops/languages.py` while keeping `"rubber band"` and pure English queries isolated, updated `OwnedKokoro.run_tts` (`backend/voiceops/response_guards.py`) to select `hf_alpha` for Romanized Hinglish chunks as well as Devanagari, and removed appliance/dishwasher bias in `backend/voiceops/config.py` and `backend/voiceops/booking_agent.py` while ensuring both `hi` and `hinglish` free-form LLM replies stay in Devanagari Hindi/Hinglish.
- Verified `pytest -q` (`127 passed`, including new tests for hotword removal, hallucination/noise suppression, leading-English prefix rescue, mixed Hinglish preservation, phonetic normalization, `hi`-mode Devanagari replies, and `OwnedKokoro` Romanized Hinglish voice switching), `npm.cmd test --prefix apps/web` (`11/11`), `pip check`, `scripts/evaluate_languages.py` (`3/3` passed in `2,587 ms`, `2,722 ms`, and `4,292 ms`), a 5-turn live Hindi/Hinglish WebRTC check covering general Hindi greeting, `ड्रायर`, `fridge`, `oven` fee, and mixed `morning`/`slot available` queries (`0` phantom `dishwasher`/`Aster` occurrences), and `scripts/evaluate_conversation.py --repeats 1` (`502 ms` barge-in stop, `2,116 ms` correction, `1,497 ms` follow-up, `0.0` WER, `reconnect` passed). Live human microphone confirmation in Chrome remains pending with the user.

## Section 58 — real-time DSP denoising, smart endpointing, single-pass JSON, multilingual ONNX RAG, OTel waterfall & CI/robustness suite (2026-12-15)

- Implemented real-time pure-NumPy DSP noise suppression and echo-aware barge-in gating (`AudioDenoiser` and `AudioDenoiserGate` in `backend/voiceops/audio_dsp.py`, wired right after `transport.input()` in `backend/voiceops/pipeline.py`) stripping DC offset / sub-75 Hz hum, dampening stationary fan noise, and suppressing low-amplitude speaker bleed during `bot_speaking` while passing real barge-in audio.
- Added semantic smart-turn endpointing and speculative prefetching (`classify_turn_completion` and `SmartTurnTimeout` in `backend/voiceops/turn_policy.py`), and upgraded `BookingLLM._english_request` (`backend/voiceops/booking_agent.py`) to constrained single-pass JSON schema decoding (`_BILINGUAL_RESPONSE_SCHEMA` + `_resolve_single_pass` + `_guard_freeform_reply`) with Hindi rupee (`रुपये`/`रुपए`) verification guards.
- Added optional local quantized `Xenova/multilingual-e5-small` INT8 ONNX retrieval (`MultilingualE5Encoder`, `HybridManualLibrary`, `live_manual_library`, and single-hit lexical fast-path preservation in `backend/voiceops/manual_semantic.py`), updated `scripts/setup_manual_encoder.py`, wired `BookingWorkflow` (`backend/voiceops/workflow.py`) and threaded startup prewarm (`backend/voiceops/server.py`), and added `evaluations/manual-multilingual-v1.json` + `--multilingual` evaluation mode in `scripts/evaluate_manuals.py`.
- Added OTLP/JSON session trace construction and optional `VOICEOPS_TRACE_DIR` export (`backend/voiceops/telemetry.py`, `GET /api/history/{session_id}/trace` in `backend/voiceops/server.py`), upgraded `apps/web/src/ReplayPanel.tsx` (+ `apps/web/src/replayUtils.ts` + `apps/web/src/style.css`) with a per-turn latency waterfall bar chart, OTel trace download, and bundled static read-only showcase traces (`scripts/export_showcase.py`, `apps/web/public/showcase/`).
- Added the noisy-SNR (`clean`, `20 dB`, `10 dB`, `5 dB`) & adversarial robustness suite (`scripts/evaluate_robustness.py`), GitHub Actions CI workflow (`.github/workflows/ci.yml` + `VOICEOPS_EXTERNAL_POSTGRES=1` in `backend/voiceops/database.py`), and Architecture Decision Records (`docs/adr/0001`–`0003`).
- Verified final post-edit checks (`f14c6b6`, `c001429`, `a5d30d6`, and follow-up single-hit/non-blocking fixes): `pytest -q` (`137 passed in 78.62s`), `pip check`, `scripts/manual_library.py validate-okf`, `npm.cmd test --prefix apps/web` (`12/12`), `npm.cmd run build --prefix apps/web`, `scripts/evaluate_robustness.py` (echo-bleed VAD triggers `78 -> 0`, hum RMS `0.2173 -> 0.0168`, `0.0551 ms/frame`, Hindi WER `20 dB: 0.413 -> 0.367`, `10 dB: 0.367 -> 0.290`, `5 dB: 0.458 -> 0.413`, `4/4` adversarial guards), `scripts/evaluate_manuals.py` (`minilm`: `40/40`, `106.489 ms` P95; `multilingual-e5`: `40/40`, `164.855 ms` P95; `--multilingual`: `11/12` vs `8/12` lexical), and full live server checks (`evaluate_languages.py` `3/3` in `3,461 / 3,551 / 4,523 ms`, `evaluate_conversation.py --repeats 1` `0.0` WER / `514 ms` barge-in / `reconnect` passed, `evaluate_manual_calls.py` `8/8`, `evaluate_heldout.py` `20/20` with `2,477 ms` median and `0` unauthorized changes, and live `/api/history/{id}/trace` `200 OK` OTLP probe). Tradeoffs & remaining limitations: `multilingual-e5` adds ~100–130 ms CPU retrieval overhead on non-lexical queries (`164.855 ms` vs `67.747 ms` lexical) and missed 1 Hindi paraphrase (`ml-bright-hi`) at threshold `0.82` (`87.5% < 90%` release gate); live Hindi/Hinglish single-pass JSON schema (`3,461–4,523 ms`) adds ~0.2–0.9 s over baseline short-text translation (`2,587–4,292 ms`) on Qwen3-4B; real human microphone hardware acoustics in Chrome remain unverified by automated tests.

## Section 59 — full-stack bug audit and hardening fixes (2026-12-15)

- Fixed all 8 issues identified during the project-wide code audit:
  1. Wrapped `SessionManager.stop()` (`backend/voiceops/server.py`) in `try ... finally` with per-step exception guards so failed WebRTC disconnects or task errors cannot leave `session_id` stuck in a permanent `HTTP 409` lock.
  2. Raised CUDA bilingual `ttfs_p99_latency` from `0.35s` to `0.75s` (`0.45s` EN) in `backend/voiceops/pipeline.py` so Hindi/Hinglish `stop_secs=0.35` no longer collapses Pipecat's STT wait window to `0s`.
  3. Extended `confirmation_words` (`backend/voiceops/languages.py`) to strip Hindi/Hinglish affirmative prefixes (`हाँ`, `जी हाँ`, `हां`, `ठीक है`, `haan`, etc.) before matching standalone `CONFIRM` phrases while keeping conditionals and questions blocked.
  4. Anchored OTLP `voiceops.stage.*` spans in `backend/voiceops/telemetry.py` without clamping past event timestamps and expanded parent `voiceops.turn` / `voiceops.session` intervals to strictly enclose all child spans.
  5. Updated `ManualLibrary.resolve_models()` (`backend/voiceops/manuals.py`) to match Devanagari words before alias suffixes so unsupported brands (`सैमसंग D100`) are rejected while Hindi pronouns (`मेरा D100`) still resolve cleanly.
  6. Guarded the `awaiting_next` `next(...)` iterator in `backend/voiceops/manual_support.py` against empty remaining steps (`exhausted` handoff fallback), and added `change_intent` + single-pass `select_booking` execution to `BookingLLM` (`backend/voiceops/booking_agent.py`).
  7. Extracted shared `fetchJson` / `readJsonResponse` (`apps/web/src/http.ts`) across `voice.ts`, `App.tsx`, `BookingPanel.tsx`, `OperatorPanel.tsx`, `OperationPanel.tsx`, `CasePanel.tsx`, `KnowledgePanel.tsx`, and `ReplayPanel.tsx` so non-JSON errors and SPA HTML `200` fallbacks never raise raw JSON `SyntaxError`s, and added a proposal expiration timer in `BookingPanel.tsx`.
  8. Guarded non-Windows environments and missing PowerShell executables inside `backend/voiceops/label_photo.py` so `POST /api/sessions/{id}/label` returns `HTTP 503` instead of `HTTP 500`.
- Added 6 regression tests across `tests/test_session_control.py`, `tests/test_booking_workflow.py`, `tests/test_telemetry.py`, `tests/test_manual_library.py`, `tests/test_manual_support.py`, and `apps/web/tests/session.test.mjs`.
- Verified after all edits: `pip check` (`No broken requirements found.`), `scripts/manual_library.py validate-okf` (`20` docs, `2` manuals, `3` branches, `1` policy), `npm.cmd test --prefix apps/web` (`13/13` passed), `npm.cmd run build --prefix apps/web` (`tsc -b && vite build` succeeded cleanly in `184 ms`), and `pytest -q` (`143 passed in 81.17s`). Live multi-call verification of the CUDA `ttfs_p99_latency` adjustment and physical Chrome mic acoustics remain with the user/next live server run.

## Section 60 — interactive 3D studio UI redesign (2026-12-15)

- Added zero-dependency 3D spatial math, perspective projection, unit-sphere lattice, hover perspective tilt, shortest-arc carousel rotation, and satellite node hit-testing helpers (`project3D`, `fibonacciSpherePoints`, `computeOrbitPoint`, `computeCardTilt`, `pickNearestNode`, `stepDrumRotation`, and shared `PIPELINE_STAGES_3D` metadata in `apps/web/src/spatial3d.ts`).
- Upgraded `apps/web/src/VoiceVisual.tsx` (`VisualStyle = "core3d" | "ribbon" | "orbit" | "aurora"`) with an interactive 3D Fibonacci geodesic voice sphere featuring multi-band Web Audio displacement, 3 inclined 3D gyroscope orbital planes, phase-change shockwaves (barge-in / speaking), mouse and touch orbit dragging with inertia, `-`/`Reset`/`+` camera zoom controls, and clickable 3D orbital nodes (`DSP`, `TURN`, `STT`, `RAG`, `LLM`, `TTS`) paired with a compact live stage inspector HUD. Preserved `.signal-art` canvas compatibility for `disperseRibbon` particle dispersal and HiDPI `devicePixelRatio` scaling.
- Upgraded `apps/web/src/StudioGraphics.tsx` (`Pipeline`), `apps/web/src/StudioMotion.tsx` (`tilt3DProps`), `apps/web/src/App.tsx` (default `"core3d"` visual + `.tilt-surface` on transcript panel), `apps/web/src/style.css`, and `apps/web/src/motion.css` to expand the 3D pipeline drum from 3 models to all 6 runtime stages, add pointer-tracked 3D card perspective glare and layered depth bevels/shadows across panels, and disable all 3D motion/tilt cleanly under `[data-motion="off"]`, `@media(prefers-reduced-motion: reduce)`, and coarse touch pointers.
- Added unit tests for `fibonacciSpherePoints`, `project3D`, `computeOrbitPoint`, `pickNearestNode`, `computeCardTilt`, and `stepDrumRotation` in `apps/web/tests/session.test.mjs`.
- Verified after final edits: `npm.cmd test --prefix apps/web` (`14/14` passed), `npm.cmd run build --prefix apps/web` (`tsc -b && vite build` transformed 34 modules in `238 ms`), and live Chromium browser inspection at `http://127.0.0.1:8080` across desktop (`1280x900`), mobile (`390x844`), and `?demo=1` static replay showcase (`0` console errors, `0` uncaught page errors, clean HUD layout spacing, 3D drag orbit + node inspector + visual-picker switching, and flipped 6-stage 3D card rendering). Remaining limitations: uses pure TypeScript CPU 2D-canvas 3D projection rather than WebGL shaders to preserve zero runtime dependencies and `.signal-art` pixel dispersal; live human microphone acoustics remain with the user in Chrome.

## Section 61 — large local LanceDB vector + BM25 hybrid RAG database (2026-12-15)

- Added persistent disk-backed hybrid RAG engine (`LanceRAGStore`, `chunk_guide`, `fts_query_text`, `_filter_expression`, and `live_rag_store` in `backend/voiceops/rag_store.py`) backed by local embedded `lancedb` (`0.42.1`, optional `[rag]` extra in `pyproject.toml`) storing `384`-d float32 `multilingual-e5-small` vectors indexed with `IVF_HNSW_SQ(cosine)`, Tantivy BM25 full-text indexes, RRF score fusion with normalized `[0, 1]` display relevance, safe category/source equality filters, and batched insertion + `table.optimize()` compaction into `runtime/rag/lancedb` (excluded from Git via `runtime/`).
- Created reproducible dataset ingester and retrieval benchmark (`scripts/setup_rag_database.py`) downloading the open `rub-ksv/MyFixit-Dataset` (`Appliance.json`, `Household.json`, `Electronics.json`) together with the verified OKF bundle (`knowledge/`) and curated bilingual Hinglish/Devanagari appliance FAQs, producing **11,207 indexed chunks across 3,121 repair guides and documents** (`57.18 MB` compacted disk footprint).
- Integrated `rag_store` safely into `BookingWorkflow` (`search_rag_guides` in `backend/voiceops/workflow.py`), `BookingLLM` (`_rag_answer` and `_OPEN_RAG_RE` routing in `backend/voiceops/booking_agent.py` while leaving `Aster D100`/`D200`, `ManualSupport`, `INTAKE`, single-pass JSON guards, and ungrounded DIY safety blocks untouched), and `backend/voiceops/server.py` (`_prewarm_manuals`, `GET /api/rag/stats`, `GET /api/rag/search`, and `/api/status` `rag_chunks`/`rag_docs` counts).
- Upgraded `apps/web/src/KnowledgePanel.tsx`, `apps/web/src/App.tsx`, and `apps/web/src/style.css` to provide a live **Vector RAG DB** search tab (Hybrid / Vector / BM25 modes, latency badge, preset Hinglish & English chips, dynamic category filters, tool tags, and step previews) alongside the **Verified OKF Bundle (`20`)** tab, surfaced `Vector RAG DB (LanceDB): 11,207 chunks` in `#system-health-popover` and the `RAG` 3D sphere/pipeline card, and fixed topbar `nowrap`/responsive spacing and header `z-index` layering.
- Added unit and integration tests (`tests/test_rag_store.py`) covering chunking, Hinglish BM25 expansion, filter sanitization, `/api/rag/*` & `/api/status`, open-appliance RAG voice routing, and live LanceDB English + Devanagari queries.
- Verified after final edits: `pip check` (`No broken requirements found.`), `scripts/manual_library.py validate-okf` (`20 documents, 2 manuals, 3 branches, 1 policies`), `pytest -q` (`149 passed in 87.49s`), `npm.cmd test --prefix apps/web` (`14/14` passed), `npm.cmd run build --prefix apps/web` (`34 modules transformed in 228ms`), benchmark over all `11,207` compacted chunks (`fts` `8/8` Recall@5 in `8.71 ms` mean / `49.23 ms` cold P95; `vector` `8/8` in `90.95 ms` mean / `675.39 ms` cold ONNX load P95; `hybrid` `8/8` in `9.18 ms` mean / `15.78 ms` P95), and live Chromium verification at `http://127.0.0.1:8080` across desktop and mobile (`390x844`) with `0` console errors, normalized hybrid top score `1.000` in `16.78 ms`, unclipped single-line topbar nav, and clean health popover stacking. Remaining limitations: large-corpus population (`runtime/rag/lancedb`) runs on setup rather than being committed to Git or bundled in default CI; cross-lingual queries depend on English+Hinglish keyword expansion and `multilingual-e5-small` semantics rather than curated human Hindi translations across all 3,100+ open iFixit manuals.

## Section 62 — README refresh and workspace cleanup (2026-12-15)

- Audited all tracked and gitignored artifacts across the workspace and cleaned stale one-off runtime clutter (`runtime/*.cjs`, temporary `.log`, `.png`, debug `.py`/`.json` files, `runtime/downloads/` CUDA `.zip` archives totaling `730.99 MB`, `runtime/checks/`, `runtime/backups/`, and stale audio test output folders) while retaining live runtime directories (`evaluations`, `llama`, `logs`, `postgres`, `rag`, `robustness`).
- Updated [docs/voiceops-studio.png](voiceops-studio.png) with a verified live capture of the redesigned 3D VoiceOps Studio (`3D Core` Fibonacci sphere, orbiting runtime stages, single-line topbar, and live Hinglish console).
- Updated [README.md](../README.md) with full documentation of the interactive 3D studio UI, `11,207`-chunk LanceDB + Tantivy BM25 + `multilingual-e5-small` hybrid RAG pipeline, dual-tier OKF + open repair architecture, refreshed benchmarks (`149 Py + 14 TS` passing tests, `9.18 ms` hybrid RAG search), setup instructions, and `/api/rag/*` endpoints.
- Verified after cleanup and documentation edits: `pip check` (`No broken requirements found.`), `scripts/manual_library.py validate-okf` (`20 documents, 2 manuals, 3 branches, 1 policies`), `pytest -q` (`149 passed in 89.83s`), `npm.cmd test --prefix apps/web` (`14/14` passed), and `npm.cmd run build --prefix apps/web` (`34 modules transformed in 244ms`). Remaining limitation: `runtime/rag/raw/` JSON sources (`16.36 MB`) remain locally inside gitignored `runtime/rag/` for instant offline re-indexing via `setup_rag_database.py`.

## Section 63 — unified OKF compilation & SHA-256 provenance across the full RAG corpus (2026-12-15)

- Added [backend/voiceops/rag_okf.py](../backend/voiceops/rag_okf.py) (`compile_rag_okf_bundle`, `extract_okf_rag_steps`, `read_compiled_okf_document`, `build_okf_manifest_index`) to compile all open repair guides (`MyFixit-Dataset` `Appliance`, `Household`, `Electronics`), mirrored core `knowledge/` policies/manuals, and bilingual Hinglish FAQs into a validated **3,133-file OKF Markdown graph** across 12 category hubs in gitignored `runtime/rag/okf/` (`okf.load_bundle` verified YAML frontmatter, tags, links, zero orphans, and per-file SHA-256 checksums in `31.32s`).
- Updated [backend/voiceops/rag_store.py](../backend/voiceops/rag_store.py) (`chunk_okf_documents`, `okf_path`, `okf_sha256`, `okf_doc_type`) and [scripts/setup_rag_database.py](../scripts/setup_rag_database.py) so all **11,203 LanceDB chunks** (`3,119` content documents) derive strictly from the validated OKF vault with `okf_path` and `okf_sha256` embedded per row (`okf_verified: true`).
- Added `GET /api/rag/okf` and `GET /api/rag/okf/{doc_path:path}` in [backend/voiceops/server.py](../backend/voiceops/server.py) and wired SHA-256 OKF citation attachment (`Dialogue.attach_sources` with `okf_path` + `checksum`) in `BookingLLM._rag_answer` ([backend/voiceops/booking_agent.py](../backend/voiceops/booking_agent.py)) and [apps/web/src/ManualSources.tsx](../apps/web/src/ManualSources.tsx).
- Upgraded [apps/web/src/KnowledgePanel.tsx](../apps/web/src/KnowledgePanel.tsx) (`OKF Vault Explorer` scope switcher between `Full OKF RAG Vault` `3,133` and `Core PostgreSQL OKF` `20`, clickable `Inspect OKF doc` handoff from RAG cards, relative graph navigation across categories/index/log) and [tests/test_rag_store.py](../tests/test_rag_store.py).
- Verified after all edits: `pip check` clean, `scripts/manual_library.py validate-okf` (`20 documents, 2 manuals, 3 branches, 1 policies`), `pytest -q` (`150 passed in 86.46s`, including live LanceDB hit SHA-256 verification against `runtime/rag/okf/`), `npm.cmd test --prefix apps/web` (`14/14` passed), `npm.cmd run build --prefix apps/web` (`34 modules transformed in 216ms`), benchmark across `11,203` OKF-verified chunks (`hybrid` `8/8` Recall@5 in `13.46 ms` mean / `19.14 ms` P95; `vector` `8/8` in `13.28 ms` / `31.12 ms`; `fts` `8/8` in `14.0 ms` / `64.36 ms`), and live Chromium verification at `http://127.0.0.1:8080` (`0` console/page errors, `Inspect OKF doc`, category/index/log graph traversal, and `Core PostgreSQL OKF` `20`). Remaining limitation: open-world OKF guides come from community iFixit manuals with single-document summary provenance rather than page-matched physical PDFs like the core `Aster` demo manuals.

## Section 64 — Free Render Cloud Preview & zero-ML OKF-BM25 deployment (2026-12-16)

- Added [render.yaml](../render.yaml), [Dockerfile](../Dockerfile), [.dockerignore](../.dockerignore), and lightweight [requirements-render.txt](../requirements-render.txt) (`plan: free`, `runtime: docker`, `VOICEOPS_CLOUD_DEMO=1`, `healthCheckPath: /api/status`) so VoiceOps deploys cleanly on Render's Free tier (`512 MB` RAM, ephemeral filesystem, `$PORT` binding) without heavyweight ML runtime dependencies (`torch`, `faster-whisper`, `kokoro-onnx`, `onnxruntime`, `pipecat-ai`, `lancedb`) or a 30-day expiring PostgreSQL requirement.
- Added `CloudBM25RAGStore` and `export_cloud_bm25_bundle` in [backend/voiceops/rag_store.py](../backend/voiceops/rag_store.py) plus `--cloud-only` / `--rag-dir` in [scripts/setup_rag_database.py](../scripts/setup_rag_database.py), compiling Git-tracked [knowledge/](../knowledge/index.md) docs and bilingual Hinglish repair guides into a verified offline OKF + pure-Python BM25 vault (`32` OKF documents across `6` category hubs, `31` chunks, `0.04 MB` JSON in `0.31s`).
- Added `DATABASE_URL` / `VOICEOPS_DATABASE_URL` connection support in [backend/voiceops/database.py](../backend/voiceops/database.py), dynamic cloud host/origin support and static fallback handlers (`/api/status`, `/api/knowledge`, `/api/manuals/passages`, `/api/history`, `/api/bookings`, `/api/cases`, `/api/handoffs`) for `VOICEOPS_CLOUD_DEMO=1` in [backend/voiceops/server.py](../backend/voiceops/server.py), and Cloud preview UI status badges/copy in [apps/web/src/App.tsx](../apps/web/src/App.tsx), [apps/web/src/KnowledgePanel.tsx](../apps/web/src/KnowledgePanel.tsx), and [apps/web/src/style.css](../apps/web/src/style.css).
- Added `test_cloud_bm25_and_render_cloud_demo_endpoints` in [tests/test_rag_store.py](../tests/test_rag_store.py) and updated [README.md](../README.md) with Render Blueprint deployment instructions.
- Verified: `pip check` (`No broken requirements found.`), `scripts/manual_library.py validate-okf` (`20 documents, 2 manuals, 3 branches, 1 policies`), `scripts/setup_rag_database.py --cloud-only --rag-dir <tmp>` (`0.31s`, `32` OKF files, `31` chunks), `npm.cmd test --prefix apps/web` (`14/14` passed), `npm.cmd run build --prefix apps/web` (`34 modules transformed in 212ms`), and `pytest -q` (`151 passed in 82.48s`, with live local `http://127.0.0.1:8080/api/rag/okf` confirmed intact at `3,133` docs afterward). Remaining limitations: live container image build was not run locally because Docker Desktop daemon (`dockerDesktopLinuxEngine`) was not started on this machine, no Render account/plugin is connected in this environment to trigger the Render dashboard deploy automatically, and live WebRTC voice inference (`3.86 GB` local models) remains local-only outside Render's `512 MB` Free Web Service tier.
