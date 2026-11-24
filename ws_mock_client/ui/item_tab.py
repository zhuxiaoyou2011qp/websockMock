"""One tab holding the item table for a workspace folder."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..models.item_model import ItemRow, ItemTableModel
from ..services.workspace import ItemRef, WorkspaceError, WorkspaceService


class ItemTab(QWidget):
    sendRequested = Signal(list)
    createRequested = Signal(str)
    editRequested = Signal(object)
    deleteRequested = Signal(object)
    refreshRequested = Signal(str)
    autoReplyToggled = Signal(bool)
    replyToggled = Signal(object, bool)
    timerToggled = Signal(object, bool)
    allTimersToggled = Signal(bool)

    def __init__(self, kind: str, workspace: WorkspaceService, parent=None) -> None:
        super().__init__(parent)
        self.kind = kind
        self._workspace = workspace
        columns = ("名称", "type", "间隔", "状态") if kind == "timer" else ("名称", "type", "状态")
        self.model = ItemTableModel(columns, self)

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(QFont("Consolas", 9))
        self.preview.setPlaceholderText("选中条目后在这里预览 JSON")

        preview_box = QWidget()
        preview_layout = QVBoxLayout(preview_box)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel("JSON 预览")
        title.setObjectName("SectionLabel")
        preview_layout.addWidget(title)
        preview_layout.addWidget(self.preview)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.table)
        splitter.addWidget(preview_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([600, 400])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self._build_toolbar())
        layout.addWidget(splitter, 1)

        self.table.doubleClicked.connect(self._on_edit)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self.table.selectionModel().selectionChanged.connect(self._on_selection_changed)

    # -- toolbar -----------------------------------------------------------
    def _build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        self.add_button = QPushButton("+ 新建")
        self.add_button.setObjectName("PrimaryButton")
        self.send_button = QPushButton("发送所选")
        self.refresh_button = QPushButton("刷新")
        self.delete_button = QPushButton("删除")
        bar.addWidget(self.add_button)
        bar.addWidget(self.send_button)
        bar.addWidget(self.refresh_button)
        bar.addWidget(self.delete_button)
        bar.addStretch(1)

        if self.kind == "reply":
            self.auto_reply_box = QCheckBox("自动应答总开关")
            self.auto_reply_box.setChecked(True)
            self.auto_reply_box.toggled.connect(self.autoReplyToggled.emit)
            bar.addWidget(self.auto_reply_box)
        if self.kind == "timer":
            self.start_all_button = QPushButton("全部启动")
            self.stop_all_button = QPushButton("全部停止")
            self.start_all_button.clicked.connect(lambda: self.allTimersToggled.emit(True))
            self.stop_all_button.clicked.connect(lambda: self.allTimersToggled.emit(False))
            bar.addWidget(self.start_all_button)
            bar.addWidget(self.stop_all_button)

        self.add_button.clicked.connect(lambda: self.createRequested.emit(self.kind))
        self.send_button.clicked.connect(self._on_send)
        self.refresh_button.clicked.connect(lambda: self.refreshRequested.emit(self.kind))
        self.delete_button.clicked.connect(self._on_delete)
        return bar

    # -- rows --------------------------------------------------------------
    def set_rows(self, rows: list[ItemRow]) -> None:
        selected = {ref.ref.name for ref in self.selected_rows()} if self.model.rowCount() else set()
        self.model.set_rows(rows)
        if selected:
            for row_index in range(self.model.rowCount()):
                row = self.model.row_at(self.model.index(row_index, 0))
                if row and row.ref.name in selected:
                    self.table.selectRow(row_index)
                    break
        self.preview.clear()

    def set_actions_enabled(self, enabled: bool) -> None:
        """Keep tab switching enabled even without a workspace; only item actions are gated."""
        # + 新建始终可点：没有工作区时由 MainWindow 先提示新建/打开工作区
        self.add_button.setEnabled(True)
        self.add_button.setToolTip("" if enabled else "请先新建或打开工作区")
        for widget in (self.send_button, self.refresh_button, self.delete_button):
            widget.setEnabled(enabled)
        if hasattr(self, "auto_reply_box"):
            self.auto_reply_box.setEnabled(enabled)
        if hasattr(self, "start_all_button"):
            self.start_all_button.setEnabled(enabled)
            self.stop_all_button.setEnabled(enabled)
        if not enabled:
            self.preview.setPlaceholderText("请先打开工作区（工作区 → 新建/打开）")
        else:
            self.preview.setPlaceholderText("选中条目后在这里预览 JSON")

    def selected_rows(self) -> list[ItemRow]:
        selection = self.table.selectionModel()
        if selection is None:
            return []
        return [
            row
            for row in (self.model.row_at(index) for index in selection.selectedRows(0))
            if row is not None
        ]

    def selected_refs(self) -> list[ItemRef]:
        return [row.ref for row in self.selected_rows()]

    def set_auto_reply_checked(self, checked: bool) -> None:
        if hasattr(self, "auto_reply_box"):
            self.auto_reply_box.blockSignals(True)
            self.auto_reply_box.setChecked(checked)
            self.auto_reply_box.blockSignals(False)

    # -- actions -----------------------------------------------------------
    def _on_send(self) -> None:
        refs = self.selected_refs()
        if refs:
            self.sendRequested.emit(refs)

    def _on_edit(self, *_args) -> None:
        rows = self.selected_rows()
        if rows:
            self.editRequested.emit(rows[0].ref)

    def _on_delete(self, *_args) -> None:
        refs = self.selected_refs()
        if refs:
            self.deleteRequested.emit(refs[0])

    def _on_selection_changed(self, *_args) -> None:
        rows = self.selected_rows()
        if not rows:
            self.preview.clear()
            return
        ref = rows[0].ref
        try:
            self.preview.setPlainText(self._workspace.read_text(ref))
        except WorkspaceError as exc:
            self.preview.setPlainText(str(exc))

    def _show_context_menu(self, pos) -> None:
        rows = self.selected_rows()
        if not rows:
            return
        ref = rows[0].ref
        menu = QMenu(self)
        send_action = QAction("发送", self)
        send_action.triggered.connect(self._on_send)
        edit_action = QAction("编辑", self)
        edit_action.triggered.connect(lambda: self.editRequested.emit(ref))
        delete_action = QAction("删除", self)
        delete_action.triggered.connect(lambda: self.deleteRequested.emit(ref))
        menu.addAction(send_action)
        menu.addAction(edit_action)
        menu.addAction(delete_action)
        if self.kind == "reply":
            menu.addSeparator()
            enabled = "停用自动应答" if rows[0].status.startswith("自动应答: 开") else "启用自动应答"
            toggle = QAction(enabled, self)
            toggle.triggered.connect(
                lambda: self.replyToggled.emit(ref, not rows[0].status.startswith("自动应答: 开"))
            )
            menu.addAction(toggle)
        if self.kind == "timer":
            menu.addSeparator()
            running = rows[0].status == "运行中"
            toggle = QAction("停止" if running else "启动", self)
            toggle.triggered.connect(lambda: self.timerToggled.emit(ref, not running))
            menu.addAction(toggle)
        menu.exec(self.table.viewport().mapToGlobal(pos))
