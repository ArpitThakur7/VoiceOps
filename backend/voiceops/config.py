"""Paths and local-only inference settings."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"
LLM_URL = "http://127.0.0.1:8081/v1"
LLM_API_KEY = os.environ.get("VOICEOPS_LLM_API_KEY", "local")
WHISPER_PATH = MODELS / "whisper-small.en"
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
    "Your only capability is conversation. You cannot check records, look up models, "
    "book appointments, verify prices or perform actions. Never offer to check anything. "
    "Instead, ask the customer for missing details. Never reveal hidden reasoning. "
    "For an appliance-name question, a suitable answer is: 'Your dishwasher.' "
    "For an unknown detail, a suitable question is: 'What brand is your oven?' "
    "Do not append an unrelated question or an offer to check to a direct answer."
)


def missing_assets() -> list[str]:
    required = [WHISPER_PATH / "model.bin", WHISPER_PATH / "config.json", KOKORO_PATH, VOICES_PATH]
    return [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
