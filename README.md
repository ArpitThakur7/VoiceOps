# VoiceOps

VoiceOps is a local voice agent for appliance troubleshooting and service bookings. It retrieves model-specific manual passages, speaks a reviewed step, and shows the source page. A caller can interrupt, correct the model, review a service visit or ask for a person. Speech recognition, retrieval, language inference, speech synthesis and storage all run on the same computer.

**[Watch the 32-second manual correction](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-manual-support-v1)** · [Watch the booking and handoff demo](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1) · [Run locally](#run-locally)

![VoiceOps studio with the session waveform, microphone controls, and live transcript](docs/voiceops-studio.png)

## One call from start to handoff

In the filmed call, the caller asks for an oven visit in Central. While VoiceOps is answering, the caller interrupts with “Sorry, I meant the dishwasher” and asks for appointments in North. VoiceOps stops the old reply and looks up the corrected appliance and area. A slot is prepared on screen for review.

The caller then asks, “Could you put me through to someone on your team?” VoiceOps pauses, closes the unconfirmed proposal, and passes its details to the operator inbox. The database records a waiting handoff, **zero bookings**, and **zero accepted booking operations**. The caller is synthetic. The audio, tool decisions, and database checks come from the local application. [Inspect the call evidence](evaluations/portfolio-evidence.json).

## Run locally

**Already set up?** Open PowerShell in the VoiceOps folder and run `.\start.ps1`.

**First install.** The tested setup uses Windows 11 x64, Python 3.13 with the `py` launcher, Node.js 24 with npm, PostgreSQL 18 Windows binaries, and an NVIDIA GPU with a working CUDA-capable driver. The benchmark machine had 16 GB RAM and an RTX 4050 Laptop GPU with 6 GB VRAM. Setup needs internet access for several GB of model and runtime downloads. Inference runs locally afterward, with no paid API key required. [Model sources](docs/model-sources.md) · [PostgreSQL setup](docs/phase3.md).

```powershell
git clone https://github.com/ArpitThakur7/VoiceOps.git
cd VoiceOps
.\setup.ps1
.\start.ps1
```

The launcher opens [the local studio](http://127.0.0.1:8080). Wait for **System online**, select **Start conversation**, and allow microphone access. If prompted, select **Enable audio**. Choose **End session** to release the microphone. Press **Ctrl+C** in the launcher terminal to stop the servers.

### Try manual support

**Continue across calls.** In the first call, say “My Aster D100 dishwasher shows E24.” After the agent reads the clock check, say “I tried it” and end the call. In a new call, say “Continue my dishwasher case. The code is still there.” The agent recalls the attempt and offers the next step from page 2. Say “Book someone,” review the time and fee, then say “Confirm booking.” Open **Support cases** to see both calls and the technician’s brief.

**Read a label or control panel.** During a call, choose a JPEG or PNG of the model label or a close crop of one display code. Check the local OCR reading, then say “Use that photo.” If only a code is visible, the agent uses the model already identified in the case or asks for it. Photos are processed in memory. Case history belongs to the single local demo identity.

To try troubleshooting first, say **“My Aster D100 dishwasher shows E24.”** During the reply, say **“Actually, my model is Aster D200.”** Open the citation beside either reply to inspect the corresponding fictional manual. [Manual support and PDF imports](docs/manual-support.md)

### Try a demo booking

1. Say **“Check dishwasher availability in Central.”** Then say **“Prepare the first slot.”**
2. Review the appliance, area, time, fee, and policy. Say **“Confirm booking”** or select **Confirm demo booking** to save it. To try withholding consent instead, say **“Let me ask my flatmate first.”** The proposal closes.
3. For a saved visit, say **“List my bookings.”** You can then review a cancellation or a replacement slot. Each change requires its own confirmation.

Central and North are fictional service areas. Visits use demo records and carry no charge or dispatch. To try a handoff, ask for an operator, open **Operator inbox** in a second tab, and select **Take over**. The operator can continue by text after the call ends. [Booking and recovery](docs/phase4.md) · [Operator handoff](docs/phase5.md).

## How it works

| Stage | Implementation |
| --- | --- |
| Listen | The React and TypeScript studio sends microphone audio over WebRTC. Silero detects speech boundaries and faster-whisper transcribes finalized speech on CPU. |
| Decide | Pipecat coordinates each turn. Qwen3-4B runs through llama.cpp on the GPU. The application validates tool arguments, checks the current proposal, and handles explicit confirmation before writing to PostgreSQL. |
| Speak and interrupt | Kokoro synthesizes the reply on CPU. Text and queued audio carry a response ID, so an interrupted reply cannot continue into the corrected turn. |
| Inspect and recover | Replay shows transcripts, tool outcomes, and turn timings. Persistent operation IDs let the app recover an accepted confirmation after a disconnect or restart. |

In **Replay → Turn timing**, select a turn to see how much time went into recognition, the decision and tools, and first synthesized audio. Supported browsers also report when the receiver observed audio. That measurement includes the acknowledgment trip. [Architecture](docs/architecture.md) · [Response ownership](backend/voiceops/response_guards.py) · [Booking workflow](backend/voiceops/workflow.py).

## Benchmark results

Manual support passed **8/8 synthetic WebRTC calls**, including model corrections during retrieval and during audible playback. All eight calls preserved live citations in Replay and completed with zero booking writes. On a separate frozen retrieval benchmark, PostgreSQL returned the correct manual passage in the top three for **23/24 answerable questions** and correctly handled all **16/16 ambiguous or unsupported questions**. [Call results](evaluations/manual-call-results-v1.json) · [Retrieval results](evaluations/manual-results-v1.json)

One synthetic English-speaking caller exercised the local WebRTC and inference stack on an RTX 4050 laptop. PostgreSQL records were checked after each of the 20 regression calls.

| Measure | Result |
| --- | ---: |
| Completed workflows | **20/20** |
| Completed requests for an operator | **4/4** |
| Unauthorized booking changes | **0** |
| Median time to first decoded reply audio | **3.96 s** |
| 95th percentile time to first decoded reply audio | **6.11 s** |

Latency covers 19 spoken replies, measured from the end of caller speech to the first decoded reply audio. A separate suite passed **4/4 additional calls** using alternate phrasings for handoff and deferred consent. [Audited results for both suites](evaluations/manual-booking-final.json).

Physical microphone and speaker performance has yet to be measured. [Microphone trial protocol](evaluations/microphone-trials.md).

## Runtime scope

VoiceOps supports one local English call at a time, one demo identity, and a 10-minute call limit. Live microphone audio is processed in memory. Transcripts, generated replies, and booking records are stored in local PostgreSQL.

## Verify and develop

Run these from the repository root after setup:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd test --prefix apps/web
```

For an end-to-end check, leave the studio running and idle. In a second PowerShell terminal, run the smoke test for one synthetic call or the regression suite for all 20. The full suite creates demo booking records as part of its audit. [Scoring and reproduction](evaluations/README.md).

```powershell
.\.venv\Scripts\python.exe scripts\smoke_voice.py
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
```

For frontend development, run `npm.cmd run dev --prefix apps/web` alongside the launcher. Use `npm.cmd run build --prefix apps/web` to update the studio served by the backend. For startup problems, inspect `runtime/logs/backend.log`, `runtime/logs/llama.log`, and `runtime/postgres/server.log`. The app, model server, and database use local ports 8080, 8081, and 55432 respectively. [Implementation history](docs/progress.md).
