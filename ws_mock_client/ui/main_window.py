"""Main application window."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_DISPLAY_NAME, APP_VERSION, KINDS, KIND_LABELS
from ..controller import AppController
from ..services.log import LogFilterProxy
from ..services.workspace import ConnectionSettings, ItemRef
from .item_dialog import ItemDialog
from .item_tab import ItemTab
from .message_panel import MessagePanel
from .settings_dialog import SettingsDialog
from .widgets import STATE_TEXT, StatusDot


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController) -> None:
        super().__init__()
        from ..config import AppSettings

        self.controller = controller
        self._app_settings = AppSettings()
        self._current_settings = None

        self._build_actions()
        self._build_ui()
        self._wire_signals()
        self._restore_geometry()

        self._update_connection(controller.ws.state)
        if controller.opened:
            self._on_workspace_opened(controller.settings)
        else:
            self._update_workspace_enabled(False)

    # -- actions -----------------------------------------------------------
    def _build_actions(self) -> None:
        self.new_workspace_action = QAction("新建工作区…", self)
        self.new_workspace_action.setShortcut(QKeySequence.StandardKey.New)
        self.new_workspace_action.triggered.connect(self._new_workspace)

        self.open_workspace_action = QAction("打开工作区…", self)
        self.open_workspace_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_workspace_action.triggered.connect(self._open_workspace)

        self.recent_menu = QMenu(self)
        self.recent_menu.setTitle("最近打开")

        self.open_folder_action = QAction("在资源管理器中打开", self)
        self.open_folder_action.triggered.connect(self._open_in_explorer)

        self.exit_action = QAction("退出", self)
        self.exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self.exit_action.triggered.connect(self.close)

        self.connect_action = QAction("连接", self)
        self.connect_action.triggered.connect(self._toggle_connection)

        self.settings_action = QAction("设置目标地址…", self)
        self.settings_action.triggered.connect(self._edit_settings)

        self.clear_log_action = QAction("清空日志", self)
        self.clear_log_action.triggered.connect(self._clear_log)

        self.about_action = QAction("关于", self)
        self.about_action.triggered.connect(self._about)

    # -- UI ----------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.resize(1200, 800)
        self.setMinimumSize(960, 640)

        menu_bar = self.menuBar()
        workspace_menu = menu_bar.addMenu("工作区(&W)")
        workspace_menu.addAction(self.new_workspace_action)
        workspace_menu.addAction(self.open_workspace_action)
        workspace_menu.addMenu(self.recent_menu)
        self.recent_menu.aboutToShow.connect(self._rebuild_recent_menu)
        workspace_menu.addSeparator()
        workspace_menu.addAction(self.open_folder_action)
        workspace_menu.addSeparator()
        workspace_menu.addAction(self.exit_action)

        connection_menu = menu_bar.addMenu("连接(&C)")
        connection_menu.addAction(self.connect_action)
        connection_menu.addAction(self.settings_action)
        connection_menu.addSeparator()
        connection_menu.addAction(self.clear_log_action)

        help_menu = menu_bar.addMenu("帮助(&H)")
        help_menu.addAction(self.about_action)

        toolbar = QToolBar("连接")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(16, 16))
        self.addToolBar(toolbar)
        self._dot = StatusDot()
        toolbar.addWidget(self._dot)
        self._state_label = QLabel(STATE_TEXT["DISCONNECTED"])
        self._state_label.setObjectName("StateLabel")
        toolbar.addWidget(self._state_label)
        toolbar.addSeparator()
        self._url_label = QLabel("未设置目标地址")
        self._url_label.setObjectName("MutedLabel")
        toolbar.addWidget(self._url_label)
        spacer = QWidget()
        spacer.setObjectName("ToolbarSpacer")
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        self._settings_button = QPushButton("设置")
        self._settings_button.clicked.connect(self._edit_settings)
        toolbar.addWidget(self._settings_button)
        self._connect_button = QPushButton("连接")
        self._connect_button.setObjectName("PrimaryButton")
        self._connect_button.clicked.connect(self._toggle_connection)
        toolbar.addWidget(self._connect_button)

        self._tabs = QTabWidget()
        self._tab_map: dict[str, ItemTab] = {}
        for kind in KINDS:
            tab = ItemTab(kind, self.controller.workspace, self)
            self._tab_map[kind] = tab
            self._tabs.addTab(tab, KIND_LABELS[kind])
        self._tabs.currentChanged.connect(self._on_tab_changed)

        self._log_proxy = LogFilterProxy(self)
        self._log_proxy.setSourceModel(self.controller.log_model)
        self._message_panel = MessagePanel(self.controller.log_model, self._log_proxy, self)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._tabs)
        splitter.addWidget(self._message_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([500, 340])

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(splitter)
        self.setCentralWidget(central)

        self._status_workspace = QLabel("未打开工作区")
        self.statusBar().addWidget(self._status_workspace, 1)
        self.statusBar().addPermanentWidget(QLabel(f"v{APP_VERSION}"))

    # -- signal wiring ----------------------------------------------------
    def _wire_signals(self) -> None:
        self.controller.stateChanged.connect(self._update_connection)
        self.controller.workspaceOpened.connect(self._on_workspace_opened)
        self.controller.itemsChanged.connect(self._on_items_changed)
        self.controller.settingsChanged.connect(self._on_settings_changed)
        self.controller.errorRaised.connect(self._on_error)

        for tab in self._tab_map.values():
            tab.createRequested.connect(self._create_item)
            tab.sendRequested.connect(self._send_refs)
            tab.editRequested.connect(self._edit_item)
            tab.deleteRequested.connect(self._delete_item)
            tab.refreshRequested.connect(self._refresh_tab)
            tab.autoReplyToggled.connect(self.controller.set_auto_reply_enabled)
            tab.replyToggled.connect(self.controller.set_reply_enabled)
            tab.timerToggled.connect(self.controller.set_timer_running)

        self._tab_map["timer"].allTimersToggled.connect(self._on_all_timers)
        self._message_panel.clearRequested.connect(self._clear_log)
        self._message_panel.autoScrollChanged.connect(self._on_auto_scroll_changed)

    # -- workspace ---------------------------------------------------------
    def _default_workspace_parent(self) -> str:
        candidates = [
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation),
            str(Path.home()),
        ]
        for candidate in candidates:
            if candidate and Path(candidate).is_dir() and self.controller.directory_writable(candidate):
                return candidate
        return str(Path.home())

    def _new_workspace(self) -> None:
        parent = QFileDialog.getExistingDirectory(self, "选择工作区父文件夹", self._default_workspace_parent())
        if not parent:
            return
        name, ok = QInputDialog.getText(self, "新建工作区", "工作区文件夹名称:", text="workspace")
        if not ok or not name.strip():
            return

        if not self.controller.directory_writable(parent):
            fallback = self._default_workspace_parent()
            answer = QMessageBox.question(
                self,
                "目录没有写入权限",
                f"所选文件夹不可写：\n{parent}\n\n是否改到文档目录创建？\n{fallback}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            parent = fallback

        if self.controller.create_workspace(parent, name.strip()):
            self._message_panel.set_last_error("")

    def _open_workspace(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "打开工作区文件夹", self._default_workspace_parent())
        if not path:
            return
        if not self.controller.directory_writable(path):
            QMessageBox.warning(
                self,
                "目录不可写",
                f"该目录没有写入权限：\n{path}\n\n将以只读方式打开，"
                "可以查看但无法新建/修改条目或保存设置。",
            )
        if self.controller.open_workspace(path):
            self._message_panel.set_last_error("")

    def _open_recent(self, path: str) -> None:
        if self.controller.open_workspace(path):
            self._message_panel.set_last_error("")

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        paths = self.controller.recent_workspaces()
        if not paths:
            empty = self.recent_menu.addAction("（无）")
            empty.setEnabled(False)
            return
        for path in paths:
            action = self.recent_menu.addAction(path)
            action.triggered.connect(lambda _checked=False, item=path: self._open_recent(item))

    def _open_in_explorer(self) -> None:
        if not self.controller.opened:
            return
        root = str(self.controller.workspace.workspace.root)
        if hasattr(os, "startfile"):
            os.startfile(root)  # type: ignore[attr-defined]
        else:
            QMessageBox.information(self, "路径", root)

    def _on_workspace_opened(self, settings) -> None:
        self._current_settings = settings
        root = self.controller.workspace.workspace.root
        self.setWindowTitle(f"{APP_DISPLAY_NAME} - {root.name if root else ''}")
        self._status_workspace.setText(str(root))
        self._update_workspace_enabled(True)
        self._url_label.setText(settings.connection.url)
        self._message_panel.set_url(settings.connection.url)
        self._tab_map["reply"].set_auto_reply_checked(bool(settings.auto_reply_enabled))
        self._message_panel.set_auto_scroll(bool(settings.auto_scroll))
        if settings.last_tab in self._tab_map:
            self._tabs.setCurrentWidget(self._tab_map[settings.last_tab])
        for kind in KINDS:
            self._refresh_tab(kind)
        self._on_settings_changed()

    def _on_items_changed(self, kind: str) -> None:
        self._refresh_tab(kind)

    def _refresh_tab(self, kind: str) -> None:
        tab = self._tab_map.get(kind)
        if tab is None:
            return
        if not self.controller.opened:
            tab.set_rows([])
        else:
            tab.set_rows(self.controller.item_rows(kind))
        index = self._tabs.indexOf(tab)
        if index >= 0:
            self._tabs.setTabText(index, f"{KIND_LABELS[kind]} ({tab.model.rowCount()})")

    def _on_tab_changed(self, index: int) -> None:
        if index < 0 or index >= len(KINDS) or not self.controller.opened:
            return
        kind = KINDS[index]
        if self.controller.settings.last_tab != kind:
            self.controller.settings.last_tab = kind
            self.controller.workspace.save_settings()

    def _update_workspace_enabled(self, opened: bool) -> None:
        # 连接动作始终可用：没有目标地址时点击会先弹出设置对话框
        self.connect_action.setEnabled(True)
        self._connect_button.setEnabled(True)
        self.settings_action.setEnabled(True)
        self._settings_button.setEnabled(True)
        self.open_folder_action.setEnabled(opened)
        # Tab 始终可切换；没有工作区时只禁用条目操作按钮
        self._tabs.setEnabled(True)
        for tab in self._tab_map.values():
            tab.set_actions_enabled(opened)
        # 报文面板始终可用：未打开工作区时也能看到连接状态和收发记录
        self._message_panel.setEnabled(True)
        if not opened:
            self._status_workspace.setText("未打开工作区")
            defaults = self._app_settings.default_connection()
            if defaults:
                url = ConnectionSettings.from_dict(defaults).url
                self._url_label.setText(url)
                self._message_panel.set_url(url)
            else:
                self._url_label.setText("未设置目标地址")
                self._message_panel.set_url("")

    # -- items -------------------------------------------------------------
    def _ensure_workspace(self) -> bool:
        """Ask the user to create/open a workspace when none is active."""
        if self.controller.opened:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("需要工作区")
        box.setText("请先新建或打开工作区，再创建测试项。")
        new_button = box.addButton("新建工作区", QMessageBox.ButtonRole.AcceptRole)
        open_button = box.addButton("打开工作区", QMessageBox.ButtonRole.ActionRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(new_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is new_button:
            self._new_workspace()
        elif clicked is open_button:
            self._open_workspace()
        return self.controller.opened

    def _create_item(self, kind: str) -> None:
        if not self._ensure_workspace():
            return
        dialog = ItemDialog(kind, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        meta = dialog.meta()
        payload = dialog.payload()
        ref = self.controller.create_item(
            kind,
            str(payload.get("type", "")),
            payload.get("data"),
            extra={key: value for key, value in payload.items() if key not in ("type", "data")},
            filename=dialog.filename(),
            meta=meta,
        )
        if ref is not None:
            self._refresh_tab(kind)
            if kind == "timer" and meta.get("enabled"):
                self.controller.set_timer_running(ref, True)

    def _edit_item(self, ref: ItemRef) -> None:
        try:
            payload = self.controller.workspace.load_payload(ref)
        except Exception as exc:  # WorkspaceError
            QMessageBox.warning(self, "打开失败", str(exc))
            return
        meta = self.controller.workspace.meta(ref.kind, ref.name)
        dialog = ItemDialog(ref.kind, self, payload=payload, meta=meta, filename=ref.name)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if self.controller.update_item(ref, dialog.payload(), dialog.meta()):
            if ref.kind == "timer" and self.controller.timers.is_running(ref.name):
                self.controller.set_timer_interval(ref, int(dialog.meta().get("intervalMs", 1000)))
            self._refresh_tab(ref.kind)

    def _delete_item(self, ref: ItemRef) -> None:
        answer = QMessageBox.question(
            self,
            "删除条目",
            f"确定删除 {ref.kind}/{ref.name} 吗？",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.delete_item(ref)
            self._refresh_tab(ref.kind)

    def _send_refs(self, refs: list) -> None:
        self.controller.send_refs(list(refs), "manual")

    def _on_all_timers(self, start: bool) -> None:
        if start:
            self.controller.start_all_timers()
        else:
            self.controller.stop_all_timers()
        self._refresh_tab("timer")

    # -- connection --------------------------------------------------------
    def _update_connection(self, state: str) -> None:
        self._dot.set_state(state)
        self._state_label.setText(STATE_TEXT.get(state, state))
        self._state_label.setProperty("state", state)
        self._state_label.style().unpolish(self._state_label)
        self._state_label.style().polish(self._state_label)
        self._message_panel.set_state(state)
        connected = state == "CONNECTED"
        self._connect_button.setText("断开" if connected else "连接")
        self.connect_action.setText("断开" if connected else "连接")
        if connected:
            self._message_panel.set_last_error("")
        if state in ("CONNECTING", "RECONNECTING"):
            self.statusBar().showMessage("正在连接…" if state == "CONNECTING" else "正在重连…", 3000)
        elif connected:
            self.statusBar().showMessage("已连接", 3000)
        else:
            self.statusBar().showMessage("已断开", 3000)

    def _edit_settings(self) -> None:
        if self.controller.opened:
            current = self.controller.connection_settings()
        else:
            current = ConnectionSettings.from_dict(self._app_settings.default_connection() or {})
        dialog = SettingsDialog(current, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values: ConnectionSettings = dialog.values()
        if self.controller.opened:
            self.controller.update_connection_settings(values)
        else:
            self._app_settings.set_default_connection(values.to_dict())
            self._app_settings.sync()
            self._url_label.setText(values.url)
            self.statusBar().showMessage(f"已保存目标地址 {values.url}，新建工作区时生效", 5000)

    def _toggle_connection(self) -> None:
        if self.controller.ws.state in ("CONNECTED", "CONNECTING", "RECONNECTING"):
            self.controller.disconnect_websocket()
            return
        if not self.controller.connection_target_configured():
            self._edit_settings()
            if not self.controller.connection_target_configured():
                return
        self.controller.toggle_connection()

    def _on_settings_changed(self) -> None:
        settings = self.controller.settings
        self._url_label.setText(settings.connection.url)
        self._message_panel.set_url(settings.connection.url)
        self._tab_map["reply"].set_auto_reply_checked(bool(settings.auto_reply_enabled))

    def _on_auto_scroll_changed(self, enabled: bool) -> None:
        if not self.controller.opened:
            return
        self.controller.settings.auto_scroll = bool(enabled)
        self.controller.workspace.save_settings()

    # -- misc --------------------------------------------------------------
    def _clear_log(self) -> None:
        self.controller.clear_log()
        self._message_panel.clear_view()

    def _on_error(self, message: str) -> None:
        self._message_panel.set_last_error(message)
        QMessageBox.warning(self, "操作失败", message)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "关于",
            f"{APP_DISPLAY_NAME} v{APP_VERSION}\n\n"
            "WebSocket JSON 报文 mock 客户端\n"
            "工作区结构：sender / reply / timer\n"
            "reply 目录用于按 type 自动应答。",
        )

    # -- geometry ----------------------------------------------------------
    def _restore_geometry(self) -> None:
        geometry = self._app_settings.window_geometry()
        if geometry:
            self.restoreGeometry(geometry)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._app_settings.set_window_geometry(bytes(self.saveGeometry()))
        self._app_settings.sync()
        self.controller.shutdown()
        super().closeEvent(event)
