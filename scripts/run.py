"""Run the local model server and web application, and clean up both on exit."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from voiceops.bookings import BookingStore
from voiceops.database import start_database, stop_database

ROOT = Path(__file__).resolve().parents[1]


def wait_ready(url, process, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Process exited with code {process.returncode}. See runtime/logs.")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(1)
    raise TimeoutError(f"Startup timed out for {url}. See runtime/logs.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    binaries = list((ROOT / "runtime" / "llama").rglob("llama-server.exe"))
    model = ROOT / "models" / "Qwen3-4B-Q4_K_M.gguf"
    if not binaries or not model.is_file() or not (ROOT / "apps/web/dist/index.html").exists():
        raise SystemExit("Setup is incomplete. Run .\\setup.ps1 first.")
    log_dir = ROOT / "runtime/logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    processes = []
    database_started = False
    child_env = os.environ.copy()
    child_env["HF_HUB_OFFLINE"] = "1"
    child_env["TRANSFORMERS_OFFLINE"] = "1"
    child_env["VOICEOPS_LLM_API_KEY"] = secrets.token_urlsafe(32)
    child_env["LLAMA_API_KEY"] = child_env["VOICEOPS_LLM_API_KEY"]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    with (log_dir / "llama.log").open("w", encoding="utf-8") as llama_log, (log_dir / "backend.log").open("w", encoding="utf-8") as backend_log:
        try:
            print("Starting the local demo database...", flush=True)
            database_started = start_database()
            BookingStore().initialize()
            llm = subprocess.Popen([
                str(binaries[0]), "-m", str(model), "--host", "127.0.0.1", "--port", "8081",
                "--alias", "voiceops", "-ngl", "99", "-c", "4096", "--parallel", "1",
                "--jinja", "--chat-template-kwargs", json.dumps({"enable_thinking": False}),
                "--cors-origins", "localhost",
            ], cwd=binaries[0].parent, env=child_env, stdout=llama_log, stderr=subprocess.STDOUT, creationflags=flags)
            processes.append(llm)
            print("Loading Qwen on the GPU...", flush=True)
            wait_ready("http://127.0.0.1:8081/health", llm)
            backend = subprocess.Popen([
                sys.executable, "-m", "uvicorn", "voiceops.server:app", "--host", "127.0.0.1", "--port", "8080",
            ], cwd=ROOT, env=child_env, stdout=backend_log, stderr=subprocess.STDOUT, creationflags=flags)
            processes.append(backend)
            wait_ready("http://127.0.0.1:8080/api/status", backend)
            print("VoiceOps is ready at http://127.0.0.1:8080. Press Ctrl+C to stop.", flush=True)
            if not args.no_browser:
                webbrowser.open("http://127.0.0.1:8080")
            while llm.poll() is None and backend.poll() is None:
                time.sleep(1)
            raise RuntimeError("A VoiceOps process stopped. See runtime/logs.")
        except KeyboardInterrupt:
            print("Stopping VoiceOps...", flush=True)
        finally:
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            if database_started:
                stop_database()


if __name__ == "__main__":
    main()
