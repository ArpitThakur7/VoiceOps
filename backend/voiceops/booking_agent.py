"""Bounded tool selection using local Qwen; no model-callable booking write."""
import asyncio
import json
import re

from pipecat.frames.frames import LLMTextFrame

from voiceops.bookings import BookingError
from voiceops.response_guards import OwnedLLM, _response_scope
from voiceops.workflow import Lookup, Selection, slot_label, receipt_text


def tool(name, description, schema):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": schema.model_json_schema()}}


TOOLS = [
    tool("lookup_service", "Read the service price, coverage and policy for an appliance. Use for service or policy questions.", Lookup),
    tool("check_availability", "Read available slots for an appliance. Use before offering any date or preparing a visit. Default demo area is central.", Lookup),
    tool("prepare_booking", "Prepare a proposal for a slot number from the latest displayed availability. Does not book. Use when the user selects a displayed slot.", Selection),
]


def required_tool(text, has_slots):
    """Route explicit workflow commands; the model still extracts validated arguments."""
    if has_slots and re.search(r"\b(prepare|choose|select|first|second|third|fourth)\b", text, re.I):
        return "prepare_booking"
    if re.search(r"\b(availability|available|appointment|appointments|book|booking|schedule|slots?)\b", text, re.I):
        return "check_availability"
    if re.search(r"\b(prices?|costs?|fees?|polic(?:y|ies)|coverage|services?|rupees?)\b", text, re.I):
        return "lookup_service"
    return None


class BookingLLM(OwnedLLM):
    def __init__(self, dialogue, workflow, **kwargs):
        super().__init__(dialogue, **kwargs)
        self.workflow = workflow

    async def _process_context(self, context):
        response_id = _response_scope.get()
        try:
            direct = await self.workflow.begin_turn(self.dialogue.latest_user_text, response_id)
            if direct:
                await self.push_frame(LLMTextFrame(direct))
                return
            snapshot = self.workflow.snapshot()
            offered = [{"slot_number": i + 1, "appliance": s["appliance"], "when": slot_label(s)}
                       for i, s in enumerate(snapshot["slots"])]
            # Tool context is transient and bounded; it cannot split tool-call/result
            # pairs in the speech history because no such pairs are persisted there.
            messages = [dict(m) for m in context.get_messages()]
            messages[0]["content"] += (" Current demo area: " + snapshot["area"] + ". Displayed slots: "
                                        + json.dumps(offered) + ". Saved booking: "
                                        + json.dumps(snapshot["receipt"]) + ".")
            required = required_tool(self.dialogue.latest_user_text, bool(offered))
            choice = {"type": "function", "function": {"name": required}} if required else "auto"
            async with asyncio.timeout(25):
                completion = await self._client.chat.completions.create(
                    model="voiceops", messages=messages, tools=TOOLS, tool_choice=choice,
                    parallel_tool_calls=False, temperature=0.1, max_completion_tokens=220,
                    extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                )
            self.workflow.current(response_id)
            message = completion.choices[0].message
            if message.tool_calls:
                if len(message.tool_calls) != 1:
                    raise BookingError("multiple_tools", "Please ask for one booking step at a time.")
                call = message.tool_calls[0]
                if required and call.function.name != required:
                    raise BookingError("wrong_tool", "Please repeat that booking step or use its on-screen button.")
                try:
                    arguments = json.loads(call.function.arguments)
                except (ValueError, TypeError) as error:
                    raise BookingError("invalid_arguments", "I could not understand that selection. Please choose a displayed slot.") from error
                text, _ = await self.workflow.execute(call.function.name, arguments, response_id)
            else:
                if required:
                    raise BookingError("missing_tool", "That booking step was not completed. Please use its on-screen button or try again.")
                text = message.content or "Please name your appliance or ask for available visits."
                if re.search(r"\b(booked|confirmed|reserved|scheduled)\b", text, re.I):
                    text = receipt_text(self.workflow.receipt) if self.workflow.receipt else (
                        "No booking has been saved. Check availability, review a proposal, then say confirm booking.")
                elif re.search(r"\b(proposal|availability|available|appointments?|visits?|slots?|rupees?|prices?|fees?|polic(?:y|ies))\b", text, re.I):
                    text = "Ask me to check the service policy or available slots, and I will read them from the demo database."
            # Tool facts and write acknowledgments use application-rendered speech.
            # Buffer the model decision so speculative pre-tool text is never spoken.
            await self.push_frame(LLMTextFrame(text))
        except BookingError as error:
            if self.dialogue.accepts(response_id):
                self.workflow.emit("booking_error", message=str(error), code=error.code)
                await self.push_frame(LLMTextFrame(str(error)))
        except TimeoutError:
            if self.dialogue.accepts(response_id):
                await self.push_frame(LLMTextFrame("The local model took too long. Please try that request again."))
