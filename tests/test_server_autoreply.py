import json

from PySide6.QtTest import QSignalSpy

from ws_mock_client.services.workspace import WorkspaceService
from ws_mock_server.services.autoreply import AutoReplyService
from ws_mock_server.services.ws_server import Incoming


def make_service(tmp_path):
    workspace = WorkspaceService()
    workspace.create(tmp_path / "ws")
    service = AutoReplyService(workspace)
    return workspace, service


def add_reply(workspace, type_name, extra=None, data=None, **meta):
    ref = workspace.create_item("reply", type_name, data if data is not None else {}, extra=extra)
    workspace.set_meta("reply", ref.name, **meta)
    return ref


def incoming(payload, client_id="c1", seq=1):
    return Incoming(seq, json.dumps(payload), payload, client_id, f"127.0.0.1:{client_id}")


def test_reply_is_sent_back_to_the_requesting_client(qtbot, tmp_path):
    workspace, service = make_service(tmp_path)
    add_reply(workspace, "getTaskList", {"status": 0, "id": ""}, enabled=True, echo=["id"], delayMs=0)
    spied = QSignalSpy(service.sendRequested)

    service.handle(incoming({"type": "getTaskList", "id": "abc", "data": {}}, client_id="c7"))

    assert spied.count() == 1
    text, meta, client_id = spied.at(0)
    assert client_id == "c7"
    assert json.loads(text)["id"] == "abc"
    assert meta["source"] == "auto-reply"


def test_dedup_is_per_client(qtbot, tmp_path):
    workspace, service = make_service(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=True)
    spied = QSignalSpy(service.sendRequested)
    payload = {"type": "x", "id": 1}

    service.handle(incoming(payload, client_id="c1"))
    service.handle(incoming(payload, client_id="c2"))
    # 同一客户端同一请求立即重复会被去重
    service.handle(incoming(payload, client_id="c1"))

    assert spied.count() == 2
    assert {spied.at(i)[2] for i in range(2)} == {"c1", "c2"}


def test_reply_to_reply_is_skipped(qtbot, tmp_path):
    workspace, service = make_service(tmp_path)
    add_reply(workspace, "x", {"status": 0}, enabled=True)
    spied = QSignalSpy(service.sendRequested)

    service.handle(incoming({"type": "x", "status": 0}))
    assert spied.count() == 0


def test_placeholders_keep_types(qtbot, tmp_path):
    workspace, service = make_service(tmp_path)
    add_reply(workspace, "x", {"status": 0, "reqId": "${reqId}", "n": "${data.n}"}, enabled=True, echo=[])
    spied = QSignalSpy(service.sendRequested)

    service.handle(incoming({"type": "x", "reqId": 12, "data": {"n": 3}}))

    sent = json.loads(spied.at(0)[0])
    assert sent["reqId"] == 12
    assert isinstance(sent["reqId"], int)
    assert sent["n"] == 3
