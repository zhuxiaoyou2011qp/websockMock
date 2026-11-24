import json

from PySide6.QtTest import QSignalSpy

from ws_mock_client.services.autoreply import AutoReplyService
from ws_mock_client.services.workspace import WorkspaceService
from ws_mock_client.services.ws import Incoming


def make_workspace(tmp_path) -> WorkspaceService:
    workspace = WorkspaceService()
    workspace.create(tmp_path / "ws")
    return workspace


def add_reply(workspace: WorkspaceService, type_name: str, extra=None, data=None, **meta):
    ref = workspace.create_item("reply", type_name, data if data is not None else {}, extra=extra)
    workspace.set_meta("reply", ref.name, **meta)
    return ref


def incoming(payload, seq=1):
    return Incoming(seq, json.dumps(payload, ensure_ascii=False), payload)


def test_auto_reply_echoes_correlation_field(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "getTaskList", {"status": 0, "id": ""}, enabled=True, echo=["id"])
    service = AutoReplyService(workspace)

    payload = {"type": "getTaskList", "id": "abc", "data": {}}
    spy = QSignalSpy(service.sendRequested)
    service.handle(incoming(payload))

    assert spy.count() == 1
    text, meta = spy.at(0)
    sent = json.loads(text)
    assert sent["id"] == "abc"
    assert sent["status"] == 0
    assert meta["source"] == "auto-reply"
    assert meta["reply_file"] == "getTaskList.json"


def test_placeholders_preserve_types(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(
        workspace,
        "x",
        {"status": 0, "reqId": "${reqId}", "count": "${data.count}"},
        enabled=True,
        echo=[],
    )
    service = AutoReplyService(workspace)

    payload = {"type": "x", "reqId": 12, "data": {"count": 5}}
    spy = QSignalSpy(service.sendRequested)
    service.handle(incoming(payload))

    assert spy.count() == 1
    sent = json.loads(spy.at(0)[0])
    assert sent["reqId"] == 12
    assert isinstance(sent["reqId"], int)
    assert sent["count"] == 5


def test_disabled_reply_is_skipped(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=False)
    service = AutoReplyService(workspace)
    spy = QSignalSpy(service.sendRequested)

    service.handle(incoming({"type": "x"}))
    qtbot.wait(120)
    assert spy.count() == 0


def test_reply_to_a_reply_is_not_sent(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=True)
    service = AutoReplyService(workspace)
    spy = QSignalSpy(service.sendRequested)

    service.handle(incoming({"type": "x", "status": 0}))
    qtbot.wait(120)
    assert spy.count() == 0


def test_pending_response_is_not_auto_replied(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=True)
    service = AutoReplyService(workspace, is_pending=lambda payload: True)
    spy = QSignalSpy(service.sendRequested)

    service.handle(incoming({"type": "x"}))
    qtbot.wait(120)
    assert spy.count() == 0


def test_unresolved_placeholder_reports_error(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "x", {"status": 0, "reqId": "${missing}"}, enabled=True, echo=[])
    service = AutoReplyService(workspace)
    send_spy = QSignalSpy(service.sendRequested)
    error_spy = QSignalSpy(service.error)

    service.handle(incoming({"type": "x"}))
    qtbot.wait(100)
    assert send_spy.count() == 0
    assert error_spy.count() == 1


def test_multiple_matches_warn_and_use_first(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=True)
    add_reply(workspace, "x", {"status": 1}, enabled=True)
    service = AutoReplyService(workspace)
    send_spy = QSignalSpy(service.sendRequested)
    error_spy = QSignalSpy(service.error)

    service.handle(incoming({"type": "x"}))
    qtbot.wait(100)
    assert error_spy.count() == 1
    assert send_spy.count() == 1
    assert send_spy.at(0)[1]["reply_file"] == "x.json"


def test_array_payload_is_handled_per_element(qtbot, tmp_path):
    workspace = make_workspace(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=True)
    service = AutoReplyService(workspace)
    spy = QSignalSpy(service.sendRequested)

    service.handle(incoming([{"type": "x"}, {"type": "other"}]))
    qtbot.wait(100)
    assert spy.count() == 1
