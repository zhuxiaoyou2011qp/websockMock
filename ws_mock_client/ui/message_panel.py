"""Bottom message panel: connection status + Postman-like traffic log."""

from __future__ import annotations

import json
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..jsonutil import pretty
from ..services.log import LogEntry, LogFilterProxy, LogModel
from .widgets import STATE_TEXT, StatusDot


class MessagePanel(QWidget):
    clearRequested = Signal()
    autoScrollChanged = Signal(bool)

    def __init__(self, model: LogModel, proxy: LogFilterProxy, parent=None) -> None:
        super().__init__(parent)
        self._model = model
        self._proxy = proxy

        self._dot = StatusDot()
        self._state = QLabel(STATE_TEXT["DISCONNECTED"])
        self._state.setObjectName("StateLabel")
        self._url = QLabel("")
        self._url.setObjectName("MutedLabel")
        self._counts = QLabel("发送 0 · 接收 0")
        self._counts.setObjectName("MutedLabel")
        self._last_error = QLabel("最后错误：无")
        self._last_error.setObjectName("MutedLabel")
        self._last_error.setMaximumWidth(420)
        self._last_error.setWordWrap(False)

        status_row = QHBoxLayout()
        status_row.addWidget(self._dot)
        status_row.addWidget(self._state)
        status_row.addSpacing(8)
        status_row.addWidget(self._url)
        status_row.addStretch(1)
        status_row.addWidget(self._counts)
        status_row.addSpacing(12)
        status_row.addWidget(self._last_error)

        self._filter = QComboBox()
        self._filter.addItem("全部", "all")
        self._filter.addItem("发送", "out")
        self._filter.addItem("接收", "in")
        self._filter.addItem("错误", "error")
        self._filter.currentIndexChanged.connect(self._on_filter_changed)

        self._auto_scroll = QCheckBox("自动滚动")
        self._auto_scroll.setChecked(True)
        self._auto_scroll.toggled.connect(self.autoScrollChanged.emit)
        self._clear = QPushButton("清空")
        self._export = QPushButton("导出 JSONL")
        self._clear.clicked.connect(self._on_clear)
        self._export.clicked.connect(self._on_export)

        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("报文日志"))
        toolbar.addWidget(self._filter)
        toolbar.addWidget(self._auto_scroll)
        toolbar.addStretch(1)
        toolbar.addWidget(self._clear)
        toolbar.addWidget(self._export)

        self._table = QTableView()
        self._table.setModel(proxy)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._table.horizontalHeader().setStretchLastSection(True)
        for index, width in enumerate((92, 42, 68, 120, 130, 70)):
            self._table.setColumnWidth(index, width)

        self._detail = QPlainTextEdit()
        self._detail.setReadOnly(True)
        self._detail.setFont(QFont("Consolas", 9))
        self._detail.setPlaceholderText("选中一条报文查看完整内容")

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._table)
        splitter.addWidget(self._detail)
        splitter.setSizes([260, 240])
        self._detail.setMinimumHeight(110)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.addLayout(status_row)
        layout.addLayout(toolbar)
        layout.addWidget(splitter, 1)

        self._model.rowsInserted.connect(self._on_rows_inserted)
        self._model.modelReset.connect(self._refresh_counts)
        self._table.selectionModel().selectionChanged.connect(self._on_selection_changed)

    # -- status ------------------------------------------------------------
    def set_state(self, state: str) -> None:
        self._dot.set_state(state)
        self._state.setText(STATE_TEXT.get(state, state))
        self._state.setProperty("state", state)
        self._state.style().unpolish(self._state)
        self._state.style().polish(self._state)

    def set_url(self, url: str) -> None:
        self._url.setText(url)

    def set_last_error(self, message: str) -> None:
        self._last_error.setText(f"最后错误：{message}" if message else "最后错误：无")

    def set_auto_scroll(self, enabled: bool) -> None:
        self._auto_scroll.blockSignals(True)
        self._auto_scroll.setChecked(bool(enabled))
        self._auto_scroll.blockSignals(False)

    def _refresh_counts(self) -> None:
        entries = self._model.entries()
        sent = sum(1 for entry in entries if entry.direction == "out")
        received = sum(1 for entry in entries if entry.direction == "in")
        self._counts.setText(f"发送 {sent} · 接收 {received}")

    # -- table -------------------------------------------------------------
    def _on_rows_inserted(self, parent, first: int, last: int) -> None:
        self._refresh_counts()
        if self._auto_scroll.isChecked():
            self._table.scrollToBottom()

    def _on_selection_changed(self, *_args) -> None:
        index = self._table.currentIndex()
        if not index.isValid():
            self._detail.clear()
            return
        source = self._proxy.mapToSource(index)
        entry = self._model.entry_at(source.row())
        if entry is None:
            self._detail.clear()
            return
        self._show_entry(entry)

    def _show_entry(self, entry: LogEntry) -> None:
        parts = []
        if entry.note:
            parts.append(entry.note)
        if entry.payload is not None:
            parts.append(pretty(entry.payload))
        else:
            parts.append(entry.text)
        self._detail.setPlainText("\n\n".join(parts))

    def _on_filter_changed(self, _index: int) -> None:
        self._proxy.set_mode(str(self._filter.currentData()))

    def _on_clear(self) -> None:
        self.clearRequested.emit()

    def clear_view(self) -> None:
        self._detail.clear()
        self._refresh_counts()

    # -- export ------------------------------------------------------------
    def _on_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出报文日志", "message-log.jsonl", "JSON Lines (*.jsonl)")
        if not path:
            return
        with open(path, "w", encoding="utf-8", newline="\n") as stream:
            for entry in self._model.entries():
                record = {
                    "time": datetime.fromtimestamp(entry.ts).isoformat(timespec="milliseconds"),
                    "direction": entry.direction,
                    "source": entry.source,
                    "type": entry.type_name,
                    "correlation": entry.correlation,
                    "result": entry.result,
                    "note": entry.note,
                    "payload": entry.payload,
                    "text": entry.text,
                }
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
