"""Server controller: workspace, listening server, auto-reply, timers and log."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ws_mock_client.config import DEFAULT_TIMER_MS, KINDS, MAX_TIMER_MS, MIN_TIMER_MS
from ws_mock_client.jsonutil import compact, correlation_of, result_of, summarize, type_of
from ws_mock_client.models.item_model import ItemRow
from ws_mock_client.services.log import LogEntry, LogModel
from ws_mock_client.services.timers import TimerService
from ws_mock_client.services.workspace import (
    ConnectionSettings,
    ItemRef,
    WorkspaceError,
    WorkspaceService,
    WorkspaceSettings,
    is_writable_dir,
)

from .config import DEFAULT_HOST, DEFAULT_PORT, ServerAppSettings
from .services.autoreply import AutoReplyService
from .services.ws_server import Incoming, Outgoing, ServerClient, WsServer


class AppController(QObject):
    stateChanged = Signal(str)
    workspaceOpened = Signal(object)
    itemsChanged = Signal(str)
    settingsChanged = Signal()
    clientsChanged = Signal()
    errorRaised = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.workspace = WorkspaceService(self)
        self.server = WsServer(self)
        self.timers = TimerService(self)
        self.autoreply = AutoReplyService(self.workspace, self)
        self.log_model = LogModel(parent=self)
        self._log_seq = 0
        self.target_client_id: str | None = None  # None = broadcast to all clients

        self.server.stateChanged.connect(self._on_server_state)
        self.server.clientConnected.connect(self._on_client_connected)
        self.server.clientDisconnected.connect(self._on_client_disconnected)
        self.server.incoming.connect(self._on_incoming)
        self.server.outgoing.connect(self._on_outgoing)
        self.server.sendFailed.connect(self._on_send_failed)
        self.server.errorOccurred.connect(self._on_server_error)
        self.server.binaryReceived.connect(self._on_binary)
        self.timers.fired.connect(self._on_timer_fired)
        self.autoreply.sendRequested.connect(self._on_auto_send)
        self.autoreply.error.connect(lambda message: self.log_system(message, "warn"))
        self.autoreply.triggered.connect(self._on_auto_triggered)
        self.workspace.itemsChanged.connect(self._on_items_changed)

    # -- workspace ---------------------------------------------------------
    @property
    def opened(self) -> bool:
        return self.workspace.opened

    @property
    def settings(self) -> WorkspaceSettings:
        return self.workspace.workspace.settings

    def _default_listen(self) -> tuple[str, int]:
        data = ServerAppSettings().default_listen()
        host = str(data.get("host", DEFAULT_HOST) or DEFAULT_HOST)
        try:
            port = int(data.get("port", DEFAULT_PORT) or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        return host, max(1, min(65535, port))

    def open_workspace(self, root: str | Path) -> bool:
        settings_path = Path(root).expanduser() / "workspace.json"
        had_settings = settings_path.exists()
        try:
            self._before_workspace_switch()
            self.workspace.open(root)
        except WorkspaceError as exc:
            self._report_error(str(exc))
            return False
        if not had_settings:
            host, port = self._default_listen()
            self.settings.connection.host = host
            self.settings.connection.port = port
            self.workspace.workspace.save_settings()
        self._after_workspace_switch()
        self.log_system(f"打开工作区: {self.workspace.workspace.root}")
        if not self.workspace.workspace.writable:
            self.log_system("工作区目录只读，可浏览但无法保存修改", "warn")
        return True

    def create_workspace(self, parent_dir: str | Path, name: str) -> bool:
        name = (name or "").strip()
        if not name:
            self._report_error("工作区名称不能为空")
            return False
        root = Path(parent_dir).expanduser().resolve() / name
        try:
            self._before_workspace_switch()
            self.workspace.create(root)
            host, port = self._default_listen()
            self.settings.connection.host = host
            self.settings.connection.port = port
            self.workspace.workspace.save_settings()
        except (OSError, WorkspaceError) as exc:
            self._report_error(f"新建工作区失败: {exc}")
            return False
        self._after_workspace_switch()
        self.log_system(f"新建工作区: {root}")
        return True

    def open_last_workspace(self) -> bool:
        last = ServerAppSettings().last_workspace()
        if last and Path(last).is_dir():
            return self.open_workspace(last)
        return False

    def _before_workspace_switch(self) -> None:
        self.timers.stop_all()
        if self.server.is_listening:
            self.server.stop()
            self.log_system("切换工作区，停止监听")

    def _after_workspace_switch(self) -> None:
        settings = self.settings
        self.autoreply.set_enabled(settings.auto_reply_enabled)
        self.log_model.set_limit(settings.log_limit)
        app_settings = ServerAppSettings()
        app_settings.add_recent_workspace(str(self.workspace.workspace.root))
        app_settings.set_last_workspace(str(self.workspace.workspace.root))
        app_settings.sync()
        self._restore_timers()
        self.workspaceOpened.emit(settings)
        for kind in KINDS:
            self.itemsChanged.emit(kind)

    def _restore_timers(self) -> None:
        for ref in self.workspace.list_items("timer"):
            meta = self.workspace.meta("timer", ref.name)
            if not bool(meta.get("enabled", False)):
                continue
            self.timers.start(ref.name, self.workspace.timer_interval(ref))
        self.timers.set_paused(not self.server.is_listening)

    def recent_workspaces(self) -> list[str]:
        return [path for path in ServerAppSettings().recent_workspaces() if Path(path).is_dir()]

    def directory_writable(self, path: str | Path) -> bool:
        return is_writable_dir(path)

    # -- listening ---------------------------------------------------------
    def listening_settings(self) -> tuple[str, int]:
        if self.opened:
            connection = self.settings.connection
            host = connection.host or DEFAULT_HOST
            port = int(connection.port or DEFAULT_PORT)
            return host, max(1, min(65535, port))
        return self._default_listen()

    def configured_address(self) -> str:
        if self.server.is_listening:
            host, port = self.server.host, self.server.port
        else:
            host, port = self.listening_settings()
        return f"ws://{host}:{port}/"

    def start_listening(self, host: str | None = None, port: int | None = None) -> bool:
        if host is None or port is None:
            default_host, default_port = self.listening_settings()
            host = host or default_host
            port = default_port if port is None else port
        ok = self.server.listen(host, int(port))
        if not ok:
            return False
        actual_port = self.server.port
        self.log_system(f"开始监听: ws://{host}:{actual_port}/")
        if self.opened and port != 0:
            connection = self.settings.connection
            if connection.host != host or connection.port != int(port):
                connection.host = host
                connection.port = int(port)
                self.workspace.save_settings()
                self.settingsChanged.emit()
        return True

    def stop_listening(self) -> None:
        if self.server.is_listening:
            self.server.stop()
            self.log_system("停止监听")

    def toggle_listening(self) -> None:
        if self.server.is_listening:
            self.stop_listening()
        else:
            self.start_listening()

    def update_listen_settings(self, host: str, port: int) -> None:
        host = (host or DEFAULT_HOST).strip()
        port = max(1, min(65535, int(port)))
        if self.opened:
            self.settings.connection.host = host
            self.settings.connection.port = port
            self.workspace.save_settings()
        app_settings = ServerAppSettings()
        app_settings.set_default_listen({"host": host, "port": port})
        app_settings.sync()
        self.settingsChanged.emit()
        self.log_system(f"更新监听地址: ws://{host}:{port}/")
        if self.server.is_listening:
            self.start_listening(host, port)

    # -- clients / target --------------------------------------------------
    def clients(self) -> list[ServerClient]:
        return self.server.clients()

    def set_target_client(self, client_id: str | None) -> None:
        if client_id and self.server.find_client(client_id) is None:
            client_id = None
        self.target_client_id = client_id

    # -- items -------------------------------------------------------------
    def item_rows(self, kind: str) -> list[ItemRow]:
        rows: list[ItemRow] = []
        for ref in self.workspace.list_items(kind):
            meta = self.workspace.meta(kind, ref.name)
            try:
                payload = self.workspace.load_payload(ref)
                type_name = type_of(payload) or "?"
                valid = True
            except WorkspaceError:
                type_name = "?"
                valid = False

            interval = ""
            if kind == "timer":
                try:
                    interval_ms = self.workspace.timer_interval(ref)
                except WorkspaceError:
                    interval_ms = DEFAULT_TIMER_MS
                interval = f"{interval_ms} ms"
                status = "运行中" if self.timers.is_running(ref.name) else "已停止"
            elif kind == "reply":
                enabled = bool(meta.get("enabled", True))
                delay = int(meta.get("delayMs", 0) or 0)
                status = "自动应答: 开" if enabled else "自动应答: 关"
                if enabled and delay:
                    status += f"（延迟 {delay} ms）"
            else:
                status = "可发送"
            if not valid:
                status = "JSON 错误"
            rows.append(ItemRow(ref=ref, type_name=str(type_name), status=status, interval=interval, valid=valid))
        return rows

    def create_item(
        self,
        kind: str,
        type_name: str,
        data: Any,
        extra: dict | None = None,
        filename: str | None = None,
        meta: dict | None = None,
    ) -> ItemRef | None:
        try:
            ref = self.workspace.create_item(kind, type_name, data, extra=extra, filename=filename)
        except (WorkspaceError, OSError) as exc:
            self._report_error(str(exc))
            return None
        defaults = dict(meta or {})
        if kind == "reply":
            defaults.setdefault("enabled", True)
            defaults.setdefault("echo", ["reqId", "id"])
            defaults.setdefault("delayMs", 0)
        elif kind == "timer":
            defaults.setdefault("intervalMs", self.workspace.timer_interval(ref))
            defaults.setdefault("enabled", False)
        if defaults:
            self.workspace.set_meta(kind, ref.name, **defaults)
        self.itemsChanged.emit(kind)
        self.log_system(f"新建条目: {kind}/{ref.name}")
        return ref

    def update_item(self, ref: ItemRef, payload: dict, meta: dict | None = None) -> bool:
        try:
            self.workspace.update_item(ref, payload)
        except (WorkspaceError, OSError) as exc:
            self._report_error(str(exc))
            return False
        if meta:
            self.workspace.set_meta(ref.kind, ref.name, **meta)
        self.itemsChanged.emit(ref.kind)
        self.log_system(f"更新条目: {ref.kind}/{ref.name}")
        return True

    def delete_item(self, ref: ItemRef) -> bool:
        try:
            self.workspace.delete_item(ref)
        except (WorkspaceError, OSError) as exc:
            self._report_error(str(exc))
            return False
        if ref.kind == "timer":
            self.timers.stop(ref.name)
        self.itemsChanged.emit(ref.kind)
        self.log_system(f"删除条目: {ref.kind}/{ref.name}")
        return True

    def refresh(self, kind: str | None = None) -> None:
        for item in KINDS if kind is None else (kind,):
            self.itemsChanged.emit(item)

    # -- sending -----------------------------------------------------------
    def _target_label(self) -> str:
        if self.target_client_id:
            client = self.server.find_client(self.target_client_id)
            return client.label if client else "全部客户端"
        return "全部客户端"

    def send_ref(self, ref: ItemRef, source: str = "manual") -> bool:
        try:
            payload = self.workspace.load_payload(ref)
        except WorkspaceError as exc:
            self.log_system(str(exc), "error")
            return False
        text = compact(payload)
        count = self.server.send_text(
            text, self.target_client_id, {"source": source, "name": ref.name}
        )
        return count > 0

    def send_refs(self, refs: list[ItemRef], source: str = "manual") -> None:
        if not refs:
            return
        sent = 0
        for ref in refs:
            if self.send_ref(ref, source):
                sent += 1
        if sent:
            self.log_system(f"已发送 {sent}/{len(refs)} 条（{source}，目标: {self._target_label()}）")

    # -- timers ------------------------------------------------------------
    def set_timer_running(self, ref: ItemRef, running: bool) -> None:
        if running:
            try:
                self.workspace.load_payload(ref)
            except WorkspaceError as exc:
                self.log_system(str(exc), "error")
                return
            interval = self.workspace.timer_interval(ref)
            self.timers.start(ref.name, interval)
            self.workspace.set_meta("timer", ref.name, intervalMs=interval, enabled=True)
            self.log_system(f"启动定时器 {ref.name}（{interval} ms）")
        else:
            self.timers.stop(ref.name)
            self.workspace.set_meta("timer", ref.name, enabled=False)
            self.log_system(f"停止定时器 {ref.name}")
        self.itemsChanged.emit("timer")

    def set_timer_interval(self, ref: ItemRef, interval_ms: int) -> None:
        interval = max(MIN_TIMER_MS, min(MAX_TIMER_MS, int(interval_ms)))
        self.workspace.set_meta("timer", ref.name, intervalMs=interval)
        if self.timers.is_running(ref.name):
            self.timers.start(ref.name, interval)
        self.itemsChanged.emit("timer")

    def stop_all_timers(self) -> None:
        for name in list(self.timers.running_names()):
            ref = self.workspace.find_item("timer", name)
            if ref is not None:
                self.set_timer_running(ref, False)
        self.timers.stop_all()
        self.itemsChanged.emit("timer")

    def start_all_timers(self) -> None:
        for ref in self.workspace.list_items("timer"):
            self.set_timer_running(ref, True)

    # -- reply / auto-reply ------------------------------------------------
    def set_reply_enabled(self, ref: ItemRef, enabled: bool) -> None:
        self.workspace.set_meta("reply", ref.name, enabled=bool(enabled))
        self.itemsChanged.emit("reply")

    def set_auto_reply_enabled(self, enabled: bool) -> None:
        self.settings.auto_reply_enabled = bool(enabled)
        self.autoreply.set_enabled(bool(enabled))
        self.workspace.save_settings()
        self.settingsChanged.emit()
        self.log_system(f"自动应答总开关: {'开' if enabled else '关'}")

    # -- server events -----------------------------------------------------
    def _on_server_state(self, state: str) -> None:
        self.stateChanged.emit(state)
        self.timers.set_paused(state != WsServer.LISTENING)

    def _on_server_error(self, message: str) -> None:
        self.log_system(message, "error")
        self.errorRaised.emit(message)

    def _on_client_connected(self, client: ServerClient) -> None:
        self.clientsChanged.emit()
        self.log_system(f"客户端连接: {client.label}")

    def _on_client_disconnected(self, client: ServerClient) -> None:
        if self.target_client_id == client.client_id:
            self.target_client_id = None
        self.clientsChanged.emit()
        self.log_system(f"客户端断开: {client.label}")

    def _on_incoming(self, incoming: Incoming) -> None:
        payload = incoming.payload
        note = incoming.client_label
        if isinstance(payload, list):
            note = f"{note} · 数组帧 {len(payload)} 条"
        elif payload is None:
            note = f"{note} · 非 JSON 文本"
        self._append_log(
            direction="in",
            source="recv",
            type_name=type_of(payload) or (type_of(payload[0]) if isinstance(payload, list) and payload else "") or "",
            correlation=self._correlation_text(payload),
            result=self._result_text(payload),
            summary=f"[{incoming.client_label}] {summarize(incoming.text)}",
            payload=payload,
            text=incoming.text,
            note=note,
        )
        self.autoreply.handle(incoming)

    def _on_outgoing(self, out: Outgoing) -> None:
        payload = self._safe_parse(out.text)
        source = out.meta.get("source", "manual")
        note_parts = [f"发送 #{out.seq}", out.client_label]
        if out.meta.get("name"):
            note_parts.append(str(out.meta["name"]))
        if source == "auto-reply" and out.meta.get("reply_file"):
            note_parts.append(f"自动应答 {out.meta['reply_file']}")
        if out.meta.get("incoming_seq"):
            note_parts.append(f"触发 #{out.meta['incoming_seq']}")
        self._append_log(
            direction="out",
            source=source,
            type_name=type_of(payload) or "",
            correlation=self._correlation_text(payload),
            result=self._result_text(payload),
            summary=f"[{out.client_label}] {summarize(out.text)}",
            payload=payload,
            text=out.text,
            note=" · ".join(part for part in note_parts if part),
        )

    def _on_send_failed(self, client_id: str, reason: str) -> None:
        client = self.server.find_client(client_id) if client_id else None
        label = client.label if client else (client_id or "全部客户端")
        self.log_system(f"发送失败 [{label}]: {reason}", "error")

    def _on_binary(self, client_id: str, encoded: str, length: int) -> None:
        client = self.server.find_client(client_id)
        label = client.label if client else client_id
        self._append_log(
            direction="in",
            source="recv",
            type_name="<binary>",
            summary=f"[{label}] 二进制帧 {length} 字节",
            payload={"base64": encoded, "length": length},
            text=encoded,
            note=f"{label} · 二进制帧不参与自动应答",
        )

    def _on_timer_fired(self, name: str) -> None:
        ref = self.workspace.find_item("timer", name)
        if ref is None:
            self.timers.stop(name)
            return
        if self.target_client_id is None:
            if not self.server.clients():
                return
        elif self.server.find_client(self.target_client_id) is None:
            return
        self.send_ref(ref, "timer")

    def _on_auto_send(self, text: str, meta: dict, client_id: str) -> None:
        self.server.send_text(text, client_id, meta)

    def _on_auto_triggered(self, name: str, type_name: str, client_id: str) -> None:
        client = self.server.find_client(client_id)
        label = client.label if client else client_id
        self.log_system(f"自动应答匹配 {name} → type={type_name}（{label}）", "info")

    def _on_items_changed(self, kind: str) -> None:
        self.itemsChanged.emit(kind)

    # -- logging -----------------------------------------------------------
    def _append_log(self, **kwargs: Any) -> None:
        self._log_seq += 1
        entry = LogEntry(seq=self._log_seq, ts=time.time(), **kwargs)
        self.log_model.append(entry)

    def log_system(self, text: str, level: str = "info") -> None:
        self._append_log(direction="sys", source="system", summary=text, text=text, level=level)

    def clear_log(self) -> None:
        self.log_model.clear()

    def _report_error(self, message: str) -> None:
        self.log_system(message, "error")
        self.errorRaised.emit(message)

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _safe_parse(text: str) -> Any:
        import json

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    @staticmethod
    def _correlation_text(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        correlation = correlation_of(payload)
        return f"{correlation[0]}={correlation[1]}" if correlation else ""

    @staticmethod
    def _result_text(payload: Any) -> str:
        if not isinstance(payload, dict):
            return ""
        result = result_of(payload)
        return f"{result[0]}={result[1]}" if result else ""

    def shutdown(self) -> None:
        self.timers.stop_all()
        self.server.stop()
        try:
            self.workspace.workspace.save_settings()
        except OSError:
            pass
