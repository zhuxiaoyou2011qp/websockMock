"""In-process QWebSocketServer used by integration tests and manual demos."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtNetwork import QHostAddress
from PySide6.QtWebSockets import QWebSocketServer


class FakeServer:
    """Small WebSocket server: records traffic, can echo, push and close."""

    def __init__(self, echo: bool = True) -> None:
        self.echo = echo
        self.server = QWebSocketServer("fake", QWebSocketServer.SslMode.NonSecureMode)
        if not self.server.listen(QHostAddress.LocalHost, 0):
            raise RuntimeError(f"cannot listen: {self.server.errorString()}")
        self.clients: list[Any] = []
        self.received: list[str] = []
        self.server.newConnection.connect(self._on_new_connection)

    @property
    def port(self) -> int:
        return self.server.serverPort()

    def _on_new_connection(self) -> None:
        client = self.server.nextPendingConnection()
        if client is None:
            return
        self.clients.append(client)
        client.textMessageReceived.connect(lambda text, sock=client: self._on_text(sock, text))
        client.disconnected.connect(lambda sock=client: self._forget(sock))

    def _on_text(self, client, text: str) -> None:
        self.received.append(text)
        if self.echo:
            client.sendTextMessage(text)

    def _forget(self, client) -> None:
        if client in self.clients:
            self.clients.remove(client)

    def send_text(self, text: str) -> None:
        for client in list(self.clients):
            client.sendTextMessage(text)

    def send_json(self, payload: Any) -> None:
        self.send_text(json.dumps(payload, ensure_ascii=False))

    def send_binary(self, data: bytes) -> None:
        for client in list(self.clients):
            client.sendBinaryMessage(data)

    def close_client(self) -> None:
        for client in list(self.clients):
            client.close()

    def close(self) -> None:
        for client in list(self.clients):
            try:
                client.close()
            except RuntimeError:
                pass
        self.clients.clear()
        self.server.close()
