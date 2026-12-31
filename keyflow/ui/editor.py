"""Project editor page: header, step canvas and the add-step palette dialog."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ..model import (
    BLOCK_TYPES, Project, Step, find_step, iter_tree, parent_block_of,
    step_detail, step_title,
)
from . import icons
from .step_cards import StepCard
from .theme import C, make_button
from .widgets import ClickableFrame, IconTile, clear_layout

STEP_CHOICES: dict[str, tuple[str, str, str]] = {
    "click": ("点击鼠标", "在固定坐标或识别到的图像、文字上单击、双击。", "pointer"),
    "move": ("移动鼠标", "把鼠标移到指定位置，不点击。", "move"),
    "drag": ("拖拽", "从起点拖到终点，可设置持续时间。", "drag"),
    "scroll": ("滚动滚轮", "按格数上下滚动，可指定滚动位置。", "scroll"),
    "mouse_down": ("按住鼠标", "按住某个鼠标键，直到松开步骤或结束运行。", "hold"),
    "mouse_up": ("松开鼠标", "松开之前按住的鼠标键。", "release"),
    "key": ("按键", "按下并松开一个键。", "keyboard"),
    "hotkey": ("组合键", "例如 Ctrl+C、Ctrl+Shift+S。", "hotkey"),
    "text": ("输入文本", "向当前焦点输入一段文字，支持中文。", "text"),
    "key_down": ("按住按键", "按住一个键，适合游戏里的持续移动。", "hold"),
    "key_up": ("松开按键", "松开之前按住的键。", "release"),
    "wait": ("等待", "固定等待一段时间。", "wait"),
    "random_wait": ("随机等待", "在最短和最长时间之间随机等待。", "random"),
    "image": ("识别图片", "框选图片和查找范围，找到后在块内执行子步骤。", "image"),
    "image_click": ("识别并点击", "框选图片和范围，自动生成“找到后点击它”。", "pointer"),
    "ocr": ("查找文字", "在屏幕或指定范围内查找文字，找到后执行块内步骤。", "text"),
    "ocr_click": ("查找文字并点击", "输入要找的文字，自动生成“找到后点击这段文字”。", "text"),
    "repeat": ("重复块", "把块内步骤重复指定次数，可设每次间隔。", "repeat"),
}

PALETTE_SECTIONS: list[tuple[str, list[str]]] = [
    ("鼠标", ["click", "move", "drag", "scroll", "mouse_down", "mouse_up"]),
    ("键盘", ["key", "hotkey", "text", "key_down", "key_up"]),
    ("时间", ["wait", "random_wait"]),
    ("图像", ["image", "image_click"]),
    ("文字", ["ocr", "ocr_click"]),
    ("控制", ["repeat"]),
]


class AddTypeButton(ClickableFrame):
    def __init__(self, kind: str, dialog: "AddStepDialog"):
        super().__init__(dialog)
        self.kind = kind
        self.setObjectName("AddTypeButton")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        title, desc, icon_name = STEP_CHOICES[kind]
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 11, 12, 11)
        layout.setSpacing(11)
        tint = C["warning"] if kind in ("image", "image_click") else C["primary"]
        bg = C["warning_soft"] if kind in ("image", "image_click") else "#EEF4F1"
        layout.addWidget(IconTile(icon_name, tint, bg, 36, 19), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        t = QLabel(title)
        t.setProperty("role", "stepTitle")
        t.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        d = QLabel(desc)
        d.setProperty("role", "stepDetail")
        d.setWordWrap(True)
        d.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        col.addWidget(t)
        col.addWidget(d)
        layout.addLayout(col, 1)
        self.setMinimumHeight(74)
        self.clicked.connect(lambda: dialog.choose(kind))


class AddStepDialog(QDialog):
    def __init__(self, context_text: str, parent=None):
        super().__init__(parent)
        self.choice: str | None = None
        self.setWindowTitle("添加步骤")
        self.setModal(True)
        self.setMinimumSize(720, 600)
        self.resize(760, 660)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        title = QLabel("添加步骤")
        title.setProperty("role", "h1")
        titles.addWidget(title)
        sub = QLabel(f"将添加到：{context_text}")
        sub.setProperty("role", "muted")
        titles.addWidget(sub)
        head.addLayout(titles, 1)
        close = make_button("", "icon", "x")
        close.setIcon(icons.icon("x", C["muted"], 18))
        close.setIconSize(QSize(18, 18))
        close.setFixedSize(30, 30)
        close.setToolTip("关闭")
        close.clicked.connect(self.reject)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("ScrollContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 8, 8)
        body.setSpacing(10)
        for section, kinds in PALETTE_SECTIONS:
            lbl = QLabel(section)
            lbl.setProperty("role", "section")
            body.addWidget(lbl)
            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(10)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            for index, kind in enumerate(kinds):
                button = AddTypeButton(kind, self)
                grid.addWidget(button, index // 2, index % 2)
            body.addLayout(grid)
            body.addSpacing(4)
        body.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        note = QLabel("选择后直接添加，步骤可以随时修改、复制或删除。")
        note.setProperty("role", "small")
        footer.addWidget(note)
        footer.addStretch(1)
        cancel = make_button("取消")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def choose(self, kind: str) -> None:
        self.choice = kind
        self.accept()


class EditorWidget(QWidget):
    newProjectRequested = Signal()
    nameEdited = Signal(str)
    selectionChanged = Signal(str)
    addStepRequested = Signal(object)
    recordRequested = Signal()
    undoRequested = Signal()
    redoRequested = Signal()
    toggleRequested = Signal(str, bool)
    duplicateRequested = Signal(str)
    deleteRequested = Signal(str)
    moveRequested = Signal(str, int)
    dropRequested = Signal(str, str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Editor")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.project: Project | None = None
        self.project_dir: Path = Path(".")
        self.issues_by_step: dict = {}
        self.readonly = False
        self.can_undo = False
        self.can_redo = False
        self.selected_id = ""
        self._top_cards: list[StepCard] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # header
        header = QWidget()
        header.setStyleSheet("background: transparent;")
        hv = QVBoxLayout(header)
        hv.setContentsMargins(28, 16, 28, 10)
        hv.setSpacing(3)
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("ProjectNameEdit")
        self.name_edit.setMaxLength(80)
        self.name_edit.setPlaceholderText("项目名称")
        self.name_edit.editingFinished.connect(self._on_name_finished)
        top_row.addWidget(self.name_edit, 1)

        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.undo_btn = make_button("", "ghost", "undo")
        self.undo_btn.setIcon(icons.icon("undo", C["muted"], 17))
        self.undo_btn.setIconSize(QSize(17, 17))
        self.undo_btn.setFixedSize(34, 34)
        self.undo_btn.setToolTip("撤销  Ctrl+Z")
        self.undo_btn.clicked.connect(self.undoRequested)
        self.redo_btn = make_button("", "ghost", "redo")
        self.redo_btn.setIcon(icons.icon("redo", C["muted"], 17))
        self.redo_btn.setIconSize(QSize(17, 17))
        self.redo_btn.setFixedSize(34, 34)
        self.redo_btn.setToolTip("重做  Ctrl+Y")
        self.redo_btn.clicked.connect(self.redoRequested)
        tools.addWidget(self.undo_btn)
        tools.addWidget(self.redo_btn)
        self.record_btn = make_button("录制", "soft", "record")
        self.record_btn.setMinimumHeight(36)
        self.record_btn.setToolTip("录制鼠标、键盘和等待时间，追加到这个项目的末尾")
        self.record_btn.clicked.connect(self.recordRequested)
        tools.addSpacing(4)
        tools.addWidget(self.record_btn)
        top_row.addLayout(tools)
        hv.addLayout(top_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self.summary_label = QLabel("")
        self.summary_label.setProperty("role", "muted")
        self.summary_label.setWordWrap(False)
        self.save_label = QLabel("已保存")
        self.save_label.setProperty("role", "tiny")
        meta_row.addWidget(self.summary_label)
        meta_row.addWidget(self.save_label)
        meta_row.addStretch(1)
        hv.addLayout(meta_row)
        root.addWidget(header)

        # scrollable canvas
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("ScrollContent")
        outer = QHBoxLayout(self.scroll_content)
        outer.setContentsMargins(24, 6, 24, 28)
        outer.setSpacing(0)
        outer.addStretch(1)
        self.column = QWidget()
        self.column.setObjectName("ScrollContent")
        self.column.setFixedWidth(700)
        self.column_layout = QVBoxLayout(self.column)
        self.column_layout.setContentsMargins(0, 0, 0, 0)
        self.column_layout.setSpacing(10)
        outer.addWidget(self.column)
        outer.addStretch(1)
        self.scroll.setWidget(self.scroll_content)
        root.addWidget(self.scroll, 1)
        self.scroll.viewport().installEventFilter(self)
        self.scroll_content.installEventFilter(self)

    # ------------------------------------------------------------- public API
    def reload(self, project: Project | None, project_dir: Path | str,
               issues_by_step: dict | None, readonly: bool,
               can_undo: bool, can_redo: bool, selected: str | None = None,
               save_status: str | None = None) -> None:
        self.project = project
        self.project_dir = Path(project_dir) if project is not None else Path(".")
        self.issues_by_step = issues_by_step or {}
        self.readonly = bool(readonly)
        self.can_undo = bool(can_undo)
        self.can_redo = bool(can_redo)
        if project is None:
            self.selected_id = ""
        else:
            wanted = self.selected_id if selected is None else selected
            if wanted and not find_step(project.steps, wanted):
                wanted = ""
            self.selected_id = wanted
        self._refresh(save_status)

    def set_save_status(self, text: str) -> None:
        self.save_label.setText(text)

    def select_step(self, step_id: str, emit: bool = False, scroll: bool = True) -> None:
        if self.project is not None and step_id and not find_step(self.project.steps, step_id):
            step_id = ""
        changed = step_id != self.selected_id
        self.selected_id = step_id
        self._apply_selection()
        if emit and changed:
            self.selectionChanged.emit(step_id)
        if scroll and step_id:
            card = self._find_card(step_id)
            if card is not None:
                QTimer.singleShot(0, lambda c=card: self.scroll.ensureWidgetVisible(c, 20, 30))

    def focus_name(self) -> None:
        self.name_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.name_edit.selectAll()

    def add_context(self) -> dict:
        """Where the next step is inserted and which bound result it can target."""
        base = {
            "after_id": None, "block_id": None, "scope_image_id": None,
            "scope_block_id": None, "scope_kind": None, "label": "项目末尾",
        }
        if self.project is None or not self.selected_id:
            return base
        found = find_step(self.project.steps, self.selected_id)
        if not found:
            return base
        step = found[0]
        if step.type in BLOCK_TYPES:
            if step.type == "image":
                scope_kind, scope_block, label = "image", step, "「图像条件」块内"
            elif step.type == "ocr":
                scope_kind, scope_block, label = "text", step, "「文字识别」块内"
            else:
                parent = parent_block_of(self.project.steps, step.id)
                scope_block = parent
                scope_kind = None if parent is None else ("image" if parent.type == "image" else "text")
                label = "「重复块」内"
                if parent is not None:
                    label += "（仍在图像条件中）" if parent.type == "image" else "（仍在文字识别中）"
            return {
                "after_id": None, "block_id": step.id,
                "scope_image_id": scope_block.id if scope_kind == "image" and scope_block else None,
                "scope_block_id": scope_block.id if scope_block else None,
                "scope_kind": scope_kind, "label": label,
            }
        scope_block = parent_block_of(self.project.steps, step.id)
        scope_kind = None if scope_block is None else (
            "image" if scope_block.type == "image" else "text"
        )
        label = "当前步骤之后"
        if scope_block is not None:
            label += "（仍在图像条件中）" if scope_block.type == "image" else "（仍在文字识别中）"
        return {
            "after_id": step.id, "block_id": None,
            "scope_image_id": scope_block.id if scope_kind == "image" and scope_block else None,
            "scope_block_id": scope_block.id if scope_block else None,
            "scope_kind": scope_kind, "label": label,
        }

    # ---------------------------------------------------------------- render
    def _refresh(self, save_status: str | None = None) -> None:
        if save_status is not None:
            self.save_label.setText(save_status)
        project = self.project
        editable = project is not None and not self.readonly
        self.name_edit.setEnabled(project is not None)
        self.name_edit.setReadOnly(not editable)
        if project is None:
            self.name_edit.setText("迷路的keyflow 工作台")
            self.summary_label.setText("每个脚本项目都可以独立循环运行")
        else:
            if not self.name_edit.hasFocus() or self.name_edit.text() != project.name:
                if not self.name_edit.hasFocus():
                    self.name_edit.setText(project.name)
            self.summary_label.setText(self._summary_text(project))
        self.undo_btn.setEnabled(bool(project and self.can_undo and not self.readonly))
        self.redo_btn.setEnabled(bool(project and self.can_redo and not self.readonly))
        self.record_btn.setEnabled(bool(project and not self.readonly))
        self.name_edit.setToolTip("项目名称，回车或移开焦点保存" if editable else "")

        bar = self.scroll.verticalScrollBar()
        keep = bar.value()
        clear_layout(self.column_layout)
        self._top_cards = []
        self._update_column_width()

        if project is None:
            self.column_layout.addWidget(self._workspace_empty())
            self.column_layout.addStretch(1)
        elif not project.steps:
            self.column_layout.addWidget(self._project_empty())
            self.column_layout.addStretch(1)
        else:
            for step in project.steps:
                card = StepCard(
                    step, self.project_dir,
                    selected=(step.id == self.selected_id),
                    issues_map=self.issues_by_step,
                    readonly=self.readonly,
                )
                self._wire_card(card)
                self._top_cards.append(card)
                self.column_layout.addWidget(card)
            for top in self._top_cards:
                for card in top.all_cards():
                    card.set_selected(card.step_id == self.selected_id)
            add_btn = make_button("添加步骤", "soft", "plus")
            add_btn.setMinimumHeight(40)
            add_btn.setEnabled(not self.readonly)
            add_btn.setToolTip("添加到选中步骤之后；选中图像或重复块时添加到块内")
            add_btn.clicked.connect(lambda: self.addStepRequested.emit(self.add_context()))
            self.column_layout.addSpacing(2)
            self.column_layout.addWidget(add_btn)
            self.column_layout.addStretch(1)
        QTimer.singleShot(0, lambda value=keep: self.scroll.verticalScrollBar().setValue(
            min(value, self.scroll.verticalScrollBar().maximum())))

    def _summary_text(self, project: Project) -> str:
        loop = ("无限循环" if project.loop_mode == "forever"
                else f"循环 {project.loop_count} 次")
        count = sum(1 for _ in iter_tree(project.steps))
        interval = f"{project.loop_interval:g}"
        return f"{loop} · 间隔 {interval} 秒 · {count} 步"

    def _wire_card(self, card: StepCard) -> None:
        card.selected.connect(self._on_card_selected)
        card.toggleRequested.connect(self.toggleRequested)
        card.duplicateRequested.connect(self.duplicateRequested)
        card.deleteRequested.connect(self.deleteRequested)
        card.moveRequested.connect(self.moveRequested)
        card.addChildRequested.connect(self._on_add_child)
        card.dropRequested.connect(self.dropRequested)

    def _on_card_selected(self, step_id: str) -> None:
        self.select_step(step_id, emit=True, scroll=False)

    def _on_add_child(self, block_id: str) -> None:
        if self.project is None:
            return
        found = find_step(self.project.steps, block_id)
        if not found:
            return
        self.select_step(block_id, emit=True, scroll=False)
        self.addStepRequested.emit(self.add_context())

    def _on_name_finished(self) -> None:
        if self.project is None or self.readonly:
            if self.project is not None:
                self.name_edit.setText(self.project.name)
            return
        text = self.name_edit.text().strip()
        if not text:
            self.name_edit.setText(self.project.name)
            return
        if text != self.project.name:
            self.nameEdited.emit(text)

    def _find_card(self, step_id: str) -> StepCard | None:
        for top in self._top_cards:
            for card in top.all_cards():
                if card.step_id == step_id:
                    return card
        return None

    def _apply_selection(self) -> None:
        for top in self._top_cards:
            for card in top.all_cards():
                card.set_selected(card.step_id == self.selected_id)

    def _update_column_width(self) -> None:
        viewport_w = self.scroll.viewport().width() if hasattr(self, "scroll") else self.width()
        if viewport_w <= 0:
            viewport_w = self.width() - 48
        self.column.setFixedWidth(max(300, min(780, viewport_w - 48)))

    def eventFilter(self, watched, event) -> bool:
        if watched is self.scroll.viewport():
            if event.type() == QEvent.Type.Resize:
                self._update_column_width()
            elif event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                if self.selected_id:
                    self.select_step("", emit=True, scroll=False)
        return super().eventFilter(watched, event)

    # ----------------------------------------------------------- empty states
    def _workspace_empty(self) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 60, 0, 0)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        logo = IconTile("repeat", C["primary"], C["primary_soft"], 68, 32)
        layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("还没有脚本项目")
        title.setProperty("role", "h1")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        body = QLabel("新建一个项目，然后添加步骤，或直接录制一段键鼠操作。\n每个项目都有自己的步骤、循环和启动热键，\n可以独立运行。")
        body.setProperty("role", "muted")
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setWordWrap(True)
        body.setFixedWidth(360)
        layout.addWidget(body, 0, Qt.AlignmentFlag.AlignHCenter)
        btn = make_button("新建第一个项目", "primary", "plus")
        btn.setMinimumHeight(40)
        btn.clicked.connect(self.newProjectRequested)
        layout.addSpacing(6)
        layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        return box

    def _project_empty(self) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 44, 0, 0)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        logo = IconTile("pointer", C["primary"], C["primary_soft"], 64, 30)
        layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("这个项目还没有步骤")
        title.setProperty("role", "h1")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        body = QLabel("先录制一段键鼠操作，或手动添加一个步骤。\n录下来的每一步都可以继续修改、排序、复制或删除。")
        body.setProperty("role", "muted")
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setWordWrap(True)
        body.setFixedWidth(360)
        layout.addWidget(body, 0, Qt.AlignmentFlag.AlignHCenter)
        row = QHBoxLayout()
        row.setSpacing(10)
        rec = make_button("开始录制", "primary", "record")
        rec.setMinimumHeight(40)
        rec.clicked.connect(self.recordRequested)
        add = make_button("添加步骤", "soft", "plus")
        add.setMinimumHeight(40)
        add.clicked.connect(lambda: self.addStepRequested.emit(self.add_context()))
        row.addWidget(rec)
        row.addWidget(add)
        layout.addSpacing(6)
        layout.addLayout(row)
        if self.readonly:
            rec.setEnabled(False)
            add.setEnabled(False)
        return box


def ask_step_type(context_text: str, parent=None) -> str | None:
    dialog = AddStepDialog(context_text, parent)
    dialog.exec()
    return dialog.choice
