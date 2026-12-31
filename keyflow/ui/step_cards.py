"""Step cards, nested blocks, drag handle and drag-and-drop reordering."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy, QVBoxLayout,
    QWidget,
)

from .. import model
from ..model import BLOCK_TYPES, Step, step_detail, step_title
from . import icons
from .theme import C, make_button, repolish
from .widgets import IconTile, ToggleSwitch

MIME_STEP = "application/x-keyflow-step"

STEP_ICONS = {
    "click": "pointer", "move": "move", "drag": "drag", "scroll": "scroll",
    "mouse_down": "hold", "mouse_up": "release",
    "key": "keyboard", "hotkey": "hotkey", "text": "text",
    "key_down": "hold", "key_up": "release",
    "wait": "wait", "random_wait": "random", "image": "image", "ocr": "text",
    "repeat": "repeat",
}


def thumbnail_pixmap(path: str | Path, width: int = 64, height: int = 40) -> QPixmap | None:
    try:
        pm = QPixmap(str(path))
    except Exception:
        return None
    if pm.isNull():
        return None
    scaled = pm.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - width) // 2)
    y = max(0, (scaled.height() - height) // 2)
    return scaled.copy(x, y, width, height)


class DragHandle(QLabel):
    def __init__(self, step_id: str, card: "StepCard", editable: bool):
        super().__init__(card)
        self._step_id = step_id
        self._card = card
        self._press_pos: QPoint | None = None
        self._editable = editable
        self.setPixmap(icons.pixmap("grip", C["faint"], 16))
        self.setFixedSize(22, 28)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if editable:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.setToolTip("拖动调整顺序")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._editable:
            self._press_pos = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self._editable or self._press_pos is None:
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if (event.position().toPoint() - self._press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME_STEP, self._step_id.encode("utf-8"))
        drag.setMimeData(mime)
        card_pixmap = self._card.grab()
        if not card_pixmap.isNull():
            small = card_pixmap.scaledToWidth(min(card_pixmap.width(), 420),
                                              Qt.TransformationMode.SmoothTransformation)
            drag.setPixmap(small)
            drag.setHotSpot(QPoint(24, 20))
        drag.exec(Qt.DropAction.MoveAction)
        self._press_pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        self._press_pos = None
        if self._editable:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class StepCard(QFrame):
    selected = Signal(str)
    toggleRequested = Signal(str, bool)
    duplicateRequested = Signal(str)
    deleteRequested = Signal(str)
    moveRequested = Signal(str, int)
    addChildRequested = Signal(str)
    dropRequested = Signal(str, str, bool)      # source, target, after
    clickedEmpty = Signal()                     # not used currently

    def __init__(self, step: Step, project_dir: Path, *, selected: bool = False,
                 issues: list | None = None, readonly: bool = False, parent=None,
                 issues_map: dict | None = None):
        super().__init__(parent)
        self.step = step
        self.project_dir = Path(project_dir)
        self.readonly = readonly
        self.step_id = step.id
        self._child_cards: list[StepCard] = []
        self.setObjectName("StepCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAcceptDrops(readonly is False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("selected", bool(selected))
        self.setProperty("disabled", not step.enabled)
        if issues_map is not None:
            self._issues = list(issues_map.get(step.id, []))
        else:
            self._issues = issues or []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(0)

        header = QWidget(self)
        header.setStyleSheet("background: transparent;")
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(9)
        self._header = header
        self._handle = DragHandle(step.id, self, not readonly)
        h.addWidget(self._handle, 0, Qt.AlignmentFlag.AlignVCenter)

        is_image = step.type == "image"
        tile_color = C["warning"] if is_image else C["primary"]
        tile_bg = C["warning_soft"] if is_image else "#EEF4F1"
        if not step.enabled:
            tile_color = C["faint"]
            tile_bg = "#F1F4F1"
        tile = IconTile(STEP_ICONS.get(step.type, "pointer"), tile_color, tile_bg, 34, 18)
        h.addWidget(tile, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        self.title_label = QLabel(step_title(step))
        self.title_label.setProperty("role", "stepTitle")
        self.title_label.setProperty("disabled", not step.enabled)
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_col.addWidget(self.title_label)
        self.detail_label = QLabel(step_detail(step))
        self.detail_label.setProperty("role", "stepDetail")
        self.detail_label.setProperty("disabled", not step.enabled)
        self.detail_label.setWordWrap(True)
        self.detail_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.detail_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.detail_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        text_col.addWidget(self.detail_label)
        h.addLayout(text_col, 1)

        if is_image:
            templates = step.params.get("templates") or []
            if templates:
                pm = thumbnail_pixmap(self.project_dir / templates[0], 62, 38)
                if pm is not None:
                    thumb = QLabel()
                    thumb.setFixedSize(66, 42)
                    thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    thumb.setStyleSheet(
                        f"background: {C['surface_alt']}; border: 1px solid {C['border_soft']}; border-radius: 6px;"
                    )
                    thumb.setPixmap(pm)
                    thumb.setToolTip("识别图片预览")
                    thumb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                    h.addWidget(thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        if self._issues:
            badge = QLabel(f"需处理 {len(self._issues)}")
            badge.setProperty("role", "badgeError")
            badge.setToolTip("\n".join(f"· {i.message}" for i in self._issues))
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            h.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

        self.toggle = ToggleSwitch(checked=step.enabled)
        self.toggle.setToolTip("启用 / 停用这一步")
        self.toggle.setEnabled(not readonly)
        self.toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggle.toggled.connect(self._on_toggled)
        h.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter)

        self.menu_btn = make_button("", "icon")
        self.menu_btn.setIcon(icons.icon("more", C["muted"], 18))
        self.menu_btn.setIconSize(QSize(18, 18))
        self.menu_btn.setFixedSize(28, 28)
        self.menu_btn.setToolTip("更多操作")
        self.menu_btn.setEnabled(not readonly)
        self.menu_btn.clicked.connect(self._show_menu)
        h.addWidget(self.menu_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(header)

        if step.type in BLOCK_TYPES:
            wrap = QWidget(self)
            wrap.setStyleSheet("background: transparent;")
            wrap_layout = QVBoxLayout(wrap)
            wrap_layout.setContentsMargins(30, 8, 0, 0)
            wrap_layout.setSpacing(0)
            children_area = QWidget(wrap)
            children_area.setObjectName("ChildrenArea")
            children_area.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            children_layout = QVBoxLayout(children_area)
            children_layout.setContentsMargins(9, 10, 9, 10)
            children_layout.setSpacing(8)
            if not step.children:
                hint = QLabel("把要执行的步骤放进这个块里")
                hint.setProperty("role", "small")
                hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                children_layout.addWidget(hint)
            for child in step.children:
                child_selected = False
                # selection is handled by the editor after construction; cards store id
                child_card = StepCard(child, self.project_dir, selected=child_selected,
                                      readonly=readonly, parent=children_area,
                                      issues_map=issues_map or {s.id: self._issues for s in [step]})
                child_card._forward_to(self)
                self._child_cards.append(child_card)
                children_layout.addWidget(child_card)
            footer = QHBoxLayout()
            footer.setContentsMargins(2, 2, 0, 0)
            add_btn = make_button("在块内添加步骤", "link", "plus")
            add_btn.setEnabled(not readonly)
            add_btn.clicked.connect(lambda: self.addChildRequested.emit(self.step_id))
            footer.addWidget(add_btn)
            footer.addStretch(1)
            children_layout.addLayout(footer)
            wrap_layout.addWidget(children_area)
            root.addWidget(wrap)

    def all_cards(self) -> list["StepCard"]:
        cards = [self]
        for child in self._child_cards:
            cards.extend(child.all_cards())
        return cards

    def _forward_to(self, parent_card: "StepCard") -> None:
        # Bubble child events to the top-level card so the editor receives one
        # set of signals; the step id identifies which card was acted on.
        self.selected.connect(parent_card.selected)
        self.toggleRequested.connect(parent_card.toggleRequested)
        self.duplicateRequested.connect(parent_card.duplicateRequested)
        self.deleteRequested.connect(parent_card.deleteRequested)
        self.moveRequested.connect(parent_card.moveRequested)
        self.addChildRequested.connect(parent_card.addChildRequested)
        self.dropRequested.connect(parent_card.dropRequested)

    def set_selected(self, value: bool) -> None:
        if self.property("selected") == value:
            return
        self.setProperty("selected", bool(value))
        repolish(self)

    def set_issues(self, issues: list) -> None:
        self._issues = issues

    def _on_toggled(self, checked: bool) -> None:
        self.toggleRequested.emit(self.step_id, bool(checked))

    def _show_menu(self) -> None:
        menu = QMenu(self)
        up = menu.addAction("上移")
        down = menu.addAction("下移")
        menu.addSeparator()
        dup = menu.addAction("复制一份")
        menu.addSeparator()
        delete = menu.addAction("删除")
        action = menu.exec(self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height() + 2)))
        if action is up:
            self.moveRequested.emit(self.step_id, -1)
        elif action is down:
            self.moveRequested.emit(self.step_id, 1)
        elif action is dup:
            self.duplicateRequested.emit(self.step_id)
        elif action is delete:
            self.deleteRequested.emit(self.step_id)

    # ------------------------------------------------------------ selection
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.step_id)
            event.accept()
            return
        super().mousePressEvent(event)

    # ----------------------------------------------------------- drag & drop
    def dragEnterEvent(self, event) -> None:
        if self.readonly:
            return
        if event.mimeData().hasFormat(MIME_STEP):
            event.acceptProposedAction()
            self._set_drop(True)

    def dragMoveEvent(self, event) -> None:
        if self.readonly:
            return
        if event.mimeData().hasFormat(MIME_STEP):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._set_drop(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._set_drop(False)
        if self.readonly or not event.mimeData().hasFormat(MIME_STEP):
            return
        source = bytes(event.mimeData().data(MIME_STEP)).decode("utf-8")
        if source == self.step_id:
            return
        after = event.position().y() > self.height() / 2
        event.acceptProposedAction()
        self.dropRequested.emit(source, self.step_id, after)

    def _set_drop(self, value: bool) -> None:
        if self.property("drop") == value:
            return
        self.setProperty("drop", bool(value))
        repolish(self)
