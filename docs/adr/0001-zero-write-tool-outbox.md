# ADR 0001: Zero-Write LLM Tool Surface and Outbox Booking Reconciliation

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

Voice agents handling transactional bookings face two classic failure modes when local 4B quantized models call tools:

1. **Unconsented side effects:** noisy transcripts or optimistic tool calls mutate customer bookings before explicit confirmation.
2. **Double-execution or state drift:** caller disconnects or retries during a database write leaves ambiguous confirmation status.

## Decision

- Expose **read/proposal-only** functions to `BookingLLM` (`lookup_service`, `check_availability`, `prepare_booking`, `list_bookings`, `select_booking`). The LLM cannot invoke any booking creation, cancellation, or reschedule write tool directly.
- Transitions require creating an explicit proposal row (`proposals` table, tied to conversation `turn_id` and expected revision) followed by explicit caller confirmation (verbal confirmation outside `bot_speaking` / pending speech windows, or explicit screen button click).
- Execute confirmed state mutations through an idempotent PostgreSQL transactional outbox (`booking_operations` + `RecoveryWorker`) indexed by `operation_id`, safe to reconcile across reconnects and restarts (`GET /api/operations/{id}`, `POST /api/operations/{id}/retry`).

## Consequences

- **Positive:** 0 unauthorized booking mutations in held-out adversarial evaluations (`evaluate_heldout.py`), full auditability (`bookings_audit`), and deterministic UI synchronization via monotonically versioned snapshots.
- **Tradeoff:** Confirmation requires an explicit second step after `prepare_booking`, adding one conversational turn compared to autonomous one-shot booking agents.
