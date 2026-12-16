"""An isolated local PostgreSQL cluster; never modifies the system cluster."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

import psycopg
from psycopg.rows import dict_row

from voiceops.config import ROOT

RUNTIME = ROOT / "runtime" / "postgres"
DATA = RUNTIME / "data"
CREDENTIALS = RUNTIME / "connection.json"
PORT = 55432


def pg_bin():
    configured = os.environ.get("VOICEOPS_PG_BIN")
    path = Path(configured) if configured else Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL/18/bin"
    if not (path / "pg_ctl.exe").is_file():
        raise RuntimeError("Install PostgreSQL 18, or set VOICEOPS_PG_BIN to its bin directory. See docs/phase3.md.")
    return path


def command(name, *args, check=True):
    # A daemon can inherit PIPE handles on Windows and keep communicate() waiting
    # for EOF after pg_ctl exits. A temporary output file has no such dependency.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output:
        result = subprocess.run([str(pg_bin() / f"{name}.exe"), *map(str, args)],
                                stdout=output, stderr=subprocess.STDOUT, timeout=90,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        output.seek(0)
        if check and result.returncode:
            raise RuntimeError(f"PostgreSQL {name} failed: {output.read()[-2000:]}")
        return result


def _database_url():
    return (os.environ.get("VOICEOPS_DATABASE_URL") or os.environ.get("DATABASE_URL") or "").strip()


def connection_options():
    url = _database_url()
    if url:
        return {"conninfo": url, "connect_timeout": 5,
                "options": "-c statement_timeout=5000 -c lock_timeout=2000"}
    if not CREDENTIALS.exists():
        raise RuntimeError("Database is not initialized. Run scripts/setup_database.py.")
    credentials = json.loads(CREDENTIALS.read_text(encoding="utf-8"))
    return {"host": "127.0.0.1", "port": PORT, "dbname": "voiceops", "user": "voiceops",
            "password": credentials["password"], "connect_timeout": 3,
            "options": "-c statement_timeout=5000 -c lock_timeout=2000"}


def connect():
    return psycopg.connect(**connection_options(), row_factory=dict_row)


def start_database():
    """Return whether this call started the project-owned cluster."""
    if _database_url() or os.environ.get("VOICEOPS_EXTERNAL_POSTGRES", "").strip() == "1":
        with connect() as conn:
            conn.execute("SELECT 1")
        return False
    # Another local process may own pg_ctl's OS handles. Verify the authenticated
    # cluster over its normal connection before trying to launch a second server.
    if CREDENTIALS.exists():
        try:
            with connect() as conn:
                directory = conn.execute("SHOW data_directory").fetchone()["data_directory"]
        except psycopg.OperationalError:
            pass
        else:
            if Path(directory).resolve() != DATA.resolve():
                raise RuntimeError("The configured database port belongs to a different cluster.")
            return False
    pg_bin()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if not CREDENTIALS.exists():
        if DATA.exists():
            raise RuntimeError("Database credentials are missing. Restore runtime/postgres/connection.json; do not reset existing data.")
        CREDENTIALS.write_text(json.dumps({"password": secrets.token_urlsafe(32)}), encoding="utf-8")
    if not (DATA / "PG_VERSION").exists():
        password_file = RUNTIME / "init-password.tmp"
        try:
            password_file.write_text(json.loads(CREDENTIALS.read_text())["password"], encoding="utf-8")
            command("initdb", "-D", DATA, "-U", "voiceops", "--auth=scram-sha-256",
                    "--pwfile", password_file, "--encoding=UTF8", "--locale=C")
        finally:
            password_file.unlink(missing_ok=True)
    if command("pg_ctl", "-D", DATA, "status", check=False).returncode == 0:
        return False
    command("pg_ctl", "-D", DATA, "-l", RUNTIME / "server.log", "-o",
            f"-h 127.0.0.1 -p {PORT} -c max_connections=20 -c shared_buffers=64MB", "-w", "start")
    try:
        options = {**connection_options(), "dbname": "postgres"}
        with psycopg.connect(**options, autocommit=True) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname='voiceops'").fetchone():
                conn.execute("CREATE DATABASE voiceops")
    except BaseException:
        stop_database()
        raise
    return True


def stop_database():
    command("pg_ctl", "-D", DATA, "-m", "fast", "-w", "stop")


def healthy():
    try:
        with connect() as conn:
            return conn.execute("SELECT count(*) AS n FROM services").fetchone()["n"] > 0
    except (psycopg.Error, OSError, RuntimeError, ValueError):
        return False
