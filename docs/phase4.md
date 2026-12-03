# Phase 4 — recoverable booking changes

## Durable operation boundary

A confirmation first commits an `operations` row and marks its proposal accepted. The operation
ID is the proposal UUID, so a retry cannot create a different request. Only accepted operations
are eligible for recovery. Unconfirmed proposals are never executed by a recovery worker.

Execution locks the operation, checks the booking revision and current terms, and commits the
booking mutation and immutable result in one PostgreSQL transaction. A crash before commit
leaves the operation pending and rolls back the business change. A lost acknowledgment after
commit is resolved by reading the same operation ID. Success and business rejection are terminal.
Transient database errors leave the request pending for the next recovery attempt. Recovery
covers the local PostgreSQL booking change and its stored receipt.

Concurrent executors lock the same operation row and reuse its recorded outcome. Slot uniqueness
is also enforced by the database. [PostgreSQL transaction isolation](https://www.postgresql.org/docs/18/transaction-iso.html)
and [index constraints](https://www.postgresql.org/docs/18/sql-createindex.html).

## Cancellation and rescheduling

Bookings retain a stable ID, status and monotonic revision. Cancellation preserves history and
releases the slot using an active-only unique index. Rescheduling changes the existing booking's
slot and increments its revision. The old slot is released only when the replacement claim and
success receipt commit. A taken replacement, changed terms, stale revision or failed transaction
preserves the original booking. Competing changes to the same revision cannot both succeed.

Changes apply to future visits. Rescheduling keeps the same appliance service and area.
Changing the service requires a separate booking. The demo cancellation fee is zero.
Each mutation requires its own reviewed proposal and explicit confirmation.

During an active conversation, say **“List my bookings”** to obtain numbered visits or open
**Saved demo bookings**. Check the service, area and time before selecting a visit. Examples
below assume the intended visit is number one.

| Change | Voice | Screen |
| --- | --- | --- |
| Move a visit | “Reschedule booking one”, “Prepare the first slot”, then “Confirm reschedule”. | Select **Reschedule**, choose a new slot, review the old and new times, and press **Confirm reschedule**. |
| Cancel a visit | “Cancel booking one”, then “Confirm cancellation”. | Select **Review cancellation**, check the visit, and press **Confirm cancellation**. |

The standalone confirmation phrase must match the action under review. A new proposal expires
after five minutes. Once consent has been accepted, ending a session or passing the proposal's
original expiry does not discard the request. Execution still checks the current appointment
revision, start time and, for a reschedule, replacement availability and terms.

## Read the outcome

After a timeout, refresh **Confirmation status** with **Check status**. The booking reference
identifies the visit throughout its lifetime. The operation ID identifies one confirmation,
so a booking, its reschedule and its cancellation each have their own operation ID.

| State | Meaning | What to do |
| --- | --- | --- |
| Pending | The database durably accepted consent and execution is unfinished. | Wait for automatic recovery, or click **Recover now** to retry that same ID. |
| Succeeded | The booking mutation and its operation receipt committed together. | Check **Saved demo bookings** for the latest appointment state. |
| Failed | A business check rejected the change, such as an occupied replacement slot or a stale booking revision. | Read the reason, refresh the booking, and prepare a new proposal if appropriate. |
| Unknown | The client could not read an authoritative outcome. | Restore the local database connection and check status again. |
| No acceptance record found | The database has no accepted operation for that ID at lookup time. | Check again if the request is in flight. If it remains absent, review and confirm the intended change. |

On startup and every five seconds thereafter, the recovery worker checks accepted requests
that are due. Transient failures use increasing delays capped at 60 seconds. While one operation
is pending, the database prevents another confirmation for this demo customer. A status lookup
can be performed after a reconnect without opening a voice session.

## HTTP operations

| Request | Behavior |
| --- | --- |
| `POST /api/sessions/{id}/changes` | Takes `booking_id`, `booking_revision` and `intent` (`cancel` or `reschedule`). Returns a review or replacement choices for the current session. |
| `POST /api/sessions/{id}/confirm` | Accepts the reviewed proposal ID and revision. HTTP 200 includes the success receipt. HTTP 202 means consent was durably accepted and the result is pending. If the database is unavailable and acceptance cannot be established, HTTP 503 tells the client to check the operation ID before confirming again. |
| `GET /api/operations` | Returns the 20 most recently accepted operations for the local demo customer. |
| `GET /api/operations/{operation_id}` | Reads one operation and its result. HTTP 404 means no matching acceptance record was visible. |
| `POST /api/operations/{operation_id}/retry` | Resumes an accepted operation or returns its recorded terminal result. An unknown ID returns HTTP 404. |

## Migration and data

Initialization applies a transactional version-4 migration once, guarded by an advisory lock.
Existing Phase 3 bookings remain active at revision 1. Their original success receipts are
backfilled into the operation ledger so an old retry still returns the original result after a
later reschedule. Existing model assets, audio and credentials are unaffected. Runtime data and
the generated local database password remain excluded from Git.

The ledger stores action type, consent source, acceptance time, attempts, terminal result or
error, and retry scheduling. Screen confirmations save the operation ID locally before sending
the request so the browser can recover it after a reload. PostgreSQL stores the receipts.
The app still runs on loopback with one demo customer identity.

## Verification

Run the process-crash evaluation from the project root. It operates in a disposable PostgreSQL
schema and starts the local database if necessary.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_recovery.py
```

The recorded run on 3 December 2026 passed five scenarios. An accepted request survived a
process exit before execution. A forced exit after each of the three booking mutations rolled
the transaction back, and a fresh process applied the change once. A forced exit after commit
returned the original receipt on retry. The machine-readable report is stored in
`runtime/recovery-evaluation/report.json`.

With the app running and no conversation active, exercise the real local speech path with
the following command. A successful run leaves one cancelled dryer visit in demo history.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_changes.py
```

On 3 December 2026, all nine turns passed using synthetic speech over local WebRTC with
Whisper, Qwen, PostgreSQL and Kokoro. The agent booked a dryer visit, refreshed availability
while rescheduling it, and cancelled the replacement after explicit confirmation. The booking
kept its ID through revision 3. Each of the three confirmations had a distinct operation ID
and returned its original result on retry. See `runtime/change-evaluation/report.json`.
Physical microphone input and speaker playback remain manual checks.
