"""Global constants and application-wide settings helpers."""

from __future__ import annotations

import json
import os

from PySide6.QtCore import QSettings

APP_NAME = "ws-mock-client"
APP_DISPLAY_NAME = "WebSocket Mock Client"
APP_VERSION = "0.1.0"

KINDS = ("sender", "reply", "timer")
KIND_LABELS = {"sender": "Sender", "reply": "Reply", "timer": "Timer"}
KIND_DIR_LABELS = {"sender": "请求", "reply": "自动应答", "timer": "定时器"}
KIND_ALIASES = {"replay": "reply", "time": "timer"}

# 关联键 / 类型键 / 结果键：协议无关，按顺序取第一个存在的字段
CORRELATION_KEYS = ("reqId", "id")
TYPE_KEYS = ("type", "instruct")
RESULT_KEYS = ("result", "status")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9001
DEFAULT_PATH = "/"
DEFAULT_ECHO_KEYS = ("reqId", "id")

MIN_TIMER_MS = 50
MAX_TIMER_MS = 3_600_000
DEFAULT_TIMER_MS = 1000

LOG_LIMIT = 5000
JSON_INDENT = 4

RECENT_LIMIT = 10


def make_qsettings() -> QSettings:
    """Application settings stored under %APPDATA%/ws-mock-client."""
    override = os.environ.get("WS_MOCK_CLIENT_SETTINGS")
    if override:
        return QSettings(override, QSettings.IniFormat)
    return QSettings(QSettings.IniFormat, QSettings.UserScope, APP_NAME, APP_NAME)


class AppSettings:
    """Small wrapper around QSettings for recent workspaces and geometry."""

    def __init__(self) -> None:
        self._settings = make_qsettings()

    # -- recent workspaces -------------------------------------------------
    def recent_workspaces(self) -> list[str]:
        raw = self._settings.value("recentWorkspaces", "[]")
        try:
            data = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except (TypeError, ValueError):
            return []
        return [str(item) for item in data if item]

    def add_recent_workspace(self, path: str) -> None:
        items = [item for item in self.recent_workspaces() if item != path]
        items.insert(0, path)
        self._settings.setValue("recentWorkspaces", json.dumps(items[:RECENT_LIMIT], ensure_ascii=False))

    def last_workspace(self) -> str | None:
        value = self._settings.value("lastWorkspace", "")
        return str(value) if value else None

    def set_last_workspace(self, path: str | None) -> None:
        self._settings.setValue("lastWorkspace", path or "")

    # -- window ------------------------------------------------------------
    def window_geometry(self) -> bytes | None:
        value = self._settings.value("windowGeometry")
        if value is None:
            return None
        if isinstance(value, bytes):
            return value
        return bytes(value)

    def set_window_geometry(self, data: bytes) -> None:
        self._settings.setValue("windowGeometry", data)

    # -- defaults ----------------------------------------------------------
    def default_connection(self) -> dict:
        value = self._settings.value("defaultConnection", "")
        if not value:
            return {}
        try:
            data = json.loads(value) if isinstance(value, str) else {}
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def set_default_connection(self, data: dict) -> None:
        self._settings.setValue("defaultConnection", json.dumps(data, ensure_ascii=False))

    def sync(self) -> None:
        self._settings.sync()
