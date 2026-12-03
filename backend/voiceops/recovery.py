"""Resume durably accepted local operations on startup and while the app runs."""
import asyncio
import logging
import psycopg

from voiceops.bookings import BookingStore

logger = logging.getLogger(__name__)


class RecoveryWorker:
    def __init__(self, store=None, interval=5):
        self.store = store or BookingStore()
        self.interval = interval

    async def run(self):
        was_unavailable = False
        while True:
            try:
                await asyncio.to_thread(self.store.recover_pending)
                was_unavailable = False
            except (psycopg.Error, OSError, RuntimeError):
                if not was_unavailable:
                    logger.warning("Booking recovery is waiting for the local database.")
                was_unavailable = True
            await asyncio.sleep(self.interval)
