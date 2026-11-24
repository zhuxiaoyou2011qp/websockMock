from ws_mock_client.controller import AppController
from ws_mock_client.ui.main_window import MainWindow


def test_main_window_smoke(qtbot, tmp_path):
    controller = AppController()
    window = MainWindow(controller)
    qtbot.addWidget(window)

    assert controller.create_workspace(tmp_path, "ws")
    controller.create_item("sender", "getTaskList", {}, extra={"id": "1"})
    controller.create_item("reply", "getTaskList", {}, extra={"status": 0})
    controller.create_item("timer", "uploadTimelyData", {"duration": 1000})
    qtbot.wait(80)

    assert window._tabs.count() == 3
    assert window._tab_map["sender"].model.rowCount() == 1
    assert window._tab_map["reply"].model.rowCount() == 1
    assert window._tab_map["timer"].model.rowCount() == 1
    assert controller.item_rows("timer")[0].interval == "1000 ms"
    assert controller.log_model.count > 0

    window.close()


def test_send_while_disconnected_logs_error(qtbot, tmp_path):
    controller = AppController()
    assert controller.create_workspace(tmp_path, "ws")
    ref = controller.create_item("sender", "ping", {})
    assert ref is not None
    assert controller.send_ref(ref) is False
    qtbot.wait(50)
    assert any(entry.level == "error" for entry in controller.log_model.entries())


def test_auto_reply_toggle_is_persisted(qtbot, tmp_path):
    controller = AppController()
    assert controller.create_workspace(tmp_path, "ws")
    controller.set_auto_reply_enabled(False)
    assert controller.settings.auto_reply_enabled is False
    assert controller.autoreply.enabled is False
    controller.set_auto_reply_enabled(True)
    assert controller.settings.auto_reply_enabled is True
