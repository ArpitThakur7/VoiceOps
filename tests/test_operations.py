from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest

from voiceops.bookings import BookingStore, BookingError


def create(store, owner="original"):
    slot = store.available("dishwasher", "central")[0]["slot_id"]
    draft = store.propose(owner, 1, slot, "central")
    return draft, store.confirm(owner, draft["proposal_id"], 1)


def change(store, receipt, kind, owner="change"):
    target = store.available("dishwasher", "central")[0]["slot_id"] if kind == "reschedule" else None
    return store.propose_change(owner, 2, kind, receipt["booking_id"], receipt["booking_revision"], target)


def test_accepted_work_survives_session_end_expiry_and_new_store_instance(store):
    draft = store.propose("old-session", 1, store.available("oven", "north")[0]["slot_id"], "north")
    accepted = store.accept("old-session", draft["proposal_id"], 1, "voice")
    store.invalidate("old-session")
    with store.connect() as conn:
        conn.execute("UPDATE proposals SET expires_at=now()-interval '1 minute'")
    assert store.recent() == []
    restarted = BookingStore(store.connect)
    assert restarted.operation(accepted["id"])["status"] == "pending"
    assert restarted.recover_pending()[0]["status"] == "succeeded"
    assert len(restarted.recent()) == 1
    assert restarted.recover_pending() == []
    assert restarted.accept("old-session", draft["proposal_id"], 1)["status"] == "succeeded"


def test_unconfirmed_proposals_are_never_recovered(store):
    store.propose("session", 1, store.available("oven", "central")[0]["slot_id"], "central")
    assert store.recover_pending() == []
    assert store.operations() == []
    assert store.recent() == []


def test_cancellation_releases_slot_and_keeps_history_and_original_receipt(store):
    original, receipt = create(store)
    draft = change(store, receipt, "cancel")
    assert store.booking(receipt["booking_id"])["status"] == "active"
    cancelled = store.confirm("change", draft["proposal_id"], 2)
    assert cancelled["status"] == "cancelled" and cancelled["booking_revision"] == 2
    assert store.confirm("change", draft["proposal_id"], 2) == cancelled
    assert store.confirm("original", original["proposal_id"], 1) == receipt
    assert receipt["slot_id"] in [s["slot_id"] for s in store.available("dishwasher", "central")]
    assert len(store.recent()) == 1
    _, replacement = create(store, "new-customer-request")
    assert replacement["slot_id"] == receipt["slot_id"]
    assert len(store.recent()) == 2


def test_reschedule_is_one_booking_with_a_new_revision_and_original_receipt_preserved(store):
    original, receipt = create(store)
    draft = change(store, receipt, "reschedule")
    changed = store.confirm("change", draft["proposal_id"], 2)
    assert changed["booking_id"] == receipt["booking_id"]
    assert changed["slot_id"] == draft["slot_id"] != receipt["slot_id"]
    assert changed["previous_starts_at"] == receipt["starts_at"]
    assert changed["booking_revision"] == 2
    assert changed["status"] == "active"
    assert len(store.recent()) == 1
    assert store.confirm("original", original["proposal_id"], 1) == receipt


def test_replacement_taken_after_proposal_preserves_original(store):
    _, receipt = create(store)
    draft = change(store, receipt, "reschedule")
    rival = store.propose("rival", 1, draft["slot_id"], "central")
    store.confirm("rival", rival["proposal_id"], 1)
    with pytest.raises(BookingError, match="already booked"):
        store.confirm("change", draft["proposal_id"], 2)
    assert store.booking(receipt["booking_id"]) == receipt
    operation = store.operation(draft["proposal_id"])
    assert operation["status"] == "failed" and operation["error_code"] == "slot_taken"
    assert store.execute_operation(operation["id"]) == operation


@pytest.mark.parametrize("kind", ["book", "cancel", "reschedule"])
def test_connection_loss_after_mutation_rolls_back_effect_and_recovers_once(store, kind):
    if kind == "book":
        draft = store.propose("change", 2, store.available("dishwasher", "central")[0]["slot_id"], "central")
        original = None
    else:
        _, original = create(store)
        draft = change(store, original, kind)
    store.accept("change", draft["proposal_id"], 2)
    class BrokenStore(BookingStore):
        def _apply_operation(self, conn, proposal):
            super()._apply_operation(conn, proposal)
            raise psycopg.OperationalError("simulated connection loss before commit")
    with pytest.raises(psycopg.OperationalError):
        BrokenStore(store.connect).execute_operation(draft["proposal_id"])
    assert store.operation(draft["proposal_id"])["status"] == "pending"
    if original:
        assert store.booking(original["booking_id"]) == original
    else:
        assert store.recent() == []
    restarted = BookingStore(store.connect)
    recovered = restarted.recover_pending()[0]
    assert recovered["status"] == "succeeded"
    assert restarted.execute_operation(recovered["id"]) == recovered
    assert len(store.recent()) == 1


