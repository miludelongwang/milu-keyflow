"""Shared small widgets: toggle switch, clickable cards, toast, helpers."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import (
    Property, QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt,
    QTimer, Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QDoubleSpinBox, QFrame, QLabel, QSpinBox, QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import C, repolish


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(38, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(130)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)
        if checked:
            self.setChecked(True)
            self._offset = 1.0

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        if not self.isVisible():
            self._offset = 1.0 if checked else 0.0
            self.update()
            return
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def sizeHint(self) -> QSize:
        return QSize(38, 22)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        if not self.isEnabled():
            bg = QColor("#E4E9E5")
            knob = QColor("#F9FAF9")
        elif self.isChecked():
            bg = QColor(C["primary"])
            knob = QColor("#FFFFFF")
        else:
            bg = QColor("#C5D0C9")
            knob = QColor("#FFFFFF")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(1, 2, w - 2, h - 4), (h - 4) / 2, (h - 4) / 2)
        d = h - 8
        x = 4 + self._offset * (w - 8 - d)
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(x, 4, d, d))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(C["primary"]), 1.5))
            painter.drawRoundedRect(QRectF(0.8, 0.8, w - 1.6, h - 1.6), (h - 1.6) / 2, (h - 1.6) / 2)
        painter.end()


class ClickableFrame(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class IconTile(QLabel):
    def __init__(self, name: str, color: str = C["primary"], bg: str = "#EEF4F1",
                 size: int = 34, icon_size: int = 18, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(f"background: {bg}; border-radius: 8px;")
        self.setPixmap(icons.pixmap(name, color, icon_size))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, msec: int = 2600) -> None:
        self.setText(text)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(msec)

    def _place(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 34
        self.move(max(8, x), max(8, y))


def clear_layout(layout, keep: int = 0) -> None:
    while layout.count() > keep:
        item = layout.takeAt(layout.count() - 1)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
            item.layout().deleteLater()


def set_prop(widget: QWidget, **props) -> None:
    for key, value in props.items():
        widget.setProperty(key, value)
    repolish(widget)


def make_spin(lo: float, hi: float, value, *, decimals: int = 0, step: float = 1.0,
              suffix: str = "", width: int = 84, parent=None):
    if decimals > 0:
        spin = QDoubleSpinBox(parent)
        spin.setDecimals(decimals)
        spin.setSingleStep(step)
    else:
        spin = QSpinBox(parent)
        spin.setSingleStep(max(1, int(step)))
    spin.setRange(lo, hi)
    spin.setValue(value)
    spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    spin.setKeyboardTracking(False)
    spin.setFixedWidth(width)
    spin.setAlignment(Qt.AlignmentFlag.AlignRight)
    if suffix:
        spin.setSuffix(suffix)
    return spin


def make_combobox(items: list[tuple[str, object]], current, parent=None):
    from PySide6.QtWidgets import QComboBox
    combo = QComboBox(parent)
    for label, value in items:
        combo.addItem(label, value)
    index = combo.findData(current)
    if index < 0:
        index = 0
    combo.setCurrentIndex(index)
    combo.setCursor(Qt.CursorShape.PointingHandCursor)
    return combo


def prepare_hotkey_edit(edit, placeholder: str = "点击后按下热键"):
    """QKeySequenceEdit helper: single chord, Chinese placeholder, no weird flex."""
    from PySide6.QtWidgets import QLineEdit
    if hasattr(edit, "setMaximumSequenceLength"):
        edit.setMaximumSequenceLength(1)
    line = edit.findChild(QLineEdit)
    if line is not None:
        def _sync(*_args):
            line.setPlaceholderText(placeholder)
        line.setPlaceholderText(placeholder)
        # QKeySequenceEdit resets its placeholder whenever the key sequence changes.
        edit.keySequenceChanged.connect(_sync)
    edit.setToolTip("点击后直接按下想用的键或组合键，例如 F1 或 Ctrl+Alt+1")
    return edit


def section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("SectionTitle")
    return label


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line


def vdivider() -> QFrame:
    line = QFrame()
    line.setObjectName("VDivider")
    line.setFixedWidth(1)
    return line


class FlowLayoutlessRow(QWidget):
    """Simple helper to build a horizontal settings row with a fixed label."""
    def __init__(self, label: str, field: QWidget, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QHBoxLayout
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        lbl = QLabel(label)
        lbl.setProperty("role", "muted")
        lbl.setFixedWidth(88)
        row.addWidget(lbl)
        row.addWidget(field, 1)
