#!/usr/bin/env python3
"""Standalone fake WebSocket server for manual client testing.

Examples:
    python tools/fake_ws_server.py --port 9001
    python tools/fake_ws_server.py --port 9001 --push-ms 2000
    python tools/fake_ws_server.py --port 9001 --request '{"type":"getTaskList","id":"srv-1","data":{}}'
"""

from __future__ import annotations

import argparse
import json
import sys

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWebSockets import QWebSocketServer


class Server:
    def __init__(self, port: int, echo: bool, push_ms: int, request: str | None) -> None:
        self.echo = echo
        self.request = request
        self.server = QWebSocketServer("fake-ws", QWebSocketServer.SslMode.NonSecureMode)
        if not self.server.listen(QHostAddress.Any, port):
            raise SystemExit(f"无法监听端口 {port}: {self.server.errorString()}")
        self.clients: list = []
        self.server.newConnection.connect(self._on_new_connection)
        print(f"listening on ws://0.0.0.0:{self.server.serverPort()}")
        if push_ms > 0:
            self.push_timer = QTimer()
            self.push_timer.timeout.connect(self._push)
            self.push_timer.start(push_ms)

    def _on_new_connection(self) -> None:
        client = self.server.nextPendingConnection()
        if client is None:
            return
        self.clients.append(client)
        client.disconnected.connect(lambda c=client: self.clients.remove(c) if c in self.clients else None)
        client.textMessageReceived.connect(lambda text, c=client: self._on_text(c, text))
        print(f"client connected: {client.peerAddress().toString()}:{client.peerPort()}")
        if self.request:
            QTimer.singleShot(500, lambda c=client: self._send(c, self.request))

    def _on_text(self, client, text: str) -> None:
        print(f"<- {text}")
        if self.echo:
            self._send(client, text)

    def _send(self, client, text: str) -> None:
        client.sendTextMessage(text)
        print(f"-> {text}")

    def _push(self) -> None:
        payload = {
            "duration": 1000,
            "ori": "robot",
            "dest": "ui",
            "type": "uploadTimelyData",
            "data": {"taskStatus": 0, "power": 49, "taskName": "定时推送"},
        }
        for client in list(self.clients):
            self._send(client, json.dumps(payload, ensure_ascii=False))

    def close(self) -> None:
        for client in list(self.clients):
            try:
                client.close()
            except RuntimeError:
                pass
        self.clients.clear()
        self.server.close()


def parse_duration(text: str) -> int:
    """Parse 300 / 300s / 5m / 1h into seconds."""
    value = text.strip().lower()
    units = {"s": 1, "m": 60, "h": 3600}
    if value and value[-1] in units:
        return int(float(value[:-1]) * units[value[-1]])
    return int(float(value))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="fake WebSocket server")
    parser.add_argument("--port", type=int, default=9001)
    parser.add_argument("--no-echo", action="store_true")
    parser.add_argument("--push-ms", type=int, default=0, help="push a sample message every N ms (0 = off)")
    parser.add_argument("--request", default=None, help="JSON sent to a client 500ms after connect")
    parser.add_argument(
        "--duration",
        type=parse_duration,
        default=0,
        metavar="SECONDS",
        help="stop automatically after N seconds; accepts 300, 300s, 5m, 1h (0 = forever)",
    )
    args = parser.parse_args(argv)

    app = QCoreApplication(sys.argv)
    server = Server(args.port, not args.no_echo, args.push_ms, args.request)
    if args.duration > 0:
        print(f"will stop after {args.duration}s")
        QTimer.singleShot(args.duration * 1000, app.quit)
    try:
        return app.exec()
    finally:
        server.close()


if __name__ == "__main__":
    raise SystemExit(main())
