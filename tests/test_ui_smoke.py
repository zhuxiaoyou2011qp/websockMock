from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from ws_mock_client.config import AppSettings
from ws_mock_client.controller import AppController
from ws_mock_client.services.workspace import ConnectionSettings
from ws_mock_client.ui import main_window as main_window_module
from ws_mock_client.ui.main_window import MainWindow
from tests.support.fake_server import FakeServer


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


def test_tabs_switch_by_click_without_workspace(qtbot):
    controller = AppController()
    window = MainWindow(controller)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)

    assert window._tabs.isEnabled()
    # 没有工作区时条目操作按钮禁用，但 Tab 仍可切换
    assert not window._tab_map["sender"].add_button.isEnabled()

    bar = window._tabs.tabBar()
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(2).center())
    assert window._tabs.currentIndex() == 2
    assert window._tabs.currentWidget() is window._tab_map["timer"]

    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(1).center())
    assert window._tabs.currentIndex() == 1
    assert window._tabs.currentWidget() is window._tab_map["reply"]
    window.close()


def test_tabs_switch_with_workspace_enables_actions(qtbot, tmp_path):
    controller = AppController()
    assert controller.create_workspace(tmp_path, "ws")
    controller.create_item("sender", "getTaskList", {})
    window = MainWindow(controller)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)

    assert window._tab_map["sender"].add_button.isEnabled()
    bar = window._tabs.tabBar()
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(2).center())
    assert window._tabs.currentIndex() == 2
    assert window._tab_map["timer"].model.rowCount() == 0
    window.close()


class _FakeSettingsDialog:
    def __init__(self, *args, **kwargs):
        pass

    def exec(self):
        return QDialog.DialogCode.Accepted

    def values(self):
        return ConnectionSettings(host="10.0.0.8", port=4321)


def test_settings_can_be_set_before_workspace(qtbot, monkeypatch):
    AppSettings().set_default_connection({})
    controller = AppController()
    window = MainWindow(controller)
    qtbot.addWidget(window)

    assert window.settings_action.isEnabled()
    assert window._settings_button.isEnabled()
    assert window.connect_action.isEnabled()
    assert window._connect_button.isEnabled()

    monkeypatch.setattr(main_window_module, "SettingsDialog", _FakeSettingsDialog)
    window._edit_settings()

    saved = AppSettings().default_connection()
    assert saved["host"] == "10.0.0.8"
    assert saved["port"] == 4321
    assert "10.0.0.8:4321" in window._url_label.text()
    window.close()


def test_new_workspace_inherits_default_connection(qtbot, tmp_path):
    default = ConnectionSettings(host="10.0.0.9", port=5000, path="/ws")
    AppSettings().set_default_connection(default.to_dict())
    controller = AppController()
    try:
        assert controller.create_workspace(tmp_path, "ws")
        assert controller.connection_settings().host == "10.0.0.9"
        assert controller.connection_settings().port == 5000
        assert controller.connection_settings().path == "/ws"
    finally:
        controller.shutdown()


def test_connect_action_connects_without_workspace(qtbot):
    server = FakeServer(echo=False)
    default = ConnectionSettings(
        host="127.0.0.1", port=server.port, auto_reconnect=False, heartbeat_ms=0
    )
    AppSettings().set_default_connection(default.to_dict())
    controller = AppController()
    window = MainWindow(controller)
    qtbot.addWidget(window)
    try:
        with qtbot.waitSignal(
            controller.stateChanged, timeout=5000, check_params_cb=lambda state: state == "CONNECTED"
        ):
            window.connect_action.trigger()
        qtbot.waitUntil(lambda: bool(server.clients), timeout=3000)
        assert controller.ws.is_connected
    finally:
        controller.ws.disconnect_from()
        server.close()
        window.close()


def test_connect_action_opens_settings_when_no_target(qtbot, monkeypatch):
    server = FakeServer(echo=False)
    AppSettings().set_default_connection({})

    class _Dialog:
        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return QDialog.DialogCode.Accepted

        def values(self):
            return ConnectionSettings(
                host="127.0.0.1", port=server.port, auto_reconnect=False, heartbeat_ms=0
            )

    monkeypatch.setattr(main_window_module, "SettingsDialog", _Dialog)
    controller = AppController()
    window = MainWindow(controller)
    qtbot.addWidget(window)
    try:
        with qtbot.waitSignal(
            controller.stateChanged, timeout=5000, check_params_cb=lambda state: state == "CONNECTED"
        ):
            window.connect_action.trigger()
        assert controller.ws.is_connected
        saved = AppSettings().default_connection()
        assert saved["port"] == server.port
    finally:
        controller.ws.disconnect_from()
        server.close()
        window.close()
