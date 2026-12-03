"""Validated demo booking operations. SQL parameters and transactions own all writes."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from voiceops.database import connect

DEMO_CUSTOMER = "local-demo"
LOCAL_ZONE = ZoneInfo("Asia/Kolkata")
APPLIANCES = ("washing machine", "dishwasher", "refrigerator", "microwave", "oven", "dryer")
POLICY = ("Demo diagnostic visit only. The visit fee excludes parts and repairs. "
          "No payment is collected. A real technician will not be dispatched. "
          "Cancellation and rescheduling are not available in this phase.")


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
                  AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.slot_id=s.id)
                ORDER BY s.starts_at LIMIT 4""", (appliance,)).fetchall()
        return [public(row) for row in rows]

    def invalidate(self, session_id):
        with self.connect() as conn:
            conn.execute("UPDATE proposals SET state='invalid' WHERE session_id=%s AND state='pending'", (session_id,))

    def propose(self, session_id, revision, slot_id, area):
        with self.connect() as conn:
            row = conn.execute(f"""SELECT {DETAILS}, v.coverage FROM slots s JOIN services v ON v.id=s.service_id
                WHERE s.id=%s AND s.starts_at > now()
                  AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.slot_id=s.id)""", (slot_id,)).fetchone()
            if not row:
                raise BookingError("slot_unavailable", "That slot is no longer available. Check availability again.")
            if area not in row.pop("coverage"):
                raise BookingError("outside_coverage", "That area is outside demo coverage.")
            conn.execute("UPDATE proposals SET state='invalid' WHERE session_id=%s AND state='pending'", (session_id,))
            proposal = conn.execute("""INSERT INTO proposals VALUES (%s,%s,%s,%s,%s,%s,now()+interval '5 minutes','pending')
                RETURNING id AS proposal_id, revision, area, expires_at, state""",
                (uuid4(), session_id, revision, slot_id, area, row["fee_paise"])).fetchone()
            return public({**row, **proposal})

    def confirm(self, session_id, proposal_id, revision):
        with self.connect() as conn:
            proposal = conn.execute("SELECT *, expires_at > now() AS fresh FROM proposals WHERE id=%s AND session_id=%s FOR UPDATE",
                                    (proposal_id, session_id)).fetchone()
            if not proposal or proposal["revision"] != revision:
                raise BookingError("stale_proposal", "This proposal is no longer current. Review a new one.")
            existing = self._receipt(conn, proposal_id)
            if existing:
                return existing  # The proposal ID is the idempotency key.
            if proposal["state"] != "pending" or not proposal["fresh"]:
                raise BookingError("stale_proposal", "This proposal expired or was replaced. Review a new one.")
            slot = conn.execute("""SELECT s.starts_at > now() AS future, v.fee_paise, v.coverage
                FROM slots s JOIN services v ON v.id=s.service_id WHERE s.id=%s FOR UPDATE OF s, v""",
                (proposal["slot_id"],)).fetchone()
            if not slot["future"] or slot["fee_paise"] != proposal["fee_paise"] or proposal["area"] not in slot["coverage"]:
                raise BookingError("changed_terms", "The slot or service terms changed. Review a new proposal.")
            inserted = conn.execute("""INSERT INTO bookings (id,proposal_id,slot_id,customer_id)
                VALUES (%s,%s,%s,%s) ON CONFLICT (slot_id) DO NOTHING RETURNING id""",
                (uuid4(), proposal_id, proposal["slot_id"], DEMO_CUSTOMER)).fetchone()
            if not inserted:
                raise BookingError("slot_taken", "Someone already booked that slot. Check availability again.")
            conn.execute("UPDATE proposals SET state='confirmed' WHERE id=%s", (proposal_id,))
            return self._receipt(conn, proposal_id)

    def _receipt(self, conn, proposal_id):
        row = conn.execute(f"""SELECT b.id AS booking_id, b.proposal_id, b.confirmed_at, p.area, {DETAILS}, p.fee_paise
            FROM bookings b JOIN proposals p ON p.id=b.proposal_id JOIN slots s ON s.id=b.slot_id
            JOIN services v ON v.id=s.service_id WHERE b.proposal_id=%s""", (proposal_id,)).fetchone()
        return public(row) if row else None

    def recent(self):
        with self.connect() as conn:
            ids = conn.execute("SELECT proposal_id FROM bookings WHERE customer_id=%s ORDER BY confirmed_at DESC LIMIT 10",
                               (DEMO_CUSTOMER,)).fetchall()
            return [self._receipt(conn, row["proposal_id"]) for row in ids]
