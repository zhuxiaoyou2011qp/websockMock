"""Automatic replies on the mock server: match inbound type and reply to the sender."""

from __future__ import annotations

import copy
import time
from collections import deque
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ws_mock_client.config import DEFAULT_ECHO_KEYS
from ws_mock_client.jsonutil import (
    PlaceholderError,
    compact,
    correlation_of,
    echo_fields,
    iter_messages,
    looks_like_reply,
    substitute_placeholders,
    type_of,
)
from ws_mock_client.services.workspace import ItemRef, WorkspaceService

from .ws_server import Incoming

MAX_PER_WINDOW = 100
WINDOW_SECONDS = 5.0
DEDUP_SECONDS = 1.0
MAX_DELAY_MS = 5000


class AutoReplyService(QObject):
    sendRequested = Signal(str, dict, str)  # text, meta, client_id
    triggered = Signal(str, str, str)  # reply file, type, client_id
    error = Signal(str)

    def __init__(self, workspace: WorkspaceService, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._workspace = workspace
        self._enabled = True
        self._sent_times: deque[float] = deque()
        self._dedup: dict[str, float] = {}

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def handle(self, incoming: Incoming) -> None:
        if not self._enabled or incoming.payload is None:
            return
        for item in iter_messages(incoming.payload):
            try:
                self._handle_one(item, incoming)
            except PlaceholderError as exc:
                self.error.emit(f"自动应答占位符错误: {exc}")
            except Exception as exc:  # pragma: no cover - defensive
                self.error.emit(f"自动应答失败: {exc}")

    def _handle_one(self, payload: Any, incoming: Incoming) -> None:
        if not isinstance(payload, dict):
            return
        type_name = type_of(payload)
        if not type_name:
            return
        if looks_like_reply(payload):
            return

        match = self._find_reply(type_name)
        if match is None:
            return
        ref, template, meta = match

        reply_payload = copy.deepcopy(template)
        reply_payload = substitute_placeholders(reply_payload, incoming.payload)
        echo_keys = meta.get("echo", list(DEFAULT_ECHO_KEYS)) or []
        if isinstance(reply_payload, dict):
            echo_fields(reply_payload, incoming.payload, echo_keys)

        try:
            text = compact(reply_payload)
        except (TypeError, ValueError) as exc:
            self.error.emit(f"{ref.name} 无法序列化: {exc}")
            return

        correlation = correlation_of(payload)
        dedup_key = (
            f"{incoming.client_id}|{ref.name}|"
            f"{correlation[0] if correlation else ''}|{correlation[1] if correlation else ''}"
        )
        now = time.time()
        if now - self._dedup.get(dedup_key, 0.0) < DEDUP_SECONDS:
            return
        while self._sent_times and now - self._sent_times[0] > WINDOW_SECONDS:
            self._sent_times.popleft()
        if len(self._sent_times) >= MAX_PER_WINDOW:
            self.error.emit("自动应答触发频率超限，已跳过本次回复")
            return

        self._dedup[dedup_key] = now
        self._sent_times.append(now)

        try:
            delay = int(meta.get("delayMs", 0) or 0)
        except (TypeError, ValueError):
            delay = 0
        delay = max(0, min(MAX_DELAY_MS, delay))

        self.triggered.emit(ref.name, type_name, incoming.client_id)
        send_meta = {
            "source": "auto-reply",
            "reply_file": ref.name,
            "incoming_seq": incoming.seq,
            "type": type_name,
        }
        client_id = incoming.client_id
        if delay:
            QTimer.singleShot(delay, lambda: self._dispatch(text, send_meta, client_id))
        else:
            self._dispatch(text, send_meta, client_id)

    def _dispatch(self, text: str, meta: dict, client_id: str) -> None:
        if not self._enabled:
            return
        self.sendRequested.emit(text, meta, client_id)

    def _find_reply(self, type_name: str) -> tuple[ItemRef, Any, dict] | None:
        matches: list[tuple[ItemRef, Any, dict]] = []
        for ref in self._workspace.list_items("reply"):
            meta = self._workspace.meta("reply", ref.name)
            if not bool(meta.get("enabled", True)):
                continue
            try:
                payload = self._workspace.load_payload(ref)
            except Exception as exc:
                self.error.emit(str(exc))
                continue
            if type_of(payload) == type_name:
                matches.append((ref, payload, meta))
        if not matches:
            return None
        if len(matches) > 1:
            names = ", ".join(item[0].name for item in matches)
            self.error.emit(f"多个自动应答条目匹配 type={type_name}: {names}，取第一个")
        return matches[0]
