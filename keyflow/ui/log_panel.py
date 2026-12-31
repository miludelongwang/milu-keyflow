"""Collapsible run log drawer with diagnostic screenshot preview."""
from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QSizePolicy, QVBoxLayout, QWidget,
)

from . import icons
from .theme import C, make_button

MAX_ENTRIES = 300


class LogDrawer(QWidget):
    closeRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("LogDrawer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(214)
        self._preview_bytes: bytes | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget()
        header.setFixedHeight(36)
        h = QHBoxLayout(header)
        h.setContentsMargins(18, 3, 12, 0)
        h.setSpacing(8)
        title = QLabel("运行日志")
        title.setObjectName("SectionTitle")
        h.addWidget(title)
        self.count_label = QLabel("0 条")
        self.count_label.setProperty("role", "tiny")
        h.addWidget(self.count_label)
        self.status_hint = QLabel("")
        self.status_hint.setProperty("role", "tiny")
        h.addWidget(self.status_hint)
        h.addStretch(1)
        copy_btn = make_button("复制", "link")
        copy_btn.clicked.connect(self._copy_all)
        clear_btn = make_button("清空", "link")
        clear_btn.clicked.connect(self.clear)
        close_btn = make_button("", "icon", "x")
        close_btn.setIcon(icons.icon("x", C["muted"], 15))
        close_btn.setIconSize(QSize(15, 15))
        close_btn.setFixedSize(26, 26)
        close_btn.setToolTip("收起日志")
        close_btn.clicked.connect(self.closeRequested)
        h.addWidget(copy_btn)
        h.addWidget(clear_btn)
        h.addWidget(close_btn)
        root.addWidget(header)

        body = QHBoxLayout()
        body.setContentsMargins(12, 0, 12, 8)
        body.setSpacing(10)
        self.list = QListWidget()
        self.list.setObjectName("LogList")
        self.list.setWordWrap(True)
        self.list.setSpacing(1)
        self.list.setUniformItemSizes(False)
        self.list.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.list.itemClicked.connect(self._on_item_clicked)
        self.list.setStyleSheet(
            "QListWidget { background: transparent; }"
            "QListWidget::item { padding: 3px 6px; border-radius: 5px; }"
        )
        body.addWidget(self.list, 1)

        self.preview = QFrame()
        self.preview.setObjectName("LogPreview")
        self.preview.setFixedWidth(286)
        pv = QVBoxLayout(self.preview)
        pv.setContentsMargins(10, 8, 10, 8)
        pv.setSpacing(5)
        pv_title = QLabel("失败时的屏幕")
        pv_title.setProperty("role", "small")
        pv.addWidget(pv_title)
        self.preview_image = QLabel()
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.setMinimumHeight(100)
        self.preview_image.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_image.setStyleSheet(
            f"background: {C['surface_alt']}; border-radius: 6px; color: {C['muted']};"
        )
        pv.addWidget(self.preview_image, 1)
        pv_hint = QLabel("橙框是查找范围，绿框是识别到的结果")
        pv_hint.setProperty("role", "tiny")
        pv.addWidget(pv_hint)
        self.preview.hide()
        body.addWidget(self.preview)
        root.addLayout(body, 1)

    def add(self, level: str, message: str, image: bytes | None = None,
            prefix: str = "") -> None:
        stamp = time.strftime("%H:%M:%S")
        text = f"{stamp}  {prefix}{message}"
        if image:
            text += "    · 点击查看截图"
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, image)
        item.setToolTip(message)
        if level == "error":
            item.setForeground(QColor(C["danger"]))
        elif level == "warning":
            item.setForeground(QColor(C["warning"]))
        elif level == "success":
            item.setForeground(QColor(C["success"]))
        else:
            item.setForeground(QColor(C["text"]))
        self.list.addItem(item)
        while self.list.count() > MAX_ENTRIES:
            self.list.takeItem(0)
        self.count_label.setText(f"{self.list.count()} 条")
        self.list.scrollToBottom()

    def set_status_hint(self, text: str) -> None:
        self.status_hint.setText(text)

    def clear(self) -> None:
        self.list.clear()
        self.count_label.setText("0 条")
        self._preview_bytes = None
        self.preview.hide()

    def _copy_all(self) -> None:
        lines = [self.list.item(i).text() for i in range(self.list.count())]
        QApplication.clipboard().setText("\n".join(lines))

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            self.preview.hide()
            return
        image = QImage.fromData(data, "JPG")
        if image.isNull():
            self.preview_image.setText("截图无法显示")
        else:
            pm = QPixmap.fromImage(image)
            max_w, max_h = 264, 118
            if pm.width() > max_w or pm.height() > max_h:
                pm = pm.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            self.preview_image.setText("")
            self.preview_image.setPixmap(pm)
        self.preview.show()
