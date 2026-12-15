# ADR 0002: Single-Session Concurrency and Single Cached Whisper Engine on 6 GB VRAM

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

The target local deployment host provides **16 GB system RAM** and an **NVIDIA RTX 4050 with 6 GB VRAM**. Running `Qwen3-4B Q4_K_M` (`~3.3 GB` VRAM via `llama-server --parallel 1`), `faster-whisper`, `Kokoro-82M` ONNX, and a multilingual ONNX retriever simultaneously must avoid out-of-memory thrashing and unbounded queuing latency.

## Decision

- Enforce **single active session admission** (`SessionManager` returns `HTTP 409` when occupied) aligned with `llama-server --parallel 1`.
- Cache **at most one loaded `WhisperModel` instance** (`_WHISPER_CACHE` size = 1) in `backend/voiceops/pipeline.py`, evicting and collecting the prior engine (`gc.collect()` + CUDA cache flush) before swapping between `small.en` (English mode) and `small` (Hindi/Hinglish bilingual mode).
- Run `AudioDenoiserGate` (pure NumPy causal HPF + adaptive spectral floor + speaker-bleed attenuation), Silero VAD, Kokoro TTS, and `Xenova/multilingual-e5-small` INT8 (`118 MB`) in-process on CPU with bounded worker threads while reserving GPU VRAM primarily for Qwen3-4B and optional Whisper CUDA.

## Consequences

- **Positive:** Predictable peak VRAM (< 5.2 GB), zero silent OOM crashes when switching EN <-> HI/Hinglish sessions, and sub-millisecond DSP denoising with zero added native binary dependencies.
- **Tradeoff:** Concurrent multi-user calls require horizontal scaling behind a worker pool; single-instance switching EN -> HI incurs a one-time cold Whisper reload on the first bilingual call.
