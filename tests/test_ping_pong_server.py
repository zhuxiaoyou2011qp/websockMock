import json

from PySide6.QtCore import QUrl
from PySide6.QtWebSockets import QWebSocket

from tools.ping_pong_server import PingPongServer


def test_reply_for_plain_ping():
    assert PingPongServer.reply_for("ping") == "pong"
    assert PingPongServer.reply_for("PING") == "pong"
    assert PingPongServer.reply_for("ping abc") == "pong abc"


def test_reply_for_json_ping_echoes_id():
    reply = json.loads(PingPongServer.reply_for('{"type":"ping","id":12,"data":{"a":1}}'))
    assert reply["type"] == "pong"
    assert reply["id"] == 12
    assert reply["data"] == {"a": 1}
    assert isinstance(reply["ts"], int)


def test_reply_for_other_message():
    assert PingPongServer.reply_for("hello") is None
    assert PingPongServer.reply_for('{"type":"getName"}') is None


def test_server_answers_ping(qtbot):
    server = PingPongServer(host="127.0.0.1", port=0, echo=False, quiet=True)
    client = QWebSocket()
    received: list[str] = []
    client.textMessageReceived.connect(received.append)
    try:
        with qtbot.waitSignal(client.connected, timeout=3000):
            client.open(QUrl(f"ws://127.0.0.1:{server.port}/"))
        client.sendTextMessage("ping")
        qtbot.waitUntil(lambda: bool(received), timeout=3000)
        assert received[0] == "pong"

        client.sendTextMessage('{"type":"ping","id":7}')
        qtbot.waitUntil(lambda: len(received) >= 2, timeout=3000)
        reply = json.loads(received[1])
        assert reply["type"] == "pong"
        assert reply["id"] == 7
    finally:
        client.close()
        server.close()
