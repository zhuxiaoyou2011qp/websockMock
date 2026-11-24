"""Workspace model: folder layout, item files, settings persistence."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from ..config import (
    DEFAULT_HOST,
    DEFAULT_PATH,
    DEFAULT_PORT,
    JSON_INDENT,
    KINDS,
    KIND_ALIASES,
)
from ..jsonutil import pretty, sanitize_filename, type_of


class WorkspaceError(Exception):
    """Raised for invalid workspace structure or item payloads."""


def is_writable_dir(path: Path | str) -> bool:
    """Probe a directory with a real temp file (os.access is unreliable on Windows)."""
    directory = Path(path)
    if not directory.is_dir():
        return False
    probe = directory / f".write-check-{os.getpid()}"
    try:
        probe.write_text("ok", encoding="utf-8")
        return True
    except OSError:
        return False
    finally:
        try:
            probe.unlink()
        except OSError:
            pass


@dataclass
class ConnectionSettings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    path: str = DEFAULT_PATH
    auto_reconnect: bool = True
    connect_timeout_ms: int = 5000
    heartbeat_ms: int = 30000

    @property
    def url(self) -> str:
        host = (self.host or DEFAULT_HOST).strip()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        path = (self.path or DEFAULT_PATH).strip()
        if not path.startswith("/"):
            path = "/" + path
        return f"ws://{host}:{self.port}{path}"

    def to_dict(self) -> dict:
        return {
            "host": self.host,
            "port": self.port,
            "path": self.path,
            "autoReconnect": self.auto_reconnect,
            "connectTimeoutMs": self.connect_timeout_ms,
            "heartbeatMs": self.heartbeat_ms,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "ConnectionSettings":
        data = data or {}
        try:
            port = int(data.get("port", DEFAULT_PORT))
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        return cls(
            host=str(data.get("host", DEFAULT_HOST) or DEFAULT_HOST),
            port=min(65535, max(1, port)),
            path=str(data.get("path", DEFAULT_PATH) or DEFAULT_PATH),
            auto_reconnect=bool(data.get("autoReconnect", True)),
            connect_timeout_ms=int(data.get("connectTimeoutMs", 5000) or 5000),
            heartbeat_ms=int(data.get("heartbeatMs", 30000) or 0),
        )


@dataclass
class WorkspaceSettings:
    connection: ConnectionSettings = field(default_factory=ConnectionSettings)
    last_tab: str = "sender"
    auto_scroll: bool = True
    auto_reply_enabled: bool = True
    log_limit: int = 5000
    items: dict[str, dict[str, dict]] = field(default_factory=lambda: {kind: {} for kind in KINDS})

    def to_dict(self) -> dict:
        return {
            "schemaVersion": 1,
            "connection": self.connection.to_dict(),
            "ui": {
                "lastTab": self.last_tab,
                "autoScroll": self.auto_scroll,
                "autoReplyEnabled": self.auto_reply_enabled,
                "logLimit": self.log_limit,
            },
            "items": {kind: dict(self.items.get(kind, {})) for kind in KINDS},
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "WorkspaceSettings":
        data = data or {}
        ui = data.get("ui") or {}
        items_raw = data.get("items") or {}
        items = {kind: {} for kind in KINDS}
        for kind in KINDS:
            kind_items = items_raw.get(kind) or {}
            if isinstance(kind_items, dict):
                items[kind] = {
                    str(name): dict(meta)
                    for name, meta in kind_items.items()
                    if isinstance(meta, dict)
                }
        last_tab = str(ui.get("lastTab", "sender"))
        if last_tab not in KINDS:
            last_tab = "sender"
        return cls(
            connection=ConnectionSettings.from_dict(data.get("connection")),
            last_tab=last_tab,
            auto_scroll=bool(ui.get("autoScroll", True)),
            auto_reply_enabled=bool(ui.get("autoReplyEnabled", True)),
            log_limit=int(ui.get("logLimit", 5000) or 5000),
            items=items,
        )


@dataclass(frozen=True)
class ItemRef:
    kind: str
    name: str
    path: Path

    @property
    def stem(self) -> str:
        return Path(self.name).stem

    def __str__(self) -> str:
        return f"{self.kind}/{self.name}"


class Workspace:
    """Pure filesystem model; no Qt widgets required (easy to unit test)."""

    def __init__(self, root: Path | None = None) -> None:
        self.root: Path | None = None
        self._dirs: dict[str, Path] = {}
        self.settings = WorkspaceSettings()
        self.writable = False
        if root is not None:
            self.open(root)

    @property
    def opened(self) -> bool:
        return self.root is not None

    def create(self, root: Path | str) -> None:
        root_path = Path(root).expanduser().resolve()
        try:
            root_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise WorkspaceError(
                f"无法创建工作区目录: {root_path}\n{exc}\n"
                "请选择有写入权限的目录（例如“文档”），或检查文件夹是否只读。"
            ) from exc
        if not is_writable_dir(root_path):
            raise WorkspaceError(
                f"工作区目录不可写: {root_path}\n"
                "请选择用户目录（例如“文档”），或检查文件夹权限/只读属性；"
                "也可以尝试以管理员身份运行。"
            )
        self.root = root_path
        self.writable = True
        try:
            self._resolve_dirs(create=True)
            self.settings = WorkspaceSettings()
            self.save_settings()
        except OSError as exc:
            raise WorkspaceError(f"初始化工作区失败: {root_path}\n{exc}") from exc

    def open(self, root: Path | str) -> None:
        root_path = Path(root).expanduser().resolve()
        if not root_path.exists():
            raise WorkspaceError(f"工作区不存在: {root_path}")
        if not root_path.is_dir():
            raise WorkspaceError(f"不是文件夹: {root_path}")
        self.root = root_path
        self.writable = is_writable_dir(root_path)
        try:
            self._resolve_dirs(create=True)
        except OSError as exc:
            raise WorkspaceError(
                f"工作区目录不可写，无法补齐 sender/reply/timer 子目录: {root_path}\n{exc}"
            ) from exc
        self._load_settings()

    # -- layout ------------------------------------------------------------
    def _resolve_dirs(self, create: bool) -> None:
        assert self.root is not None
        for kind in KINDS:
            canonical = self.root / kind
            alias = next((name for name, target in KIND_ALIASES.items() if target == kind), None)
            alias_path = self.root / alias if alias else None
            if canonical.exists():
                chosen = canonical
            elif alias_path is not None and alias_path.exists():
                chosen = alias_path
            else:
                chosen = canonical
                if create:
                    chosen.mkdir(parents=True, exist_ok=True)
            self._dirs[kind] = chosen

    def dir_for(self, kind: str) -> Path:
        if kind not in self._dirs:
            raise WorkspaceError(f"未知分类: {kind}")
        return self._dirs[kind]

    def list_items(self, kind: str) -> list[ItemRef]:
        directory = self.dir_for(kind)
        if not directory.exists():
            return []
        refs = [
            ItemRef(kind, path.name, path)
            for path in sorted(directory.glob("*.json"), key=lambda p: p.name.lower())
            if path.is_file()
        ]
        return refs

    def find_item(self, kind: str, name: str) -> ItemRef | None:
        for ref in self.list_items(kind):
            if ref.name == name:
                return ref
        return None

    # -- item files --------------------------------------------------------
    def read_text(self, ref: ItemRef) -> str:
        try:
            return ref.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise WorkspaceError(f"读取失败 {ref.name}: {exc}") from exc

    def load_payload(self, ref: ItemRef) -> dict:
        text = self.read_text(ref)
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise WorkspaceError(f"{ref.name} JSON 解析失败（第 {exc.lineno} 行）: {exc.msg}") from exc
        if not isinstance(payload, dict):
            raise WorkspaceError(f"{ref.name} 顶层必须是 JSON 对象")
        return payload

    def create_item(
        self,
        kind: str,
        type_name: str,
        data: Any,
        extra: dict | None = None,
        filename: str | None = None,
    ) -> ItemRef:
        type_name = (type_name or "").strip()
        if not type_name:
            raise WorkspaceError("type 不能为空")
        payload = dict(extra or {})
        payload["type"] = type_name
        payload["data"] = data
        directory = self.dir_for(kind)
        directory.mkdir(parents=True, exist_ok=True)
        proposed = filename or f"{sanitize_filename(type_name)}.json"
        if not proposed.lower().endswith(".json"):
            proposed += ".json"
        target = self._unique_path(directory, sanitize_filename(Path(proposed).stem) + ".json")
        self._atomic_write(target, pretty(payload) + "\n")
        return ItemRef(kind, target.name, target)

    def update_item(self, ref: ItemRef, payload: dict) -> None:
        if not isinstance(payload, dict):
            raise WorkspaceError("报文顶层必须是 JSON 对象")
        self._atomic_write(ref.path, pretty(payload) + "\n")

    def delete_item(self, ref: ItemRef) -> None:
        try:
            ref.path.unlink()
        except OSError as exc:
            raise WorkspaceError(f"删除失败 {ref.name}: {exc}") from exc

    def item_type(self, ref: ItemRef) -> str:
        try:
            payload = self.load_payload(ref)
        except WorkspaceError:
            return "?"
        return type_of(payload) or "?"

    def _unique_path(self, directory: Path, name: str) -> Path:
        candidate = directory / name
        if not candidate.exists():
            return candidate
        stem, suffix = Path(name).stem, Path(name).suffix or ".json"
        index = 2
        while True:
            candidate = directory / f"{stem}_{index}{suffix}"
            if not candidate.exists():
                return candidate
            index += 1

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            # 覆盖只读文件时先去掉只读属性，否则 Windows 上 os.replace 会拒绝访问
            if path.exists():
                try:
                    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
            last_error: OSError | None = None
            for attempt in range(3):
                try:
                    os.replace(temp_name, path)
                    return
                except PermissionError as exc:
                    last_error = exc
                    if attempt < 2:
                        time.sleep(0.05)
            if last_error is not None:
                raise WorkspaceError(
                    f"写入文件失败: {path}\n{last_error}\n"
                    "请检查文件是否只读、被其他程序占用，或所在目录是否有写入权限。"
                ) from last_error
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    # -- settings ----------------------------------------------------------
    def _load_settings(self) -> None:
        assert self.root is not None
        path = self.root / "workspace.json"
        if not path.exists():
            self.settings = WorkspaceSettings()
            self.save_settings()
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        self.settings = WorkspaceSettings.from_dict(data if isinstance(data, dict) else {})

    def save_settings(self) -> None:
        if self.root is None:
            return
        self._atomic_write(self.root / "workspace.json", pretty(self.settings.to_dict()) + "\n")

    def meta(self, kind: str, name: str) -> dict:
        return dict(self.settings.items.get(kind, {}).get(name, {}))

    def set_meta(self, kind: str, name: str, **kwargs: Any) -> None:
        bucket = self.settings.items.setdefault(kind, {})
        meta = dict(bucket.get(name, {}))
        meta.update(kwargs)
        bucket[name] = meta
        self.save_settings()

    def remove_meta(self, kind: str, name: str) -> None:
        bucket = self.settings.items.get(kind, {})
        if name in bucket:
            bucket.pop(name)
            self.save_settings()

    def timer_interval(self, ref: ItemRef) -> int:
        meta = self.meta("timer", ref.name)
        if "intervalMs" in meta:
            try:
                return max(50, int(meta["intervalMs"]))
            except (TypeError, ValueError):
                pass
        try:
            payload = self.load_payload(ref)
            duration = payload.get("duration")
            if isinstance(duration, (int, float)) and duration > 0:
                return max(50, int(duration))
        except WorkspaceError:
            pass
        return 1000

    def reply_enabled(self, ref: ItemRef) -> bool:
        return bool(self.meta("reply", ref.name).get("enabled", True))

    def scan(self) -> dict[str, list[ItemRef]]:
        return {kind: self.list_items(kind) for kind in KINDS}


class WorkspaceService(QObject):
    """Qt wrapper adding file watching and change signals."""

    itemsChanged = Signal(str)
    settingsChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.workspace = Workspace()
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._schedule_refresh)
        self._watcher.fileChanged.connect(self._schedule_refresh)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._emit_refresh)
        self._watching = False

    # -- delegates ---------------------------------------------------------
    def open(self, root: Path | str) -> None:
        self.workspace.open(root)
        self._start_watching()

    def create(self, root: Path | str) -> None:
        self.workspace.create(root)
        self._start_watching()

    def close(self) -> None:
        self._stop_watching()
        self.workspace = Workspace()

    @property
    def opened(self) -> bool:
        return self.workspace.opened

    def list_items(self, kind: str) -> list[ItemRef]:
        return self.workspace.list_items(kind)

    def find_item(self, kind: str, name: str) -> ItemRef | None:
        return self.workspace.find_item(kind, name)

    def load_payload(self, ref: ItemRef) -> dict:
        return self.workspace.load_payload(ref)

    def read_text(self, ref: ItemRef) -> str:
        return self.workspace.read_text(ref)

    def create_item(self, *args: Any, **kwargs: Any) -> ItemRef:
        return self.workspace.create_item(*args, **kwargs)

    def update_item(self, ref: ItemRef, payload: dict) -> None:
        self.workspace.update_item(ref, payload)

    def delete_item(self, ref: ItemRef) -> None:
        self.workspace.delete_item(ref)
        self.workspace.remove_meta(ref.kind, ref.name)

    def save_settings(self) -> None:
        self.workspace.save_settings()
        self.settingsChanged.emit()

    def meta(self, kind: str, name: str) -> dict:
        return self.workspace.meta(kind, name)

    def set_meta(self, kind: str, name: str, **kwargs: Any) -> None:
        self.workspace.set_meta(kind, name, **kwargs)

    def timer_interval(self, ref: ItemRef) -> int:
        return self.workspace.timer_interval(ref)

    def reply_enabled(self, ref: ItemRef) -> bool:
        return self.workspace.reply_enabled(ref)

    # -- watching ----------------------------------------------------------
    def _start_watching(self) -> None:
        self._stop_watching()
        if not self.workspace.opened or self.workspace.root is None:
            return
        # Only directories are watched: workspace.json is rewritten by the app
        # itself (tab changes, meta updates), and watching it would reset the
        # tables/selection on every save.
        paths = [str(self.workspace.dir_for(kind)) for kind in KINDS]
        existing = [path for path in paths if Path(path).exists()]
        if existing:
            self._watcher.addPaths(existing)
        self._watching = True

    def _stop_watching(self) -> None:
        if self._watcher.directories() or self._watcher.files():
            self._watcher.removePaths(self._watcher.directories() + self._watcher.files())
        self._watching = False

    def _schedule_refresh(self, _path: str) -> None:
        self._debounce.start()

    def _emit_refresh(self) -> None:
        for kind in KINDS:
            self.itemsChanged.emit(kind)
