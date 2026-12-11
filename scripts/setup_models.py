"""Download the pinned local models and Windows CUDA runtime into this project."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HOME", str(ROOT / "runtime" / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
MODEL_REPO = "Qwen/Qwen3-4B-GGUF"
MODEL_REVISION = "bc640142c66e1fdd12af0bd68f40445458f3869b"
MODEL_NAME = "Qwen3-4B-Q4_K_M.gguf"
RELEASE = "b12921"
WHISPER_REVISION = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
RUNTIME_FILES = {
    "llama-b12921-bin-win-cuda-12.4-x64.zip": "add56ee19675cf7622dfcbe246a8ce2fbb25f8c3a09794f13c07a1eb67af670a",
    "cudart-llama-bin-win-cuda-12.4-x64.zip": "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
}


def download(url: str, target: Path, expected_sha: str | None = None):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        with target.open("rb") as source:
            actual = hashlib.file_digest(source, "sha256").hexdigest()
        if expected_sha is None or actual == expected_sha:
            print(f"Available: {target.name}", flush=True)
            return
    partial = target.with_suffix(target.suffix + ".part")
    print(f"Downloading: {target.name}", flush=True)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=45) as response, partial.open("wb") as output:
                expected_length = response.headers.get("Content-Length")
                shutil.copyfileobj(response, output, length=1024 * 1024)
            if expected_length and partial.stat().st_size != int(expected_length):
                raise ConnectionError(f"Incomplete download for {target.name}")
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
            print(f"Retrying: {target.name}", flush=True)
            time.sleep(2)
    with partial.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if expected_sha and actual != expected_sha:
        raise RuntimeError(f"Checksum mismatch for {target.name}")
    partial.replace(target)
    print(f"Downloaded: {target.name}", flush=True)


def setup_llm():
    url = f"https://huggingface.co/api/models/{MODEL_REPO}/revision/{MODEL_REVISION}?blobs=true"
    with urllib.request.urlopen(url, timeout=30) as response:
        metadata = json.load(response)
    file = next(f for f in metadata["siblings"] if f["rfilename"] == MODEL_NAME)
    download(f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{MODEL_NAME}",
             ROOT / "models" / MODEL_NAME, file["lfs"]["sha256"])


def setup_runtime():
    destination = ROOT / "runtime" / "llama"
    destination.mkdir(parents=True, exist_ok=True)
    for name, checksum in RUNTIME_FILES.items():
        archive = ROOT / "runtime" / "downloads" / name
        download(f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/{name}", archive, checksum)
        with zipfile.ZipFile(archive) as source:
            for member in source.infolist():
                if not (destination / member.filename).resolve().is_relative_to(destination.resolve()):
                    raise RuntimeError("Invalid runtime archive path")
            source.extractall(destination)


def setup_whisper():
    from huggingface_hub import snapshot_download
    repo = "Systran/faster-whisper-small.en"
    destination = ROOT / "models" / "whisper-small.en"
    if all((destination / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json")):
        print("Whisper model is ready", flush=True)
        return
    try:
        cached = Path(snapshot_download(repo, revision=WHISPER_REVISION, local_files_only=True))
        if not (cached / "model.bin").is_file():
            raise FileNotFoundError("Cached model is incomplete")
        shutil.copytree(cached, destination, dirs_exist_ok=True)
        print("Copied existing Whisper model into project", flush=True)
    except (FileNotFoundError, OSError):
        snapshot_download(repo, revision=WHISPER_REVISION, local_dir=destination,
                          allow_patterns=["*.json", "*.txt", "model.bin"])


def setup_kokoro():
    prefix = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
    assets = {
        "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
        "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    }
    for name, checksum in assets.items():
        download(prefix + name, ROOT / "models" / name, checksum)


def setup_multilingual_whisper():
    revision = "536b0662742c02347bc0e980a01041f333bce120"
    base = f"https://huggingface.co/Systran/faster-whisper-small/resolve/{revision}/"
    files = {"model.bin": "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
             "config.json": None, "tokenizer.json": None, "vocabulary.txt": None}
    for name, digest in files.items():
        download(base + name, ROOT / "models/whisper-small" / name, digest)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fn) for fn in (setup_whisper, setup_multilingual_whisper, setup_kokoro, setup_llm, setup_runtime)]
        for future in futures:
            future.result()
    print("Local models and runtime are ready.", flush=True)
