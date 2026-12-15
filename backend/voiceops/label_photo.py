"""Read a caller-selected appliance label in memory using Windows' local OCR."""
import base64
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess

from PIL import Image, ImageOps, UnidentifiedImageError

from voiceops.config import ROOT


def label_candidate(text, models):
    code_pattern = r"\b[EFHIUC][\s-]*\d{1,4}\b"
    codes = {re.sub(r"[\s-]", "", s).upper() for s in re.findall(code_pattern, text, re.I)}
    if len(models) > 1 or len(codes) > 1:
        raise ValueError("More than one model or code is visible. Crop the photo to one label or one code.")
    if not models and not re.fullmatch(r"\s*(?:(?:error(?:\s+code)?|code|fault)\s*[:#-]?\s*)?"
                                       + code_pattern + r"\s*", text, re.I):
        raise ValueError("No clear model or single display code was readable. Try a closer photo or say what you see.")
    return {"model_id": models[0] if models else None, "error_code": next(iter(codes), None)}


def confirmed_label_text(label):
    if not label["model_id"]:
        return f"The display shows code {label['error_code']}."
    text = f"My model is {label['model_id']}"
    return text + (f" and it shows {label['error_code']}." if label["error_code"] else ".")


def read_label(data):
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as img:
            if img.width * img.height > 24_000_000:
                raise ValueError("Choose a smaller label photo.")
            img.thumbnail((2400, 2400))
            png = BytesIO()
            ImageOps.exif_transpose(img).convert("RGB").save(png, format="PNG")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as err:
        raise ValueError("Choose a readable JPEG or PNG photo.") from err
    if os.name != "nt":
        raise RuntimeError("Local Windows OCR is unavailable on this platform. Say the model number instead.")
    system_root = os.environ.get("SystemRoot", "")
    powershell = Path(system_root) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not system_root or not powershell.is_file():
        raise RuntimeError("Local Windows OCR is unavailable. Check the installed OCR language or say the model number.")
    result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", str(ROOT / "scripts/read_label.ps1")], input=base64.b64encode(png.getvalue()),
                            capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError("Local Windows OCR is unavailable. Check the installed OCR language or say the model number.")
    return result.stdout.decode("utf-8-sig").strip()
