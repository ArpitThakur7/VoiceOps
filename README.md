<div align="center">

# VoiceOps

**A local-first bilingual voice AI agent built for real-time interruption, deterministic state, 3D studio telemetry, and hybrid RAG.**  
Troubleshoot appliances from SHA-256-verified OKF manuals and an 11,203-chunk OKF-compiled LanceDB repair vault, resume open cases across calls in English, Hindi, or Hinglish, and confirm crash-safe technician visits by voice—on a single 6 GB VRAM laptop.

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)
![React 19](https://img.shields.io/badge/React-19_%2B_TypeScript-61DAFB?style=flat-square&logo=react&logoColor=111827)
![PostgreSQL 18](https://img.shields.io/badge/PostgreSQL-18-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![LanceDB + OKF RAG](https://img.shields.io/badge/RAG-3%2C133_OKF_Docs_%C2%B7_11%2C203_Chunks-2E8B57?style=flat-square)
![OpenTelemetry](https://img.shields.io/badge/Telemetry-OTLP%2FJSON_Traces-7C3AED?style=flat-square)
![Tests](https://img.shields.io/badge/Tests-151_Py_%2B_14_TS-16A34A?style=flat-square)

[**Watch 32s Manual Demo**](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-manual-support-v1)
&nbsp;·&nbsp; [**Watch 90s Booking & Handoff Demo**](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1)
&nbsp;·&nbsp; [**Architecture**](#architecture)
&nbsp;·&nbsp; [**3D Studio UI**](#interactive-3d-voice-studio)
&nbsp;·&nbsp; [**LanceDB RAG & OKF**](#lancedb-vector-rag--okf-provenance)
&nbsp;·&nbsp; [**Benchmarks**](#measured-results)
&nbsp;·&nbsp; [**Run Locally**](#run-locally)

</div>

![VoiceOps interactive 3D studio showing orbital pipeline nodes, live Hinglish console, and transcript](docs/voiceops-studio.png)

---

## Key Engineering Highlights

| Capability | What VoiceOps Does |
| --- | --- |
| **Interactive 3D Voice Studio** | Zero-dependency 3D spatial engine ([`VoiceVisual.tsx`](apps/web/src/VoiceVisual.tsx) + [`spatial3d.ts`](apps/web/src/spatial3d.ts)) renders an audio-reactive 144-vertex Fibonacci voice sphere, 3 inclined orbital planes, phase shockwaves, drag/zoom camera controls, clickable 6-stage pipeline nodes (`DSP`, `TURN`, `STT`, `RAG`, `LLM`, `TTS`), a 6-sided 3D inference drum ([`StudioGraphics.tsx`](apps/web/src/StudioGraphics.tsx)), and pointer-tracked card tilt—all honoring `[data-motion="off"]` and `prefers-reduced-motion: reduce`. |
| **11,203-Chunk OKF-Verified LanceDB RAG** | [`rag_okf.py`](backend/voiceops/rag_okf.py) + [`LanceRAGStore`](backend/voiceops/rag_store.py) compile all [`MyFixit-Dataset`](https://github.com/rub-ksv/MyFixit-Dataset) repair guides, `knowledge/`, and Hinglish FAQs into a validated **3,133-file OKF Markdown graph** (`runtime/rag/okf/`) before embedding `11,203` SHA-256-stamped chunks (`IVF_HNSW_SQ` + Tantivy BM25 + RRF, `13.46 ms` mean). Browse interactively in [`KnowledgePanel`](apps/web/src/KnowledgePanel.tsx) or receive clickable OKF citations directly in voice replies via [`BookingLLM._rag_answer`](backend/voiceops/booking_agent.py). |
| **OKF PDF Provenance + E5 Manuals** | Reviewed service manuals stay strictly governed inside a Git-tracked [OKF Markdown bundle](knowledge/index.md) validated against physical PDF SHA-256 checksums. [`HybridManualLibrary`](backend/voiceops/manual_semantic.py) preserves unambiguous single-hit English FTS matches and uses `multilingual-e5-small` RRF fallback (`11/12` vs. `8/12` lexical on Hindi/Hinglish). |
| **Real-Time DSP & Echo-Aware Gate** | Pure-NumPy [`AudioDenoiserGate`](backend/voiceops/audio_dsp.py) runs inline after WebRTC ingress (`~55 µs/frame`), stripping DC / sub-75 Hz mains hum (`-92.3%` RMS), dampening stationary fan noise, and suppressing speaker bleed (`78 → 0` false Silero VAD triggers during `bot_speaking`) while passing human barge-in. |
| **Smart-Turn Endpointing & Prefetch** | [`SmartTurnTimeout`](backend/voiceops/turn_policy.py) adapts pause windows (`1.15 s` EN / `1.35 s` HI on incomplete clauses vs. `0.55 s` EN / `0.70 s` HI on completed sentences) and speculatively warms passages and booking catalogs while STT finalizes. |
| **Single-Pass Constrained JSON & Outbox** | [`BookingLLM`](backend/voiceops/booking_agent.py) runs strict JSON Schema decoding (`_BILINGUAL_RESPONSE_SCHEMA`) for Hindi/Hinglish routing and exposes **zero write tools**. Confirmed visits run through an idempotent PostgreSQL transactional outbox ([`RecoveryWorker`](backend/voiceops/recovery.py)) with monotonic UI state versioning. |
| **OpenTelemetry Traces & Static Showcase** | [`telemetry.py`](backend/voiceops/telemetry.py) exports W3C-style OTLP/JSON traces via `GET /api/history/{id}/trace` and `VOICEOPS_TRACE_DIR`. [`ReplayPanel`](apps/web/src/ReplayPanel.tsx) plots turn latency waterfalls, OTel JSON downloads, and bundled read-only showcase runs (`?demo=1`) without needing a live GPU backend. |
| **Cross-Call Cases, OCR & Handoff** | Multi-call `Support cases` track *offered* vs. *attempted* manual steps, attach technician briefs to booked visits, OCR uploaded appliance labels in memory, and escalate cleanly to **Operator inbox**. |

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
| **"My Kenmore washing machine door lock won't spin."** | Routes open-world multi-appliance repair queries past generic chat to the **11,207-chunk LanceDB hybrid index**, returning a concise spoken summary grounded strictly in retrieved repair steps. |
| **"Use that photo."** | Reads an uploaded JPEG/PNG label or fault display in memory via Windows OCR and pairs it with the active case after explicit voice confirmation. |
| **"Could you put me through to someone?"** | Halts the agent, invalidates any unconfirmed proposal, and opens a ticket in **Operator inbox** for live text takeover. |
| **"वाशिंग मशीन स्पिन नहीं कर रही" / "मेरे dishwasher की service fee कितनी है?"** | Switch **Call language** to **Hinglish** or **हिन्दी** for mixed Hindi/English STT (`faster-whisper small` with anti-hallucination filters) + `Kokoro hf_alpha` TTS + cross-lingual E5 retrieval. |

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
    State --> Router{"Consent / Case / OKF / Open RAG / LLM"}
    Router -->|"Exact Consent or Handoff"| AppReply["Deterministic Application Gate"]
    Router -->|"Reviewed Demo Models"| OKFRAG["ManualSupport + OKF / E5 Hybrid ManualLibrary"]
    Router -->|"Open Multi-Appliance Repair"| OpenRAG["LanceRAGStore (11,207 chunks · IVF_HNSW_SQ + Tantivy BM25)"]
    Router -->|"Service or Slot Action"| LLM["BookingLLM (Qwen3-4B · Constrained JSON + 5 Read/Draft Tools)"]
    LLM <--> Outbox["BookingWorkflow + Outbox Recovery"]
    OKFRAG <--> PG[("PostgreSQL 18 (127.0.0.1:55432)")]
    OpenRAG <--> Lance[("runtime/rag/lancedb (57.18 MB)")]
    Outbox <--> PG
    AppReply --> TTS["OwnedKokoro ONNX CPU (24 kHz · EN/HI)"]
    OKFRAG --> TTS
    OpenRAG --> TTS
    LLM --> TTS
    TTS --> Guard["OutputGuard + SpokenTextAligner"]
    Guard --> Output["WebRTC Audio + 3D Studio UI & Synced Transcript"]
    PG --> OTel["OTLP/JSON Trace API + Replay Waterfall / Static Showcase"]
```

### Interactive 3D Voice Studio

Built directly in TypeScript and Canvas 2D projection ([`spatial3d.ts`](apps/web/src/spatial3d.ts), [`VoiceVisual.tsx`](apps/web/src/VoiceVisual.tsx), [`StudioMotion.tsx`](apps/web/src/StudioMotion.tsx), [`StudioGraphics.tsx`](apps/web/src/StudioGraphics.tsx)) with zero external WebGL bundle bloat (`~319 kB` compiled JS):

- **`3D Core` Spatial Orb + `Orbit` / `Ribbon` / `Aurora`:** 144 Fibonacci geodesic vertices react live to `low`/`mid`/`high` Web Audio bands alongside 3 tilted orbital rings and barge-in shockwaves. Drag anywhere to orbit, adjust zoom (`-` / `Reset` / `+`), or double-click to reset.
- **Interactive Stage Nodes & 6-Sided 3D Pipeline Drum:** Click any orbiting jewel (`DSP`, `TURN`, `STT`, `RAG`, `LLM`, `TTS`) inside the viewport—or flip through all 6 stages on the hexagonal 3D `Inference pipeline` drum below—to inspect live active runtime stats (`LanceDB + E5 (11,203)`, Whisper, Qwen3, Kokoro).
- **Accessible & Motion-Safe:** Pointer perspective tilt (`.tilt-surface`), specular highlights, liquid heading lens, and 3D transforms automatically disable under **Pause animation** (`data-motion="off"`), `@media(prefers-reduced-motion: reduce)`, and coarse touch pointers.

### Local Stack Budget (16 GB RAM · RTX 4050 6 GB VRAM)

| Layer | Component | Execution | Notes |
| --- | --- | --- | --- |
| **Voice Transport** | Pipecat `1.17.0` (`SmallWebRTCTransport`) | `asyncio` on CPU | Single active call (`HTTP 409` if busy), 90 s idle / 600 s max duration ([ADR 0002](docs/adr/0002-single-whisper-vram-budget.md)) |
| **DSP & Endpointing** | [`AudioDenoiserGate`](backend/voiceops/audio_dsp.py) + [`SmartTurnTimeout`](backend/voiceops/turn_policy.py) | CPU | Causal 75 Hz HPF, speaker-bleed attenuation, clause-aware timeouts & cache prefetch |
| **Speech Recognition** | `faster-whisper` (`small.en` / `small`) | CPU/CUDA (`int8`) | Single cached model in memory (`gc.collect()` on EN ↔ HI switch); no hotword hallucination bias |
| **Reasoning & Tools** | `Qwen3-4B-Q4_K_M` via `llama.cpp` `b12921` | GPU (`-ngl 99`, Port `8081`) | 4,096 ctx, thinking disabled, constrained JSON & read/draft tools only ([ADR 0001](docs/adr/0001-zero-write-tool-outbox.md)) |
| **Vector RAG DB (Large)** | [`rag_okf.py`](backend/voiceops/rag_okf.py) + [`LanceRAGStore`](backend/voiceops/rag_store.py) (`lancedb 0.42.1`) | Disk + CPU ONNX | `3,133` OKF files → `11,203` SHA-256-verified chunks, `IVF_HNSW_SQ(cosine)` + Tantivy BM25 + RRF (`13.46 ms` mean) |
| **OKF Manual Retrieval** | PostgreSQL FTS + `multilingual-e5-small` INT8 | CPU ONNX (`118 MB`) | Single-hit FTS fast-path + RRF semantic fallback ([ADR 0003](docs/adr/0003-okf-provenance-and-hybrid-rag.md)) |
| **Speech Synthesis** | `Kokoro-82M v1.0` ONNX + [`HindiEnglishTokenizer`](backend/voiceops/pronunciation.py) | CPU (`af_heart` / `hf_alpha`) | Response-owned frames synced to playout drain (`SpokenTextAligner`) |
| **Frontend & Traces** | React 19 Studio + [`telemetry.py`](backend/voiceops/telemetry.py) | Port `8080` / Static | 3D Core & RAG Explorer UI, `/api/rag/*`, `/api/history/{id}/trace`, waterfall bars, `?demo=1` static showcase |

---

## LanceDB Vector RAG & OKF Provenance

VoiceOps separates **strictly audited service manuals** from **open-world repair knowledge** so neither accuracy nor scale compromises safety:

1. **Verified OKF Provenance Bundle (`knowledge/`, Git-tracked):**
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
   On startup or `scripts/manual_library.py sync-okf`, [`okf.py`](backend/voiceops/okf.py) validates frontmatter, internal links, and physical PDF SHA-256 excerpts before activating PostgreSQL records.

2. **Unified OKF RAG Vault & Embedded LanceDB (`runtime/rag/okf` + `runtime/rag/lancedb`, gitignored & reproducible):**
   `scripts/setup_rag_database.py --benchmark` compiles open [`rub-ksv/MyFixit-Dataset`](https://github.com/rub-ksv/MyFixit-Dataset) repair guides (`Appliance`, `Household`, `Electronics`), mirrored `knowledge/` docs, and bilingual Hinglish troubleshooting FAQs into a validated **3,133-file OKF Markdown graph** across 12 category hubs (`okf.load_bundle`), then chunks those verified documents into **11,203 LanceDB vector + BM25 rows** carrying `okf_path` and `okf_sha256`. Browse via **Vector RAG DB** (`Inspect OKF doc`) or **OKF Vault Explorer** in `#knowledge` and `/api/rag/okf/{path}`, with voice replies attaching SHA-256-verified OKF source cards without altering `Aster D100`/`D200` procedures.

---

## Measured Results

All benchmarks ran locally on Windows 11 (16 GB RAM, NVIDIA RTX 4050 6 GB VRAM) using synthetic `Kokoro` WebRTC callers, isolated PostgreSQL schemas, and [GitHub Actions CI](.github/workflows/ci.yml) validation.

| Suite | Baseline (`dd1b356`) | Latest | Notes & Tradeoffs |
| --- | --- | --- | --- |
| **Backend & Frontend Unit Suites** | `127` Py + `11` TS passed | **`151` Py + `14` TS passed** | `0` skipped/failed; covers OKF compiler & SHA-256 vault, Cloud BM25/Render mode, 3D math/picking, LanceDB RAG routes/citations, DSP, SmartTurn, OTLP |
| **11,203-Chunk OKF-Verified RAG (`setup_rag_database.py`)** | `—` (`20` OKF docs only) | **Hybrid `8/8` (`13.46 ms` mean / `19.14 ms` P95)** | `3,133` validated OKF docs across `12` category hubs; FTS `8/8` (`14.0 ms` / `64.36 ms`); Vector `8/8` (`13.28 ms` / `31.12 ms`) |
| **Held-Out EN OKF Retrieval (40 queries)** | Lexical `39/40` · MiniLM `40/40` (`197.6 ms` P95) | MiniLM **`40/40`** (`106.5 ms` P95) · **E5 `40/40` (`164.9 ms` P95)** | Single-hit FTS fast-path cut MiniLM P95 by `46%`; `0` wrong-model/stale/unapproved |
| **Hindi/Hinglish OKF Retrieval (12 queries)** | Lexical `8/12` (`2/6` paraphrase) | **E5 Hybrid `11/12` (`5/6` paraphrase, `200.4 ms` P95)** | `+37.5 pp` answerable Hindi recall (`7/8` vs. `4/8`); missed `ml-bright-hi` at strict `0.82` gate (`87.5% < 90%`) |
| **Noisy-SNR & Echo Bleed (`evaluate_robustness.py`)** | `78` bleed VAD triggers · `0.2173` hum RMS · HI WER `0.413 / 0.367 / 0.458` | **`0` bleed triggers** · **`0.0168` hum RMS** · **HI WER `0.367 / 0.290 / 0.413`** | `-100%` self-echo triggers (`70` real barge-in triggers retained); `0.0` EN WER across all SNRs; `4/4` adversarial guards |
| **Live 20-Call Held-Out (`evaluate_heldout.py`)** | `20/20` passed (`0` unauth, `4/4` handoffs, `2,505 ms` median) | **`20/20` passed (`0` unauth, `4/4` handoffs, `2,477 ms` median)** | P95 `4,460 ms` (`4,292 ms` baseline); zero unconsented DB writes |
| **Live Multi-Turn Manual Calls (`evaluate_manual_calls.py`)** | `8/8` passed (`1,433–3,162 ms`) | **`8/8` passed (`1,424–2,915 ms`)** | Single-hit FTS preservation prevents disambiguation dilution on English manual lookups |
| **Live Conversation (`evaluate_conversation.py`)** | `passed`, `0.0` WER, `502 ms` barge-in, `1,806 ms` P50 | **`passed`, `0.0` WER, `514 ms` barge-in, `1,822 ms` P50** | Correction `2,059 ms`, reconnect `1,920 ms` (`1,838 ms` baseline) |
| **Live Hindi & Hinglish Calls (`evaluate_languages.py`)** | `3/3` (`2,587 / 2,722 / 4,292 ms`) | **`3/3` (`3,461 / 3,551 / 4,523 ms`)** | Constrained single-pass JSON schema adds `~0.2–0.9 s` over raw text translation (`55–59 tok/s` GPU) |

> [!NOTE]
> Speech evaluations use synthetic `Kokoro` audio and colored mains-hum/fan noise (`evaluate_robustness.py`). Physical laptop microphone and room-acoustic trials remain to be recorded using the [Microphone trial protocol](evaluations/microphone-trials.md).

---

## Run Locally

**Tested prerequisites:** Windows 11 x64, Python 3.13 (`py` launcher), Node.js 22–24 with npm, PostgreSQL 18 binaries, and an NVIDIA CUDA GPU. Model weights, LanceDB vector storage, and `llama.cpp` binaries stay inside gitignored `models/` and `runtime/`. [Model sources](docs/model-sources.md) · [Database setup](docs/phase3.md)

```powershell
git clone https://github.com/ArpitThakur7/VoiceOps.git
cd VoiceOps
.\setup.ps1

# Download quantized Xenova/multilingual-e5-small (118 MB) for cross-lingual Hindi RAG
.\.venv\Scripts\python.exe scripts\setup_manual_encoder.py

# Optional: install LanceDB and build the 11,207-chunk local hybrid RAG database
.\.venv\Scripts\python.exe -m pip install -e ".[dev,rag]"
.\.venv\Scripts\python.exe scripts\setup_rag_database.py --benchmark

.\start.ps1
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080), wait for **System online**, explore the **3D Core** visualizer or **Knowledge & Vector RAG database**, select **Auto · English + Hindi / Hinglish**, and click **Start conversation** (**Ctrl+C** stops all local processes).

### Deploy Free on Render (Cloud Preview)

Deploy the FastAPI + React 3D Studio backend as a **Render Free Web Service** using the included [`render.yaml`](render.yaml) Blueprint and [`Dockerfile`](Dockerfile) (`VOICEOPS_CLOUD_DEMO=1`):

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/ArpitThakur7/VoiceOps)

Or in the [Render Dashboard](https://dashboard.render.com/): **New + → Blueprint** (or **Web Service**) → connect `ArpitThakur7/VoiceOps`. Render builds the React bundle and lightweight [`requirements-render.txt`](requirements-render.txt) image, compiles the offline SHA-256 OKF + BM25 index (`scripts/setup_rag_database.py --cloud-only`), and serves the interactive **3D Core Studio**, **OKF Vault Explorer**, **Cloud BM25 search**, **manual PDF provenance**, and **OTLP Replay** well within Render Free's `512 MB` RAM limit without needing a 30-day expiring Postgres instance (or optionally attach `DATABASE_URL`). Live microphone WebRTC inference (`Qwen3-4B`, `Whisper`, `Kokoro`, `11,203`-chunk LanceDB) runs strictly locally on GPU/CPU hardware.

### Static Read-Only Showcase Mode (No GPU / Backend Required)

Build the frontend and open Replay with `?demo=1` (or host `apps/web/dist` on any static host) to inspect bundled anonymized conversations, OTLP latency waterfalls, and downloadable `.otel.json` traces:

```powershell
npm.cmd run build --prefix apps/web
npm.cmd run preview --prefix apps/web
# Open http://127.0.0.1:4173/?demo=1
```

---

<details>
<summary><strong>Verification suite, local endpoints & architecture documentation</strong></summary>

### Tests, RAG Benchmarks & Evaluations

```powershell
# Unit & isolated PostgreSQL integration tests + frontend tests/build
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd test --prefix apps/web
npm.cmd run build --prefix apps/web

# Validate / sync OKF knowledge bundle & rebuild/benchmark LanceDB RAG index
.\.venv\Scripts\python.exe scripts\manual_library.py validate-okf
.\.venv\Scripts\python.exe scripts\manual_library.py sync-okf
.\.venv\Scripts\python.exe scripts\setup_rag_database.py --benchmark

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

### Local Services & Key API Endpoints

| Service / API | Endpoint / Port | Notes / Log |
| --- | --- | --- |
| Studio UI, Replay, OKF & RAG API (`FastAPI`) | Port `8080` | `runtime/logs/backend.log` |
| Vector RAG Telemetry & Hybrid Search | `GET /api/rag/stats`, `GET /api/rag/search?q=...&mode=hybrid` | Reads `runtime/rag/lancedb` off event loop |
| OTLP Trace & Showcase Export | `GET /api/history/{id}/trace` | W3C OTLP/JSON span tree |
| `llama.cpp` (`Qwen3-4B-Q4_K_M`) | Port `8081` | `runtime/logs/llama.log` |
| Isolated PostgreSQL 18 | Port `55432` | `runtime/postgres/server.log` |

### Documentation & Decisions

- **ADRs:** [0001 Zero-Write Tool Outbox](docs/adr/0001-zero-write-tool-outbox.md) · [0002 Single Whisper VRAM Budget](docs/adr/0002-single-whisper-vram-budget.md) · [0003 OKF Provenance & Hybrid RAG](docs/adr/0003-okf-provenance-and-hybrid-rag.md)
- **Architecture & Phases:** [Architecture](docs/architecture.md) · [Phase 2](docs/phase2-evaluation.md) · [Phase 3](docs/phase3.md) · [Phase 4](docs/phase4.md) · [Phase 5](docs/phase5.md)
- **Knowledge & Evals:** [OKF Manual Support](docs/manual-support.md) · [Model Sources](docs/model-sources.md) · [Held-Out Evals](evaluations/README.md) · [CI Workflow](.github/workflows/ci.yml) · [Progress Log](docs/progress.md)

</details>
