"""Response-owned, read-only troubleshooting with operator-reviewed manual steps."""
import asyncio
import re

import psycopg

from voiceops.bookings import BookingError
from voiceops.facts import MENTION, update_appliance
from voiceops.manuals import extract_code


BOOKING = re.compile(
    r"\b(?:appointments?|bookings?|book|reschedule|visits?|slots?|openings?|availability|fees?|prices?|"
    r"coverage|costs?|rupees?|service call|open times?|available times?|time slots?)\b", re.I)
INTAKE = re.compile(r"\b(?:which|what) appliance\b|\bwhat (?:brand|appliance) did i\b", re.I)
MODEL = re.compile(r"\b(?:model|aster)\b|\b(?!e(?:rror)?\s*-?\d)[a-z]{1,8}[- ]?\d{2,}[a-z0-9]*\b", re.I)
ISSUE = re.compile(
    r"\b(?:e[- ]?\d+|e (?:two|twenty|ninety)|manual|troubleshoot\w*|error|code|fault|"
    r"blinks?|blink\w+|flashes|flashing|lights?|indicator|display|screen|icon|symbols?|buttons?|"
    r"padlock|lock(?:ed)?|reminder|timer|chime|beeps?|clock|delay(?:ed)?|brightness|"
    r"noise|noisy|loud|sound|leak\w*|broken|repair|fix|stuck|won.t (?:start|run|drain)|how (?:do|can|should) i)\b", re.I)
CORRECTION = re.compile(r"\b(?:actually|correction|i (?:meant|mean)|model (?:number )?is|instead)\b", re.I)
BRAND = re.compile(r"\b(?:it(?:'s| is)|mine is|i (?:have|own)|the label says) (?:an? )?\w+\s+"
                   r"(?:dishwasher|washing machine|refrigerator|microwave|oven|dryer)\b|\bbrand\b", re.I)
REPEAT = re.compile(r"\b(?:repeat|say (?:it|that) again|what was (?:the|that) step)\b", re.I)
STILL_PRESENT = re.compile(r"no change|it still shows the code|"
                           r"(?:the )?(?:issue|problem|code) (?:persists|is still (?:there|showing))|"
                           r"(?:(?:it s|it is) )?still (?:there|showing|the same)")
OUTCOME = {
    "resolved": re.compile(r"(?:(?:yes|great|thanks|thank you) )?(?:that (?:worked|fixed it)|it (?:worked|is fixed|is working(?: now)?)|(?:the )?(?:problem|issue|code) is (?:fixed|gone|resolved)|fixed|resolved|yes)(?: now| thanks| thank you)?"),
    "skipped": re.compile(r"(?:please )?(?:skip(?: (?:that|this|the)(?: step)?)?|i (?:want to skip(?: it)?|can(?:not| t) (?:do|try) (?:that|it)))"),
    "failed": re.compile(r"(?:(?:no|i tried (?:it|that)(?: step)?(?: and| but)?) )?(?:(?:it|that) (?:did not|didn t|does not|doesn t) (?:work|help)|(?:it s |it is )?still (?:there|showing|the same)|no change|(?:the )?(?:issue|problem|code) (?:persists|is still there))"),
    "attempted": re.compile(r"(?:(?:yes|okay) )?i (?:tried|did|completed) (?:it|that|the step|that step)"),
}


def normalized(text):
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def source_card(passage, step):
    return {"passage_id": passage["passage_id"], "model_id": passage["model_id"],
            "revision": passage["revision"], "checksum": passage["sha256"],
            "title": passage["model_id"] + " manual", "page": passage["page"], "section": passage["section"],
            "step_id": step["id"], "step_text": step["text"]}


