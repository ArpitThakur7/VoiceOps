<div align="center">

# VoiceOps

**A local-first bilingual voice AI agent built for real-time interruption, deterministic state, and verifiable telemetry.**  
Troubleshoot appliances from SHA-256-verified PDF & OKF manuals, resume open cases across calls in English, Hindi, or Hinglish, and confirm crash-safe technician visits by voice—on a single 6 GB VRAM laptop.

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)
![React 19](https://img.shields.io/badge/React-19_%2B_TypeScript-61DAFB?style=flat-square&logo=react&logoColor=111827)
![PostgreSQL 18](https://img.shields.io/badge/PostgreSQL-18-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![OKF + Multilingual E5](https://img.shields.io/badge/RAG-OKF_%2B_Multilingual--E5_INT8-2E8B57?style=flat-square)
![OpenTelemetry](https://img.shields.io/badge/Telemetry-OTLP%2FJSON_Traces-7C3AED?style=flat-square)
![Tests](https://img.shields.io/badge/Tests-143_Py_%2B_13_TS-16A34A?style=flat-square)

[**Watch 32s Manual Demo**](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-manual-support-v1)
&nbsp;·&nbsp; [**Watch 90s Booking & Handoff Demo**](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1)
&nbsp;·&nbsp; [**Architecture**](#architecture)
&nbsp;·&nbsp; [**Benchmarks**](#measured-results-before-vs-after)
&nbsp;·&nbsp; [**OKF & Hybrid RAG**](#open-knowledge-format-okf--multilingual-rag)
&nbsp;·&nbsp; [**Run Locally**](#run-locally)
&nbsp;·&nbsp; [**ADRs**](docs/adr)

</div>

![VoiceOps studio showing microphone controls, a session waveform, and a live transcript](docs/voiceops-studio.png)

---

## Key Engineering Highlights

| Capability | What VoiceOps Does |
| --- | --- |
| **Real-Time DSP & Echo-Aware Gate** | Pure-NumPy [`AudioDenoiserGate`](backend/voiceops/audio_dsp.py) runs inline after WebRTC ingress (`~55 µs/frame`), stripping DC / sub-75 Hz mains hum (`-92.3%` RMS), attenuating stationary fan noise, and suppressing low-level speaker bleed (`78 → 0` false Silero VAD triggers during `bot_speaking`) while passing loud human barge-in. |
| **Smart-Turn Endpointing & Prefetch** | [`SmartTurnTimeout`](backend/voiceops/turn_policy.py) adapts pause windows (`1.15 s` EN / `1.35 s` HI on incomplete clauses vs. `0.55 s` EN / `0.70 s` HI on completed sentences) and speculatively warms model passages and service catalogs while STT finalizes. |
| **Single-Pass Constrained JSON & Outbox** | [`BookingLLM`](backend/voiceops/booking_agent.py) uses strict JSON Schema decoding (`_BILINGUAL_RESPONSE_SCHEMA`) for Hindi/Hinglish intent/slot extraction and exposes **zero write tools**. Confirmed visits execute via an idempotent PostgreSQL transactional outbox ([`RecoveryWorker`](backend/voiceops/recovery.py)) with monotonic UI revision guards. |
| **OKF Provenance + Multilingual-E5 RAG** | Operational manuals live in a Git-tracked [OKF Markdown bundle](knowledge/index.md) verified against physical PDF SHA-256 checksums. [`HybridManualLibrary`](backend/voiceops/manual_semantic.py) pairs PostgreSQL FTS (preserving exact single-hit English matches) with local quantized `Xenova/multilingual-e5-small` INT8 ONNX + Reciprocal Rank Fusion (`11/12` vs `8/12` lexical on Hindi/Hinglish). |
| **OpenTelemetry Traces & Static Showcase** | [`telemetry.py`](backend/voiceops/telemetry.py) exports W3C-compatible OTLP/JSON spans via `GET /api/history/{id}/trace` and `VOICEOPS_TRACE_DIR`. [`ReplayPanel`](apps/web/src/ReplayPanel.tsx) visualizes per-turn latency waterfalls, OTel JSON downloads, and bundled read-only showcase traces (`?demo=1`) without needing a live GPU backend. |
| **Cross-Call Cases, OCR & Handoff** | Multi-call `Support cases` track *offered* vs. *attempted* troubleshooting steps, feed a technician brief into booked visits, verify appliance label/fault photos via in-memory Windows OCR, and transfer immediately to **Operator inbox**. |

---

## One Case, Two Calls

> **First call** · *"My Aster D100 dishwasher shows E24."*  
> VoiceOps cites page 2 of the D100 manual and asks the caller to read the delay time beside the clock. The caller says **"I tried it"** and hangs up.
>
> **Next call** · *"Continue my dishwasher case. The code is still there."*  
> VoiceOps recalls the reported attempt and moves directly to the next reviewed step on the same page.

| Try Saying | What Happens |
| --- | --- |
| **"Actually, my model is Aster D200."** | Interrupts TTS mid-utterance (`~514 ms` to last old audio); swaps `E24` citations from D100 (*Delay start*) to D200 (*Rinse aid reminder*) with immutable per-reply PDF links. |
| **"Use that photo."** | Reads an uploaded JPEG/PNG label or fault display in memory via Windows OCR and pairs it with the active case after explicit voice confirmation. |
| **"Could you put me through to someone?"** | Halts the agent, invalidates any unconfirmed proposal, and opens a ticket in **Operator inbox** for live text takeover. |
| **"मेरे dishwasher की service fee कितनी है?"** | Switch **Call language** to **Hinglish** or **हिन्दी** to speak in Hindi/Hinglish. Whisper `small` + anti-hallucination segment filters + `Kokoro hf_alpha` handle mixed speech without phantom model guesses. |

> **Recorded Demo Evidence:** Watch the [90s booking & handoff flow](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1) or inspect the [portfolio audit JSON](evaluations/portfolio-evidence.json).

---

## Architecture

```mermaid
flowchart TD
    Mic["Browser Microphone (WebRTC 16 kHz)"] --> Transport["Pipecat SmallWebRTCTransport"]
    Transport --> DSP["AudioDenoiserGate (HPF + Echo-Bleed Gate · ~55 µs/frame)"]
    DSP --> VAD["Silero VAD + SmartTurnTimeout (Dynamic Pause + Prefetch)"]
    VAD --> STT["faster-whisper CPU int8 (small.en / small)"]
    STT --> State["ContextWindow + Dialogue (turn_id & response_id)"]
    State --> Router{"Consent / Case / OKF Branch / LLM"}
    Router -->|"Exact Consent or Handoff"| AppReply["Deterministic Application Gate"]
    Router -->|"Troubleshooting"| RAG["ManualSupport + OKF / Multilingual-E5 INT8 Hybrid RAG"]
    Router -->|"Service or Slot Action"| LLM["BookingLLM (Qwen3-4B · Constrained JSON + 5 Read/Draft Tools)"]
    LLM <--> Outbox["BookingWorkflow + Outbox Recovery"]
    RAG <--> PG[("PostgreSQL 18 (127.0.0.1:55432)")]
    Outbox <--> PG
    AppReply --> TTS["OwnedKokoro ONNX CPU (24 kHz · EN/HI)"]
    RAG --> TTS
    LLM --> TTS
    TTS --> Guard["OutputGuard + SpokenTextAligner"]
    Guard --> Output["WebRTC Audio + Monotonic Data Channel"]
    PG --> OTel["OTLP/JSON Trace API + Replay Waterfall / Static Showcase"]
```

### Local Stack Budget (16 GB RAM · RTX 4050 6 GB VRAM)

| Layer | Component | Execution | Notes |
| --- | --- | --- | --- |
| **Voice Transport** | Pipecat `1.17.0` (`SmallWebRTCTransport`) | `asyncio` on CPU | Single active call (`HTTP 409` if busy), 90 s idle / 600 s max duration ([ADR 0002](docs/adr/0002-single-whisper-vram-budget.md)) |
| **DSP & Endpointing** | [`AudioDenoiserGate`](backend/voiceops/audio_dsp.py) + [`SmartTurnTimeout`](backend/voiceops/turn_policy.py) | CPU | Causal 75 Hz HPF, speaker-bleed attenuation, clause-aware timeouts & cache prefetch |
| **Speech Recognition** | `faster-whisper` (`small.en` / `small`) | CPU/CUDA (`int8`) | Single cached model in memory (`gc.collect()` on EN ↔ HI switch); no hotword hallucination bias |
| **Reasoning & Tools** | `Qwen3-4B-Q4_K_M` via `llama.cpp` `b12921` | GPU (`-ngl 99`, Port `8081`) | 4,096 ctx, thinking disabled, constrained JSON & read/draft tools only ([ADR 0001](docs/adr/0001-zero-write-tool-outbox.md)) |
| **Retrieval** | PostgreSQL FTS + `multilingual-e5-small` INT8 | CPU ONNX (`118 MB`) | Single-hit FTS fast-path + RRF semantic fallback ([ADR 0003](docs/adr/0003-okf-provenance-and-hybrid-rag.md)) |
| **Speech Synthesis** | `Kokoro-82M v1.0` ONNX + [`HindiEnglishTokenizer`](backend/voiceops/pronunciation.py) | CPU (`af_heart` / `hf_alpha`) | Response-owned frames synced to playout drain (`SpokenTextAligner`) |
| **Observability** | [`telemetry.py`](backend/voiceops/telemetry.py) + [`ReplayPanel.tsx`](apps/web/src/ReplayPanel.tsx) | Port `8080` / Static | `GET /api/history/{id}/trace` OTLP/JSON export + waterfall bars + `?demo=1` static showcase |

---

## Open Knowledge Format (OKF) & Multilingual RAG

Operational manuals and policies live in a Git-tracked **OKF Markdown bundle** under [`knowledge/`](knowledge/index.md):

```text
knowledge/
├── index.md                              # Root OKF manifest linking policies & manuals
├── log.md                                # Dated OKF change & approval log
├── policies/
│   └── diagnostic-visit.md               # Service fee, coverage, and change policy (EN + HI)
└── appliances/
    ├── aster-d100/                       # Model metadata (rev 1.1), verified steps, ## Localized Steps (hi), branches
    └── aster-d200/                       # Model metadata (rev 1.0), verified steps, ## Localized Steps (hi), branches
```

On startup or via `scripts/manual_library.py sync-okf`, [`okf.py`](backend/voiceops/okf.py) validates frontmatter, internal links, and physical PDF SHA-256 excerpts before activating PostgreSQL records. When `models/manual-multilingual-e5/` is installed (`scripts/setup_manual_encoder.py`), [`HybridManualLibrary`](backend/voiceops/manual_semantic.py) preserves unambiguous 1-hit English FTS matches and activates quantized `multilingual-e5-small` RRF retrieval for English paraphrases and Hindi/Hinglish queries.

---

## Measured Results (Before vs. After)

All benchmarks ran locally on Windows 11 (16 GB RAM, NVIDIA RTX 4050 6 GB VRAM) using synthetic `Kokoro` WebRTC callers, isolated PostgreSQL schemas, and [GitHub Actions CI](.github/workflows/ci.yml) validation.

| Suite | Before (`dd1b356`) | After (`006ab41`) | Notes & Tradeoffs |
| --- | --- | --- | --- |
| **Backend & Frontend Unit Suites** | `127` Py + `11` TS passed | **`143` Py + `13` TS passed** | `0` skipped/failed; covers DSP, SmartTurn, OTLP, waterfall, single-pass JSON, audit bug fixes |
| **Held-Out EN Retrieval (40 queries)** | Lexical `39/40` · MiniLM `40/40` (`197.6 ms` P95) | MiniLM **`40/40`** (`106.5 ms` P95) · **E5 `40/40` (`164.9 ms` P95)** | Single-hit FTS fast-path cut MiniLM P95 by `46%`; `0` wrong-model/stale/unapproved |
| **Hindi/Hinglish Retrieval (12 queries)** | Lexical `8/12` (`2/6` paraphrase) | **E5 Hybrid `11/12` (`5/6` paraphrase, `200.4 ms` P95)** | `+37.5 pp` answerable Hindi recall (`7/8` vs `4/8`); missed `ml-bright-hi` at strict `0.82` gate (`87.5% < 90%`) |
| **Noisy-SNR & Echo Bleed (`evaluate_robustness.py`)** | `78` bleed VAD triggers · `0.2173` hum RMS · HI WER `0.413 / 0.367 / 0.458` (`20/10/5 dB`) | **`0` bleed triggers** · **`0.0168` hum RMS** · **HI WER `0.367 / 0.290 / 0.413`** | `-100%` self-echo triggers (`70` real barge-in triggers retained); `0.0` EN WER across all SNRs; `4/4` adversarial guards |
| **Live 20-Call Held-Out (`evaluate_heldout.py`)** | `20/20` passed (`0` unauth, `4/4` handoffs, `2,505 ms` median) | **`20/20` passed (`0` unauth, `4/4` handoffs, `2,477 ms` median)** | P95 `4,460 ms` (`4,292 ms` baseline); zero unconsented DB writes |
| **Live Multi-Turn Manual Calls (`evaluate_manual_calls.py`)** | `8/8` passed (`1,433–3,162 ms`) | **`8/8` passed (`1,424–2,915 ms`)** | Single-hit FTS preservation prevents disambiguation dilution on English manual lookups |
| **Live Conversation (`evaluate_conversation.py`)** | `passed`, `0.0` WER, `502 ms` barge-in, `1,806 ms` P50 | **`passed`, `0.0` WER, `514 ms` barge-in, `1,822 ms` P50** | Correction `2,059 ms`, reconnect `1,920 ms` (`1,838 ms` baseline) |
| **Live Hindi & Hinglish Calls (`evaluate_languages.py`)** | `3/3` (`2,587 / 2,722 / 4,292 ms`) | **`3/3` (`3,461 / 3,551 / 4,523 ms`)** | Tradeoff: constrained single-pass JSON schema adds `~0.2–0.9 s` over raw text translation (`55–59 tok/s` GPU) |

> [!NOTE]
> Speech evaluations use synthetic `Kokoro` audio and colored mains-hum/fan noise (`evaluate_robustness.py`). Physical laptop microphone and room-acoustic trials remain to be recorded using the [Microphone trial protocol](evaluations/microphone-trials.md).

---

## Run Locally

**Tested prerequisites:** Windows 11 x64, Python 3.13 (`py` launcher), Node.js 22–24 with npm, PostgreSQL 18 binaries, and an NVIDIA CUDA GPU. Setup stores pinned model weights and `llama.cpp` binaries under gitignored `models/` and `runtime/`. [Model sources](docs/model-sources.md) · [Database setup](docs/phase3.md)

```powershell
git clone https://github.com/ArpitThakur7/VoiceOps.git
cd VoiceOps
.\setup.ps1
# Optional: download quantized Xenova/multilingual-e5-small (118 MB) for cross-lingual Hindi RAG
.\.venv\Scripts\python.exe scripts\setup_manual_encoder.py
.\start.ps1
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080), wait for **System online**, select **English**, **हिन्दी · Hindi**, or **Hinglish**, and click **Start conversation** (**Ctrl+C** stops all local processes).

### Static Read-Only Showcase Mode (No GPU / Backend Required)

Build the frontend and open Replay with `?demo=1` (or host `apps/web/dist` on any static host) to inspect bundled anonymized conversations, OTLP latency waterfalls, and downloadable `.otel.json` traces:

```powershell
npm.cmd run build --prefix apps/web
npm.cmd run preview --prefix apps/web
# Open http://127.0.0.1:4173/?demo=1
```

---

<details>
<summary><strong>Verification suite, local ports & architecture documentation</strong></summary>

### Tests, OKF & Evaluations

```powershell
# Unit & isolated PostgreSQL integration tests + frontend build
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd test --prefix apps/web
npm.cmd run build --prefix apps/web

# Validate / sync the OKF knowledge bundle
.\.venv\Scripts\python.exe scripts\manual_library.py validate-okf
.\.venv\Scripts\python.exe scripts\manual_library.py sync-okf

# Offline retrieval & robustness benchmarks
.\.venv\Scripts\python.exe scripts\evaluate_manuals.py --hybrid --encoder multilingual-e5
.\.venv\Scripts\python.exe scripts\evaluate_manuals.py --multilingual
.\.venv\Scripts\python.exe scripts\evaluate_robustness.py

# End-to-end WebRTC evaluations (requires VoiceOps running & idle via .\start.ps1)
.\.venv\Scripts\python.exe scripts\smoke_voice.py
.\.venv\Scripts\python.exe scripts\evaluate_conversation.py --repeats 1
.\.venv\Scripts\python.exe scripts\evaluate_manual_calls.py
.\.venv\Scripts\python.exe scripts\evaluate_languages.py
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
```

### Local Services

| Service | Port | Startup Log |
| --- | --- | --- |
| Studio, Replay & OTLP Trace API (`FastAPI`) | `8080` | `runtime/logs/backend.log` |
| `llama.cpp` (`Qwen3-4B-Q4_K_M`) | `8081` | `runtime/logs/llama.log` |
| Isolated PostgreSQL 18 | `55432` | `runtime/postgres/server.log` |

### Documentation & Decisions

- **ADRs:** [0001 Zero-Write Tool Outbox](docs/adr/0001-zero-write-tool-outbox.md) · [0002 Single Whisper VRAM Budget](docs/adr/0002-single-whisper-vram-budget.md) · [0003 OKF Provenance & Hybrid RAG](docs/adr/0003-okf-provenance-and-hybrid-rag.md)
- **Architecture & Phases:** [Architecture](docs/architecture.md) · [Phase 2](docs/phase2-evaluation.md) · [Phase 3](docs/phase3.md) · [Phase 4](docs/phase4.md) · [Phase 5](docs/phase5.md)
- **Knowledge & Evals:** [OKF Manual Support](docs/manual-support.md) · [Model Sources](docs/model-sources.md) · [Held-Out Evals](evaluations/README.md) · [CI Workflow](.github/workflows/ci.yml) · [Progress Log](docs/progress.md)

</details>
