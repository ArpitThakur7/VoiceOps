"""Session-scoped tool validation and explicit confirmation outside model control."""
import asyncio
from datetime import datetime
import re
from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from voiceops.bookings import BookingError, BookingStore, LOCAL_ZONE


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appliance: Literal["washing machine", "dishwasher", "refrigerator", "microwave", "oven", "dryer"]
    area: Literal["central", "north", "south"] = "central"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_number: int = Field(ge=1, le=4, strict=True)


def normalise(text):
    return " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split())


def slot_label(slot):
    moment = datetime.fromisoformat(slot["starts_at"]).astimezone(LOCAL_ZONE)
    return moment.strftime("%A, %d %B at %I:%M %p") + " India time"


def receipt_text(receipt):
    return (f"Your demo {receipt['appliance']} visit is confirmed for {slot_label(receipt)}. "
            "The saved booking reference is on screen. No payment was taken.")


async def database_call(function, *args):
    try:
        return await asyncio.to_thread(function, *args)
    except (psycopg.Error, OSError, RuntimeError) as error:
        raise BookingError("database_unavailable", "The database is unavailable. Check saved bookings before retrying a confirmation.") from error


class BookingWorkflow:
    def __init__(self, session_id, dialogue, store=None):
        self.session_id, self.dialogue = session_id, dialogue
        self.store = store or BookingStore()
        self.lock = asyncio.Lock()
        self.slots = []
        self.area = "central"
        self.pending = None
        self.proposal_epoch = None
        self.receipt = None
        self.closed = False
        self.version = 0

    def emit(self, event, **payload):
        self.dialogue.emit(event, **payload)

    def current(self, response_id):
        if self.closed or not self.dialogue.accepts(response_id):
            raise BookingError("stale_turn", "That request was interrupted. Please choose again.")

    def snapshot(self):
        return {"version": self.version, "slots": self.slots, "area": self.area, "proposal": self.pending, "receipt": self.receipt}

    def publish(self):
        self.version += 1
        self.emit("booking_state", booking=self.snapshot())

    async def begin_turn(self, text, response_id):
        async with self.lock:
            self.current(response_id)
            if normalise(text) in {"confirm booking", "yes confirm booking"}:
                if self.pending and self.dialogue.turn_id == self.pending["revision"] + 1:
                    result = await self._confirm(self.pending["proposal_id"], self.pending["revision"])
                    return receipt_text(result)
                if self.receipt and not self.pending:
                    return "Your earlier demo booking is already saved. Its reference is on screen."
                return "There is no current proposal to confirm. Check availability and choose a slot first."
            if self.pending:
                self.pending = None
                self.publish()  # Immediately remove the confirmation capability from the UI.
                await database_call(self.store.invalidate, self.session_id)
            if self.slots and self.slots[0]["appliance"] != self.dialogue.appliance:
                self.slots = []
                self.publish()
            if normalise(text) in {"cancel proposal", "discard proposal", "do not book", "don't book"}:
                return "The proposal has been discarded. No booking was made by that proposal."
        return None

    async def execute(self, name, arguments, response_id, *, from_screen=False):
        async with self.lock:
            self.current(response_id)
            if from_screen and (self.dialogue.user_speaking or not self.dialogue.response.generation_finished):
                raise BookingError("turn_in_progress", "Wait for the current turn to finish before choosing on screen.")
            self.emit("tool_started", name=name)
            try:
                if name in {"lookup_service", "check_availability"}:
                    args = Lookup.model_validate(arguments)
                    if from_screen:
                        self.dialogue.appliance = args.appliance
                        self.dialogue.snapshot()
                    elif self.dialogue.appliance and args.appliance != self.dialogue.appliance:
                        raise BookingError("appliance_mismatch", "Please clarify which appliance needs the visit.")
                    # Changing lookup invalidates a previous proposal even when done from the UI.
                    if self.pending:
                        self.pending = None
                        self.publish()
                        await database_call(self.store.invalidate, self.session_id)
                    self.slots = []
                    self.area = args.area
                    self.publish()
                    service = await database_call(self.store.lookup, args.appliance, args.area)
                    self.current(response_id)
                    if name == "lookup_service":
                        text = (f"The demo {service['appliance']} diagnostic visit costs {service['fee_paise'] // 100} rupees "
                                f"and lasts {service['duration_minutes']} minutes. " + service["policy"])
                        result = {"service": service}
                    else:
                        slots = await database_call(self.store.available, args.appliance, args.area)
                        self.current(response_id)
                        self.slots = slots
                        text = (f"The first available {args.appliance} visit is {slot_label(slots[0])}, "
                                "for 499 rupees. Choose a slot on screen or say prepare the first slot.") if slots else "There are no available demo slots in the next seven days."
                        result = {"slots": slots, "area": args.area}
                elif name == "prepare_booking":
                    args = Selection.model_validate(arguments)
                    if args.slot_number > len(self.slots):
                        raise BookingError("unknown_slot", "Check availability before selecting a slot.")
                    slot = self.slots[args.slot_number - 1]
                    if self.dialogue.appliance and slot["appliance"] != self.dialogue.appliance:
                        raise BookingError("appliance_mismatch", "The appliance changed. Check availability again.")
                    draft = await database_call(self.store.propose, self.session_id, self.dialogue.turn_id, slot["slot_id"], self.area)
                    # If a cancelled DB thread finishes late its draft remains unconfirmable:
                    # only the current in-memory capability can reach the confirmation endpoint.
                    self.current(response_id)
                    self.pending = draft
                    self.proposal_epoch = self.dialogue.speech_epoch
                    text = (f"Review the demo {draft['appliance']} visit on {slot_label(draft)}, "
                            f"in {draft['area']}, for {draft['fee_paise'] // 100} rupees. "
                            "Say confirm booking or press Confirm demo booking to save it.")
                    result = {"proposal": draft}
                else:
                    raise BookingError("unknown_tool", "That action is unavailable. No booking was made.")
                self.publish()
                self.emit("tool_finished", name=name, outcome="success")
                return text, result
            except ValidationError as error:
                self.emit("tool_finished", name=name, outcome="invalid_arguments")
                raise BookingError("invalid_arguments", "Please choose a supported appliance, area, or displayed slot.") from error
            except BookingError as error:
                self.emit("tool_finished", name=name, outcome=error.code)
                raise

    async def confirm_from_screen(self, proposal_id, revision):
        async with self.lock:
            if self.closed:
                raise BookingError("closed_session", "Start a new session to continue.")
            if self.receipt and self.receipt["proposal_id"] == proposal_id:
                return self.receipt
            if (not self.pending or self.pending["proposal_id"] != proposal_id
                    or self.pending["revision"] != revision or self.dialogue.turn_id != revision
                    or self.dialogue.user_speaking or self.proposal_epoch != self.dialogue.speech_epoch):
                raise BookingError("stale_proposal", "The conversation changed. Review a new proposal before confirming.")
            return await self._confirm(proposal_id, revision)

    async def _confirm(self, proposal_id, revision):
        self.emit("tool_started", name="confirm_booking")
        # Once explicit consent is accepted, complete the bounded local transaction even
        # if its HTTP request or speech response is cancelled. Read the saved receipt.
        task = asyncio.create_task(database_call(self.store.confirm, self.session_id, proposal_id, revision))
        cancelled = False
        try:
            try:
                receipt = await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
                receipt = await task
            self.receipt = receipt
            self.pending = None
            self.slots = []
            self.publish()
            self.emit("tool_finished", name="confirm_booking", outcome="success")
            if cancelled:
                raise asyncio.CancelledError
            return receipt
        except BookingError as error:
            self.pending = None
            self.publish()
            self.emit("tool_finished", name="confirm_booking", outcome=error.code)
            raise

    async def close(self):
        self.closed = True
        async with self.lock:
            self.pending = None
            await database_call(self.store.invalidate, self.session_id)
