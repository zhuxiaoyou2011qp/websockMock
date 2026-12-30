"""Listen address dialog for the mock server."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)


class ListenSettingsDialog(QDialog):
    def __init__(self, host: str, port: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("监听地址")
        self.setModal(True)
        self.setMinimumWidth(420)

        self._host = QLineEdit(host)
        self._host.setPlaceholderText("0.0.0.0 表示允许局域网/本机连接")
        self._port = QSpinBox()
        self._port.setRange(1, 65535)
        self._port.setValue(max(1, min(65535, int(port))))

        hint = QLabel("本机测试可用 127.0.0.1；允许其他设备连接请用 0.0.0.0。")
        hint.setObjectName("MutedLabel")
        hint.setWordWrap(True)

        form = QFormLayout()
        form.addRow("监听 IP / 主机", self._host)
        form.addRow("端口", self._port)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(buttons)
        self.setLayout(layout)

    def _on_accept(self) -> None:
        if not self._host.text().strip():
            QMessageBox.warning(self, "参数错误", "监听 IP / 主机不能为空")
            return
        self.accept()

    def values(self) -> tuple[str, int]:
        return self._host.text().strip(), self._port.value()
