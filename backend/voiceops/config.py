"""Paths and local-only inference settings."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
LLM_URL = "http://127.0.0.1:8081/v1"
LLM_API_KEY = os.environ.get("VOICEOPS_LLM_API_KEY", "local")
WHISPER_PATH = MODELS / "whisper-small.en"
MULTILINGUAL_WHISPER_PATH = MODELS / "whisper-small"
KOKORO_PATH = MODELS / "kokoro-v1.0.onnx"
VOICES_PATH = MODELS / "voices-v1.0.bin"
WEB_DIST = ROOT / "apps" / "web" / "dist"

# Keep runtime caches inside the project and bound CPU inference parallelism.
os.environ.setdefault("HF_HOME", str(ROOT / "runtime" / "huggingface"))
os.environ.setdefault("OMP_NUM_THREADS", "4")

SYSTEM_PROMPT = (
    "You are VoiceOps, an appliance repair intake assistant in a local demo. "
    "Reply in plain spoken English, at most two short sentences and thirty words. "
    "Answer the customer's question directly. Ask at most one question, only when needed. "
    "The latest correction replaces earlier appliance details. Acknowledge corrections "
    "briefly; do not repeat abandoned replies or assume interrupted speech was heard. "
    "You have tools for demo service policy, availability, booking proposals and saved booking changes. "
    "Always use a tool for prices, policies, coverage, availability or preparing appointments. "
    "Never invent dates, prices, policies or booking confirmations. Only an application receipt proves a booking. "
    "Do not say a booking is confirmed unless the saved receipt is present. "
    "For booking requests without displayed slots, check availability first. "
    "For choosing a displayed slot, call prepare_booking with its number. "
    "To cancel or reschedule, first list_bookings, then select_booking with the displayed booking number and intent. "
    "When the workflow is reschedule, prepare_booking prepares the replacement time for the selected booking. "
    "Confirm cancellation and confirm reschedule are separate exact user commands handled by the application. "
    "The user must separately say confirm booking or use the on-screen confirmation button. "
    "You cannot confirm bookings yourself. Never reveal hidden reasoning. "
    "For an appliance-name question, answer with the current appliance from customer statements, "
    "or say that no appliance has been mentioned yet if it is unknown. "
    "Never invent, guess, or assume an appliance type or model name that the customer did not mention. "
    "Do not append an unrelated question or an offer to check to a direct answer."
)


def missing_assets(language="en") -> list[str]:
    model = WHISPER_PATH if language == "en" else MULTILINGUAL_WHISPER_PATH
    required = [model / name for name in ("model.bin", "config.json", "tokenizer.json")]
    required.extend((KOKORO_PATH, VOICES_PATH))
    return [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
