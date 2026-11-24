#!/usr/bin/env python3
"""Create a demo workspace for the WebSocket mock client.

    python tools/make_demo_workspace.py .pip-tmp/demo-ws --port 9001
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ws_mock_client.services.workspace import ConnectionSettings, Workspace, WorkspaceSettings  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="create a demo workspace")
    parser.add_argument("target", help="workspace folder to create")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9001)
    args = parser.parse_args(argv)

    root = Path(args.target)
    workspace = Workspace()
    workspace.create(root)
    settings = WorkspaceSettings(connection=ConnectionSettings(host=args.host, port=args.port))
    workspace.settings = settings

    sender = workspace.create_item(
        "sender",
        "getTaskList",
        {},
        extra={"ori": "ui", "dest": "robot", "id": "dfee111"},
    )
    reply = workspace.create_item(
        "reply",
        "getTaskList",
        {"data": {}},
        extra={"status": 0, "id": "", "type": "getTaskList"},
    )
    workspace.set_meta("reply", reply.name, enabled=True, echo=["id"], delayMs=0)

    timer = workspace.create_item(
        "timer",
        "uploadTimelyData",
        {"taskStatus": 0, "power": 49, "taskName": "定时推送"},
        extra={"duration": 1000, "ori": "robot", "dest": "ui", "type": "uploadTimelyData"},
    )
    workspace.set_meta("timer", timer.name, intervalMs=1000, enabled=False)

    workspace.save_settings()
    print(f"workspace created: {root}")
    print(f"sender: {sender.name}, reply: {reply.name}, timer: {timer.name}")
    print(f"target: {settings.connection.url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
