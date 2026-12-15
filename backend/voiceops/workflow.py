"""Session-scoped tool validation and explicit confirmation outside model control."""
import asyncio
from copy import deepcopy
from uuid import uuid4
from datetime import datetime
import re
from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from voiceops.bookings import BookingError, BookingStore, LOCAL_ZONE
from voiceops.handoffs import HandoffStore, wants_operator
from voiceops.manual_support import ManualSupport, STILL_PRESENT
from voiceops.manual_semantic import live_manual_library
from voiceops.cases import CaseStore
from voiceops.facts import update_appliance
from voiceops.languages import confirmation_words
from voiceops.rag_store import live_rag_store


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appliance: Literal["washing machine", "dishwasher", "refrigerator", "microwave", "oven", "dryer"]
    area: Literal["central", "north", "south"] = "central"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_number: int = Field(ge=1, le=4, strict=True)


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SavedSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    booking_number: int = Field(ge=1, le=10, strict=True)
    intent: Literal["cancel", "reschedule"]


def normalise(text):
    # Ignore common transcription punctuation, while retaining qualifiers such
    # as a booking number or a condition spoken in another language.
    return " ".join(re.sub(r"[.,!?'’…]", " ", text.casefold()).split())


def slot_label(slot):
    moment = slot["starts_at"]
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    moment = moment.astimezone(LOCAL_ZONE)
    return moment.strftime("%A, %d %B at %I:%M %p") + " India time"


def receipt_text(receipt):
    if receipt["status"] == "cancelled":
        return f"Your demo {receipt['appliance']} visit has been cancelled. Its record remains in saved bookings, and no payment was taken."
    if receipt["action"] == "reschedule":
        return f"Your demo {receipt['appliance']} visit has been rescheduled to {slot_label(receipt)}. The booking reference stays the same."
    return (f"Your demo {receipt['appliance']} visit is confirmed for {slot_label(receipt)}. "
            "The saved booking reference is on screen. No payment was taken.")


async def database_call(function, *args):
    try:
        return await asyncio.to_thread(function, *args)
    except (psycopg.Error, OSError, RuntimeError) as error:
        raise BookingError("database_unavailable", "The database is unavailable. Check saved bookings before retrying a confirmation.") from error