def test_concurrent_duplicate_workers_apply_one_operation_once(store):
    draft = store.propose("session", 1, store.available("oven", "central")[0]["slot_id"], "central")
    store.accept("session", draft["proposal_id"], 1)
    barrier = Barrier(3)
    def execute(_):
        barrier.wait()
        return store.execute_operation(draft["proposal_id"])
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(execute, range(3)))
    assert results[0] == results[1] == results[2]
    assert results[0]["attempts"] == 1
    assert len(store.recent()) == 1


def test_pending_change_blocks_a_second_consent_and_stale_change_cannot_overwrite(store):
    _, receipt = create(store)
    cancel = change(store, receipt, "cancel", "cancel-session")
    reschedule = change(store, receipt, "reschedule", "reschedule-session")
    store.accept("cancel-session", cancel["proposal_id"], 2)
    with pytest.raises(BookingError, match="earlier confirmation"):
        store.accept("reschedule-session", reschedule["proposal_id"], 2)
    first = store.execute_operation(cancel["proposal_id"])
    store.accept("reschedule-session", reschedule["proposal_id"], 2)
    results = [first, store.execute_operation(reschedule["proposal_id"])]
    assert sorted(result["status"] for result in results) == ["failed", "succeeded"]
    failed = next(result for result in results if result["status"] == "failed")
    assert failed["error_code"] == "booking_changed"
    assert store.booking(receipt["booking_id"])["booking_revision"] == 2


def test_transient_recovery_failure_is_pending_with_backoff(store, monkeypatch):
    draft = store.propose("session", 1, store.available("oven", "central")[0]["slot_id"], "central")
    store.accept("session", draft["proposal_id"], 1)
    def unavailable(_):
        raise psycopg.OperationalError("transient failure")
    monkeypatch.setattr(store, "execute_operation", unavailable)
    assert store.recover_pending() == []
    operation = store.operation(draft["proposal_id"])
    assert operation["status"] == "pending" and operation["attempts"] == 1
    assert datetime.fromisoformat(operation["next_attempt_at"]) > datetime.now(timezone.utc)


def test_changes_reject_stale_wrong_service_and_started_visits(store):
    _, receipt = create(store)
    with pytest.raises(BookingError, match="booking changed"):
        store.propose_change("change", 1, "cancel", receipt["booking_id"], 99)
    with pytest.raises(BookingError, match="same appliance"):
        store.propose_change("change", 1, "reschedule", receipt["booking_id"], 1,
                             store.available("oven", "central")[0]["slot_id"])
    with store.connect() as conn:
        conn.execute("UPDATE slots SET starts_at=now()-interval '1 hour' WHERE id=%s", (receipt["slot_id"],))
    with pytest.raises(BookingError, match="future"):
        change(store, receipt, "cancel")


def test_phase_three_migration_preserves_booking_and_backfills_retry_receipt(empty_store):
    ids = [uuid4() for _ in range(3)]
    with empty_store.connect() as conn:
        conn.execute("""
            CREATE TABLE services (id text PRIMARY KEY, name text NOT NULL, appliance text UNIQUE NOT NULL,
              fee_paise integer NOT NULL, currency text NOT NULL, duration_minutes integer NOT NULL, coverage text[] NOT NULL, policy text NOT NULL);
            CREATE TABLE slots (id uuid PRIMARY KEY, service_id text REFERENCES services(id), starts_at timestamptz NOT NULL, UNIQUE(service_id,starts_at));
            CREATE TABLE proposals (id uuid PRIMARY KEY, session_id text NOT NULL, revision integer NOT NULL,
              slot_id uuid REFERENCES slots(id), area text NOT NULL, fee_paise integer NOT NULL, expires_at timestamptz NOT NULL,
              state text CHECK(state IN ('pending','invalid','confirmed')));
            CREATE TABLE bookings (id uuid PRIMARY KEY, proposal_id uuid UNIQUE REFERENCES proposals(id),
              slot_id uuid UNIQUE REFERENCES slots(id), customer_id text NOT NULL, confirmed_at timestamptz NOT NULL DEFAULT now());
            INSERT INTO services VALUES ('oven','Oven diagnosis','oven',49900,'INR',60,ARRAY['central','north'],'Legacy policy');
        """)
        conn.execute("INSERT INTO slots VALUES (%s,'oven',%s)", (ids[0], datetime.now(timezone.utc) + timedelta(days=3)))
        conn.execute("INSERT INTO proposals VALUES (%s,'legacy',1,%s,'central',49900,now(),'confirmed')", (ids[1], ids[0]))
        conn.execute("INSERT INTO bookings(id,proposal_id,slot_id,customer_id) VALUES (%s,%s,%s,'local-demo')", (ids[2], ids[1], ids[0]))
    empty_store.initialize()
    original = empty_store.booking(ids[2])
    assert original["status"] == "active" and original["booking_revision"] == 1
    assert empty_store.confirm("legacy", ids[1], 1) == original
    empty_store.initialize()
    assert len(empty_store.recent()) == 1 and len(empty_store.operations()) == 1
