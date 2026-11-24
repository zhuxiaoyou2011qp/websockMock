"""Create / edit item dialog."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
)

from ..config import (
    DEFAULT_ECHO_KEYS,
    DEFAULT_TIMER_MS,
    MAX_TIMER_MS,
    MIN_TIMER_MS,
)
from ..jsonutil import pretty, sanitize_filename


class ItemDialog(QDialog):
    def __init__(
        self,
        kind: str,
        parent=None,
        *,
        payload: dict | None = None,
        meta: dict | None = None,
        filename: str = "",
    ) -> None:
        super().__init__(parent)
        self._kind = kind
        self._editing = payload is not None
        self._payload = dict(payload or {})
        self._meta = dict(meta or {})
        self._filename_edited = bool(filename)

        title = "编辑" if self._editing else "新建"
        self.setWindowTitle(f"{title} {kind} 条目")
        self.setModal(True)
        self.resize(680, 640)

        self._filename = QLineEdit(filename)
        self._filename.setPlaceholderText("留空则按 type 自动命名")
        if self._editing:
            self._filename.setEnabled(False)

        self._type = QLineEdit(str(self._payload.get("type", "")))
        self._type.setPlaceholderText("必填，例如 getTaskList")

        self._data = QPlainTextEdit()
        self._data.setPlaceholderText("可留空，保存时自动为 {}；输入时实时校验 JSON")
        self._data.setMinimumHeight(160)
        if "data" in self._payload:
            self._data.setPlainText(pretty(self._payload["data"]))
        else:
            self._data.setPlainText("{}")

        extra = {key: value for key, value in self._payload.items() if key not in ("type", "data")}
        self._extra = QPlainTextEdit()
        self._extra.setPlaceholderText('可选的额外顶层字段，JSON 对象，例如 {"ori": "ui"}')
        self._extra.setMinimumHeight(90)
        self._extra.setPlainText(pretty(extra) if extra else "")

        form = QFormLayout()
        form.addRow("文件名", self._filename)
        form.addRow("type", self._type)
        form.addRow("data", self._data)
        form.addRow("额外字段", self._extra)

        layout = QVBoxLayout(self)
        layout.addLayout(form)

        if kind == "timer":
            default_interval = int(self._meta.get("intervalMs", DEFAULT_TIMER_MS) or DEFAULT_TIMER_MS)
            self._interval = QSpinBox()
            self._interval.setRange(MIN_TIMER_MS, MAX_TIMER_MS)
            self._interval.setSingleStep(100)
            self._interval.setValue(default_interval)
            self._interval.setSuffix(" ms")
            box = QGroupBox("定时器设置")
            box_form = QFormLayout(box)
            box_form.addRow("间隔", self._interval)
            layout.addWidget(box)

        if kind == "reply":
            self._reply_enabled = QCheckBox("启用自动应答")
            self._reply_enabled.setChecked(bool(self._meta.get("enabled", True)))
            self._delay = QSpinBox()
            self._delay.setRange(0, 5000)
            self._delay.setSingleStep(100)
            self._delay.setValue(int(self._meta.get("delayMs", 0) or 0))
            self._delay.setSuffix(" ms")
            echo = self._meta.get("echo", list(DEFAULT_ECHO_KEYS)) or []
            self._echo = QLineEdit(", ".join(str(item) for item in echo))
            self._echo.setPlaceholderText("reqId, id")
            box = QGroupBox("自动应答设置")
            box_form = QFormLayout(box)
            box_form.addRow("", self._reply_enabled)
            box_form.addRow("延迟", self._delay)
            box_form.addRow("回显关联字段", self._echo)
            layout.addWidget(box)

        self._error = QLabel()
        self._error.setObjectName("DialogError")
        self._error.setWordWrap(True)
        self._error.setVisible(False)
        layout.addWidget(self._error)

        preview_box = QGroupBox("预览")
        preview_layout = QVBoxLayout(preview_box)
        self._preview = QPlainTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setMinimumHeight(110)
        preview_layout.addWidget(self._preview)
        layout.addWidget(preview_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._save_button = buttons.button(QDialogButtonBox.StandardButton.Save)

        self._type.textEdited.connect(self._on_type_edited)
        self._type.textChanged.connect(self._refresh_preview)
        self._data.textChanged.connect(self._refresh_preview)
        self._extra.textChanged.connect(self._refresh_preview)
        self._filename.textEdited.connect(lambda: setattr(self, "_filename_edited", True))
        self._refresh_preview()

    # -- helpers -----------------------------------------------------------
    def _on_type_edited(self, text: str) -> None:
        if self._editing or self._filename_edited:
            return
        self._filename.setText(f"{sanitize_filename(text)}.json" if text.strip() else "")

    def _parse(self, widget: QPlainTextEdit, label: str) -> Any:
        text = widget.toPlainText().strip()
        if not text:
            # data 允许留空，保存为 {}
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{label} JSON 解析失败（第 {exc.lineno} 行）: {exc.msg}") from exc

    def _validate(self) -> tuple[dict | None, str | None, str | None]:
        """Return (payload, error, invalid_field)."""
        type_name = self._type.text().strip()
        if not type_name:
            return None, "type 不能为空", "type"
        try:
            data = self._parse(self._data, "data")
        except ValueError as exc:
            return None, str(exc), "data"
        try:
            extra = self._parse(self._extra, "额外字段")
        except ValueError as exc:
            return None, str(exc), "extra"
        if not isinstance(extra, dict):
            return None, "额外字段必须是 JSON 对象", "extra"
        payload = dict(extra)
        payload["type"] = type_name
        payload["data"] = data
        return payload, None, None

    def _build_payload(self) -> dict:
        payload, error, _field = self._validate()
        if error:
            raise ValueError(error)
        assert payload is not None
        return payload

    @staticmethod
    def _mark_invalid(widget, invalid: bool) -> None:
        widget.setProperty("invalid", "true" if invalid else "false")
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _refresh_preview(self) -> None:
        payload, error, field = self._validate()
        self._mark_invalid(self._type, field == "type")
        self._mark_invalid(self._data, field == "data")
        self._mark_invalid(self._extra, field == "extra")

        if payload is None:
            self._error.setText(error or "输入不合法")
            self._error.setVisible(True)
            self._preview.setPlainText("")
            self._save_button.setEnabled(False)
            return

        self._error.setVisible(False)
        self._preview.setPlainText(pretty(payload))
        self._save_button.setEnabled(True)

    def _on_accept(self) -> None:
        try:
            payload = self._build_payload()
        except ValueError as exc:
            QMessageBox.warning(self, "JSON 错误", str(exc))
            return
        filename = self._filename.text().strip()
        if not filename:
            filename = f"{sanitize_filename(str(payload.get('type', '')))}.json"
        if not filename.lower().endswith(".json"):
            filename += ".json"
        self._final_payload = payload
        self._final_filename = filename
        self.accept()

    # -- results -----------------------------------------------------------
    def payload(self) -> dict:
        return self._final_payload

    def filename(self) -> str:
        return self._final_filename

    def meta(self) -> dict:
        result: dict = {}
        if self._kind == "timer":
            result["intervalMs"] = self._interval.value()
        if self._kind == "reply":
            result["enabled"] = self._reply_enabled.isChecked()
            result["delayMs"] = self._delay.value()
            echo_text = self._echo.text().strip()
            result["echo"] = [item.strip() for item in echo_text.split(",") if item.strip()]
        return result
