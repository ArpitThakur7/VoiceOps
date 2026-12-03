"""Local operator queue and durable caller/operator text exchange."""
import re

from psycopg.types.json import Jsonb

from voiceops.bookings import BookingError
from voiceops.database import connect


def wants_operator(text):
    phrase = " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split()).removeprefix("please ")
    return phrase.removesuffix(" please") in {
        "i want to speak to a person", "i want to talk to a person", "i want to speak to a human",
        "can i speak to a person", "can i speak to a human", "talk to a human", "speak to a person",
        "connect me to an operator", "transfer me to a human", "operator",
    }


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
