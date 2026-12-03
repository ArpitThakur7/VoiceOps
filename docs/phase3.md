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
later phases. The API and speech integration are described here when that section is complete.
