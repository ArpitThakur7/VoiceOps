# VoiceOps

VoiceOps is a local voice agent for appliance-service bookings. A caller can interrupt mid-reply, correct the appliance, review a visit, or ask for a person. Speech recognition, the language model, speech synthesis, and booking storage all run on the same computer.

**[Watch the 90-second demo](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1)** · [Run locally](#run-locally) · [Benchmark results](#benchmark-results)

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

The same 20 English calls ran through the local WebRTC and inference stack on the same laptop. The first column is the original held-out run. After its failures informed fixes, the second run used those calls as a regression suite.

| Measure | Original | Updated |
| --- | ---: | ---: |
| Completed workflows | 17/20 | **20/20** |
| Completed requested handoffs | 2/4 | **4/4** |
| Unauthorized booking changes in 20 database audits | 0 | **0** |
| Median time to first decoded reply audio | 5.41 s | **4.20 s** |
| P95 time to first decoded reply audio | 6.94 s | **6.73 s** |

Timing starts when the synthetic caller finishes speaking. Two corrected handoffs now transfer silently, so the updated run has 19 timed replies versus 21 originally. Across the 18 matched spoken turns from workflows that passed both runs, median latency fell from **5.34 s to 4.30 s**. Four additional spoken phrasings also passed. [Per-case results](evaluations/candidate-v2.json) · [Additional calls](evaluations/paraphrase-results-v2.json) · [Before-and-after failure replay](evaluations/replay-withhold-thinking.md).

The current scope is one local English call at a time, one demo identity, and a 10-minute call limit. Live microphone audio is processed in memory. Transcripts, generated replies, and booking records are stored in local PostgreSQL. The benchmark used one synthetic voice. Physical microphone and speaker trials are pending, and the median remains above the 4-second target. [Physical microphone trial protocol](evaluations/microphone-trials.md).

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
