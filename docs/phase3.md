# Phase 3: local booking workflow

## Database setup

VoiceOps uses PostgreSQL 18 and Psycopg 3.3.9. On this computer PostgreSQL 18.4 is already
installed. On another Windows computer install the free database from the
[official PostgreSQL Windows page](https://www.postgresql.org/download/windows/).
The default binary directory is `C:\Program Files\PostgreSQL\18\bin`.
For another installation location set `VOICEOPS_PG_BIN` to that directory before setup/start.

`setup.ps1` initializes the cluster; `start.ps1` starts it with the speech servers and stops
it on exit if the launcher started it. No Docker service or paid cloud database is required.
The isolated cluster binds **127.0.0.1:55432**, uses SCRAM authentication, and lives entirely in
ignored `runtime/postgres/`. The system PostgreSQL service and its databases are not modified.
Keep `runtime/postgres/connection.json` private; it contains a generated local database password.
Do not delete that file while retaining its database cluster.

For database-only setup:

```powershell
.\.venv\Scripts\python.exe scripts\setup_database.py
```

## Demo fixtures and persistence

Six appliance diagnostic services cost **INR 499** for a 60-minute visit. Central and North
are fictional coverage areas. Visits are seeded at 10:00 and 14:00 Asia/Kolkata for the next
seven days. These are demo policies and fixtures, not real market prices or appointments.
No payment is taken and no technician is dispatched. The local customer is `local-demo`;
there is no multi-user authentication or collection of customer contact details in Phase 3.

Services, slots, versioned proposals, and confirmed bookings persist in PostgreSQL. A proposal
expires in five minutes. Availability does not reserve a slot. Confirmation rechecks coverage,
price, expiry, and start time transactionally. A unique slot constraint prevents double booking;
repeating a successful confirmation with the same proposal ID returns the same booking receipt.
Seed operations preserve existing bookings and never replenish occupied slots.

## Verification

`python -m pytest tests/test_bookings.py -q` uses fresh, uniquely named database schemas.
Tests never clear the application's tables. Ten PostgreSQL checks cover persistence,
duplicate requests, concurrent slot claims, unsupported services/coverage, stale revisions,
wrong session ownership, expired proposals, changed fees, and past slots.

Database queries have three-second connection, five-second statement, and two-second lock
timeouts. Distributed write recovery, rescheduling, real customers, and operator handoff are
later phases.

## Agent and confirmation boundary

The local Qwen model selects one of three validated tools per turn:

| Tool | What it can do |
| --- | --- |
| `lookup_service` | Read a supported appliance's fee, coverage and service policy |
| `check_availability` | Read up to four upcoming unbooked slots in a covered demo area |
| `prepare_booking` | Prepare one of the displayed slots for explicit review |

The model has **no confirmation tool**. A proposal is only written as a booking when the
application receives the standalone utterance **"confirm booking"** / **"yes confirm booking"**
(ignoring punctuation/case), or the matching on-screen confirmation. A bare "yes", negation,
conditional statement, or confirmation combined with changed details does not authorize a write.
The spoken command refers to the latest immediately preceding proposal shown on screen; users
can review the full date, time zone, area, duration, fee and policy before confirming.

Any other new spoken turn invalidates the proposal. Speech start immediately blocks the old
screen confirmation, even before Whisper has finished transcribing. Corrections clear slots for
the previous appliance. After an unrelated question, select a slot again to prepare a fresh proposal.
Proposals and operations are bound to the session capability; reconnecting starts fresh state.

Pydantic rejects unknown arguments and invalid selections. Slot IDs and the demo customer ID
come from application state, not from model-generated identifiers. A response ID check rejects
late tool results after interruption. Queries run off the audio event loop. An accepted confirmation
finishes its bounded transaction if its response is cancelled, and the receipt remains readable.

Explicit workflow commands require a tool call. This addresses an observed Qwen failure in which
it described a review without invoking `prepare_booking`. Unsupported model acknowledgments are
replaced with application guidance. Tool results and confirmation speech use deterministic text
rendered from database results. The keyword routing is a limited English demo aid, not a universal
intent or safety classifier; free conversation may still need clarification.

Phase 3 buffers Qwen's short decision (at most 220 tokens, 25-second deadline) before speech,
so speculative pre-tool text is not spoken. This changes Phase 2's text-streaming latency profile.
There is one tool decision per voice turn rather than an unbounded agent loop. Audio output and
interruptions still use the Phase 2 response ownership guards.

## Local HTTP endpoints

`GET /api/services` and `GET /api/bookings` read the local demo catalogue and ten most recent
receipts. Within a live voice session, `GET /api/sessions/{id}/booking` reconciles browser state,
`POST /api/sessions/{id}/tools` performs the three review operations, and
`POST /api/sessions/{id}/confirm` accepts the exact proposal ID and revision. A model cannot
reach confirmation through the tool endpoint. Stale requests return 409, ended/wrong sessions
404, invalid request shapes 422, and unavailable database operations 503.

The app remains a loopback-only, single-user demo, with origin and host checks. Session capability
IDs isolate active conversation actions; they are not a replacement for authenticated users in a
hosted product. Local demo history is intentionally visible to whoever can access this local app.
