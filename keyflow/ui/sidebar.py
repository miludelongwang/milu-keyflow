"""Left sidebar: searchable, reorderable script project list."""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea,
    QVBoxLayout, QWidget,
)

from ..model import Project
from ..storage import Workspace
from . import icons
from .theme import C, make_button, repolish
from .widgets import ClickableFrame, clear_layout

MIME_PROJECT = "application/x-keyflow-project"

_STATE_META = {
    "run_countdown": "即将启动",
    "starting_run": "即将启动",
    "running": "运行中",
    "paused": "已暂停",
    "rec_countdown": "即将录制",
    "starting_rec": "即将录制",
    "recording": "录制中",
}


class ProjectDragHandle(QLabel):
    def __init__(self, project_id: str, editable: bool, parent=None):
        super().__init__(parent)
        self._project_id = project_id
        self._editable = editable
        self._press: QPoint | None = None
        self.setPixmap(icons.pixmap("grip", C["faint"], 15))
        self.setFixedSize(18, 28)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if editable:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.setToolTip("拖动调整项目顺序")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:
        if self._editable and event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self._editable or self._press is None:
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if (event.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME_PROJECT, self._project_id.encode("utf-8"))
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)
        self._press = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        self._press = None
        if self._editable:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class ProjectItem(ClickableFrame):
    selectRequested = Signal(str)
    runRequested = Signal(str)
    stopRequested = Signal()
    renameRequested = Signal(str)
    duplicateRequested = Signal(str)
    exportRequested = Signal(str)
    deleteRequested = Signal(str)
    moveRequested = Signal(str, int)
    reorderRequested = Signal(str, str, bool)

    def __init__(self, project: Project, *, selected: bool, active: bool, state: str,
                 interactive: bool, can_start_other: bool, parent=None):
        super().__init__(parent)
        self.project_id = project.id
        self.setObjectName("ProjectItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("selected", bool(selected))
        self.setMinimumHeight(58)
        self.setAcceptDrops(interactive)
        if not interactive:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self._interactive = interactive
        self._selected = selected

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 7, 5, 7)
        lay.setSpacing(4)

        handle = ProjectDragHandle(project.id, interactive, self)
        lay.addWidget(handle, 0, Qt.AlignmentFlag.AlignVCenter)

        dot_wrap = QWidget()
        dot_wrap.setFixedWidth(10)
        dot_wrap.setStyleSheet("background: transparent;")
        dl = QVBoxLayout(dot_wrap)
        dl.setContentsMargins(2, 0, 2, 0)
        dl.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        dot = QLabel()
        dot.setFixedSize(6, 6)
        color = {
            "running": C["success"],
            "paused": C["warning"],
            "run_countdown": C["warning"],
            "starting_run": C["warning"],
            "rec_countdown": C["danger"],
            "starting_rec": C["danger"],
            "recording": C["danger"],
        }.get(state if active else "", C["border_strong"] if not selected else C["primary_line"])
        dot.setStyleSheet(f"background: {color}; border-radius: 3px;")
        dl.addWidget(dot)
        lay.addWidget(dot_wrap, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        name = project.name
        meta = f"{project.total_step_count()} 步 · " + (
            "无限循环" if project.loop_mode == "forever" else f"循环 {project.loop_count} 次")
        if active and state in _STATE_META:
            meta = f"{_STATE_META[state]} · {project.total_step_count()} 步"
        name_lbl = QLabel(self._elide(name, 134))
        name_lbl.setObjectName("ProjectName")
        name_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        name_lbl.setToolTip(name)
        name_lbl.setMaximumWidth(138)
        meta_lbl = QLabel(self._elide(meta, 134))
        meta_lbl.setObjectName("ProjectMeta")
        meta_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        meta_lbl.setToolTip(meta)
        meta_lbl.setMaximumWidth(138)
        text_col.addWidget(name_lbl)
        text_col.addWidget(meta_lbl)
        wrap_text = QWidget()
        wrap_text.setStyleSheet("background: transparent;")
        wrap_text.setLayout(text_col)
        wrap_text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(wrap_text, 1)

        self.play_btn = make_button("", "icon")
        self.play_btn.setFixedSize(28, 28)
        self.play_btn.setIconSize(QSize(15, 15))
        recording_state = active and state in ("rec_countdown", "starting_rec", "recording")
        run_state = active and state in ("run_countdown", "starting_run", "running", "paused")
        if recording_state:
            self.play_btn.setIcon(icons.icon("record", C["danger"], 15))
            self.play_btn.setToolTip("正在录制，按 F8 结束")
            self.play_btn.setEnabled(False)
        elif run_state:
            self.play_btn.setIcon(icons.icon("stop", C["danger"], 15))
            self.play_btn.setToolTip("停止")
            self.play_btn.clicked.connect(self.stopRequested)
        else:
            self.play_btn.setIcon(icons.icon("play", C["primary"], 15))
            self.play_btn.setToolTip("启动这个项目")
            self.play_btn.setEnabled(can_start_other)
            self.play_btn.clicked.connect(lambda: self.runRequested.emit(self.project_id))
        lay.addWidget(self.play_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.more_btn = make_button("", "icon")
        self.more_btn.setFixedSize(26, 26)
        self.more_btn.setIcon(icons.icon("more", C["muted"], 16))
        self.more_btn.setIconSize(QSize(16, 16))
        self.more_btn.setToolTip("项目操作")
        self.more_btn.setEnabled(interactive)
        self.more_btn.clicked.connect(self._show_menu)
        lay.addWidget(self.more_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.clicked.connect(lambda: self.selectRequested.emit(self.project_id) if self._interactive else None)

    def _elide(self, text: str, width: int) -> str:
        metrics = self.fontMetrics()
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)

    def _show_menu(self) -> None:
        menu = QMenu(self)
        up = menu.addAction("上移")
        down = menu.addAction("下移")
        menu.addSeparator()
        rename = menu.addAction("重命名")
        dup = menu.addAction("复制项目")
        export = menu.addAction("导出项目…")
        menu.addSeparator()
        delete = menu.addAction("删除项目")
        action = menu.exec(self.more_btn.mapToGlobal(QPoint(0, self.more_btn.height() + 2)))
        if action is up:
            self.moveRequested.emit(self.project_id, -1)
        elif action is down:
            self.moveRequested.emit(self.project_id, 1)
        elif action is rename:
            self.renameRequested.emit(self.project_id)
        elif action is dup:
            self.duplicateRequested.emit(self.project_id)
        elif action is export:
            self.exportRequested.emit(self.project_id)
        elif action is delete:
            self.deleteRequested.emit(self.project_id)

    # ----------------------------------------------------------- drag & drop
    def dragEnterEvent(self, event) -> None:
        if self._interactive and event.mimeData().hasFormat(MIME_PROJECT):
            event.acceptProposedAction()
            self.setProperty("drop", True)
            repolish(self)

    def dragMoveEvent(self, event) -> None:
        if self._interactive and event.mimeData().hasFormat(MIME_PROJECT):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self.setProperty("drop", False)
        repolish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self.setProperty("drop", False)
        repolish(self)
        if not self._interactive or not event.mimeData().hasFormat(MIME_PROJECT):
            return
        source = bytes(event.mimeData().data(MIME_PROJECT)).decode("utf-8")
        if source == self.project_id:
            return
        after = event.position().y() > self.height() / 2
        event.acceptProposedAction()
        self.reorderRequested.emit(source, self.project_id, after)


class Sidebar(QWidget):
    newRequested = Signal()
    importRequested = Signal()
    selectRequested = Signal(str)
    runRequested = Signal(str)
    stopRequested = Signal()
    renameRequested = Signal(str)
    duplicateRequested = Signal(str)
    exportRequested = Signal(str)
    deleteRequested = Signal(str)
    moveRequested = Signal(str, int)
    reorderRequested = Signal(str, str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(264)
        self._query = ""
        self._projects: list[Project] = []
        self._selected_id = ""
        self._active_id: str | None = None
        self._state = "idle"
        self._interactive = True
        self._can_start_other = True

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 18, 12, 12)
        root.setSpacing(9)

        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 2, 0)
        title = QLabel("脚本项目")
        title.setObjectName("SectionTitle")
        self.count_lbl = QLabel("0 个项目")
        self.count_lbl.setProperty("role", "tiny")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.count_lbl)
        root.addLayout(head)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索项目")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search)
        root.addWidget(self.search_edit)

        self.new_btn = make_button("新建项目", "primary", "plus")
        self.new_btn.setObjectName("SidebarNew")
        self.new_btn.setMinimumHeight(38)
        self.new_btn.setIcon(icons.icon("plus", "#FFFFFF", 16))
        self.new_btn.setIconSize(QSize(16, 16))
        self.new_btn.clicked.connect(self.newRequested)
        root.addWidget(self.new_btn)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_host = QWidget()
        self.list_host.setObjectName("ScrollContent")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 2, 4, 8)
        self.list_layout.setSpacing(4)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(2, 0, 0, 0)
        self.import_btn = make_button("导入项目", "ghost", "upload")
        self.import_btn.setIcon(icons.icon("upload", C["muted"], 15))
        self.import_btn.setIconSize(QSize(15, 15))
        self.import_btn.clicked.connect(self.importRequested)
        bottom.addWidget(self.import_btn)
        bottom.addStretch(1)
        root.addLayout(bottom)
        self.hint_lbl = QLabel("F9 启动/暂停 · F10 停止 · F8 结束录制")
        self.hint_lbl.setProperty("role", "tiny")
        self.hint_lbl.setWordWrap(True)
        root.addWidget(self.hint_lbl)

    # --------------------------------------------------------------- public
    def set_data(self, ws: Workspace, selected_id: str | None, active_id: str | None,
                 state: str, interactive: bool, can_start_other: bool,
                 hint: str | None = None) -> None:
        self._projects = list(ws.projects)
        self._selected_id = selected_id or ""
        self._active_id = active_id
        self._state = state
        self._interactive = interactive
        self._can_start_other = can_start_other
        self.new_btn.setEnabled(interactive)
        self.import_btn.setEnabled(interactive)
        if hint is not None:
            self.hint_lbl.setText(hint)
        self._rebuild()

    def _on_search(self, text: str) -> None:
        self._query = text.strip().lower()
        self._rebuild()

    def _rebuild(self) -> None:
        clear_layout(self.list_layout)
        self.count_lbl.setText(f"{len(self._projects)} 个项目")
        projects = [p for p in self._projects if self._query in p.name.lower()]
        if not projects:
            empty = QLabel("没有匹配的项目" if self._query else "还没有项目\n点击上方「新建项目」开始")
            empty.setProperty("role", "small")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setContentsMargins(8, 24, 8, 0)
            self.list_layout.addWidget(empty)
            self.list_layout.addStretch(1)
            return
        for project in projects:
            item = ProjectItem(
                project,
                selected=(project.id == self._selected_id),
                active=(project.id == self._active_id),
                state=self._state,
                interactive=self._interactive,
                can_start_other=self._can_start_other,
            )
            for sig_name in ("selectRequested", "runRequested", "renameRequested",
                             "duplicateRequested", "exportRequested", "deleteRequested"):
                getattr(item, sig_name).connect(getattr(self, sig_name))
            item.stopRequested.connect(self.stopRequested)
            item.moveRequested.connect(self.moveRequested)
            item.reorderRequested.connect(self.reorderRequested)
            self.list_layout.addWidget(item)
        self.list_layout.addStretch(1)
