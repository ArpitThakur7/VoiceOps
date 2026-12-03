# Phase 4: recoverable booking changes

## Durable operation boundary

A confirmation first commits an `operations` row and marks its proposal accepted. The operation
ID is the proposal UUID, so a retry cannot create a different request. Only accepted operations
are eligible for recovery. Unconfirmed proposals are never executed by a recovery worker.

Execution locks the operation, checks the booking revision and current terms, and commits the
booking mutation and immutable result in one PostgreSQL transaction. A crash before commit
leaves the operation pending and rolls back the business change. A lost acknowledgment after
commit is resolved by reading the same operation ID. Success and business rejection are terminal;
transient database errors remain pending with retry backoff. There are no external payments or
dispatch side effects, so these guarantees cover the local PostgreSQL mutation only.

The [PostgreSQL transaction model](https://www.postgresql.org/docs/18/transaction-iso.html) and
[unique-index constraints](https://www.postgresql.org/docs/18/sql-createindex.html) underpin this
boundary. This is one committed local effect per operation, not a claim of exactly-once network delivery.

## Cancellation and rescheduling

Bookings retain a stable ID, status and monotonic revision. Cancellation preserves history and
releases the slot using an active-only unique index. Rescheduling changes the existing booking's
slot and increments its revision. The old slot is released only when the replacement claim and
success receipt commit. A taken replacement, changed terms, stale revision or failed transaction
preserves the original booking. Competing changes to the same revision cannot both succeed.

Changes apply only to future visits. Rescheduling keeps the same appliance service and area;
changing the service requires a separate booking. There are no cancellation fees or payments
in this local demo. Each mutation will require its own reviewed proposal and explicit confirmation.

## Migration and data

Initialization applies a transactional version-4 migration once, guarded by an advisory lock.
Existing Phase 3 bookings remain active at revision 1. Their original success receipts are
backfilled into the operation ledger so an old retry still returns the original result after a
later reschedule. Existing model assets, audio and credentials are unaffected. Runtime data and
the generated local database password remain excluded from Git.

The operation ledger stores action type, consent source, acceptance time, attempts, terminal
result or error, and retry scheduling. It does not store conversation audio or raw utterances.
The app remains a loopback-only, single demo customer system; production authentication is not
introduced in this phase.
