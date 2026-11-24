import base64
import json

from PySide6.QtTest import QSignalSpy

from ws_mock_client.services.workspace import ConnectionSettings
from ws_mock_client.services.ws import WsService

from .support.fake_server import FakeServer


def connect(qtbot, service: WsService, server: FakeServer, auto_reconnect: bool = False):
    settings = ConnectionSettings(
        host="127.0.0.1",
        port=server.port,
        heartbeat_ms=0,
        auto_reconnect=auto_reconnect,
        connect_timeout_ms=3000,
    )
    with qtbot.waitSignal(service.stateChanged, timeout=5000, check_params_cb=lambda state: state == "CONNECTED"):
        service.connect_to(settings)
    qtbot.waitUntil(lambda: bool(server.clients), timeout=3000)


def test_connect_send_and_receive(qtbot):
    server = FakeServer(echo=True)
    service = WsService()
    try:
        connect(qtbot, service, server)
        with qtbot.waitSignal(service.incoming, timeout=3000) as blocker:
            service.send_text('{"type":"ping"}')
        incoming = blocker.args[0]
        assert incoming.payload == {"type": "ping"}
    finally:
        service.disconnect_from()
        server.close()


def test_send_when_disconnected(qtbot):
    service = WsService()
    spy = QSignalSpy(service.sendFailed)
    seq = service.send_text("{}")
    assert seq == -1
    assert spy.count() == 1
    assert spy.at(0)[0] == -1
    assert "未连接" in spy.at(0)[1]


def test_binary_message_is_reported(qtbot):
    server = FakeServer(echo=False)
    service = WsService()
    try:
        connect(qtbot, service, server)
        with qtbot.waitSignal(service.binaryReceived, timeout=3000) as blocker:
            server.send_binary(b"\x01\x02\x03")
        encoded, length = blocker.args
        assert base64.b64decode(encoded) == b"\x01\x02\x03"
        assert length == 3
    finally:
        service.disconnect_from()
        server.close()


def test_server_close_triggers_reconnecting_state(qtbot):
    server = FakeServer(echo=False)
    service = WsService()
    try:
        connect(qtbot, service, server, auto_reconnect=True)
        with qtbot.waitSignal(
            service.stateChanged, timeout=5000, check_params_cb=lambda state: state == "RECONNECTING"
        ):
            server.close_client()
    finally:
        service.disconnect_from()
        server.close()


def test_auto_reconnect_succeeds(qtbot):
    server = FakeServer(echo=False)
    service = WsService()
    try:
        connect(qtbot, service, server, auto_reconnect=True)
        with qtbot.waitSignal(
            service.stateChanged, timeout=8000, check_params_cb=lambda state: state == "CONNECTED"
        ):
            server.close_client()
        qtbot.waitUntil(lambda: bool(server.clients), timeout=3000)
        assert service.is_connected
    finally:
        service.disconnect_from()
        server.close()


def test_socket_can_be_reopened_after_disconnect(qtbot):
    server = FakeServer(echo=False)
    service = WsService()
    try:
        connect(qtbot, service, server, auto_reconnect=False)
        service.disconnect_from()
        qtbot.waitUntil(lambda: service.state == "DISCONNECTED", timeout=2000)
        with qtbot.waitSignal(
            service.stateChanged, timeout=5000, check_params_cb=lambda state: state == "CONNECTED"
        ):
            service.connect_to(
                ConnectionSettings(host="127.0.0.1", port=server.port, heartbeat_ms=0, auto_reconnect=False)
            )
        qtbot.waitUntil(lambda: len(server.clients) >= 1, timeout=3000)
        assert service.is_connected
    finally:
        service.disconnect_from()
        server.close()


def test_non_connected_send_does_not_raise():
    service = WsService()
    assert service.send_text("{}") == -1
    assert service.is_connected is False
