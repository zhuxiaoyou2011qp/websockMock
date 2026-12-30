import json

from PySide6.QtCore import QUrl
from PySide6.QtTest import QSignalSpy
from PySide6.QtWebSockets import QWebSocket

from ws_mock_server.services.ws_server import WsServer


def connect_client(qtbot, port: int) -> tuple[QWebSocket, list[str]]:
    client = QWebSocket()
    received: list[str] = []
    client.textMessageReceived.connect(received.append)
    with qtbot.waitSignal(client.connected, timeout=3000):
        client.open(QUrl(f"ws://127.0.0.1:{port}/"))
    return client, received


def test_listen_accept_client_and_echo(qtbot):
    server = WsServer()
    try:
        assert server.listen("127.0.0.1", 0)
        assert server.state == "LISTENING"
        client, received = connect_client(qtbot, server.port)
        try:
            qtbot.waitUntil(lambda: server.client_count == 1, timeout=3000)

            with qtbot.waitSignal(server.incoming, timeout=3000) as blocker:
                client.sendTextMessage('{"type":"hello","id":1}')
            incoming = blocker.args[0]
            assert incoming.payload == {"type": "hello", "id": 1}
            assert incoming.client_id in [c.client_id for c in server.clients()]

            outgoing_spy = QSignalSpy(server.outgoing)
            count = server.send_text('{"type":"pong"}', incoming.client_id)
            assert count == 1
            assert outgoing_spy.count() == 1
            assert outgoing_spy.at(0)[0].client_id == incoming.client_id
            qtbot.waitUntil(lambda: len(received) == 1, timeout=3000)
            assert json.loads(received[0]) == {"type": "pong"}
        finally:
            client.close()
    finally:
        server.stop()


def test_broadcast_and_single_client_target(qtbot):
    server = WsServer()
    try:
        assert server.listen("127.0.0.1", 0)
        c1, r1 = connect_client(qtbot, server.port)
        c2, r2 = connect_client(qtbot, server.port)
        try:
            qtbot.waitUntil(lambda: server.client_count == 2, timeout=3000)
            ids = [c.client_id for c in server.clients()]

            assert server.send_text("all", None) == 2
            qtbot.waitUntil(lambda: len(r1) == 1 and len(r2) == 1, timeout=3000)
            assert r1[0] == "all" and r2[0] == "all"

            target = ids[0]
            assert server.send_text("one", target) == 1
            qtbot.waitUntil(lambda: len(r1) == 2, timeout=3000)
            qtbot.wait(100)
            assert r1[1] == "one"
            assert len(r2) == 1
        finally:
            c1.close()
            c2.close()
    finally:
        server.stop()


def test_stop_closes_clients(qtbot):
    server = WsServer()
    assert server.listen("127.0.0.1", 0)
    client, _received = connect_client(qtbot, server.port)
    qtbot.waitUntil(lambda: server.client_count == 1, timeout=3000)
    with qtbot.waitSignal(client.disconnected, timeout=3000):
        server.stop()
    assert server.state == "STOPPED"
    assert server.client_count == 0


def test_send_without_clients_fails(qtbot):
    server = WsServer()
    try:
        assert server.listen("127.0.0.1", 0)
        spy = []
        server.sendFailed.connect(lambda cid, reason: spy.append((cid, reason)))
        assert server.send_text("x", None) == 0
        assert spy and "客户端" in spy[0][1]
    finally:
        server.stop()
