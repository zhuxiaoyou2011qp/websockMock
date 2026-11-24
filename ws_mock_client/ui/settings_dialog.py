"""Connection settings dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)

from ..services.workspace import ConnectionSettings


class SettingsDialog(QDialog):
    def __init__(self, settings: ConnectionSettings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("WebSocket 目标地址")
        self.setModal(True)
        self.setMinimumWidth(420)

        self._host = QLineEdit(settings.host)
        self._host.setPlaceholderText("例如 127.0.0.1")
        self._port = QSpinBox()
        self._port.setRange(1, 65535)
        self._port.setValue(settings.port)
        self._path = QLineEdit(settings.path)
        self._path.setPlaceholderText("/")
        self._auto_reconnect = QCheckBox("断线自动重连")
        self._auto_reconnect.setChecked(settings.auto_reconnect)
        self._timeout = QSpinBox()
        self._timeout.setRange(500, 60000)
        self._timeout.setSingleStep(500)
        self._timeout.setValue(settings.connect_timeout_ms)
        self._timeout.setSuffix(" ms")
        self._heartbeat = QSpinBox()
        self._heartbeat.setRange(0, 300000)
        self._heartbeat.setSingleStep(5000)
        self._heartbeat.setValue(settings.heartbeat_ms)
        self._heartbeat.setSuffix(" ms")
        self._heartbeat.setSpecialValueText("关闭")

        form = QFormLayout()
        form.addRow("主机 / IP", self._host)
        form.addRow("端口", self._port)
        form.addRow("路径", self._path)
        form.addRow("连接超时", self._timeout)
        form.addRow("心跳间隔", self._heartbeat)
        form.addRow("", self._auto_reconnect)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.setLayout(layout)

    def _on_accept(self) -> None:
        if not self._host.text().strip():
            QMessageBox.warning(self, "参数错误", "主机 / IP 不能为空")
            return
        self.accept()

    def values(self) -> ConnectionSettings:
        return ConnectionSettings(
            host=self._host.text().strip(),
            port=self._port.value(),
            path=self._path.text().strip() or "/",
            auto_reconnect=self._auto_reconnect.isChecked(),
            connect_timeout_ms=self._timeout.value(),
            heartbeat_ms=self._heartbeat.value(),
        )
