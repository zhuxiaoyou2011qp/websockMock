from ws_mock_server.controller import AppController
from ws_mock_server.ui.main_window import MainWindow


def test_server_window_smoke(qtbot, tmp_path):
    controller = AppController()
    window = MainWindow(controller)
    qtbot.addWidget(window)
    assert window._tabs.count() == 3
    assert controller.create_workspace(tmp_path, "ws")
    controller.create_item("sender", "notify", {})
    controller.create_item("reply", "cmd", {})
    controller.create_item("timer", "tick", {})
    qtbot.wait(50)
    assert window._tab_map["sender"].model.rowCount() == 1
    assert window._tab_map["reply"].model.rowCount() == 1
    assert window._tab_map["timer"].model.rowCount() == 1
    window.close()
