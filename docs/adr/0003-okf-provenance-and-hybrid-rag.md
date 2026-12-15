# ADR 0003: OKF Provenance Gating and Multilingual ONNX Hybrid Retrieval

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

Service manual troubleshooting demands strict provenance (model, revision, physical PDF page citations) and zero hallucinated DIY instructions, while Indian appliance callers frequently paraphrase symptoms in Hindi or Hinglish rather than exact English manual terminology.

## Decision

- Treat **Open Knowledge Format (OKF)** YAML + SHA-256-verified PDF extraction drafts as the sole ingestion path (`scripts/manual_library.py`), activating immutable passage revisions only after explicit review approval (`active` vs `archived` revisions).
- Use PostgreSQL full-text search (FTS) + exact error-code short-circuiting as the deterministic lexical baseline.
- Layer an optional local quantized **`Xenova/multilingual-e5-small` INT8 ONNX** encoder (`HybridManualLibrary` via Reciprocal Rank Fusion, threshold `0.82` calibrated strictly on `manual-dev-v1.json`) that embeds active passages once per revision key and fuses semantic hits with lexical hits without ever bypassing model/revision scoping or `unsupported`/`clarify` gates.

## Consequences

- **Positive:** Cross-lingual Hindi/Hinglish retrieval improves from `8/12` (lexical) to `11/12` (`multilingual-e5`), and English paraphrase retrieval rises to `40/40` (`10/10` paraphrase) with `0` wrong-model, stale, or unapproved citations.
- **Tradeoff:** Warm P95 manual query latency with `multilingual-e5` on CPU (~190–228 ms) is ~100 ms slower than pure PostgreSQL lexical FTS (~79–185 ms).