class BookingWorkflow:
    def __init__(self, session_id, dialogue, store=None, manual_library=None, rag_store=None):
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
        self.saved = []
        self.selected_booking = None
        self.mode = "book"
        self.operation = None
        self.handoff = None
        self.last_request = ""
        self.handoffs = HandoffStore(self.store.connect)
        self.support = ManualSupport(dialogue, self.current, manual_library or live_manual_library(self.store.connect))
        self.rag_store = rag_store if rag_store is not None else live_rag_store()
        self.cases = CaseStore(self.store.connect)
        self.case_id = None
        self.case_version = 0
        self.last_checkpoint = None
        self.case_choices = []
        self.resume_still_present = False
        self.label = None
        self.label_upload = None
        self.support.on_offer = lambda: self.checkpoint("step offered")

    def checkpoint(self, action):
        if self.support.status == "idle":
            return None
        facts = deepcopy(self.support.snapshot())
        if self.last_checkpoint and self.last_checkpoint["facts"] == facts and action not in {"call resumed", "operator requested", "visit reviewed"}:
            return self.last_checkpoint
        self.case_id = self.case_id or str(uuid4())
        self.case_version += 1
        event = dict(case_id=self.case_id, version=self.case_version, facts=facts, action=action)
        self.last_checkpoint = event
        self.emit("case_checkpoint", **event)
        return event

    async def case_command(self, text, response_id):
        phrase = normalise(text)
        if re.search(r"\b(?:start|open) (?:a )?new case\b", phrase):
            self.support = ManualSupport(self.dialogue, self.current, self.support.library)
            self.support.on_offer = lambda: self.checkpoint("step offered")
            self.case_id, self.case_version, self.last_checkpoint = None, 0, None
            self.case_choices, self.slots, self.selected_booking, self.label = [], [], None, None
            self.label_upload = None
            self.mode, self.area = "book", "central"
            self.dialogue.appliance = None
            self.dialogue.snapshot()
            self.publish()
            return "What appliance and symptom should we record for the new case?"
        resume = re.search(r"\b(?:continue|resume|reopen)\b.*\bcase\b", phrase)
        if resume:
            report = phrase[resume.end():].strip().removeprefix("and ")
            self.resume_still_present = bool(STILL_PRESENT.fullmatch(report))
            available = await database_call(self.cases.recent, update_appliance(None, text), True)
            self.current(response_id)
            models = await database_call(self.support.library.resolve_models, text)
            self.current(response_id)
            self.case_choices = [case for case in available if not models or case["model_id"] in models]
            if not self.case_choices:
                return "I couldn't find an open case for that appliance. What model and symptom do you have?"
        if not self.case_choices:
            return None
        choices = self.case_choices
        choice = re.fullmatch(r"(?:case |number )?(one|two|three|four|five|\d+)", phrase)
        if len(choices) == 1 and resume:
            selected = choices[0]
        elif choice:
            value = choice[1]
            index = int(value) if value.isdigit() else ["one","two","three","four","five"].index(value)+1
            if not 1 <= index <= len(choices):
                return "Choose one of the listed case numbers."
            selected = choices[index-1]
        elif resume:
            options = "; ".join(f"{i}, {c['model_id'] or c['appliance'] or 'unknown model'}, {c['question'][:65]}"
                                for i,c in enumerate(choices[:5],1))
            self.case_choices = choices[:5]
            return f"Which open case? {options}. Say the case number."
        else:
            self.case_choices = []
            return None
        return await self.resume_case(selected["id"], response_id, still_present=self.resume_still_present)

    async def resume_case(self, case_id, response_id, *, still_present=False):
        if case_id == self.case_id:
            self.case_choices = []
            if still_present and self.support.active_step:
                return await self.resume_outcome(response_id)
            return "That case is already open. You can describe what happened or ask for the next step."
        saved = await database_call(self.cases.read, case_id)
        self.current(response_id)
        if not saved or saved["facts"]["status"] in {"closed","resolved"}:
            raise BookingError("case_unavailable", "Choose an open support case.")
        facts = saved["facts"]
        passage = await database_call(self.support.library.passage, facts["passage_id"]) if facts.get("passage_id") else None
        self.current(response_id)
        self.case_choices, self.slots, self.selected_booking, self.label = [], [], None, None
        self.label_upload = None
        self.mode, self.area = "book", "central"
        self.case_id, self.case_version = saved["id"], saved["version"]
        self.support.restore(facts, passage)
        self.dialogue.appliance = facts["appliance"]
        self.dialogue.snapshot()
        self.checkpoint("call resumed")
        self.publish()
        last = self.support.attempted[-1:] or self.support.offered[-1:]
        history = (" You reported trying: " if self.support.attempted else " Last suggested: ") + last[0]["step_text"] if last else ""
        visit = next((v for v in reversed(saved["visits"]) if v["status"] == "active"), None)
        booking = f" Your visit is confirmed for {slot_label(visit)}." if visit else ""
        if still_present and self.support.active_step:
            prompt = await self.resume_outcome(response_id)
            if self.dialogue.paused:
                return None
        else:
            prompt = self.support.branch["prompt"] if self.support.branch else "How is the appliance behaving now?"
        return f"Continuing the {self.support.model_id or self.support.appliance or 'appliance'} case.{history}{booking} {prompt}"

    async def resume_outcome(self, response_id):
        reply = await self.support.symptom_persists(response_id, self.request_handoff)
        if not self.dialogue.paused:
            self.checkpoint("symptom persists")
        return reply

    def emit(self, event, **payload):
        self.dialogue.emit(event, **payload)

    async def search_rag_guides(self, query: str, response_id: int, *, category: str | None = None, limit: int = 3) -> list[dict]:
        """Run hybrid LanceDB retrieval off the asyncio event loop for open-domain repair queries."""
        if not self.rag_store:
            return []
        self.dialogue.emit("tool_started", name="search_knowledge_base", source="voice", response_id=response_id)
        try:
            result = await asyncio.to_thread(
                self.rag_store.search, query, category=category, mode="hybrid", limit=limit
            )
        except Exception:
            self.dialogue.emit("tool_finished", name="search_knowledge_base", outcome="unavailable", response_id=response_id)
            return []
        self.current(response_id)
        hits = list(result.get("hits") or [])
        self.dialogue.emit(
            "tool_finished",
            name="search_knowledge_base",
            outcome="found" if hits else "empty",
            response_id=response_id,
        )
        return hits

    def current(self, response_id):
        if self.dialogue.paused:
            raise BookingError("agent_paused", "The agent is paused. Continue in the operator conversation.")
        if self.closed or not self.dialogue.accepts(response_id):
            raise BookingError("stale_turn", "That request was interrupted. Please choose again.")

    def snapshot(self):
        return {"version": self.version, "slots": self.slots, "area": self.area, "proposal": self.pending,
                "receipt": self.receipt, "saved": self.saved, "selected_booking": self.selected_booking,
                "mode": self.mode, "operation": self.operation, "handoff": self.handoff,
                "agent_paused": self.dialogue.paused}

    async def request_handoff(self, source, reason="", response_id=None):
        async with self.lock:
            if self.closed:
                raise BookingError("closed_session", "The voice session has ended.")
            if self.handoff:
                return self.handoff
            if source == "voice":
                self.current(response_id)
            question = reason or self.last_request
            if not reason and self.pending:
                question = f"Ask whether the caller still wants to {self.pending['kind']} the visit. The proposal was unconfirmed."
            context = {
                "request": self.last_request or self.dialogue.latest_user_text or "Operator requested on screen",
                "question": question or "Ask the caller what they need help with.",
                "proposal": self.pending, "booking": self.selected_booking or self.receipt,
                "operation": self.operation, "source": source,
            }
            if self.support.status != "idle":
                context["support"] = self.support.snapshot()
                self.checkpoint("operator requested")
                context["case_id"] = self.case_id
            self.dialogue.paused = True
            self.dialogue.interrupt(reason="operator_handoff")
            self.emit("agent_paused")
            # The same session ID reconciles a lost response. Invalidate unconfirmed
            # proposals in the transaction which opens the operator conversation.
            task = asyncio.create_task(database_call(self.handoffs.request, self.session_id, context))
            try:
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    await task
            except BookingError:
                self.emit("booking_error", message="Operator handoff could not be verified. Retry the same handoff on screen.")
                raise
            self.handoff = self.session_id
            self.pending = None
            self.emit("handoff_requested", message="Continue in the operator conversation.", source=source,
                      session_id=self.session_id)
            self.publish()
            return self.handoff

    def publish(self):
        self.version += 1
        self.emit("booking_state", booking=self.snapshot())

    async def begin_turn(self, text, response_id):
        if wants_operator(text):
            await self.request_handoff("voice", response_id=response_id)
            return None
        async with self.lock:
            self.current(response_id)
            self.last_request = text
            phrase = normalise(text).removeprefix("yes ")
            confirmations = {"confirm booking": "book", "confirm cancellation": "cancel", "confirm reschedule": "reschedule"}
            if self.dialogue.language == "en":
                consent = "" if "?" in text else phrase
            else:
                consent = confirmation_words(self.dialogue.latest_user_text)
            if consent in confirmations:
                if self.pending and self.dialogue.turn_id == self.pending["revision"] + 1:
                    if self.pending["kind"] != confirmations[consent]:
                        self.pending = None
                        await database_call(self.store.invalidate, self.session_id)
                        self.publish()
                        return "That confirmation does not match the proposed action. Prepare the change again and use its confirmation phrase."
                    result = await self._confirm(self.pending["proposal_id"], self.pending["revision"], source="voice")
                    return receipt_text(result) if result else "Your confirmation is being recovered. Check operation status on screen; do not create a replacement request."
                if self.receipt and not self.pending:
                    return "Your earlier demo booking is already saved. Its reference is on screen."
                return "There is no current proposal to confirm. Check availability and choose a slot first."
            if self.pending:
                self.pending = None
                self.publish()  # Immediately remove the confirmation capability from the UI.
                await database_call(self.store.invalidate, self.session_id)
            if normalise(text) in {"cancel proposal", "discard proposal", "do not book", "don t book"}:
                self.slots = []
                self.selected_booking = None
                self.mode = "book"
                self.publish()
                return "The proposal has been discarded. Your saved bookings are unchanged."
            if re.search(r"\b(?:hold off|not yet|not ready|hang on|hold on|let me (?:think|ask|check)|"
                         r"(?:need|want) to (?:think|ask|check) (?:first|with|my)|"
                         r"(?:don t|do not) (?:book|confirm|reserve)|wait (?:before|until|for now))\b", phrase):
                return "I'll wait. You can choose a slot again when you're ready."
            if self.slots and (phrase in {"yes", "okay", "ok", "maybe", "wait", "that time looks fine"}
                               or re.search(r"\bconfirm\b.*\b(?:if|unless)\b", phrase)):
                return "Would you like to review a slot or leave it for later?"
            if self.slots and self.slots[0]["appliance"] != self.dialogue.appliance:
                self.slots = []
                if self.mode != "reschedule":
                    self.selected_booking = None
                    self.mode = "book"
                self.publish()
        return None

    async def execute(self, name, arguments, response_id, *, from_screen=False):
        async with self.lock:
            self.current(response_id)
            if from_screen and (self.dialogue.user_speaking or not self.dialogue.response.generation_finished):
                raise BookingError("turn_in_progress", "Wait for the current turn to finish before choosing on screen.")
            self.emit("tool_started", name=name, source="screen" if from_screen else "voice")
            try:
                if name == "list_bookings":
                    NoArguments.model_validate(arguments)
                    saved = await database_call(self.store.recent)
                    self.current(response_id)
                    self.saved = saved
                    text = ("Your saved visits are on screen. " + "; ".join(
                        f"booking {i+1}, {b['appliance']}, {b['status']}, {slot_label(b)}" for i, b in enumerate(saved[:3]))
                        + ". Say reschedule booking one or cancel booking one to review a change.") if saved else "You have no saved demo bookings."
                    result = {"saved": saved}
                elif name == "select_booking":
                    args = SavedSelection.model_validate(arguments)
                    if args.booking_number > len(self.saved):
                        raise BookingError("unknown_booking", "Ask to list saved bookings before selecting one.")
                    selected = self.saved[args.booking_number - 1]
                    text, result = await self._select_saved(selected["booking_id"], selected["booking_revision"], args.intent, response_id)
                elif name in {"lookup_service", "check_availability"}:
                    args = Lookup.model_validate(arguments)
                    rescheduling = self.mode == "reschedule" and self.selected_booking is not None
                    if rescheduling:
                        if "area" not in args.model_fields_set:
                            args.area = self.selected_booking["area"]
                        if (args.appliance != self.selected_booking["appliance"]
                                or args.area != self.selected_booking["area"]):
                            raise BookingError("change_context", "Rescheduling keeps the same appliance and area. Say discard proposal to start a separate booking.")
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
                    if not rescheduling:
                        self.selected_booking = None
                        self.mode = "book"
                    if not rescheduling or name == "check_availability":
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
                        article = "an" if args.appliance == "oven" else "a"
                        text = (f"I found {article} {args.appliance} visit. {slot_label(slots[0])}, "
                                f"for {slots[0]['fee_paise'] // 100} rupees. Choose a slot on screen or say prepare the first slot.") if slots else "There are no available demo slots in the next seven days."
                        result = {"slots": slots, "area": args.area}
                elif name == "prepare_booking":
                    args = Selection.model_validate(arguments)
                    if args.slot_number > len(self.slots):
                        raise BookingError("unknown_slot", "Check availability before selecting a slot.")
                    slot = self.slots[args.slot_number - 1]
                    if self.dialogue.appliance and slot["appliance"] != self.dialogue.appliance:
                        raise BookingError("appliance_mismatch", "The appliance changed. Check availability again.")
                    if self.mode == "reschedule" and self.selected_booking:
                        draft = await database_call(self.store.propose_change, self.session_id, self.dialogue.turn_id,
                            "reschedule", self.selected_booking["booking_id"], self.selected_booking["booking_revision"], slot["slot_id"])
                    else:
                        case = self.checkpoint("visit reviewed") if self.support.appliance == slot["appliance"] else None
                        args = (self.session_id, self.dialogue.turn_id, slot["slot_id"], self.area)
                        draft = await database_call(self.store.propose, *args, *([case] if case else []))
                    # If a cancelled DB thread finishes late its draft remains unconfirmable:
                    # only the current in-memory capability can reach the confirmation endpoint.
                    self.current(response_id)
                    self.pending = draft
                    self.proposal_epoch = self.dialogue.speech_epoch
                    text = self.proposal_text(draft)
                    result = {"proposal": draft}
                else:
                    raise BookingError("unknown_tool", "That action is unavailable. No booking was made.")
                self.publish()
                self.emit("tool_finished", name=name, outcome="success", message=text)
                return text, result
            except ValidationError as error:
                self.emit("tool_finished", name=name, outcome="invalid_arguments")
                raise BookingError("invalid_arguments", "Please choose a supported appliance, area, or displayed slot.") from error
            except BookingError as error:
                self.emit("tool_finished", name=name, outcome=error.code)
                raise

    @staticmethod
    def proposal_text(draft):
        if draft["kind"] == "cancel":
            return (f"Review cancellation of your demo {draft['appliance']} visit on {slot_label(draft)}. "
                    "It remains active until you say confirm cancellation or press the matching button.")
        if draft["kind"] == "reschedule":
            return (f"Review moving your demo {draft['appliance']} visit to {slot_label(draft)}, for {draft['fee_paise'] // 100} rupees. "
                    "Your original visit is kept unless this succeeds. Say confirm reschedule to proceed.")
        return (f"Review the demo {draft['appliance']} visit on {slot_label(draft)}, "
                f"in {draft['area']}, for {draft['fee_paise'] // 100} rupees. "
                "Say confirm booking or press Confirm demo booking to save it.")

    async def _select_saved(self, booking_id, revision, intent, response_id):
        selected = await database_call(self.store.booking, booking_id)
        self.current(response_id)
        if selected["booking_revision"] != revision or selected["status"] != "active":
            raise BookingError("booking_changed", "The booking changed. Refresh saved bookings and select it again.")
        if datetime.fromisoformat(selected["starts_at"]).timestamp() <= datetime.now().timestamp():
            raise BookingError("visit_started", "Only future demo visits can be changed.")
        self.pending = None
        self.slots = []
        self.selected_booking = selected
        self.mode, self.area = intent, selected["area"]
        self.dialogue.appliance = selected["appliance"]
        self.dialogue.snapshot()
        self.publish()
        await database_call(self.store.invalidate, self.session_id)
        if intent == "cancel":
            draft = await database_call(self.store.propose_change, self.session_id, self.dialogue.turn_id,
                                       "cancel", booking_id, revision)
            self.current(response_id)
            self.pending = draft
            self.proposal_epoch = self.dialogue.speech_epoch
            text = self.proposal_text(draft)
        else:
            slots = await database_call(self.store.available, selected["appliance"], selected["area"])
            self.current(response_id)
            self.slots = slots
            text = (f"Your original {selected['appliance']} visit stays on {slot_label(selected)}. "
                    "Choose a replacement on screen or say prepare the first slot.") if slots else "No replacement slots are available. Your original booking is unchanged."
        return text, self.snapshot()

    async def select_from_screen(self, booking_id, revision, intent):
        async with self.lock:
            response = self.dialogue.response
            self.current(response.id if response else None)
            if self.dialogue.user_speaking or not response.generation_finished:
                raise BookingError("turn_in_progress", "Wait for the current turn before choosing a booking.")
            text, _ = await self._select_saved(booking_id, revision, intent, response.id)
            self.emit("tool_finished", name="select_booking", source="screen", outcome="success", message=text)
            self.publish()
            return {"message": text, **self.snapshot()}

    async def confirm_from_screen(self, proposal_id, revision):
        async with self.lock:
            if self.dialogue.paused:
                raise BookingError("agent_paused", "Continue in the operator conversation.")
            if self.closed:
                raise BookingError("closed_session", "Start a new session to continue.")
            if self.receipt and self.receipt["proposal_id"] == proposal_id:
                return self.receipt
            if (not self.pending or self.pending["proposal_id"] != proposal_id
                    or self.pending["revision"] != revision or self.dialogue.turn_id != revision
                    or self.dialogue.user_speaking or self.proposal_epoch != self.dialogue.speech_epoch):
                raise BookingError("stale_proposal", "The conversation changed. Review a new proposal before confirming.")
            return await self._confirm(proposal_id, revision, source="screen")

    async def _confirm(self, proposal_id, revision, source="screen"):
        self.emit("tool_started", name="confirm_booking", source=source, proposal_id=proposal_id)
        # Once explicit consent is accepted, complete the bounded local transaction even
        # if its HTTP request or speech response is cancelled. Read the saved receipt.
        kind = self.pending["kind"] if self.pending else "book"
        async def execute():
            accepted = None
            try:
                accepted = await database_call(self.store.accept, self.session_id, proposal_id, revision, source)
                operation = accepted
                self.operation = operation
                self.pending = None
                self.publish()
                if operation["status"] == "pending":
                    operation = await database_call(self.store.execute_operation, proposal_id)
            except BookingError as error:
                if error.code != "database_unavailable":
                    raise
                try:
                    operation = await database_call(self.store.operation, proposal_id)
                except BookingError:
                    if accepted is None:
                        self.operation = {"id": proposal_id, "kind": kind, "status": "unknown", "result": None}
                        self.publish()
                        raise BookingError("database_unavailable", "I could not verify whether your confirmation was accepted. Check operation status before trying again.") from error
                    operation = accepted  # Consent committed before execution lost its connection.
                if not operation:
                    self.operation = {"id": proposal_id, "kind": kind, "status": "not_recorded", "result": None}
                    self.publish()
                    raise BookingError("database_unavailable", "No accepted request is visible yet. Check operation status, then retry this same proposal if needed.") from error
            await self._show_operation(operation)
            if operation["status"] == "failed":
                raise BookingError(operation["error_code"], operation["error_message"])
            return self.receipt if operation["status"] == "succeeded" else None
        task = asyncio.create_task(execute())
        cancelled = False
        try:
            try:
                receipt = await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
                receipt = await task
            self.emit("tool_finished", name="confirm_booking", outcome="success" if receipt else "pending_recovery")
            if cancelled:
                raise asyncio.CancelledError
            return receipt
        except BookingError as error:
            if error.code != "database_unavailable":
                self.pending = None
            self.publish()
            self.emit("tool_finished", name="confirm_booking", outcome=error.code)
            raise

    async def _show_operation(self, operation):
        self.emit("operation_status", operation_id=operation["id"], status=operation["status"],
                  action=operation.get("kind"), receipt=operation.get("result"))
        self.operation = operation
        if operation["status"] == "succeeded":
            # The immutable result proves what this operation did; the visible
            # receipt shows the booking's current revision after any later changes.
            self.receipt = operation["result"]
            try:
                self.receipt = await database_call(self.store.booking, operation["result"]["booking_id"])
                self.saved = await database_call(self.store.recent)
            except BookingError:
                pass  # The committed operation result already proves success.
            self.pending = None
            self.slots = []
            self.selected_booking = None
            self.mode = "book"
        elif operation["status"] == "failed":
            self.pending = None
        self.publish()

    async def reconcile(self):
        async with self.lock:
            if self.operation and self.operation["status"] in {"pending", "unknown", "not_recorded"}:
                operation = await database_call(self.store.operation, self.operation["id"])
                if operation:
                    await self._show_operation(operation)
                elif self.operation["status"] == "unknown":
                    self.operation = {**self.operation, "status": "not_recorded"}
                    if self.pending and self.pending["revision"] != self.dialogue.turn_id:
                        self.pending = None
                    self.publish()
            return self.snapshot()

    async def close(self):
        self.closed = True
        async with self.lock:
            self.pending = None
            await database_call(self.store.invalidate, self.session_id)
