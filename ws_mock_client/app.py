"""Application entry point."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from .config import APP_DISPLAY_NAME, APP_VERSION
from .controller import AppController
from .ui.main_window import MainWindow


def _stylesheet() -> str:
    path = Path(__file__).with_name("resources") / "app.qss"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_DISPLAY_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName("ws-mock-client")
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(_stylesheet())

    controller = AppController()
    window = MainWindow(controller)
    window.show()
    controller.open_last_workspace()
    return app.exec()