class ManualSupport:
    def __init__(self, dialogue, current, library):
        self.dialogue, self.current, self.library = dialogue, current, library
        self.status = "idle"
        self.model_id = None
        self.appliance = None
        self.question = ""
        self.procedure = None
        self.active_step = None
        self.offered, self.attempted, self.skipped, self.resolved = [], [], [], []
        self.previous_cases = []
        self.branch = None
        self.on_offer = lambda: None

    def snapshot(self):
        return {"status": self.status, "model_id": self.model_id, "question": self.question,
                "sources": list(self.offered[-1:]), "offered": list(self.offered),
                "attempted": list(self.attempted), "skipped": list(self.skipped), "resolved": list(self.resolved),
                "previous_cases": list(self.previous_cases), "appliance": self.appliance,
                "active_step": self.active_step, "branch": self.branch,
                "passage_id": self.procedure["passage_id"] if self.procedure else None}

    def restore(self, facts, procedure):
        for name in ("model_id", "question", "status", "appliance", "active_step", "branch"):
            setattr(self, name, facts.get(name))
        for name in ("offered", "attempted", "skipped", "resolved", "previous_cases"):
            setattr(self, name, list(facts.get(name, [])))
        self.procedure = procedure

    def reset_case(self, model_id, question):
        if self.offered:
            previous = self.snapshot()
            previous.pop("previous_cases")
            self.previous_cases.append(previous)
        self.model_id, self.question, self.status = model_id, question, "searching"
        self.branch = None
        self.active_step = self.procedure = None
        self.offered, self.attempted, self.skipped, self.resolved = [], [], [], []

    async def continue_procedure(self, response_id, step):
        current_passages = await self.read(self.library.active_passages, response_id, self.model_id)
        if any(p["passage_id"] == self.procedure["passage_id"] for p in current_passages):
            return self.offer(response_id, self.procedure, step)
        self.reset_case(self.model_id, "")
        self.status = "identifying"
        return "The manual has been revised. What is the current error code or symptom?"

    async def read(self, function, response_id, *args):
        try:
            result = await asyncio.to_thread(function, *args)
        except (psycopg.Error, OSError, RuntimeError) as error:
            self.current(response_id)
            raise BookingError("manual_unavailable", "I couldn't open the manual library. Please try again or ask for an operator.") from error
        self.current(response_id)
        return result

    def offer(self, response_id, passage, step):
        self.current(response_id)
        source = source_card(passage, step)

        def displayed():
            # A retrieval or model decision may finish before its frame is interrupted.
            # Record the offer only after the current turn produces text for the caller.
            self.procedure, self.active_step, self.status = passage, source, "awaiting_outcome"
            if source not in self.offered:
                self.offered.append(source)
            self.on_offer()

        self.dialogue.attach_sources(response_id, [source], displayed)
        return f"For {source['model_id']}, page {source['page']}. {source['step_text']} Did that help?"

    async def record_outcome(self, outcome, response_id, handoff):
        source = self.active_step
        if outcome in {"attempted", "resolved", "failed"} and source not in self.attempted:
            self.attempted.append(source)
        if outcome == "attempted":
            return "Did that step resolve the issue?"
        if outcome == "resolved":
            self.resolved.append(source)
            self.status, self.active_step = "resolved", None
            return "I'm glad that worked. I've marked the issue resolved."
        if outcome == "skipped":
            self.skipped.append(source)
        self.active_step = None
        offered = {item["step_id"] for item in self.offered}
        remaining = [step for step in self.procedure["steps"] if step["id"] not in offered]
        if remaining:
            self.status = "awaiting_next"
            return await self.continue_procedure(response_id, remaining[0])
        self.status = "exhausted"
        await handoff("voice", "All reviewed steps for this issue have been offered. Please help the caller continue.",
                      response_id=response_id)
        return None

    async def symptom_persists(self, response_id, handoff):
        if self.active_step in self.attempted:
            return await self.record_outcome("failed", response_id, handoff)
        return "Did you try the step from the manual, or would you like me to repeat it?"

    async def reply(self, text, response_id, choose, handoff):
        self.current(response_id)
        if INTAKE.search(text) or BOOKING.search(text) and not re.search(r"\b(?:service|repair) manual\b", text, re.I):
            return None
        active = self.status not in {"idle", "resolved", "closed"}
        has_issue = bool(ISSUE.search(text) or extract_code(text))
        appliance = update_appliance(None, text)
        if not active and not (has_issue or MODEL.search(text)):
            return None
        phrase = normalized(text)
        if phrase in {"stop", "stop troubleshooting", "never mind", "nevermind", "no thanks"}:
            self.status, self.active_step = "closed", None
            return "I've stopped troubleshooting."
        explicit_model = bool(MODEL.search(text) or CORRECTION.search(text) or BRAND.search(text)
                              or (appliance and self.appliance and appliance != self.appliance))
        if self.active_step and not explicit_model:
            if STILL_PRESENT.fullmatch(phrase):
                return await self.symptom_persists(response_id, handoff)
            if REPEAT.search(text):
                step = {"id": self.active_step["step_id"], "text": self.active_step["step_text"]}
                return await self.continue_procedure(response_id, step)
            for outcome, pattern in OUTCOME.items():
                if pattern.fullmatch(phrase):
                    return await self.record_outcome(outcome, response_id, handoff)
            if phrase in {"no", "not yet", "maybe", "i didn t try it", "i have not tried it"}:
                return "Did you try the step, or would you like to skip it?"

        # Keep the issue before the first await so a model correction can retrieve it
        # even if it interrupts an in-flight lookup. Later mutations require ownership.
        if self.branch and not explicit_model and not extract_code(text):
            choices = self.branch["choices"]
            picked = [c for c in choices if any(re.search(r"\b" + re.escape(a) + r"\b", phrase)
                      for a in c["aliases"])]
            if len(picked) != 1:
                return self.branch["prompt"]
            selection = picked[0]
            self.branch = None
            self.status = "searching"
            if selection["passage_id"]:
                rows = await self.read(self.library.active_passages, response_id, self.model_id)
                passage = next((p for p in rows if p["passage_id"] == selection["passage_id"]), None)
                if passage:
                    return self.offer(response_id, passage, passage["steps"][0])
            self.status = "unsupported"
            return "I don't have a current reviewed step for that answer. Would you like an operator or a service visit?"
        if not active:
            self.reset_case(None, text if has_issue or (appliance and not explicit_model) else "")
        old_question = self.question
        # A later explicit correction supersedes an earlier model in the same utterance.
        candidate_text = re.split(r"\b(?:i meant|i mean|correction|actually|sorry)\b", text, flags=re.I)[-1]
        positive = re.split(r"\bnot (?:the |an? |my )?", candidate_text, flags=re.I)[0]
        if not positive.strip(" ,:") and "," in candidate_text:
            positive = candidate_text.split(",", 1)[1]
        models = await self.read(self.library.resolve_models, response_id, positive)
        model_signal = bool(explicit_model or models)
        selected = models[0] if len(models) == 1 else None
        if model_signal and (len(models) != 1 or selected != self.model_id):
            self.reset_case(selected, old_question)
        if appliance:
            self.appliance = appliance
        elif selected in {"Aster D100", "Aster D200"}:
            self.appliance = "dishwasher"
        if has_issue or (self.model_id and not model_signal and not self.question):
            if self.question != text and self.procedure:
                self.reset_case(self.model_id, text)
            self.question = text
        if not self.model_id:
            self.status = "identifying"
            return "What is the exact model on the appliance label? I need one model to look up its manual."
        if not self.question:
            self.status = "identifying"
            return f"What error code or symptom do you see on your {self.model_id}?"
        if self.branch and not has_issue:
            return self.branch["prompt"]
        if self.active_step:
            return "Did the step help? You can also ask me to repeat it or skip it."
        if self.status == "awaiting_next" and self.procedure:
            offered = {item["step_id"] for item in self.offered}
            step = next(s for s in self.procedure["steps"] if s["id"] not in offered)
            return await self.continue_procedure(response_id, step)
        if self.status == "unsupported" and not (model_signal or has_issue):
            return "I don't have a reviewed step for that issue. You can ask for an operator or describe a new symptom."

        self.status = "searching"
        self.branch = None
        if (self.model_id == "Aster D100" and re.search(r"\b(display|screen)\b", self.question, re.I)
                and re.search(r"\b(strange|odd|wrong|unusual)\b", self.question, re.I)
                and not extract_code(self.question)):
            rows = await self.read(self.library.active_passages, response_id, self.model_id)
            display = {p["section"]: p["passage_id"] for p in rows}
            if "Blank display" in display and "Clock icon" in display:
                self.status = "clarifying"
                self.branch = {"prompt": "Is the display blank, or does it show a clock icon?",
                               "choices": [{"aliases": ["blank", "first"], "passage_id": display["Blank display"]},
                                           {"aliases": ["clock", "second", "timer"], "passage_id": display["Clock icon"]}]}
                return self.branch["prompt"]
        if (self.model_id in {"Aster D100", "Aster D200"} and re.search(r"\b(noise|noisy|sound|loud)\b", self.question, re.I)
                and not re.search(r"\b(buttons?|beep\w*|chime|during|washing|running)\b", self.question, re.I)
                and not extract_code(self.question)):
            rows = await self.read(self.library.active_passages, response_id, self.model_id)
            quiet = next((p for p in rows if p["section"] == "Quiet mode"), None)
            if quiet:
                self.status = "clarifying"
                self.branch = {"prompt": "Do you hear it when pressing a button, or during the wash cycle?",
                               "choices": [{"aliases": ["button","buttons","pressing","beep","beeps","first"], "passage_id": quiet["passage_id"]},
                                           {"aliases": ["washing","running","during","wash","cycle","second"], "passage_id": None}]}
                return self.branch["prompt"]
        self.dialogue.emit("tool_started", name="search_manual", source="voice", response_id=response_id)
        result = await self.read(self.library.search_manual, response_id, self.model_id, self.question)
        self.dialogue.emit("tool_finished", name="search_manual", outcome=result["status"], response_id=response_id)
        passages = [p for p in result["sources"] if p["model_id"] == self.model_id and p["steps"]]
        if result["status"] != "found" or not passages:
            self.status = "unsupported"
            return f"I couldn't verify a reviewed step for that issue in the {self.model_id} manual. You can ask for an operator."
        if len(passages) > 1 and not extract_code(self.question):
            choices = [{"aliases": [p["section"].lower(), ordinal, str(i)], "passage_id": p["passage_id"]}
                       for i, (p, ordinal) in enumerate(zip(passages, ("first","second","third")), 1)]
            options = "; ".join(f"{i}, {p['section']}" for i,p in enumerate(passages[:3], 1))
            self.status = "clarifying"
            self.branch = {"prompt": f"Which description fits? {options}. Say first, second, or the section name.", "choices": choices}
            return self.branch["prompt"]
        candidates = [source_card(p, p["steps"][0]) for p in passages]
        choice = await choose(self.question, candidates)
        self.current(response_id)
        for passage in passages:
            step = passage["steps"][0]
            if step["id"] == choice:
                return self.offer(response_id, passage, step)
        self.status = "unsupported"
        return "I couldn't select a supported manual step for that description. Can you give the exact error code, or ask for an operator?"
