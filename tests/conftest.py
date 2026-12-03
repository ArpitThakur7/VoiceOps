from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
import pytest

from voiceops.bookings import BookingStore
from voiceops.database import connection_options, start_database, stop_database


@pytest.fixture(autouse=True)
def disable_application_recovery_in_tests(monkeypatch):
    # HTTP unit tests must never replay real application's pending confirmations.
    from voiceops.server import app
    monkeypatch.setattr(app.state, "recovery_enabled", False, raising=False)


@pytest.fixture(scope="session")
def postgres():
    started = start_database()
    yield
    if started:
        stop_database()


@pytest.fixture
def empty_store(postgres):
    # Tests never truncate or reuse the app's tables.
    schema = "test_" + uuid4().hex
    options = connection_options()
    with psycopg.connect(**options) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    def connection():
        return psycopg.connect(**{**options, "options": options["options"] + f" -c search_path={schema}"}, row_factory=dict_row)
    result = BookingStore(connection)
    yield result
    with psycopg.connect(**options) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def store(empty_store):
    empty_store.initialize()
    return empty_store
