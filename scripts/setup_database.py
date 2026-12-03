"""Initialize only VoiceOps's isolated cluster, seed demo fixtures, then stop it."""
from voiceops.bookings import BookingStore
from voiceops.database import start_database, stop_database


if __name__ == "__main__":
    started = start_database()
    try:
        BookingStore().initialize()
        print("VoiceOps PostgreSQL ready: loopback port 55432; demo data stays in runtime/postgres.")
    finally:
        if started:
            stop_database()
