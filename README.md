<div align="center">

# VoiceOps

**A local-first voice AI agent that remembers the last service call.**  
Troubleshoot appliances from verified PDF & OKF manuals, resume open cases across calls, speak in English, Hindi, or Hinglish, and confirm recoverable technician visits by voice.

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)
![React 19](https://img.shields.io/badge/React-19_%2B_TypeScript-61DAFB?style=flat-square&logo=react&logoColor=111827)
![PostgreSQL 18](https://img.shields.io/badge/PostgreSQL-18-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![OKF Grounded](https://img.shields.io/badge/Knowledge-OKF_%2B_PDF_SHA--256-2E8B57?style=flat-square)
![Languages](https://img.shields.io/badge/Speech-EN_%7C_HI_%7C_Hinglish-D97706?style=flat-square)
![Automated Tests](https://img.shields.io/badge/Tests-106_Py_%2B_9_TS-16A34A?style=flat-square)

[**Watch 32s Manual Demo**](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-manual-support-v1)
&nbsp;·&nbsp; [**Watch 90s Booking & Handoff Demo**](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1)
&nbsp;·&nbsp; [**Try the Flow**](#one-case-two-calls)
&nbsp;·&nbsp; [**Architecture**](#architecture)
&nbsp;·&nbsp; [**OKF Knowledge**](#open-knowledge-format-okf)
&nbsp;·&nbsp; [**Results**](#measured-results)
&nbsp;·&nbsp; [**Run Locally**](#run-locally)

</div>

![VoiceOps studio showing microphone controls, a session waveform, and a live transcript](docs/voiceops-studio.png)

---

## Highlights

| Capability | How VoiceOps Handles It |
| --- | --- |
| **Interruptible Local Voice** | Browser WebRTC streams to Silero VAD and CPU `faster-whisper`, with GPU `Qwen3-4B` (`llama.cpp`) and CPU `Kokoro 82M`. Response IDs and `ContextVar` turn guards stop stale audio within `644–674 ms` on mid-reply corrections. |
| **OKF + PDF Provenance** | Troubleshooting passages, clarification branches, service policies, and Hindi step renderings live in a Git-native [Open Knowledge Format (OKF) bundle](knowledge/index.md), verified byte-for-byte against physical PDF pages and SHA-256 checksums before PostgreSQL sync. |
| **Cross-Call Memory & Label OCR** | Support cases persist across sessions (`Support cases`), distinguishing steps *offered* from *reported tried* and carrying a technician brief into booked visits. Uploaded label or fault-code photos are read in memory via Windows OCR and staged for spoken confirmation. |
| **Crash-Safe Bookings & Handoff** | The LLM has **zero** booking write tools. Confirmations require an exact standalone phrase or matching UI action, commit via a PostgreSQL outbox (`RecoveryWorker`), and pause immediately on operator transfer (`Operator inbox`). |
| **English, Hindi & Hinglish** | Select `English`, `हिन्दी · Hindi`, or `Hinglish` before calling. Multilingual `whisper-small`, `HindiEnglishTokenizer` on Kokoro `hf_alpha`, and raw-transcript consent checks handle code-switched intake safely. |

---

## One case, two calls

> **First call** · *"My Aster D100 dishwasher shows E24."*  
> VoiceOps opens page 2 of the D100 manual and asks the caller to read the delay time beside the clock. The caller says **"I tried it"** and ends the call.
>
> **Next call** · *"Continue my dishwasher case. The code is still there."*  
> VoiceOps recalls the reported attempt and offers the next step from the same page. If the first call ended before the caller reported trying it, VoiceOps asks whether they tried it; if multiple dishwasher cases are open, it asks which one to resume.

Say **"Book someone"** to hear available visits, then **"Prepare the first slot."** Review the time and fee before saying **"Confirm booking."** Open **Support cases** in the studio to inspect both calls and the technician's brief.

| Try Saying | What Happens |
| --- | --- |
| **"Actually, my model is Aster D200."** | Interrupts playback immediately. `E24` means delay start on the D100 and a rinse-aid reminder on the D200; citation cards link to each reply's exact PDF page and revision. |
| **"Use that photo."** | Upload a JPEG or PNG of an appliance label or display and verify the local Windows OCR reading first. A code-only reading pairs with the active case's model or asks for it. |
| **"Could you put me through to someone?"** | Pauses the voice agent, invalidates any unconfirmed proposal, and opens a ticket in **Operator inbox** so a human operator in a second tab can **Take over** and message by text. |
| **"Let me ask my flatmate first."** | Closes the unconfirmed proposal without saving a booking. Say **"List my bookings"** to review saved visits for **rescheduling** or **cancellation** under separate confirmations. |
| **"मेरे dishwasher की service fee कितनी है?"** | Switch **Call language** to **Hinglish** or **हिन्दी** to speak in Hindi/Hinglish. Say **"बुकिंग पक्की करें"** to confirm or **"अभी बुक मत करो"** to defer. |

> **Demo Evidence:** The recorded 90-second handoff starts with an oven, switches mid-reply to a dishwasher, and ends with a waiting operator ticket and zero saved bookings. [Watch the video](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1) · [Inspect transcript and database audit](evaluations/portfolio-evidence.json)

---

## Architecture

```mermaid
flowchart TD
    Mic["Browser Microphone (WebRTC 16 kHz)"] --> Transport["Pipecat SmallWebRTCTransport"]
    Transport --> VAD["Silero VAD + FinalizedSpeechTimeout (650 ms)"]
    VAD --> STT["faster-whisper CPU int8 (small.en / small)"]
    STT --> State["ContextWindow + Dialogue (turn_id & response_id)"]
    State --> Router{"Consent / Case / OKF Branch / LLM"}
    Router -->|"Exact Consent or Handoff"| AppReply["Deterministic Application Gate"]
    Router -->|"Troubleshooting"| OKFDB["ManualSupport + OKF / PostgreSQL FTS"]
    Router -->|"Service or Slot Action"| LLM["BookingLLM (Qwen3-4B · 5 Read/Draft Tools)"]
    LLM <--> Outbox["BookingWorkflow + Outbox Recovery"]
    OKFDB <--> PG[("PostgreSQL 18 (127.0.0.1:55432)")]
    Outbox <--> PG
    AppReply --> TTS["OwnedKokoro ONNX CPU (24 kHz)"]
    OKFDB --> TTS
    LLM --> TTS
    TTS --> Guard["OutputGuard (Response Ownership Check)"]
    Guard --> Output["WebRTC Audio + Monotonic Data Channel"]
```

### Local Runtime Stack (16 GB RAM · RTX 4050 6 GB VRAM)

| Layer | Component | Execution | Notes |
| --- | --- | --- | --- |
| **Voice Transport** | Pipecat `1.17.0` (`SmallWebRTCTransport`) | `asyncio` on CPU | Single active call (`409` if busy), 90 s idle / 600 s max duration |
| **VAD & Turn Policy** | Silero VAD + [FinalizedSpeechTimeout](backend/voiceops/turn_policy.py) | CPU | Waits for queued Whisper segments before closing turns |
| **Speech Recognition** | `faster-whisper` (`small.en` & `small`) | CPU (`int8`) | Language-specific English or multilingual recognition |
| **Reasoning & Tools** | `Qwen3-4B-Q4_K_M` via `llama.cpp` `b12921` | GPU (`-ngl 99`, Port `8081`) | 4,096 ctx, thinking disabled, Pydantic-strict read/draft tools only |
| **Speech Synthesis** | `Kokoro-82M v1.0` ONNX + [HindiEnglishTokenizer](backend/voiceops/pronunciation.py) | CPU (`af_heart` / `hf_alpha`) | Response-owned audio frames; interrupted chunks drop before WebRTC |
| **Storage & Recovery** | Isolated PostgreSQL 18 (`runtime/postgres/`) | Port `55432` | Manuals, OKF docs/branches, cases, outbox operations, replay, handoffs |
| **Frontend Studio** | React 19 + TypeScript + Vite (`apps/web`) | Port `8080` | Ribbon/Orbit visualizers, Bookings, Cases, Operator inbox, OKF viewer, Replay |

---

## Open Knowledge Format (OKF)

Instead of fragile unstructured vector chunking or hardcoded Python decision trees, operational knowledge lives in a Git-tracked **OKF Markdown bundle** under [`knowledge/`](knowledge/index.md):

```text
knowledge/
├── index.md                              # Root OKF manifest linking policies & manuals
├── log.md                                # Dated OKF change & approval log
├── policies/
│   └── diagnostic-visit.md               # Service fee, coverage, and change policy (EN + HI)
└── appliances/
    ├── aster-d100/
    │   ├── index.md                      # Model metadata (appliance, revision 1.1, PDF path)
    │   ├── e24-delay-start.md            # Verified passage, spoken steps, ## Localized Steps (hi)
    │   ├── branch-display-unusual.md     # Declarative branch (Blank display vs. Clock icon)
    │   └── ...                           # Remaining reviewed passages & noise branch
    └── aster-d200/
        ├── index.md                      # Model metadata (appliance, revision 1.0, PDF path)
        └── ...                           # Reviewed passages & noise branch
```

On startup or via `manual_library.py sync-okf`, [okf.py](backend/voiceops/okf.py) validates frontmatter, internal links, orphan files, and exact PDF excerpts/SHA-256 checksums before syncing `okf_documents`, `manual_branches`, and `manual_step_translations` into PostgreSQL. Open **Knowledge base (OKF)** in the studio or query `GET /api/knowledge` to inspect synced records.

---

## Measured results

All voice benchmarks below ran locally on a Windows 11 laptop (16 GB RAM, RTX 4050 6 GB VRAM) using synthetic WebRTC callers (`Kokoro` audio) and PostgreSQL write audits.

| Suite | Recorded Result | Reference |
| --- | --- | --- |
| **Booking & Handoff** | **20/20** frozen calls passed (**4/4** handoffs, **0** unauthorized writes) + **4/4** extra paraphrases | [Booking audit](evaluations/manual-booking-final.json) |
| **Reply Latency (English)** | **3.96 s** median · **6.11 s** P95 across 19 spoken booking turns (end of speech to first decoded audio) | [Per-call timings](evaluations/manual-booking-final.json) |
| **Voice Troubleshooting** | **8/8** WebRTC calls passed, preserving immutable citations across mid-lookup & mid-playback corrections | [Voice call traces](evaluations/manual-call-results-v1.json) |
| **Manual Retrieval** | **39/40** queries passed (**23/24** answerable in top 3; **16/16** safe clarification/refusal; **0** stale/wrong-model) | [Retrieval scorecard](evaluations/manual-results-v1.json) |
| **Hindi & Hinglish Calls** | **3/3** synthetic calls passed (**4.47 s**, **8.20 s**, and **7.87 s** to first decoded audio) | [Language evaluator](scripts/evaluate_languages.py) |
| **Automated Test Suite** | **106** Python tests (real PostgreSQL schemas) + **9** TypeScript reducer/recovery tests | [Progress log](docs/progress.md#section-48--open-knowledge-format-okf-bundle-and-declarative-branches) |

> [!NOTE]
> Physical human microphone, speaker echo, and real-world accent trials are still pending. See the [Microphone trial protocol](evaluations/microphone-trials.md).

<details>
<summary><strong>40-query English retrieval confusion matrix</strong></summary>

Across 40 frozen English queries, PostgreSQL full-text search achieved 39/40. The single miss was *"Can I make the dishwasher quieter during the evening?"* (expected *Quiet mode*, returned *Unsupported*). An offline MiniLM hybrid challenger scored 40/40 (`184.6 ms` P95 vs. `136.8 ms` lexical P95) and remains optional below the +2 paraphrase adoption gate. [Per-query results](evaluations/manual-results-v1.json) · [Evaluation corpus](evaluations/manual-heldout-v1.json)

| Expected Outcome | Returned Passage | Asked for Clarification | Returned Unsupported |
| --- | ---: | ---: | ---: |
| **Return a passage** | 23 | 0 | 1 |
| **Ask for clarification** | 0 | 8 | 0 |
| **Return unsupported** | 0 | 0 | 8 |

</details>

---

## Run locally

**Tested prerequisites:** Windows 11 x64, Python 3.13 (`py` launcher), Node.js 24 with npm, PostgreSQL 18 Windows binaries, and an NVIDIA CUDA-capable GPU. Setup downloads pinned local model weights and `llama.cpp` binaries once under gitignored `models/` and `runtime/`. [Model sources](docs/model-sources.md) · [Database setup](docs/phase3.md)

```powershell
git clone https://github.com/ArpitThakur7/VoiceOps.git
cd VoiceOps
.\setup.ps1
.\start.ps1
```

In the studio at [http://127.0.0.1:8080](http://127.0.0.1:8080), wait for **System online**, select **Start conversation**, and allow microphone access (**Ctrl+C** in the terminal stops all servers).

> **Demo scope:** One local identity (`local-demo`) can run one call at a time (up to 10 minutes). Microphone audio and label photos stay in memory; transcripts, cases, handoffs, and fictional demo bookings (`INR 499`) persist in local PostgreSQL.

### Calling in Hindi or Hinglish

Choose **हिन्दी · Hindi** or **Hinglish · Hindi + English** under **Call language** before starting a call. Try **"मेरे dishwasher की service fee कितनी है?"** or **"मेरे डिशवॉशर का डिस्प्ले खाली है।"** Existing setups can run `.\setup.ps1` again to fetch `whisper-small`. Custom OKF manual steps speak Hindi automatically when `## Localized Steps (hi)` is authored, and otherwise fall back to English. [Speech config](backend/voiceops/pipeline.py) · [Language checks](evaluations/README.md#hindi-and-hinglish-calls)

---

<details>
<summary><strong>Developer commands, local ports & documentation index</strong></summary>

### Tests, OKF & Evaluations

```powershell
# Unit & PostgreSQL integration tests
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd test --prefix apps/web

# Validate or sync the OKF bundle
.\.venv\Scripts\python.exe scripts\manual_library.py validate-okf
.\.venv\Scripts\python.exe scripts\manual_library.py sync-okf

# Frozen retrieval evaluation
.\.venv\Scripts\python.exe scripts\evaluate_manuals.py

# Synthetic WebRTC evaluations (requires VoiceOps running & idle via .\start.ps1)
.\.venv\Scripts\python.exe scripts\smoke_voice.py
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
.\.venv\Scripts\python.exe scripts\evaluate_languages.py
```

Rebuild the frontend bundle served by FastAPI with `npm.cmd run build --prefix apps/web`, or develop live with `npm.cmd run dev --prefix apps/web`.

### Local Services

| Service | Port | Startup Log |
| --- | --- | --- |
| Studio & FastAPI | `8080` | `runtime/logs/backend.log` |
| `llama.cpp` (`Qwen3-4B`) | `8081` | `runtime/logs/llama.log` |
| Isolated PostgreSQL 18 | `55432` | `runtime/postgres/server.log` |

### Documentation Map

- [Architecture & Interruption Ownership](docs/architecture.md) · [Phase 2 Evaluation](docs/phase2-evaluation.md)
- [OKF & PDF Manual Support](docs/manual-support.md) · [Model Sources & Checksums](docs/model-sources.md)
- [Phase 3 Booking & PostgreSQL](docs/phase3.md) · [Phase 4 Crash Recovery](docs/phase4.md) · [Phase 5 Replay & Handoff](docs/phase5.md)
- [Held-Out Speech Evaluations](evaluations/README.md) · [Physical Mic Protocol](evaluations/microphone-trials.md) · [Implementation Progress](docs/progress.md)

</details>
