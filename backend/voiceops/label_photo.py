"""Read a caller-selected appliance label in memory using Windows' local OCR."""
import base64
from io import BytesIO
import os
from pathlib import Path
import subprocess

from PIL import Image, ImageOps, UnidentifiedImageError

from voiceops.config import ROOT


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
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", str(ROOT / "scripts/read_label.ps1")], input=base64.b64encode(png.getvalue()),
                            capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError("Local Windows OCR is unavailable. Check the installed OCR language or say the model number.")
    return result.stdout.decode("utf-8-sig").strip()
