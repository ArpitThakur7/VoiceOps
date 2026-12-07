"""Local support cases, their immutable checkpoints and visit briefs."""
from psycopg.types.json import Jsonb


def initialize_cases(conn):
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=8").fetchone():
        return
    conn.execute("""
        CREATE TABLE support_cases (
            id uuid PRIMARY KEY, customer_id text NOT NULL, version integer NOT NULL,
            facts jsonb NOT NULL, updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
        CREATE INDEX support_case_customer ON support_cases(customer_id, updated_at DESC);
        CREATE TABLE case_sessions (
            case_id uuid REFERENCES support_cases(id), session_id text NOT NULL,
            PRIMARY KEY(case_id, session_id));
        CREATE TABLE case_events (
            case_id uuid REFERENCES support_cases(id), version integer NOT NULL,
            session_id text NOT NULL, action text NOT NULL, facts jsonb NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(case_id,version));
        ALTER TABLE proposals ADD COLUMN case_id uuid REFERENCES support_cases(id), ADD COLUMN brief jsonb;
        ALTER TABLE bookings ADD COLUMN case_id uuid REFERENCES support_cases(id), ADD COLUMN brief jsonb;
        INSERT INTO schema_migrations(version) VALUES (8);
    """)


def record_case(conn, session_id, event):
    values = event["case_id"], event["version"], Jsonb(event["facts"])
    conn.execute("""INSERT INTO support_cases(id,customer_id,version,facts) VALUES (%s,'local-demo',%s,%s)
        ON CONFLICT (id) DO UPDATE SET version=excluded.version,facts=excluded.facts,updated_at=clock_timestamp()
        WHERE support_cases.version < excluded.version""", values)
    conn.execute("INSERT INTO case_sessions VALUES (%s,%s) ON CONFLICT DO NOTHING", (values[0], session_id))
    conn.execute("""INSERT INTO case_events(case_id,version,session_id,action,facts) VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING""", (values[0], values[1], session_id, event["action"], values[2]))


class CaseStore:
    def __init__(self, connect):
        self.connect = connect

    def recent(self, appliance=None, open_only=False):
        with self.connect() as conn:
            return conn.execute("""SELECT id::text,version,updated_at,facts->>'model_id' model_id,
                facts->>'appliance' appliance,facts->>'question' question,facts->>'status' status
                FROM support_cases WHERE customer_id='local-demo'
                AND (%s::text IS NULL OR facts->>'appliance'=%s)
                AND (NOT %s OR facts->>'status' NOT IN ('resolved','closed'))
                ORDER BY updated_at DESC, id LIMIT 50""", (appliance,appliance,open_only)).fetchall()

    def read(self, case_id):
        with self.connect() as conn:
            case = conn.execute("""SELECT id::text,version,facts FROM support_cases
                WHERE id=%s AND customer_id='local-demo'""", (case_id,)).fetchone()
            if case:
                case["events"] = conn.execute("""SELECT session_id,version,action,recorded_at
                    FROM case_events WHERE case_id=%s ORDER BY version""", (case_id,)).fetchall()
                case["visits"] = conn.execute("""SELECT b.id::text,status, starts_at, brief FROM bookings b
                    JOIN slots s ON s.id=b.slot_id WHERE case_id=%s AND customer_id='local-demo'
                    ORDER BY confirmed_at""", (case_id,)).fetchall()
            return case
