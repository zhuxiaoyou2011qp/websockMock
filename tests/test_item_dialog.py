import json

from PySide6.QtWidgets import QDialog

from ws_mock_client.controller import AppController
from ws_mock_client.ui import main_window as main_window_module
from ws_mock_client.ui.item_dialog import ItemDialog
from ws_mock_client.ui.main_window import MainWindow


def test_type_is_required(qtbot):
    dialog = ItemDialog("sender")
    qtbot.addWidget(dialog)
    dialog._type.clear()
    assert not dialog._save_button.isEnabled()
    assert "type" in dialog._error.text()

    dialog._type.setText("getTaskList")
    assert dialog._save_button.isEnabled()


def test_empty_data_defaults_to_empty_object(qtbot):
    dialog = ItemDialog("sender")
    qtbot.addWidget(dialog)
    dialog._type.setText("getTaskList")
    dialog._data.clear()

    payload = dialog._build_payload()
    assert payload["data"] == {}
    assert '"data": {}' in dialog._preview.toPlainText()


def test_invalid_json_is_checked_while_typing(qtbot):
    dialog = ItemDialog("sender")
    qtbot.addWidget(dialog)
    dialog._type.setText("getTaskList")
    dialog._data.setPlainText('{"a":')
    assert not dialog._save_button.isEnabled()
    assert "JSON" in dialog._error.text()
    assert dialog._data.property("invalid") == "true"

    dialog._data.setPlainText('{"a": 1}')
    assert dialog._save_button.isEnabled()
    assert dialog._data.property("invalid") == "false"
    assert json.loads(dialog._preview.toPlainText())["data"] == {"a": 1}


def test_extra_fields_must_be_json_object(qtbot):
    dialog = ItemDialog("sender")
    qtbot.addWidget(dialog)
    dialog._type.setText("getTaskList")
    dialog._data.setPlainText("{}")
    dialog._extra.setPlainText("[1, 2]")
    assert not dialog._save_button.isEnabled()
    assert "对象" in dialog._error.text()


class _FakeItemDialog:
    def __init__(self, kind, parent=None, *, payload=None, meta=None, filename=""):
        self._kind = kind

    def exec(self):
        return QDialog.DialogCode.Accepted

    def payload(self):
        return {"type": f"{self._kind}Item", "data": {}}

    def filename(self):
        return f"{self._kind}.json"

    def meta(self):
        return {}


def test_plus_button_saves_to_matching_folder(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(main_window_module, "ItemDialog", _FakeItemDialog)
    controller = AppController()
    assert controller.create_workspace(tmp_path, "ws")
    window = MainWindow(controller)
    qtbot.addWidget(window)

    for kind in ("sender", "reply", "timer"):
        window._create_item(kind)
        path = tmp_path / "ws" / kind / f"{kind}.json"
        assert path.is_file()
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["type"] == f"{kind}Item"
        assert payload["data"] == {}
    window.close()
