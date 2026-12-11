"""Validated demo booking operations. SQL parameters and transactions own all writes."""
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo
import psycopg
from psycopg.types.json import Jsonb

from voiceops.database import connect
from voiceops.migrations import phase_four, phase_five, operator_handoffs
from voiceops.manuals import initialize_manuals, upgrade_demo_display_manual
from voiceops.cases import initialize_cases, record_case
from voiceops.okf import OKF_ROOT, initialize_okf, sync_okf_bundle

DEMO_CUSTOMER = "local-demo"
LOCAL_ZONE = ZoneInfo("Asia/Kolkata")
APPLIANCES = ("washing machine", "dishwasher", "refrigerator", "microwave", "oven", "dryer")
POLICY = ("Demo diagnostic visit only. The visit fee excludes parts and repairs. "
          "No payment is collected. A real technician will not be dispatched. "
          "You may cancel or reschedule a future demo visit after reviewing and confirming the change.")


class BookingError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def public(row):
    return {key: value.isoformat() if isinstance(value, datetime) else str(value) if hasattr(value, "hex") else value
            for key, value in row.items()}


DETAILS = """s.id AS slot_id, s.starts_at, v.id AS service_id, v.name AS service,
             v.appliance, v.fee_paise, v.currency, v.duration_minutes, v.policy"""


