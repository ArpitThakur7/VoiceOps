<h1 align="center">VoiceOps</h1>

<p align="center"><strong>A local voice agent that remembers the last service call.</strong><br>
Troubleshoot an appliance with its manual, pick up an open case, and book a technician by voice.</p>

<p align="center">
  <a href="https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-manual-support-v1"><strong>Watch the 32-second demo</strong></a>
  &nbsp;·&nbsp; <a href="#one-case-two-calls">Try the conversation</a>
  &nbsp;·&nbsp; <a href="#run-locally">Run locally</a>
  &nbsp;·&nbsp; <a href="#measured-results">See results</a>
</p>

![VoiceOps studio showing microphone controls, a session waveform, and a live transcript](docs/voiceops-studio.png)

## One case, two calls

> **First call** · “My Aster D100 dishwasher shows E24.”
>
> VoiceOps opens page 2 of the D100 manual and asks the caller to read the delay time beside the clock. The caller says **“I tried it”** and ends the call.
>
> **Next call** · “Continue my dishwasher case. The code is still there.”
>
> VoiceOps recalls the attempt and offers the next step from the same page. If the first call ended before the caller reported trying it, the agent asks whether they tried it. If several dishwasher cases are open, it asks which one to resume.

Say **“Book someone”** to hear available visits, then **“Prepare the first slot.”** Review the time and fee before saying **“Confirm booking.”** Open **Support cases** to see both calls and the technician’s brief.

| Try another turn | What to look for |
| --- | --- |
| **“Actually, my model is Aster D200.”** | Interrupt the reply. E24 means delay start on the D100 and a rinse-aid reminder on the D200. Open either reply’s citation to see its manual page and revision. |
| **“Use that photo.”** | Select a JPEG or PNG of a label or display and check the local OCR reading first. If the photo shows only a code, VoiceOps uses the case’s model or asks for it. |
| **“Could you put me through to someone?”** | The agent pauses and closes any unconfirmed proposal. Open **Operator inbox** in a second tab and select **Take over**. The operator can continue by text after the call ends. |
| **“Let me ask my flatmate first.”** | Say this while reviewing a slot to close the proposal. To review a previously confirmed visit for cancellation or rescheduling, say **“List my bookings.”** |

The filmed handoff starts with an oven, switches to a dishwasher mid-reply, and ends with a waiting operator request and zero saved bookings. [Watch the booking and handoff demo](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1) · [Inspect its transcript and database outcome](evaluations/portfolio-evidence.json)

## Inside a voice turn

```mermaid
flowchart TD
    A["Browser microphone · WebRTC"] --> B["Silero detects speech · Whisper transcribes"]
    B --> C["Pipecat coordinates the turn"]
    C <--> D["Qwen3-4B proposes a step or tool"]
    C <--> E["Application validates the action"]
    E <--> F["PostgreSQL · manuals, cases and visits"]
    C --> G["Kokoro speaks · browser plays the reply"]
```

- **Grounded answers.** The agent retrieves reviewed passages for the identified model from an [Open Knowledge Format (OKF) bundle](knowledge/index.md) synced with SHA-256 PDF verification. Each spoken step links to a specific PDF page and revision. [Manual retrieval and review](docs/manual-support.md)
- **Interruptible speech.** Whisper and Kokoro run on CPU, with Qwen3-4B on the GPU through llama.cpp. Text and queued audio carry the response ID so a caller can interrupt and correct a turn. **Replay → Turn timing** shows recognition, decision, and audio timings. [Response handling](backend/voiceops/response_guards.py) · [Architecture](docs/architecture.md)
- **Recoverable bookings.** The application checks the proposal and explicit consent before saving a visit. A persistent operation ID lets it recover an accepted confirmation after a disconnect. Cancellation and rescheduling each require a fresh confirmation. [Booking workflow](backend/voiceops/workflow.py) · [Recovery](docs/phase4.md) · [Handoff](docs/phase5.md)

## Measured results

The recorded benchmarks used a synthetic English-speaking caller and local inference on an RTX 4050 laptop. Booking audits read the resulting records from PostgreSQL.

