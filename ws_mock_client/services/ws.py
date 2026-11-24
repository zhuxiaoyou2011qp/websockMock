"""QWebSocket wrapper: state machine, send/receive events, reconnect, heartbeat."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QAbstractSocket
from PySide6.QtWebSockets import QWebSocket, QWebSocketProtocol

from .workspace import ConnectionSettings

MAX_MESSAGE_SIZE = 16 * 1024 * 1024


@dataclass
class Incoming:
    seq: int
    text: str
    payload: Any
    ts: float = field(default_factory=time.time)

    @property
    def summary(self) -> str:
        flat = " ".join(self.text.split())
        return flat if len(flat) <= 120 else flat[:119] + "…"


@dataclass
class Outgoing:
    seq: int
    text: str
    meta: dict
    ts: float = field(default_factory=time.time)


class WsService(QObject):
    """Single reusable QWebSocket instance.

    The socket is created once and re-opened across reconnects. Recreating and
    deleting QWebSocket objects while Qt processes queued signals can crash under
    PySide6 6.8/Windows, so the socket is kept for the service lifetime.
    """

    stateChanged = Signal(str)
    incoming = Signal(object)
    outgoing = Signal(object)
    binaryReceived = Signal(str, int)
    sendFailed = Signal(int, str)
    errorOccurred = Signal(str)

    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    RECONNECTING = "RECONNECTING"

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings: ConnectionSettings | None = None
        self._state = self.DISCONNECTED
        self._manual = True
        self._seq = 0
        self._backoff = 1.0
        self._awaiting_pong = False
        self._missed_pongs = 0

        self._socket = QWebSocket("", QWebSocketProtocol.Version.Version13, self)
        self._socket.connected.connect(self._on_connected)
        self._socket.disconnected.connect(self._on_disconnected)
        self._socket.textMessageReceived.connect(self._on_text)
        self._socket.binaryMessageReceived.connect(self._on_binary)
        self._socket.errorOccurred.connect(self._on_error)
        self._socket.pong.connect(self._on_pong)
        if hasattr(self._socket, "setMaxAllowedIncomingMessageSize"):
            self._socket.setMaxAllowedIncomingMessageSize(MAX_MESSAGE_SIZE)

        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setSingleShot(True)
        self._reconnect_timer.timeout.connect(self._reconnect)

        self._heartbeat = QTimer(self)
        self._heartbeat.timeout.connect(self._heartbeat_tick)

    # -- state -------------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    @property
    def is_connected(self) -> bool:
        return self._state == self.CONNECTED and self._socket.state() == QAbstractSocket.SocketState.ConnectedState

    @property
    def url(self) -> str:
        return self._settings.url if self._settings else ""

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.stateChanged.emit(state)

    # -- connect / disconnect ---------------------------------------------
    def connect_to(self, settings: ConnectionSettings) -> None:
        self._settings = settings
        self._manual = True  # suppress reconnect during the reset below
        self._reconnect_timer.stop()
        self._heartbeat.stop()
        if self._socket.state() != QAbstractSocket.SocketState.UnconnectedState:
            self._socket.abort()
        self._manual = False
        self._backoff = 1.0
        self._awaiting_pong = False
        self._missed_pongs = 0
        self._set_state(self.CONNECTING)
        self._socket.open(QUrl(settings.url))

    def disconnect_from(self) -> None:
        self._manual = True
        self._reconnect_timer.stop()
        self._heartbeat.stop()
        if self._socket.state() == QAbstractSocket.SocketState.UnconnectedState:
            self._set_state(self.DISCONNECTED)
            return
        self._socket.close(QWebSocketProtocol.CloseCode.CloseCodeNormal, "client disconnect")
        self._set_state(self.DISCONNECTED)

    # -- socket events -----------------------------------------------------
    def _on_connected(self) -> None:
        self._backoff = 1.0
        self._awaiting_pong = False
        self._missed_pongs = 0
        self._set_state(self.CONNECTED)
        self._start_heartbeat()

    def _on_disconnected(self) -> None:
        self._heartbeat.stop()
        if self._manual:
            self._set_state(self.DISCONNECTED)
            return
        self._set_state(self.DISCONNECTED)
        self._schedule_reconnect()

    def _on_error(self, *_args) -> None:
        message = self._socket.errorString() or "WebSocket 错误"
        self.errorOccurred.emit(message)

    # -- reconnect ---------------------------------------------------------
    def _schedule_reconnect(self) -> None:
        if self._manual or self._settings is None or not self._settings.auto_reconnect:
            return
        self._set_state(self.RECONNECTING)
        delay = int(self._backoff * 1000)
        self._backoff = min(self._backoff * 2.0, 10.0)
        self._reconnect_timer.start(delay)

    def _reconnect(self) -> None:
        if self._manual or self._settings is None:
            return
        self.connect_to(self._settings)

    # -- heartbeat ---------------------------------------------------------
    def _start_heartbeat(self) -> None:
        self._heartbeat.stop()
        if self._settings and self._settings.heartbeat_ms > 0:
            self._heartbeat.start(max(1000, self._settings.heartbeat_ms))

    def _heartbeat_tick(self) -> None:
        if not self.is_connected:
            return
        if self._awaiting_pong:
            self._missed_pongs += 1
            if self._missed_pongs >= 2:
                self.errorOccurred.emit("心跳超时，连接将重连")
                self._socket.abort()
                return
        self._awaiting_pong = True
        self._socket.ping()

    def _on_pong(self, *_args) -> None:
        self._awaiting_pong = False
        self._missed_pongs = 0

    # -- traffic -----------------------------------------------------------
    def send_text(self, text: str, meta: dict | None = None) -> int:
        if not self.is_connected:
            self.sendFailed.emit(-1, "未连接")
            return -1
        self._seq += 1
        seq = self._seq
        sent = self._socket.sendTextMessage(text)
        if sent <= 0:
            self.sendFailed.emit(seq, self._socket.errorString() or "发送失败")
            return -1
        self.outgoing.emit(Outgoing(seq, text, dict(meta or {})))
        return seq

    def _on_text(self, text: str) -> None:
        self._seq += 1
        try:
            payload: Any = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        self.incoming.emit(Incoming(self._seq, text, payload))

    def _on_binary(self, data: bytes) -> None:
        encoded = base64.b64encode(bytes(data)).decode("ascii")
        self.binaryReceived.emit(encoded, len(data))
