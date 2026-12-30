"""Global constants and application-wide settings for the mock server."""

from __future__ import annotations

import json
import os

from PySide6.QtCore import QSettings

APP_NAME = "ws-mock-server"
APP_DISPLAY_NAME = "WebSocket Mock Server"
APP_VERSION = "0.1.0"

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 9001


def make_qsettings() -> QSettings:
    override = os.environ.get("WS_MOCK_SERVER_SETTINGS")
    if override:
        return QSettings(override, QSettings.IniFormat)
    return QSettings(QSettings.IniFormat, QSettings.UserScope, APP_NAME, APP_NAME)


class ServerAppSettings:
    """Recent workspaces, window geometry and default listen address."""

    def __init__(self) -> None:
        self._settings = make_qsettings()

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
        self._settings.setValue("recentWorkspaces", json.dumps(items[:10], ensure_ascii=False))

    def last_workspace(self) -> str | None:
        value = self._settings.value("lastWorkspace", "")
        return str(value) if value else None

    def set_last_workspace(self, path: str | None) -> None:
        self._settings.setValue("lastWorkspace", path or "")

    def window_geometry(self) -> bytes | None:
        value = self._settings.value("windowGeometry")
        if value is None:
            return None
        if isinstance(value, bytes):
            return value
        return bytes(value)

    def set_window_geometry(self, data: bytes) -> None:
        self._settings.setValue("windowGeometry", data)

    def default_listen(self) -> dict:
        value = self._settings.value("defaultListen", "")
        if not value:
            return {}
        try:
            data = json.loads(value) if isinstance(value, str) else {}
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def set_default_listen(self, data: dict) -> None:
        self._settings.setValue("defaultListen", json.dumps(data, ensure_ascii=False))

    def sync(self) -> None:
        self._settings.sync()
