"""Small custom widgets."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

STATE_COLORS = {
    "DISCONNECTED": "#9aa0a6",
    "CONNECTING": "#f2b134",
    "CONNECTED": "#2ecc71",
    "RECONNECTING": "#e67e22",
    "LISTENING": "#2ecc71",
    "STOPPED": "#9aa0a6",
}

STATE_TEXT = {
    "DISCONNECTED": "未连接",
    "CONNECTING": "连接中",
    "CONNECTED": "已连接",
    "RECONNECTING": "重连中",
    "LISTENING": "监听中",
    "STOPPED": "已停止",
}


class StatusDot(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._state = "DISCONNECTED"
        self.setFixedSize(14, 14)

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        color = QColor(STATE_COLORS.get(self._state, "#9aa0a6"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color.darker(130), 1))
        painter.setBrush(color)
        painter.drawEllipse(QPointF(7, 7), 5, 5)
        painter.end()
