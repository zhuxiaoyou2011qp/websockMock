import json
import os
import stat

import pytest

from ws_mock_client.services.workspace import (
    ConnectionSettings,
    Workspace,
    WorkspaceError,
    WorkspaceSettings,
    is_writable_dir,
)


def make_workspace(tmp_path) -> Workspace:
    workspace = Workspace()
    workspace.create(tmp_path / "ws")
    return workspace


def test_create_layout(tmp_path):
    workspace = make_workspace(tmp_path)
    for kind in ("sender", "reply", "timer"):
        assert (workspace.root / kind).is_dir()
    assert (workspace.root / "workspace.json").is_file()
    data = json.loads((workspace.root / "workspace.json").read_text(encoding="utf-8"))
    assert data["schemaVersion"] == 1
    assert data["connection"]["port"] == 9001


def test_settings_roundtrip(tmp_path):
    workspace = make_workspace(tmp_path)
    workspace.settings.connection = ConnectionSettings(host="10.0.0.5", port=1234, path="/ws", heartbeat_ms=0)
    workspace.settings.last_tab = "timer"
    workspace.settings.items["reply"]["a.json"] = {"enabled": False}
    workspace.save_settings()

    reopened = Workspace()
    reopened.open(tmp_path / "ws")
    assert reopened.settings.connection.host == "10.0.0.5"
    assert reopened.settings.connection.url == "ws://10.0.0.5:1234/ws"
    assert reopened.settings.last_tab == "timer"
    assert reopened.settings.items["reply"]["a.json"]["enabled"] is False


def test_create_item_and_unique_names(tmp_path):
    workspace = make_workspace(tmp_path)
    first = workspace.create_item("sender", "getTaskList", {"a": 1}, extra={"id": "1"})
    second = workspace.create_item("sender", "getTaskList", {}, extra={})
    assert first.name == "getTaskList.json"
    assert second.name == "getTaskList_2.json"
    payload = workspace.load_payload(first)
    assert payload == {"id": "1", "type": "getTaskList", "data": {"a": 1}}


def test_update_and_delete_item(tmp_path):
    workspace = make_workspace(tmp_path)
    ref = workspace.create_item("reply", "t", {})
    workspace.update_item(ref, {"type": "t", "status": 0, "data": {}})
    assert workspace.load_payload(ref)["status"] == 0
    workspace.delete_item(ref)
    assert workspace.list_items("reply") == []


def test_invalid_json_is_reported(tmp_path):
    workspace = make_workspace(tmp_path)
    bad = workspace.root / "sender" / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    ref = workspace.list_items("sender")[0]
    with pytest.raises(WorkspaceError) as excinfo:
        workspace.load_payload(ref)
    assert "JSON" in str(excinfo.value)


def test_alias_directories_are_honoured(tmp_path):
    root = tmp_path / "alias"
    (root / "sender").mkdir(parents=True)
    (root / "replay").mkdir()
    (root / "time").mkdir()
    workspace = Workspace()
    workspace.open(root)
    assert workspace.dir_for("reply").name == "replay"
    assert workspace.dir_for("timer").name == "time"
    ref = workspace.create_item("reply", "t", {})
    assert ref.path.parent.name == "replay"


def test_timer_interval_prefers_meta_then_duration(tmp_path):
    workspace = make_workspace(tmp_path)
    ref = workspace.create_item("timer", "uploadTimelyData", {}, extra={"duration": 1500})
    assert workspace.timer_interval(ref) == 1500
    workspace.set_meta("timer", ref.name, intervalMs=700)
    assert workspace.timer_interval(ref) == 700


def test_meta_defaults_and_removal(tmp_path):
    workspace = make_workspace(tmp_path)
    ref = workspace.create_item("reply", "t", {})
    assert workspace.reply_enabled(ref) is True
    workspace.set_meta("reply", ref.name, enabled=False)
    assert workspace.reply_enabled(ref) is False
    workspace.remove_meta("reply", ref.name)
    assert workspace.meta("reply", ref.name) == {}


def test_writable_dir_probe(tmp_path):
    assert is_writable_dir(tmp_path) is True
    a_file = tmp_path / "a-file"
    a_file.write_text("x", encoding="utf-8")
    assert is_writable_dir(a_file) is False
    assert is_writable_dir(tmp_path / "missing") is False


def test_create_workspace_under_a_file_reports_clear_error(tmp_path):
    parent_file = tmp_path / "not-a-dir"
    parent_file.write_text("x", encoding="utf-8")
    with pytest.raises(WorkspaceError) as excinfo:
        Workspace().create(parent_file / "ws")
    assert "无法创建工作区目录" in str(excinfo.value)


def test_update_item_clears_read_only_attribute(tmp_path):
    workspace = make_workspace(tmp_path)
    ref = workspace.create_item("sender", "t", {})
    os.chmod(ref.path, stat.S_IREAD)
    try:
        workspace.update_item(ref, {"type": "t", "data": {"a": 1}})
        assert workspace.load_payload(ref)["data"] == {"a": 1}
    finally:
        os.chmod(ref.path, stat.S_IWRITE)
