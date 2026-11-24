"""In-memory message log model and filter proxy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

from ..config import LOG_LIMIT

COLUMNS = ("时间", "方向", "来源", "type", "关联键", "结果", "摘要")
DIRECTION_TEXT = {"out": "↑", "in": "↓", "sys": "●"}
SOURCE_TEXT = {
    "manual": "手动",
    "timer": "定时",
    "auto-reply": "自动应答",
    "recv": "接收",
    "system": "系统",
}


@dataclass
class LogEntry:
    seq: int
    ts: float
    direction: str
    source: str
    type_name: str = ""
    correlation: str = ""
    result: str = ""
    summary: str = ""
    payload: Any = None
    text: str = ""
    note: str = ""
    level: str = "info"
    matched_seq: int | None = None

    @property
    def time_text(self) -> str:
        return datetime.fromtimestamp(self.ts).strftime("%H:%M:%S.%f")[:-3]


class LogModel(QAbstractTableModel):
    EntryRole = Qt.ItemDataRole.UserRole + 1

    def __init__(self, limit: int = LOG_LIMIT, parent=None) -> None:
        super().__init__(parent)
        self._entries: list[LogEntry] = []
        self._limit = max(50, limit)

    # -- Qt model ----------------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(COLUMNS):
            return COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._entries)):
            return None
        entry = self._entries[index.row()]
        if role == int(self.EntryRole):
            return entry
        if role == Qt.ItemDataRole.DisplayRole:
            values = (
                entry.time_text,
                DIRECTION_TEXT.get(entry.direction, entry.direction),
                SOURCE_TEXT.get(entry.source, entry.source),
                entry.type_name,
                entry.correlation,
                entry.result,
                entry.summary,
            )
            return values[index.column()] if index.column() < len(values) else ""
        if role == Qt.ItemDataRole.ToolTipRole:
            return entry.note or entry.text[:1000]
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() == 1:
            return int(Qt.AlignmentFlag.AlignCenter)
        return None

    # -- API ---------------------------------------------------------------
    def append(self, entry: LogEntry) -> None:
        while len(self._entries) >= self._limit:
            self.beginRemoveRows(QModelIndex(), 0, 0)
            self._entries.pop(0)
            self.endRemoveRows()
        row = len(self._entries)
        self.beginInsertRows(QModelIndex(), row, row)
        self._entries.append(entry)
        self.endInsertRows()

    def clear(self) -> None:
        self.beginResetModel()
        self._entries.clear()
        self.endResetModel()

    def entry_at(self, row: int) -> LogEntry | None:
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def entries(self) -> list[LogEntry]:
        return list(self._entries)

    @property
    def count(self) -> int:
        return len(self._entries)

    def set_limit(self, limit: int) -> None:
        self._limit = max(50, int(limit))


class LogFilterProxy(QSortFilterProxyModel):
    """Filter by direction / errors."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._mode = "all"

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.invalidateFilter()

    @property
    def mode(self) -> str:
        return self._mode

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        model = self.sourceModel()
        entry = model.entry_at(source_row) if isinstance(model, LogModel) else None
        if entry is None:
            return True
        if self._mode == "out":
            return entry.direction == "out"
        if self._mode == "in":
            return entry.direction == "in"
        if self._mode == "error":
            return entry.level in ("error", "warn")
        return True
