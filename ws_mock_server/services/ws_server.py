"""QWebSocketServer wrapper: listen, track multiple clients, send/receive."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QHostAddress
from PySide6.QtWebSockets import QWebSocket, QWebSocketProtocol, QWebSocketServer

MAX_MESSAGE_SIZE = 16 * 1024 * 1024


@dataclass
class ServerClient:
    client_id: str
    label: str
    address: str
    port: int


@dataclass
class Incoming:
    seq: int
    text: str
    payload: Any
    client_id: str
    client_label: str
    ts: float = field(default_factory=time.time)


@dataclass
class Outgoing:
    seq: int
    text: str
    meta: dict
    client_id: str
    client_label: str
    ts: float = field(default_factory=time.time)


class WsServer(QObject):
    stateChanged = Signal(str)
    clientConnected = Signal(object)
    clientDisconnected = Signal(object)
    incoming = Signal(object)
    outgoing = Signal(object)
    binaryReceived = Signal(str, str, int)
    sendFailed = Signal(str, str)
    errorOccurred = Signal(str)

    STOPPED = "STOPPED"
    LISTENING = "LISTENING"

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server = QWebSocketServer("ws-mock-server", QWebSocketServer.SslMode.NonSecureMode, self)
        self._server.newConnection.connect(self._on_new_connection)
        self._state = self.STOPPED
        self._sockets: dict[str, QWebSocket] = {}
        self._clients: dict[str, ServerClient] = {}
        self._retired: list[QWebSocket] = []
        self._client_seq = 0
        self._seq = 0
        self._host = ""
        self._port = 0

    # -- properties --------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def is_listening(self) -> bool:
        return self._state == self.LISTENING

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def clients(self) -> list[ServerClient]:
        return list(self._clients.values())

    def find_client(self, client_id: str) -> ServerClient | None:
        return self._clients.get(client_id)

    @staticmethod
    def _address(host: str) -> QHostAddress:
        if host in ("0.0.0.0", "*", ""):
            return QHostAddress(QHostAddress.SpecialAddress.Any)
        if host in ("::", "[::]"):
            return QHostAddress(QHostAddress.SpecialAddress.AnyIPv6)
        if host == "localhost":
            host = "127.0.0.1"
        return QHostAddress(host)

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.stateChanged.emit(state)

    # -- lifecycle ---------------------------------------------------------
    def listen(self, host: str, port: int) -> bool:
        if self._state == self.LISTENING:
            self.stop()
        address = self._address(host)
        if address.isNull():
            self.errorOccurred.emit(f"无效的监听地址: {host}")
            return False
        if not self._server.listen(address, int(port)):
            self.errorOccurred.emit(
                f"无法监听 {host}:{port}: {self._server.errorString()}"
            )
            return False
        self._host = host
        self._port = self._server.serverPort()
        self._set_state(self.LISTENING)
        return True

    def stop(self) -> None:
        if self._state == self.STOPPED and not self._sockets:
            return
        try:
            self._server.close()
        except RuntimeError:
            pass
        for client_id, socket in list(self._sockets.items()):
            client = self._clients.get(client_id)
            self._sockets.pop(client_id, None)
            self._clients.pop(client_id, None)
            try:
                socket.close(QWebSocketProtocol.CloseCode.CloseCodeNormal, "server stop")
            except RuntimeError:
                pass
            # 不立即 deleteLater：Qt 6.8/Windows 下在处理 queued 信号时删除 QWebSocket 会崩溃
            self._retired.append(socket)
            if client is not None:
                self.clientDisconnected.emit(client)
        self._set_state(self.STOPPED)

    # -- connections -------------------------------------------------------
    def _on_new_connection(self) -> None:
        socket = self._server.nextPendingConnection()
        if socket is None:
            return
        socket.setParent(self)
        if hasattr(socket, "setMaxAllowedIncomingMessageSize"):
            socket.setMaxAllowedIncomingMessageSize(MAX_MESSAGE_SIZE)
        self._client_seq += 1
        client_id = f"c{self._client_seq}"
        address = socket.peerAddress().toString()
        port = socket.peerPort()
        label = f"{address}:{port} (#{client_id})"
        client = ServerClient(client_id=client_id, label=label, address=address, port=port)
        self._sockets[client_id] = socket
        self._clients[client_id] = client
        socket.textMessageReceived.connect(lambda text, cid=client_id: self._on_text(cid, text))
        socket.binaryMessageReceived.connect(lambda data, cid=client_id: self._on_binary(cid, data))
        socket.disconnected.connect(lambda cid=client_id: self._on_disconnected(cid))
        socket.errorOccurred.connect(lambda _error, cid=client_id: self._on_socket_error(cid))
        self.clientConnected.emit(client)

    def _on_disconnected(self, client_id: str) -> None:
        socket = self._sockets.pop(client_id, None)
        client = self._clients.pop(client_id, None)
        if client is None:
            return
        if socket is not None:
            self._retired.append(socket)
        self.clientDisconnected.emit(client)

    def _on_socket_error(self, client_id: str) -> None:
        socket = self._sockets.get(client_id)
        client = self._clients.get(client_id)
        if socket is None or client is None:
            return
        message = socket.errorString() or "客户端连接错误"
        self.errorOccurred.emit(f"{client.label}: {message}")

    # -- traffic -----------------------------------------------------------
    def send_text(self, text: str, client_id: str | None = None, meta: dict | None = None) -> int:
        """Send to one client, or broadcast to all when client_id is None."""
        if client_id is None:
            targets = list(self._sockets.items())
            target_label = "全部客户端"
        else:
            socket = self._sockets.get(client_id)
            if socket is None:
                self.sendFailed.emit(client_id, "目标客户端不存在或已断开")
                return 0
            targets = [(client_id, socket)]
            target_label = self._clients[client_id].label if client_id in self._clients else client_id
        if not targets:
            self.sendFailed.emit(client_id or "", "没有已连接的客户端")
            return 0

        count = 0
        for cid, socket in targets:
            self._seq += 1
            seq = self._seq
            sent = socket.sendTextMessage(text)
            client = self._clients.get(cid)
            label = client.label if client else target_label
            if sent <= 0:
                self.sendFailed.emit(cid, socket.errorString() or "发送失败")
                continue
            self.outgoing.emit(Outgoing(seq, text, dict(meta or {}), cid, label))
            count += 1
        return count

    def _on_text(self, client_id: str, text: str) -> None:
        if client_id not in self._sockets:
            return
        self._seq += 1
        try:
            payload: Any = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        client = self._clients.get(client_id)
        self.incoming.emit(
            Incoming(
                seq=self._seq,
                text=text,
                payload=payload,
                client_id=client_id,
                client_label=client.label if client else client_id,
            )
        )

    def _on_binary(self, client_id: str, data: bytes) -> None:
        if client_id not in self._sockets:
            return
        client = self._clients.get(client_id)
        encoded = base64.b64encode(bytes(data)).decode("ascii")
        self.binaryReceived.emit(client_id, encoded, len(data))
