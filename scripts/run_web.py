"""Run the standalone Phase 5 caregiver dashboard & tablet web bridge without live audio.

Useful when reviewing SQLite summaries, memory candidates, and assessment scores
while the voice assistant engine is stopped.

Usage:
    uv run python scripts/run_web.py
    uv run python scripts/run_web.py --host 0.0.0.0 --port 8765
"""

from __future__ import annotations

import argparse
import signal
import time
from pathlib import Path

from care_assistant.core.config import load_settings
from care_assistant.display.web import WebBridgeState
from care_assistant.memory.sqlite_store import SQLiteMemoryStore
from care_assistant.web.server import LocalWebBridgeServer


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local caregiver dashboard web bridge.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--host", type=str, default=None, help="Bind host (override WEB_HOST).")
    parser.add_argument("--port", type=int, default=None, help="Bind port (override WEB_PORT).")
    parser.add_argument("--db", type=Path, default=None, help="Override SQLITE_DB_PATH.")
    parser.add_argument("--static-dir", type=Path, default=Path("dist"), help="Built web app folder.")
    args = parser.parse_args()

    settings = load_settings(env_file=args.env_file)
    db_path = args.db or settings.sqlite_db_path
    store = SQLiteMemoryStore(db_path)
    store.initialize()

    host = args.host or settings.web_host
    port = args.port if args.port is not None else settings.web_port
    bridge_state = WebBridgeState(app_name=settings.app_name)
    server = LocalWebBridgeServer(
        host=host,
        port=port,
        bridge_state=bridge_state,
        store=store,
        static_dir=args.static_dir,
    )
    server.start()
    print(f"Caregiver dashboard: {server.url}")
    print(f"Patient tablet view: {server.url}/?view=tablet&kiosk=1")
    print("Press Ctrl+C to stop.")

    stop = False

    def _handle_signal(_sig: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    try:
        while not stop:
            time.sleep(0.25)
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
