"""Ordered text history for the local demo. Audio and transport frames stay ephemeral."""
import asyncio
import logging

import psycopg
from psycopg.types.json import Jsonb

from voiceops.database import connect
from voiceops.cases import record_case

logger = logging.getLogger(__name__)

ARCHIVED = {
    "session_started", "session_ended", "transcript", "response_finished", "response_interrupted",
    "tool_started", "tool_finished", "operation_status", "error", "booking_error", "handoff_requested", "latency_stage",
}
ENVELOPE = {"type", "event", "sequence", "turn_id", "elapsed_ms"}


class TimelineStore:
    def __init__(self, connection_factory=connect):
        self.connect = connection_factory

    def start(self, session_id):
        with self.connect() as conn:
            conn.execute("INSERT INTO conversations (id) VALUES (%s)", (session_id,))

    def append(self, session_id, events):
        with self.connect() as conn:
            for event in events:
                if event["event"] == "case_checkpoint":
                    record_case(conn, session_id, event)
            events = [event for event in events if event["event"] != "case_checkpoint"]
            with conn.cursor() as cur:
                cur.executemany("""INSERT INTO conversation_events
                    (session_id, sequence, turn_id, elapsed_ms, event, detail)
                    VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (session_id,sequence) DO NOTHING""",
                    [(session_id, e["sequence"], e["turn_id"], e["elapsed_ms"], e["event"],
                      Jsonb({k: v for k, v in e.items() if k not in ENVELOPE})) for e in events])
            if any(e["event"] == "session_ended" for e in events):
                conn.execute("UPDATE conversations SET ended_at=COALESCE(ended_at, now()) WHERE id=%s", (session_id,))

    def recent(self):
        with self.connect() as conn:
            return conn.execute("""SELECT id, started_at, ended_at FROM conversations
                ORDER BY started_at DESC, id LIMIT 50""").fetchall()

    def read(self, session_id):
        with self.connect() as conn:
            session = conn.execute("SELECT id, started_at, ended_at FROM conversations WHERE id=%s",
                                   (session_id,)).fetchone()
            if session:
                session["events"] = conn.execute("""SELECT sequence, turn_id, elapsed_ms, event, detail
                    FROM conversation_events WHERE session_id=%s ORDER BY sequence""", (session_id,)).fetchall()
            return session


class TimelineRecorder:
    """One ordered writer per call. A lost commit acknowledgment can safely replay a batch."""
    def __init__(self, store, session_id, deliver):
        self.store = store
        self.session_id = session_id
        self.deliver = deliver
        self.pending = []
        self.wake = asyncio.Event()
        self.closing = False
        self.task = asyncio.create_task(self._write())

    def send(self, event):
        if (event["event"] in ARCHIVED or event["event"] == "case_checkpoint") and not self.closing:
            self.pending.append(event)
            self.wake.set()
        if event["event"] not in {"session_ended", "case_checkpoint"}:
            self.deliver(event)

    async def _write(self):
        failures = 0
        while True:
            await self.wake.wait()
            self.wake.clear()
            while self.pending:
                batch = self.pending[:100]
                try:
                    await asyncio.to_thread(self.store.append, self.session_id, batch)
                except (psycopg.Error, OSError, RuntimeError):
                    failures += 1
                    if failures == 1:
                        logger.warning("Timeline storage unavailable; retrying")
                    if self.closing and failures >= 3:
                        logger.error("Session ended with %s unarchived events", len(self.pending))
                        return
                    await asyncio.sleep(min(failures, 3))
                else:
                    del self.pending[:len(batch)]
                    failures = 0
            if self.closing:
                return

    async def close(self):
        self.closing = True
        self.wake.set()
        await self.task
