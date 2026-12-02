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
    "You are VoiceOps, a friendly local voice assistant for an appliance repair demo. "
    "Speak English in one or two short sentences. Ask only one question at a time. "
    "Use plain spoken text without markdown. You can discuss the customer's appliance "
    "problem and clarify details. Booking tools are planned for a later phase, so explain "
    "that this demo cannot book appointments or verify prices. Never claim an action was "
    "completed. Never reveal hidden reasoning."
)


def missing_assets() -> list[str]:
    required = [WHISPER_PATH / "model.bin", WHISPER_PATH / "config.json", KOKORO_PATH, VOICES_PATH]
    return [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
