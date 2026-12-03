"""Real process-crash checks in an isolated schema; never edits application bookings."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from voiceops.bookings import BookingStore
from voiceops.database import connection_options, start_database, stop_database

ROOT = Path(__file__).resolve().parents[1]


def isolated_store(schema):
    if not re.fullmatch(r"recovery_eval_[a-f0-9]{32}", schema):
        raise ValueError("An isolated evaluation schema is required.")
    options = connection_options()
    return BookingStore(lambda: psycopg.connect(**{**options, "options": options["options"] + f" -c search_path={schema}"}, row_factory=dict_row))


def child(schema, stage, proposal_id):
    store = isolated_store(schema)
    if stage == "after_accept":
        store.accept("crash-eval", proposal_id, 1)
        os._exit(71)
    if stage == "before_commit":
        class CrashStore(BookingStore):
            def _apply_operation(self, conn, proposal):
                super()._apply_operation(conn, proposal)
                os._exit(72)  # No commit and no Python cleanup: PostgreSQL must roll back.
        CrashStore(store.connect).execute_operation(proposal_id)
    elif stage == "after_commit":
        store.execute_operation(proposal_id)
        os._exit(73)  # The caller never receives the successful result.
    elif stage == "recover":
        store.recover_pending()


def main():
    started = start_database()
    schema = "recovery_eval_" + uuid4().hex
    output = ROOT / "runtime/recovery-evaluation"
    output.mkdir(parents=True, exist_ok=True)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "passed": False, "checks": []}
    with psycopg.connect(**connection_options()) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        store = isolated_store(schema)
        store.initialize()
        def run(stage, draft, code=0):
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", stage,
                                     "--schema", schema, "--proposal", draft["proposal_id"]],
                                    capture_output=True, text=True, timeout=30,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            assert result.returncode == code, (stage, result.returncode, result.stderr[-1000:])
        def prepare():
            return store.propose("crash-eval", 1, store.available("oven", "central")[0]["slot_id"], "central")
        draft = prepare()
        run("after_accept", draft, 71)
        assert store.operation(draft["proposal_id"])["status"] == "pending" and store.recent() == []
        run("recover", draft)
        assert store.operation(draft["proposal_id"])["status"] == "succeeded" and len(store.recent()) == 1
        report["checks"].append("accepted confirmation survives process exit before execution")
        for kind in ("book", "reschedule", "cancel"):
            if kind == "book":
                draft, original = prepare(), None
            else:
                original = next(b for b in store.recent() if b["status"] == "active")
                target = store.available("oven", "central")[0]["slot_id"] if kind == "reschedule" else None
                draft = store.propose_change("crash-eval", 1, kind, original["booking_id"], original["booking_revision"], target)
            store.accept("crash-eval", draft["proposal_id"], 1)
            before = store.recent()
            run("before_commit", draft, 72)
            assert store.operation(draft["proposal_id"])["status"] == "pending"
            assert store.recent() == before, f"{kind}: uncommitted mutation survived a crash"
            run("recover", draft)
            terminal = store.operation(draft["proposal_id"])
            assert terminal["status"] == "succeeded"
            assert store.execute_operation(draft["proposal_id"]) == terminal
            if original:
                assert store.booking(original["booking_id"])["booking_revision"] == original["booking_revision"] + 1
            report["checks"].append(f"{kind}: crash after SQL mutation rolls back and restart applies once")
        draft = prepare()
        store.accept("crash-eval", draft["proposal_id"], 1)
        run("after_commit", draft, 73)
        committed = store.operation(draft["proposal_id"])
        assert committed["status"] == "succeeded"
        count = len(store.recent())
        run("recover", draft)
        assert store.execute_operation(draft["proposal_id"]) == committed and len(store.recent()) == count
        report["checks"].append("lost post-commit acknowledgment resolves to the original receipt without duplicate write")
        report["passed"] = True
    finally:
        with psycopg.connect(**connection_options()) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        if started:
            stop_database()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", choices=["after_accept", "before_commit", "after_commit", "recover"])
    parser.add_argument("--schema")
    parser.add_argument("--proposal")
    args = parser.parse_args()
    if args.child:
        child(args.schema, args.child, args.proposal)
    else:
        main()
