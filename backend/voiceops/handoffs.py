"""Local operator queue and durable caller/operator text exchange."""
import re

from psycopg.types.json import Jsonb

from voiceops.bookings import BookingError
from voiceops.database import connect


PERSON = r"(?:(?:an? |the |your )?(?:real |live |human )?(?:human|person|agent|operator|representative)|someone (?:on|from) your team)"
TRANSFER = re.compile(
    r"(?:(?:could|can|would) you |(?:can|could|may) i |i (?:would like to|d like to|want to|need to|would rather|d rather) )?"
    r"(?:please )?(?:(?:connect|transfer) me (?:to|with)|put me through to|(?:speak|talk) (?:to|with)) " + PERSON
)


def wants_operator(text):
    for clause in re.split(r"[.!?;,]|\bbut\b", text.casefold()):
        phrase = " ".join(re.sub(r"[^\w\s]", " ", clause).split()).removeprefix("please ").removesuffix(" please")
        if phrase == "operator" or TRANSFER.fullmatch(phrase):
            return True
    return False


class HandoffStore:
    def __init__(self, connection_factory=connect):
        self.connect = connection_factory

    def request(self, session_id, context):
        with self.connect() as conn:
            conn.execute("""INSERT INTO handoffs(session_id,context) VALUES (%s,%s)
                ON CONFLICT(session_id) DO NOTHING""", (session_id, Jsonb(context)))
            conn.execute("UPDATE proposals SET state='invalid' WHERE session_id=%s AND state='pending'", (session_id,))

    def queue(self):
        with self.connect() as conn:
            return conn.execute("""SELECT session_id, state, requested_at, context->>'request' AS request
                FROM handoffs ORDER BY (state='resolved'), requested_at DESC LIMIT 50""").fetchall()

    def read(self, session_id):
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM handoffs WHERE session_id=%s", (session_id,)).fetchone()
            if row:
                row["messages"] = conn.execute("""SELECT request_id,sender,body,sent_at FROM handoff_messages
                    WHERE session_id=%s ORDER BY position""", (session_id,)).fetchall()
            return row

    def update(self, session_id, action, sender=None, body=None, request_id=None):
        with self.connect() as conn:
            row = conn.execute("SELECT state FROM handoffs WHERE session_id=%s FOR UPDATE", (session_id,)).fetchone()
            if row is None:
                return False
            state = row["state"]
            if action == "message":
                existing = conn.execute("""SELECT sender,body FROM handoff_messages
                    WHERE session_id=%s AND request_id=%s""", (session_id, request_id)).fetchone()
                if existing:
                    if existing != {"sender": sender, "body": body}:
                        raise BookingError("message_changed", "This message ID was already used for different text.")
                    return True
                if state == "resolved" or (sender == "operator" and state != "claimed"):
                    raise BookingError("handoff_state", "Claim an open handoff before replying. Resolved conversations are closed.")
                conn.execute("""INSERT INTO handoff_messages(session_id,request_id,sender,body)
                    VALUES (%s,%s,%s,%s)""", (session_id, request_id, sender, body))
            elif action == "claim" and state == "waiting":
                conn.execute("UPDATE handoffs SET state='claimed', claimed_at=now() WHERE session_id=%s", (session_id,))
            elif action == "resolve" and state == "claimed":
                conn.execute("UPDATE handoffs SET state='resolved', resolved_at=now() WHERE session_id=%s", (session_id,))
            elif (action, state) not in {("claim", "claimed"), ("resolve", "resolved")}:
                raise BookingError("handoff_state", "This handoff has changed. Refresh its current state.")
            return True
