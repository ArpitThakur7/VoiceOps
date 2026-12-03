"""Transactional, additive migrations for the existing local demo database."""


def phase_four(conn):
    # Serializes concurrent launcher/test initialization. All DDL rolls back together.
    conn.execute("SELECT pg_advisory_xact_lock(784202604)")
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=4").fetchone():
        return False
    conn.execute("""
        ALTER TABLE bookings ADD COLUMN status text NOT NULL DEFAULT 'active'
            CHECK (status IN ('active', 'cancelled'));
        ALTER TABLE bookings ADD COLUMN revision integer NOT NULL DEFAULT 1;
        ALTER TABLE bookings ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();
        ALTER TABLE bookings DROP CONSTRAINT bookings_slot_id_key;
        CREATE UNIQUE INDEX bookings_active_slot ON bookings(slot_id) WHERE status='active';
        ALTER TABLE proposals ADD COLUMN kind text NOT NULL DEFAULT 'book'
            CHECK (kind IN ('book', 'cancel', 'reschedule'));
        ALTER TABLE proposals ADD COLUMN booking_id uuid REFERENCES bookings(id);
        ALTER TABLE proposals ADD COLUMN booking_revision integer;
        ALTER TABLE proposals ADD COLUMN previous_slot_id uuid REFERENCES slots(id);
        ALTER TABLE proposals DROP CONSTRAINT proposals_state_check;
        ALTER TABLE proposals ADD CONSTRAINT proposals_state_check
            CHECK (state IN ('pending', 'accepted', 'invalid', 'confirmed'));
        ALTER TABLE proposals ADD CONSTRAINT proposal_target_check CHECK (
            (kind='book' AND booking_id IS NULL AND booking_revision IS NULL) OR
            (kind IN ('cancel','reschedule') AND booking_id IS NOT NULL AND booking_revision IS NOT NULL));
        CREATE TABLE operations (
            id uuid PRIMARY KEY, proposal_id uuid UNIQUE NOT NULL REFERENCES proposals(id),
            customer_id text NOT NULL, session_id text NOT NULL, proposal_revision integer NOT NULL,
            kind text NOT NULL CHECK (kind IN ('book','cancel','reschedule')),
            consent_source text NOT NULL CHECK (consent_source IN ('voice','screen','legacy')),
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','succeeded','failed')),
            attempts integer NOT NULL DEFAULT 0, result jsonb, error_code text, error_message text,
            accepted_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
            next_attempt_at timestamptz NOT NULL DEFAULT now(),
            CHECK (id=proposal_id),
            CHECK ((status='succeeded' AND result IS NOT NULL AND completed_at IS NOT NULL) OR
                   (status='failed' AND error_code IS NOT NULL AND completed_at IS NOT NULL) OR
                   (status='pending' AND result IS NULL AND completed_at IS NULL)));
        CREATE INDEX operations_pending ON operations(next_attempt_at) WHERE status='pending';
    """)
    return True


def phase_five(conn):
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=5").fetchone():
        return
    conn.execute("""
        CREATE TABLE conversations (
            id text PRIMARY KEY, started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            ended_at timestamptz);
        CREATE TABLE conversation_events (
            session_id text NOT NULL REFERENCES conversations(id),
            sequence integer NOT NULL, turn_id integer NOT NULL, elapsed_ms integer NOT NULL,
            event text NOT NULL, detail jsonb NOT NULL, PRIMARY KEY(session_id, sequence));
        CREATE INDEX conversations_recent ON conversations(started_at DESC);
        INSERT INTO schema_migrations(version) VALUES (5);
    """)


def operator_handoffs(conn):
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=6").fetchone():
        return
    conn.execute("""
        CREATE TABLE handoffs (
            session_id text PRIMARY KEY REFERENCES conversations(id), context jsonb NOT NULL,
            state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','claimed','resolved')),
            requested_at timestamptz NOT NULL DEFAULT now(), claimed_at timestamptz, resolved_at timestamptz);
        CREATE TABLE handoff_messages (
            position bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            session_id text NOT NULL REFERENCES handoffs(session_id), request_id uuid NOT NULL,
            sender text NOT NULL CHECK (sender IN ('caller','operator')), body text NOT NULL,
            sent_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(session_id,request_id));
        INSERT INTO schema_migrations(version) VALUES (6);
    """)