class BookingStore:
    def __init__(self, connection_factory=connect):
        self.connect = connection_factory

    def initialize(self):
        with self.connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS services (
                    id text PRIMARY KEY, name text NOT NULL, appliance text UNIQUE NOT NULL,
                    fee_paise integer NOT NULL CHECK (fee_paise >= 0), currency text NOT NULL,
                    duration_minutes integer NOT NULL CHECK (duration_minutes > 0),
                    coverage text[] NOT NULL, policy text NOT NULL);
                CREATE TABLE IF NOT EXISTS slots (
                    id uuid PRIMARY KEY, service_id text NOT NULL REFERENCES services(id),
                    starts_at timestamptz NOT NULL, UNIQUE(service_id, starts_at));
                CREATE TABLE IF NOT EXISTS proposals (
                    id uuid PRIMARY KEY, session_id text NOT NULL, revision integer NOT NULL,
                    slot_id uuid NOT NULL REFERENCES slots(id), area text NOT NULL,
                    fee_paise integer NOT NULL, expires_at timestamptz NOT NULL,
                    state text NOT NULL CHECK (state IN ('pending', 'invalid', 'confirmed')));
                CREATE TABLE IF NOT EXISTS bookings (
                    id uuid PRIMARY KEY, proposal_id uuid UNIQUE NOT NULL REFERENCES proposals(id),
                    slot_id uuid UNIQUE NOT NULL REFERENCES slots(id), customer_id text NOT NULL,
                    confirmed_at timestamptz NOT NULL DEFAULT now());
                CREATE INDEX IF NOT EXISTS proposals_session ON proposals(session_id);
            """)
            migrated = phase_four(conn)
            if migrated:
                # Preserve original success receipts for Phase 3 retries even after a
                # later reschedule changes the booking's current proposal reference.
                for row in conn.execute("SELECT id, proposal_id FROM bookings").fetchall():
                    receipt = self._booking(conn, row["id"])
                    conn.execute("""INSERT INTO operations
                        (id,proposal_id,customer_id,session_id,proposal_revision,kind,consent_source,status,result,completed_at)
                        SELECT id,id,%s,session_id,revision,'book','legacy','succeeded',%s,now()
                        FROM proposals WHERE id=%s""", (DEMO_CUSTOMER, Jsonb(receipt), row["proposal_id"]))
                conn.execute("INSERT INTO schema_migrations(version) VALUES (4)")
                conn.execute("UPDATE services SET policy=%s WHERE policy LIKE %s",
                             (POLICY, "%Cancellation and rescheduling are not available in this phase.%"))
            phase_five(conn)
            operator_handoffs(conn)
            initialize_manuals(conn)
            initialize_cases(conn)
            upgrade_demo_display_manual(conn)
            initialize_okf(conn)
            if OKF_ROOT.is_dir():
                sync_okf_bundle(conn)
            for appliance in APPLIANCES:
                conn.execute("""INSERT INTO services VALUES (%s,%s,%s,49900,'INR',60,%s,%s)
                                ON CONFLICT (id) DO NOTHING""",
                             (appliance.replace(" ", "-"), appliance.capitalize() + " diagnosis", appliance,
                              ["central", "north"], POLICY))
            # Stable natural keys keep restarts from replenishing booked slots.
            today = datetime.now(LOCAL_ZONE).date()
            for day in range(1, 8):
                for hour in (10, 14):
                    starts = datetime.combine(today + timedelta(days=day), datetime.min.time(), LOCAL_ZONE).replace(hour=hour)
                    for appliance in APPLIANCES:
                        conn.execute("INSERT INTO slots VALUES (%s,%s,%s) ON CONFLICT (service_id, starts_at) DO NOTHING",
                                     (uuid4(), appliance.replace(" ", "-"), starts))

    def services(self):
        with self.connect() as conn:
            return [public(row) for row in conn.execute("SELECT * FROM services ORDER BY appliance").fetchall()]

    def lookup(self, appliance, area):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM services WHERE appliance=%s", (appliance,)).fetchone()
        if not row:
            raise BookingError("unsupported_service", "That appliance is not in the demo service catalogue.")
        if area not in row["coverage"]:
            raise BookingError("outside_coverage", "Demo visits cover Central and North only. No slot was offered.")
        return public(row)

    def available(self, appliance, area):
        self.lookup(appliance, area)
        with self.connect() as conn:
            rows = conn.execute(f"""SELECT {DETAILS} FROM slots s JOIN services v ON v.id=s.service_id
                WHERE v.appliance=%s AND s.starts_at > now()
                  AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.slot_id=s.id AND b.status='active')
                ORDER BY s.starts_at LIMIT 4""", (appliance,)).fetchall()
        return [public(row) for row in rows]

    def invalidate(self, session_id):
        with self.connect() as conn:
            conn.execute("UPDATE proposals SET state='invalid' WHERE session_id=%s AND state='pending'", (session_id,))

    def propose(self, session_id, revision, slot_id, area, case=None):
        with self.connect() as conn:
            row = conn.execute(f"""SELECT {DETAILS}, v.coverage FROM slots s JOIN services v ON v.id=s.service_id
                WHERE s.id=%s AND s.starts_at > now()
                  AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.slot_id=s.id AND b.status='active')""", (slot_id,)).fetchone()
            if not row:
                raise BookingError("slot_unavailable", "That slot is no longer available. Check availability again.")
            if area not in row.pop("coverage"):
                raise BookingError("outside_coverage", "That area is outside demo coverage.")
            conn.execute("UPDATE proposals SET state='invalid' WHERE session_id=%s AND state='pending'", (session_id,))
            if case:
                record_case(conn, session_id, case)
            proposal = conn.execute("""INSERT INTO proposals
                (id,session_id,revision,slot_id,area,fee_paise,expires_at,state,case_id,brief)
                VALUES (%s,%s,%s,%s,%s,%s,now()+interval '5 minutes','pending',%s,%s)
                RETURNING id AS proposal_id, revision, area, expires_at, state, kind""",
                (uuid4(), session_id, revision, slot_id, area, row["fee_paise"],
                 case["case_id"] if case else None, Jsonb(case["facts"]) if case else None)).fetchone()
            draft = public({**row, **proposal})
            if case:
                draft.update(case_id=case["case_id"], brief=case["facts"])
            return draft

    def _booking(self, conn, booking_id):
        row = conn.execute(f"""SELECT b.id AS booking_id, b.proposal_id, b.confirmed_at, b.updated_at,
            b.status, b.revision AS booking_revision, p.kind AS action, p.area, {DETAILS}, p.fee_paise,
            old.starts_at AS previous_starts_at
            FROM bookings b JOIN proposals p ON p.id=b.proposal_id JOIN slots s ON s.id=b.slot_id
            JOIN services v ON v.id=s.service_id LEFT JOIN slots old ON old.id=p.previous_slot_id
            WHERE b.id=%s AND b.customer_id=%s""", (booking_id, DEMO_CUSTOMER)).fetchone()
        return public(row) if row else None

    def booking(self, booking_id):
        with self.connect() as conn:
            row = self._booking(conn, booking_id)
        if not row:
            raise BookingError("unknown_booking", "That booking does not belong to this demo customer.")
        return row

    def propose_change(self, session_id, revision, kind, booking_id, booking_revision, slot_id=None):
        if kind not in {"cancel", "reschedule"}:
            raise BookingError("invalid_change", "Choose cancellation or rescheduling.")
        with self.connect() as conn:
            current = self._booking(conn, booking_id)
            if not current or current["status"] != "active" or current["booking_revision"] != booking_revision:
                raise BookingError("booking_changed", "The booking changed. Refresh saved bookings and review again.")
            if datetime.fromisoformat(current["starts_at"]) <= datetime.now(LOCAL_ZONE):
                raise BookingError("visit_started", "Only future demo visits can be changed.")
            target = slot_id if kind == "reschedule" else current["slot_id"]
            row = conn.execute(f"SELECT {DETAILS}, v.coverage FROM slots s JOIN services v ON v.id=s.service_id WHERE s.id=%s", (target,)).fetchone()
            if not row or row["service_id"] != current["service_id"]:
                raise BookingError("wrong_service", "Choose a replacement slot for the same appliance service.")
            if kind == "reschedule":
                if str(target) == current["slot_id"]:
                    raise BookingError("same_slot", "Choose a different appointment time.")
                if current["area"] not in row["coverage"] or row["starts_at"] <= datetime.now(LOCAL_ZONE):
                    raise BookingError("slot_unavailable", "That replacement is unavailable. Check slots again.")
                if conn.execute("SELECT 1 FROM bookings WHERE slot_id=%s AND status='active'", (target,)).fetchone():
                    raise BookingError("slot_taken", "Someone already booked that replacement slot. Your original visit is unchanged.")
            row.pop("coverage")
            fee = current["fee_paise"] if kind == "cancel" else row["fee_paise"]
            conn.execute("UPDATE proposals SET state='invalid' WHERE session_id=%s AND state='pending'", (session_id,))
            proposal = conn.execute("""INSERT INTO proposals
                (id,session_id,revision,slot_id,area,fee_paise,expires_at,state,kind,booking_id,booking_revision,previous_slot_id)
                VALUES (%s,%s,%s,%s,%s,%s,now()+interval '5 minutes','pending',%s,%s,%s,%s)
                RETURNING id AS proposal_id, revision, area, fee_paise, expires_at, state, kind, booking_id, booking_revision""",
                (uuid4(), session_id, revision, target, current["area"], fee, kind, booking_id, booking_revision, current["slot_id"])).fetchone()
            return public({**row, **proposal, "previous_starts_at": current["starts_at"]})

    def accept(self, session_id, proposal_id, revision, source="screen"):
        """Durably record explicit consent before attempting its business mutation."""
        if source not in {"screen", "voice"}:
            raise BookingError("invalid_consent", "A screen or voice confirmation is required.")
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema() || %s))", (":consent:" + DEMO_CUSTOMER,))
            proposal = conn.execute("SELECT *, expires_at > now() AS fresh FROM proposals WHERE id=%s AND session_id=%s FOR UPDATE",
                                    (proposal_id, session_id)).fetchone()
            if not proposal or proposal["revision"] != revision:
                raise BookingError("stale_proposal", "This proposal is no longer current. Review a new one.")
            existing = conn.execute("SELECT * FROM operations WHERE id=%s AND customer_id=%s", (proposal_id, DEMO_CUSTOMER)).fetchone()
            if existing:
                return self._operation_view(existing)
            if conn.execute("SELECT 1 FROM operations WHERE customer_id=%s AND status='pending' LIMIT 1", (DEMO_CUSTOMER,)).fetchone():
                raise BookingError("operation_pending", "An earlier confirmation is still being recovered. Check operation status before making another change.")
            if proposal["state"] != "pending" or not proposal["fresh"]:
                raise BookingError("stale_proposal", "This proposal expired or was replaced. Review a new one.")
            operation = conn.execute("""INSERT INTO operations
                (id,proposal_id,customer_id,session_id,proposal_revision,kind,consent_source)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                (proposal_id, proposal_id, DEMO_CUSTOMER, session_id, revision, proposal["kind"], source)).fetchone()
            conn.execute("UPDATE proposals SET state='accepted' WHERE id=%s", (proposal_id,))
            return self._operation_view(operation)

    @staticmethod
    def _operation_view(row):
        return public({key: row[key] for key in ("id", "proposal_id", "kind", "status", "attempts", "result",
                      "error_code", "error_message", "accepted_at", "completed_at", "next_attempt_at")})

    def operation(self, operation_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM operations WHERE id=%s AND customer_id=%s", (operation_id, DEMO_CUSTOMER)).fetchone()
            return self._operation_view(row) if row else None

    def operations(self):
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM operations WHERE customer_id=%s ORDER BY accepted_at DESC LIMIT 20", (DEMO_CUSTOMER,)).fetchall()
            return [self._operation_view(row) for row in rows]

    def execute_operation(self, operation_id):
        with self.connect() as conn:
            operation = conn.execute("SELECT * FROM operations WHERE id=%s AND customer_id=%s FOR UPDATE", (operation_id, DEMO_CUSTOMER)).fetchone()
            if not operation:
                raise BookingError("unknown_operation", "No accepted confirmation exists for that operation.")
            if operation["status"] != "pending":
                return self._operation_view(operation)
            proposal = conn.execute("SELECT * FROM proposals WHERE id=%s", (operation["proposal_id"],)).fetchone()
            try:
                # Business rejection rolls back the mutation but records a terminal
                # failure. Connection/process failure rolls back the entire transaction.
                with conn.transaction():
                    result = self._apply_operation(conn, proposal)
                conn.execute("""UPDATE operations SET status='succeeded',result=%s,completed_at=now(),
                    attempts=attempts+1,error_code=NULL,error_message=NULL WHERE id=%s""", (Jsonb(result), operation_id))
                conn.execute("UPDATE proposals SET state='confirmed' WHERE id=%s", (proposal["id"],))
            except BookingError as error:
                conn.execute("""UPDATE operations SET status='failed',error_code=%s,error_message=%s,
                    completed_at=now(),attempts=attempts+1 WHERE id=%s""", (error.code, str(error), operation_id))
                conn.execute("UPDATE proposals SET state='invalid' WHERE id=%s", (proposal["id"],))
            return self._operation_view(conn.execute("SELECT * FROM operations WHERE id=%s", (operation_id,)).fetchone())

    def _apply_operation(self, conn, proposal):
        booking_id = proposal["booking_id"]
        if proposal["kind"] != "book":
            current = conn.execute("SELECT * FROM bookings WHERE id=%s AND customer_id=%s FOR UPDATE", (booking_id, DEMO_CUSTOMER)).fetchone()
            if not current or current["status"] != "active" or current["revision"] != proposal["booking_revision"]:
                raise BookingError("booking_changed", "The booking was already changed. Refresh and review again.")
            future = conn.execute("SELECT starts_at > now() AS future FROM slots WHERE id=%s", (current["slot_id"],)).fetchone()
            if not future["future"]:
                raise BookingError("visit_started", "The original visit has started and cannot be changed.")
        if proposal["kind"] == "cancel":
            conn.execute("""UPDATE bookings SET status='cancelled',proposal_id=%s,revision=revision+1,updated_at=now()
                WHERE id=%s""", (proposal["id"], booking_id))
        else:
            slot = conn.execute("""SELECT s.starts_at > now() AS future, s.service_id, v.fee_paise, v.coverage
                FROM slots s JOIN services v ON v.id=s.service_id WHERE s.id=%s FOR UPDATE OF s, v""", (proposal["slot_id"],)).fetchone()
            if not slot or not slot["future"] or slot["fee_paise"] != proposal["fee_paise"] or proposal["area"] not in slot["coverage"]:
                raise BookingError("changed_terms", "The slot or service terms changed. Review a new proposal.")
            if conn.execute("SELECT 1 FROM bookings WHERE slot_id=%s AND status='active'", (proposal["slot_id"],)).fetchone():
                raise BookingError("slot_taken", "Someone already booked that slot. Any original booking is unchanged.")
            try:
                with conn.transaction():
                    if proposal["kind"] == "book":
                        booking_id = uuid4()
                        conn.execute("""INSERT INTO bookings (id,proposal_id,slot_id,customer_id,case_id,brief)
                                     SELECT %s,id,slot_id,%s,case_id,brief FROM proposals WHERE id=%s""",
                                     (booking_id, DEMO_CUSTOMER, proposal["id"]))
                    else:
                        old = conn.execute("SELECT service_id FROM slots WHERE id=%s", (current["slot_id"],)).fetchone()
                        if old["service_id"] != slot["service_id"]:
                            raise BookingError("wrong_service", "A reschedule must keep the same service.")
                        # Single UPDATE: the original slot is only released if the new
                        # slot claim and the operation receipt commit successfully.
                        conn.execute("""UPDATE bookings SET slot_id=%s,proposal_id=%s,revision=revision+1,updated_at=now()
                            WHERE id=%s""", (proposal["slot_id"], proposal["id"], booking_id))
            except psycopg.errors.UniqueViolation as error:
                raise BookingError("slot_taken", "That slot was just taken. Any original booking is unchanged.") from error
        return self._booking(conn, booking_id)

    def confirm(self, session_id, proposal_id, revision):
        self.accept(session_id, proposal_id, revision)
        operation = self.execute_operation(proposal_id)
        if operation["status"] == "failed":
            raise BookingError(operation["error_code"], operation["error_message"])
        return operation["result"]

    def recover_pending(self, limit=10):
        with self.connect() as conn:
            ids = conn.execute("""SELECT id FROM operations WHERE status='pending' AND next_attempt_at <= now()
                ORDER BY accepted_at LIMIT %s""", (limit,)).fetchall()
        outcomes = []
        for item in ids:
            try:
                outcomes.append(self.execute_operation(item["id"]))
            except psycopg.Error:
                # If the DB is unreachable even this update may fail; startup and the
                # periodic worker will still discover the durable pending record.
                with self.connect() as conn:
                    conn.execute("""UPDATE operations SET attempts=attempts+1,
                        error_code='transient_database_error',error_message='Waiting to reconnect to the local database.',
                        next_attempt_at=now()+make_interval(secs => LEAST(60, 5*power(2,LEAST(attempts,4)))::int)
                        WHERE id=%s AND status='pending'""", (item["id"],))
        return outcomes

    def recent(self):
        with self.connect() as conn:
            ids = conn.execute("SELECT id FROM bookings WHERE customer_id=%s ORDER BY updated_at DESC, id LIMIT 10",
                               (DEMO_CUSTOMER,)).fetchall()
            return [self._booking(conn, row["id"]) for row in ids]