| Check | Recorded result | Evidence |
| --- | --- | --- |
| Booking and handoff | **20/20** calls passed, including **4/4** requested handoffs. **0** unauthorized booking changes. Four additional phrasing tests also passed. | [Booking audit](evaluations/manual-booking-final.json) |
| Time to first decoded reply audio | **3.96 s** median · **6.11 s** P95 across 19 spoken replies, measured from the end of caller speech. | [Per-call timings](evaluations/manual-booking-final.json) |
| Voice troubleshooting | **8/8** WebRTC calls passed. Citations survived replay, including corrections during retrieval and playback. | [Voice call traces](evaluations/manual-call-results-v1.json) |
| Manual retrieval | **23/24** answerable questions found the correct passage in the top three. All **16/16** ambiguous or unsupported questions received clarification or abstention. | [Retrieval scorecard](evaluations/manual-results-v1.json) |

Physical microphone and speaker trials are pending. [Trial protocol](evaluations/microphone-trials.md)

### Retrieval confusion matrix

Each row shows what the PostgreSQL manual search should have done. Each column shows what it returned. Across 40 English text queries, the only mismatch was “Can I make the dishwasher quieter during the evening?” The expected passage was *Quiet mode*, and the search returned *Unsupported*. [Per-query results](evaluations/manual-results-v1.json) · [Evaluation questions](evaluations/manual-heldout-v1.json)

| Expected outcome | Returned a passage | Asked for clarification | Returned unsupported |
| --- | ---: | ---: | ---: |
| Return a passage | 23 | 0 | 1 |
| Ask for clarification | 0 | 8 | 0 |
| Return unsupported | 0 | 0 | 8 |

## Run locally

**Tested setup** · Windows 11 x64, Python 3.13 with the `py` launcher, Node.js 24 with npm, PostgreSQL 18 Windows binaries, and an NVIDIA GPU with a CUDA-capable driver. The benchmark laptop had 16 GB RAM and 6 GB VRAM. Setup downloads several GB once. Speech recognition, model inference, synthesis, and storage then run locally without a paid API key. [Model sources](docs/model-sources.md) · [Database setup](docs/phase3.md)

```powershell
git clone https://github.com/ArpitThakur7/VoiceOps.git
cd VoiceOps
.\setup.ps1
.\start.ps1
```

For later launches, run `.\start.ps1` from the project folder. In the studio, wait for **System online**, select **Start conversation**, and allow microphone access. Select **Enable audio** if prompted. **End session** releases the microphone. **Ctrl+C** in the launcher stops the servers. [Open the local studio](http://127.0.0.1:8080)

**Demo scope.** One local identity can make one call at a time, up to 10 minutes. Live audio and photos are processed in memory. Transcripts, replies, cases, and bookings are stored in local PostgreSQL. The appliances and service areas are fictional, and demo visits carry no charge or dispatch.

### Call in Hindi or Hinglish

Choose **हिन्दी · Hindi** or **Hinglish · Hindi + English** under **Call language**, then start the conversation. Try **“मेरे dishwasher की service fee कितनी है?”** or **“मेरे डिशवॉशर का डिस्प्ले खाली है।”** The transcript shows what Whisper heard. Hindi mode sets the recognition language to Hindi. Hinglish lets multilingual Whisper detect the language on each turn. Both modes use a local Hindi voice for the common support and booking replies.

After reviewing a proposed visit, say **“बुकिंग पक्की करें”** to confirm, or **“अभी बुक मत करो”** to defer. VoiceOps checks the original transcript for confirmation. Manual citations retain their original English text. Custom OKF manual steps speak Hindi when `## Localized Steps (hi)` is authored, and otherwise use English.

Existing installations can add the multilingual recognizer by running `.\setup.ps1` again. New installations include it. The retrieval confusion matrix and the original booking benchmarks above used English queries and calls. [Speech configuration](backend/voiceops/pipeline.py) · [Reproduce the language checks](evaluations/README.md#hindi-and-hinglish-calls)

<details>
<summary><strong>Developer commands and troubleshooting</strong></summary>

From the repository root, run the backend and frontend checks.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd test --prefix apps/web
```

For one synthetic call or the 20-call regression suite, leave the studio running and idle, then run the corresponding command in a second PowerShell terminal. The full suite creates demo booking records for its audit. [Scoring and reproduction](evaluations/README.md)

```powershell
.\.venv\Scripts\python.exe scripts\smoke_voice.py
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
.\.venv\Scripts\python.exe scripts\manual_library.py validate-okf
```

For frontend development, use `npm.cmd run dev --prefix apps/web` alongside the launcher. To rebuild the studio served by the backend, use `npm.cmd run build --prefix apps/web`.

| Local service | Port | Startup log |
| --- | --- | --- |
| Studio and API | 8080 | `runtime/logs/backend.log` |
| Model server | 8081 | `runtime/logs/llama.log` |
| PostgreSQL | 55432 | `runtime/postgres/server.log` |

</details>
