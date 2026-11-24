"""Table model shared by the three item tabs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor

from ..services.workspace import ItemRef


@dataclass
class ItemRow:
    ref: ItemRef
    type_name: str = ""
    status: str = ""
    interval: str = ""
    valid: bool = True


class ItemTableModel(QAbstractTableModel):
    RowRole = Qt.ItemDataRole.UserRole + 1

    def __init__(self, columns: Sequence[str], parent=None) -> None:
        super().__init__(parent)
        self._columns = tuple(columns)
        self._rows: list[ItemRow] = []

    # -- Qt model ----------------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self._columns[section] if 0 <= section < len(self._columns) else None
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role == int(self.RowRole):
            return row
        if role == Qt.ItemDataRole.DisplayRole:
            header = self._columns[index.column()]
            if header == "名称":
                return row.ref.name
            if header == "type":
                return row.type_name
            if header == "间隔":
                return row.interval
            if header == "状态":
                return row.status
            return ""
        if role == Qt.ItemDataRole.ForegroundRole and not row.valid:
            return QBrush(QColor("#c0392b"))
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{row.ref.kind}/{row.ref.name}\n{row.status}"
        return None

    # -- API ---------------------------------------------------------------
    def set_rows(self, rows: list[ItemRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_at(self, index: QModelIndex) -> ItemRow | None:
        if index.isValid() and 0 <= index.row() < len(self._rows):
            return self._rows[index.row()]
        return None

    def rows(self) -> list[ItemRow]:
        return list(self._rows)
