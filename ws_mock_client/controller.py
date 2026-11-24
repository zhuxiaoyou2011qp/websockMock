"""Application controller: wires workspace, websocket, timers, auto-reply and log."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from .config import (
    DEFAULT_TIMER_MS,
    KINDS,
    MAX_TIMER_MS,
    MIN_TIMER_MS,
    AppSettings,
)
from .jsonutil import (
    compact,
    correlation_of,
    result_of,
    summarize,
    type_of,
    typed_key,
)
from .models.item_model import ItemRow
from .services.autoreply import AutoReplyService
from .services.log import LogEntry, LogModel
from .services.timers import TimerService
from .services.workspace import (
    ConnectionSettings,
    ItemRef,
    WorkspaceError,
    WorkspaceService,
    WorkspaceSettings,
    is_writable_dir,
)
from .services.ws import Incoming, Outgoing, WsService


@dataclass
class _Pending:
    seq: int
    ts: float


class AppController(QObject):
    stateChanged = Signal(str)
    workspaceOpened = Signal(object)
    itemsChanged = Signal(str)
    settingsChanged = Signal()
    errorRaised = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.workspace = WorkspaceService(self)
        self.ws = WsService(self)
        self.timers = TimerService(self)
        self.autoreply = AutoReplyService(self.workspace, self._is_pending_response, self)
        self.log_model = LogModel(parent=self)

        self._log_seq = 0
        self._pending_corr: dict[str, list[_Pending]] = {}
        self._pending_type: dict[str, list[_Pending]] = {}

        self.ws.stateChanged.connect(self._on_state)
        self.ws.incoming.connect(self._on_incoming)
        self.ws.outgoing.connect(self._on_outgoing)
        self.ws.sendFailed.connect(self._on_send_failed)
        self.ws.errorOccurred.connect(self._on_ws_error)
        self.ws.binaryReceived.connect(self._on_binary)
        self.timers.fired.connect(self._on_timer_fired)
        self.autoreply.sendRequested.connect(self._on_auto_send)
        self.autoreply.error.connect(lambda message: self.log_system(message, "warn"))
        self.autoreply.triggered.connect(
            lambda name, type_name: self.log_system(f"自动应答匹配 {name} → type={type_name}", "info")
        )
        self.workspace.itemsChanged.connect(self._on_items_changed)

    # -- workspace ---------------------------------------------------------
    @property
    def opened(self) -> bool:
        return self.workspace.opened

    @property
    def settings(self) -> WorkspaceSettings:
        return self.workspace.workspace.settings

    def open_workspace(self, root: str | Path) -> bool:
        settings_path = Path(root).expanduser() / "workspace.json"
        had_settings = settings_path.exists()
        was_connected = self.ws.is_connected
        old_url = self.ws.url
        try:
            self._before_workspace_switch()
            self.workspace.open(root)
        except WorkspaceError as exc:
            self._report_error(str(exc))
            return False
        if not had_settings:
            defaults = AppSettings().default_connection()
            if defaults:
                self.settings.connection = ConnectionSettings.from_dict(defaults)
                self.workspace.workspace.save_settings()
        self._after_workspace_switch()
        if was_connected and old_url != self.settings.connection.url:
            self.ws.disconnect_from()
        if not self.workspace.workspace.writable:
            self.log_system("工作区目录只读，可浏览但无法保存修改", "warn")
        self.log_system(f"打开工作区: {self.workspace.workspace.root}")
        return True

    def create_workspace(self, parent_dir: str | Path, name: str) -> bool:
        name = (name or "").strip()
        if not name:
            self._report_error("工作区名称不能为空")
            return False
        root = Path(parent_dir).expanduser().resolve() / name
        was_connected = self.ws.is_connected
        old_url = self.ws.url
        try:
            self._before_workspace_switch()
            self.workspace.create(root)
            defaults = AppSettings().default_connection()
            if defaults:
                self.settings.connection = ConnectionSettings.from_dict(defaults)
                self.workspace.workspace.save_settings()
        except (OSError, WorkspaceError) as exc:
            self._report_error(f"新建工作区失败: {exc}")
            return False
        self._after_workspace_switch()
        if was_connected and old_url != self.settings.connection.url:
            self.ws.disconnect_from()
        self.log_system(f"新建工作区: {root}")
        return True

    def open_last_workspace(self) -> bool:
        last = AppSettings().last_workspace()
        if last and Path(last).is_dir():
            return self.open_workspace(last)
        return False

    def _before_workspace_switch(self) -> None:
        self.timers.stop_all()
        self._pending_corr.clear()
        self._pending_type.clear()

    def _after_workspace_switch(self) -> None:
        settings = self.settings
        self.autoreply.set_enabled(settings.auto_reply_enabled)
        self.log_model.set_limit(settings.log_limit)
        app_settings = AppSettings()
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
        self.timers.set_paused(not self.ws.is_connected)

    def recent_workspaces(self) -> list[str]:
        return [path for path in AppSettings().recent_workspaces() if Path(path).is_dir()]

    def directory_writable(self, path: str | Path) -> bool:
        return is_writable_dir(path)

    # -- connection --------------------------------------------------------
    def connection_settings(self) -> ConnectionSettings:
        return self.settings.connection

    def default_connection_settings(self) -> ConnectionSettings:
        return ConnectionSettings.from_dict(AppSettings().default_connection() or {})

    def connection_target_configured(self) -> bool:
        return self.opened or bool(AppSettings().default_connection())

    def update_connection_settings(self, settings: ConnectionSettings) -> None:
        was_active = self.ws.state in (WsService.CONNECTED, WsService.CONNECTING, WsService.RECONNECTING)
        self.settings.connection = settings
        self.workspace.save_settings()
        app_settings = AppSettings()
        app_settings.set_default_connection(settings.to_dict())
        app_settings.sync()
        self.settingsChanged.emit()
        self.log_system(f"更新目标地址: {settings.url}")
        if was_active:
            self.ws.connect_to(settings)

    def connect_websocket(self) -> None:
        if self.opened:
            target = self.settings.connection
        elif AppSettings().default_connection():
            target = self.default_connection_settings()
        else:
            self._report_error("请先设置目标地址")
            return
        self.ws.connect_to(target)

    def disconnect_websocket(self) -> None:
        self.ws.disconnect_from()

    def toggle_connection(self) -> None:
        if self.ws.state in (WsService.CONNECTED, WsService.CONNECTING, WsService.RECONNECTING):
            self.disconnect_websocket()
        else:
            self.connect_websocket()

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
    def send_ref(self, ref: ItemRef, source: str = "manual") -> bool:
        try:
            payload = self.workspace.load_payload(ref)
        except WorkspaceError as exc:
            self.log_system(str(exc), "error")
            return False
        text = compact(payload)
        seq = self.ws.send_text(text, {"source": source, "name": ref.name})
        if seq > 0:
            self._register_pending(payload, seq)
            return True
        return False

    def send_refs(self, refs: list[ItemRef], source: str = "manual") -> None:
        if not refs:
            return
        sent = 0
        for ref in refs:
            if self.send_ref(ref, source):
                sent += 1
        if sent:
            self.log_system(f"已发送 {sent}/{len(refs)} 条（{source}）")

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

    # -- websocket events --------------------------------------------------
    def _on_state(self, state: str) -> None:
        self.stateChanged.emit(state)
        self.timers.set_paused(state != WsService.CONNECTED)
        if state == WsService.RECONNECTING:
            self.log_system("连接断开，准备重连…", "warn")
        else:
            self.log_system(f"连接状态: {state}")

    def _on_outgoing(self, out: Outgoing) -> None:
        payload = self._safe_parse(out.text)
        note_parts = []
        source = out.meta.get("source", "manual")
        if out.meta.get("name"):
            note_parts.append(str(out.meta["name"]))
        if source == "auto-reply" and out.meta.get("reply_file"):
            note_parts.append(f"自动应答 {out.meta['reply_file']}")
        if out.meta.get("incoming_seq"):
            note_parts.append(f"触发 #{out.meta['incoming_seq']}")
        note_parts.append(f"发送 #{out.seq}")
        self._append_log(
            direction="out",
            source=source,
            type_name=type_of(payload) or "",
            correlation=self._correlation_text(payload),
            result=self._result_text(payload),
            summary=summarize(out.text),
            payload=payload,
            text=out.text,
            note=" · ".join(part for part in note_parts if part),
        )

    def _on_incoming(self, incoming: Incoming) -> None:
        payload = incoming.payload
        matched = self._pop_pending(payload)
        note = f"对应发送 #{matched}" if matched else ""
        if isinstance(payload, list):
            note = f"数组帧 {len(payload)} 条" + (f" · {note}" if note else "")
        elif payload is None:
            note = "非 JSON 文本"
        self._append_log(
            direction="in",
            source="recv",
            type_name=type_of(payload) or (type_of(payload[0]) if isinstance(payload, list) and payload else "") or "",
            correlation=self._correlation_text(payload),
            result=self._result_text(payload),
            summary=summarize(incoming.text),
            payload=payload,
            text=incoming.text,
            note=note,
            matched_seq=matched,
        )
        self.autoreply.handle(incoming)

    def _on_send_failed(self, seq: int, reason: str) -> None:
        label = f"#{seq}" if seq > 0 else ""
        self.log_system(f"发送失败 {label}: {reason}", "error")

    def _on_ws_error(self, message: str) -> None:
        self.log_system(f"连接错误: {message}", "error")

    def _on_binary(self, encoded: str, length: int) -> None:
        self._append_log(
            direction="in",
            source="recv",
            type_name="<binary>",
            summary=f"二进制帧 {length} 字节",
            payload={"base64": encoded, "length": length},
            text=encoded,
            note="二进制帧不参与自动应答",
        )

    def _on_timer_fired(self, name: str) -> None:
        ref = self.workspace.find_item("timer", name)
        if ref is None:
            self.timers.stop(name)
            return
        self.send_ref(ref, "timer")

    def _on_auto_send(self, text: str, meta: dict) -> None:
        self.ws.send_text(text, meta)

    def _on_items_changed(self, kind: str) -> None:
        self.itemsChanged.emit(kind)

    # -- pending correlation ----------------------------------------------
    def _register_pending(self, payload: Any, seq: int) -> None:
        now = time.time()
        correlation = correlation_of(payload)
        if correlation:
            key = typed_key(*correlation)
            self._pending_corr.setdefault(key, []).append(_Pending(seq, now))
        type_name = type_of(payload)
        if type_name:
            self._pending_type.setdefault(type_name, []).append(_Pending(seq, now))

    def _find_pending(self, payload: Any) -> int | None:
        now = time.time()
        correlation = correlation_of(payload)
        if correlation:
            key = typed_key(*correlation)
            entries = self._pending_corr.get(key, [])
            while entries and now - entries[0].ts > 120:
                entries.pop(0)
            return entries[0].seq if entries else None
        type_name = type_of(payload)
        if type_name:
            entries = self._pending_type.get(type_name, [])
            while entries and now - entries[0].ts > 60:
                entries.pop(0)
            if entries:
                return entries[0].seq
        return None

    def _pop_pending(self, payload: Any) -> int | None:
        now = time.time()
        correlation = correlation_of(payload)
        if correlation:
            key = typed_key(*correlation)
            entries = self._pending_corr.get(key, [])
            while entries and now - entries[0].ts > 120:
                entries.pop(0)
            if entries:
                pending = entries.pop(0)
                if not entries:
                    self._pending_corr.pop(key, None)
                return pending.seq
            return None
        type_name = type_of(payload)
        if type_name:
            entries = self._pending_type.get(type_name, [])
            while entries and now - entries[0].ts > 60:
                entries.pop(0)
            if entries:
                pending = entries.pop(0)
                if not entries:
                    self._pending_type.pop(type_name, None)
                return pending.seq
        return None

    def _is_pending_response(self, payload: Any) -> bool:
        return self._find_pending(payload) is not None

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
        self.ws.disconnect_from()
        try:
            self.workspace.workspace.save_settings()
        except OSError:
            pass
