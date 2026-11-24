import json

from ws_mock_client.controller import AppController
from ws_mock_client.services.ws import WsService

from .support.fake_server import FakeServer


def test_controller_end_to_end(qtbot, tmp_path):
    server = FakeServer(echo=False)
    controller = AppController()
    try:
        assert controller.create_workspace(tmp_path, "ws")

        settings = controller.connection_settings()
        settings.port = server.port
        settings.auto_reconnect = False
        settings.heartbeat_ms = 0
        controller.update_connection_settings(settings)

        sender = controller.create_item(
            "sender", "getTaskList", {}, extra={"ori": "ui", "dest": "robot", "id": "dfee111"}
        )
        controller.create_item(
            "reply",
            "getTaskList",
            {"data": {}},
            extra={"status": 0, "id": "", "type": "getTaskList"},
            meta={"enabled": True, "echo": ["id"], "delayMs": 0},
        )
        timer = controller.create_item(
            "timer", "uploadTimelyData", {"duration": 1000}, meta={"intervalMs": 100, "enabled": False}
        )

        with qtbot.waitSignal(
            controller.stateChanged, timeout=5000, check_params_cb=lambda state: state == WsService.CONNECTED
        ):
            controller.connect_websocket()
        qtbot.waitUntil(lambda: bool(server.clients), timeout=3000)

        controller.send_ref(sender)
        qtbot.waitUntil(
            lambda: any('"type":"getTaskList"' in message for message in server.received), timeout=3000
        )

        server.send_json({"type": "getTaskList", "id": "srv-1", "data": {}})
        qtbot.waitUntil(
            lambda: any(
                message.startswith("{") and json.loads(message).get("id") == "srv-1" for message in server.received
            ),
            timeout=3000,
        )

        controller.set_timer_running(timer, True)
        qtbot.waitUntil(
            lambda: sum('"type":"uploadTimelyData"' in message for message in server.received) >= 2,
            timeout=4000,
        )
        controller.set_timer_running(timer, False)

        notes = [entry.note for entry in controller.log_model.entries()]
        assert any("getTaskList.json" in note for note in notes)
        assert any(entry.source == "auto-reply" for entry in controller.log_model.entries())
        assert any(entry.source == "timer" for entry in controller.log_model.entries())
    finally:
        controller.ws.disconnect_from()
        server.close()
        controller.shutdown()
