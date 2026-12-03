from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from voiceops.bookings import BookingError


def proposal(store, owner="session", revision=1, slot=None):
    slot = slot or store.available("dishwasher", "central")[0]["slot_id"]
    return store.propose(owner, revision, slot, "central")


def test_catalogue_coverage_and_seeding_does_not_replenish_booked_slots(store):
    assert len(store.services()) == 6
    assert store.lookup("dishwasher", "central")["fee_paise"] == 49900
    with pytest.raises(BookingError, match="cover Central and North"):
        store.available("dishwasher", "south")
    with pytest.raises(BookingError, match="not in the demo"):
        store.lookup("helicopter", "central")
    draft = proposal(store)
    store.confirm("session", draft["proposal_id"], 1)
    store.initialize()
    assert draft["slot_id"] not in [s["slot_id"] for s in store.available("dishwasher", "central")]


def test_confirmation_persists_and_retries_return_the_same_receipt(store):
    draft = proposal(store)
    assert store.recent() == []  # A proposal is not a booking.
    first = store.confirm("session", draft["proposal_id"], 1)
    second = store.confirm("session", draft["proposal_id"], 1)
    assert first == second
    assert len(store.recent()) == 1
    assert store.recent()[0]["booking_id"] == first["booking_id"]


@pytest.mark.parametrize("cause", ["owner", "revision", "expired", "invalid", "price", "past"])
def test_unsafe_confirmation_is_rejected(store, cause):
    draft = proposal(store)
    with store.connect() as conn:
        if cause == "expired":
            conn.execute("UPDATE proposals SET expires_at=now()-interval '1 second'")
        elif cause == "price":
            conn.execute("UPDATE services SET fee_paise=100000")
        elif cause == "past":
            conn.execute("UPDATE slots SET starts_at=now()-interval '1 second' WHERE id=%s", (draft["slot_id"],))
    if cause == "invalid":
        store.invalidate("session")
    with pytest.raises(BookingError):
        store.confirm("other" if cause == "owner" else "session", draft["proposal_id"], 2 if cause == "revision" else 1)
    assert store.recent() == []


def test_concurrent_confirmations_cannot_double_book_a_slot(store):
    slot = store.available("dishwasher", "central")[0]["slot_id"]
    drafts = [proposal(store, str(i), slot=slot) for i in range(2)]
    barrier = Barrier(2)
    def attempt(i):
        barrier.wait()
        try:
            return store.confirm(str(i), drafts[i]["proposal_id"], 1)
        except BookingError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sum(isinstance(r, dict) for r in results) == 1
    assert any(result in ("slot_taken", "operation_pending") for result in results if isinstance(result, str))
    assert len(store.recent()) == 1


def test_missing_slot_and_sql_input_are_not_accepted(store):
    with pytest.raises(BookingError):
        proposal(store, slot=uuid4())
    with pytest.raises(BookingError):
        store.lookup("dishwasher'; DROP TABLE services; --", "central")
    assert len(store.services()) == 6
