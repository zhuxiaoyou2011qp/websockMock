import json

from PySide6.QtCore import QUrl
from PySide6.QtWebSockets import QWebSocket

from ws_mock_server.controller import AppController


def connect_client(qtbot, port: int) -> tuple[QWebSocket, list[dict]]:
    client = QWebSocket()
    received: list[dict] = []

    def on_text(text: str) -> None:
        try:
            received.append(json.loads(text))
        except json.JSONDecodeError:
            received.append({"raw": text})

    client.textMessageReceived.connect(on_text)
    with qtbot.waitSignal(client.connected, timeout=3000):
        client.open(QUrl(f"ws://127.0.0.1:{port}/"))
    return client, received


def test_server_controller_auto_reply_and_proactive_send(qtbot, tmp_path):
    controller = AppController()
    client = None
    try:
        assert controller.create_workspace(tmp_path, "ws")
        reply = controller.create_item(
            "reply", "getTaskList", {"data": {}}, extra={"status": 0, "id": "", "type": "getTaskList"},
            meta={"enabled": True, "echo": ["id"], "delayMs": 0},
        )
        sender = controller.create_item(
            "sender", "notify", {"text": "hi"}, extra={"type": "notify"}
        )
        assert reply is not None and sender is not None

        assert controller.start_listening("127.0.0.1", 0)
        client, received = connect_client(qtbot, controller.server.port)
        qtbot.waitUntil(lambda: len(controller.clients()) == 1, timeout=3000)

        # 主动发送（广播给全部客户端）
        assert controller.send_ref(sender) is True
        qtbot.waitUntil(lambda: any(m.get("type") == "notify" for m in received), timeout=3000)

        # 自动应答：回复给发起请求的客户端
        client.sendTextMessage(json.dumps({"type": "getTaskList", "id": "srv-1", "data": {}}))
        qtbot.waitUntil(
            lambda: any(m.get("type") == "getTaskList" and m.get("id") == "srv-1" for m in received),
            timeout=3000,
        )

        entries = controller.log_model.entries()
        assert any(e.source == "manual" and e.direction == "out" for e in entries)
        assert any(e.source == "auto-reply" and e.direction == "out" for e in entries)
        assert any(e.direction == "in" and e.source == "recv" for e in entries)
    finally:
        if client is not None:
            client.close()
        controller.shutdown()


def test_server_controller_timer_sends_periodically(qtbot, tmp_path):
    controller = AppController()
    client = None
    try:
        assert controller.create_workspace(tmp_path, "ws")
        timer = controller.create_item(
            "timer", "uploadTimelyData", {"n": 1}, extra={"type": "uploadTimelyData"},
            meta={"intervalMs": 100, "enabled": False},
        )
        assert timer is not None
        assert controller.start_listening("127.0.0.1", 0)
        client, received = connect_client(qtbot, controller.server.port)
        qtbot.waitUntil(lambda: len(controller.clients()) == 1, timeout=3000)

        controller.set_timer_running(timer, True)
        qtbot.waitUntil(
            lambda: sum(1 for m in received if m.get("type") == "uploadTimelyData") >= 2,
            timeout=4000,
        )
        controller.set_timer_running(timer, False)
        assert any(e.source == "timer" and e.direction == "out" for e in controller.log_model.entries())
    finally:
        if client is not None:
            client.close()
        controller.shutdown()
