#!/usr/bin/env python3
"""Ping/Pong WebSocket server for manual client testing.

Start:
    .venv\\Scripts\\python.exe tools\\ping_pong_server.py --port 9001

App-level protocol (text frames):
    "ping"                    -> "pong"
    "ping abc"                -> "pong abc"
    {"type": "ping"}          -> {"type": "pong", "ts": ...}
    {"type":"ping","id":12}   -> {"type":"pong","id":12,"ts":...}
    other JSON / text         -> echo (unless --no-echo)

It also logs WebSocket protocol-level ping/pong frames when --ws-ping-ms is set.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWebSockets import QWebSocketServer


class PingPongServer:
    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 9001,
        echo: bool = True,
        ws_ping_ms: int = 0,
        quiet: bool = False,
    ) -> None:
        self.echo = echo
        self.quiet = quiet
        self.server = QWebSocketServer("ping-pong", QWebSocketServer.SslMode.NonSecureMode)
        address = self._address(host)
        if not self.server.listen(address, port):
            raise RuntimeError(f"listen failed on {host}:{port}: {self.server.errorString()}")
        self.clients: list = []
        self.server.newConnection.connect(self._on_new_connection)

        self._ping_timer: QTimer | None = None
        if ws_ping_ms > 0:
            self._ping_timer = QTimer()
            self._ping_timer.timeout.connect(self._send_protocol_ping)
            self._ping_timer.start(ws_ping_ms)

        self._log(f"listening on ws://{host}:{self.server.serverPort()}/")

    @staticmethod
    def _address(host: str) -> QHostAddress:
        if host in ("0.0.0.0", "*", ""):
            return QHostAddress(QHostAddress.SpecialAddress.Any)
        if host in ("::", "[::]"):
            return QHostAddress(QHostAddress.SpecialAddress.AnyIPv6)
        return QHostAddress(host)

    @property
    def port(self) -> int:
        return self.server.serverPort()

    # -- clients -----------------------------------------------------------
    def _on_new_connection(self) -> None:
        client = self.server.nextPendingConnection()
        if client is None:
            return
        self.clients.append(client)
        peer = f"{client.peerAddress().toString()}:{client.peerPort()}"
        client.disconnected.connect(lambda c=client: self._forget(c))
        client.textMessageReceived.connect(lambda text, c=client: self._on_text(c, text))
        client.pong.connect(lambda *_args, c=client: self._log(f"pong <- {peer} (protocol)"))
        self._log(f"connected: {peer}")

    def _forget(self, client) -> None:
        if client in self.clients:
            self.clients.remove(client)

    def _on_text(self, client, text: str) -> None:
        self._log(f"<- {text}")
        reply = self.reply_for(text)
        if reply is not None:
            client.sendTextMessage(reply)
            self._log(f"-> {reply}")
        elif self.echo:
            client.sendTextMessage(text)
            self._log(f"-> {text}")

    # -- protocol ----------------------------------------------------------
    @staticmethod
    def reply_for(text: str) -> str | None:
        raw = text.strip()
        lowered = raw.lower()
        if lowered == "ping":
            return "pong"
        if lowered.startswith("ping "):
            return "pong " + raw[5:].strip()

        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(payload, dict):
            return None
        type_name = payload.get("type", payload.get("instruct"))
        if not isinstance(type_name, str) or type_name.lower() != "ping":
            return None
        reply: dict = {"type": "pong", "ts": int(time.time() * 1000)}
        for key in ("id", "reqId", "data"):
            if key in payload:
                reply[key] = payload[key]
        return json.dumps(reply, ensure_ascii=False)

    def _send_protocol_ping(self) -> None:
        for client in list(self.clients):
            client.ping()

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        if self._ping_timer is not None:
            self._ping_timer.stop()
        for client in list(self.clients):
            try:
                client.close()
            except RuntimeError:
                pass
        self.clients.clear()
        self.server.close()

    def _log(self, message: str) -> None:
        if not self.quiet:
            print(message, flush=True)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="ping/pong WebSocket server")
    parser.add_argument("--host", default="0.0.0.0", help="bind address (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=9001, help="listen port (0 = random)")
    parser.add_argument("--no-echo", action="store_true", help="do not echo non-ping messages")
    parser.add_argument("--ws-ping-ms", type=int, default=0, help="send protocol ping every N ms (0 = off)")
    parser.add_argument("--quiet", action="store_true", help="do not print traffic")
    args = parser.parse_args(argv)

    app = QCoreApplication(sys.argv)
    try:
        server = PingPongServer(args.host, args.port, not args.no_echo, args.ws_ping_ms, args.quiet)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    signal.signal(signal.SIGINT, lambda *_args: app.quit())
    QTimer.singleShot(200, lambda: None)  # let Python signals run inside the Qt loop
    code = app.exec()
    server.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
