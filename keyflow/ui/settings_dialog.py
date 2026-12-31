"""Global settings dialog: hotkeys, scan interval and recording options."""
from __future__ import annotations

from typing import Callable

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QKeySequenceEdit,
    QLabel, QLineEdit, QMessageBox, QVBoxLayout, QWidget,
)

from .. import keymap
from ..model import WorkspaceSettings
from ..updater import default_update_source
from .theme import make_button
from .widgets import section_label, divider, make_spin, prepare_hotkey_edit

DEFAULTS = WorkspaceSettings()


class SettingsDialog(QDialog):
    def __init__(self, settings: WorkspaceSettings, project_hotkeys: list[tuple[tuple[str, ...], str]],
                 open_data_dir: Callable[[], None], parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setModal(True)
        self.setMinimumWidth(520)
        self._settings = WorkspaceSettings.from_dict(settings.to_dict())
        self._project_hotkeys = project_hotkeys
        self.check_updates_requested = False

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)
        title = QLabel("设置")
        title.setProperty("role", "h1")
        root.addWidget(title)
        sub = QLabel("全局热键在窗口最小化或收进托盘时也有效。")
        sub.setProperty("role", "small")
        root.addWidget(sub)

        root.addWidget(section_label("全局热键"))
        self.start_edit = self._hotkey_edit(self._settings.global_start_hotkey)
        self.stop_edit = self._hotkey_edit(self._settings.global_stop_hotkey)
        start_row = QHBoxLayout()
        start_row.setSpacing(10)
        start_label = QLabel("启动 / 暂停当前项目")
        start_label.setFixedWidth(170)
        start_row.addWidget(start_label)
        start_row.addWidget(self.start_edit, 1)
        root.addLayout(start_row)
        stop_row = QHBoxLayout()
        stop_row.setSpacing(10)
        stop_label = QLabel("停止运行 / 取消倒计时")
        stop_label.setFixedWidth(170)
        stop_row.addWidget(stop_label)
        stop_row.addWidget(self.stop_edit, 1)
        root.addLayout(stop_row)
        hk_hint = QLabel("点击输入框后直接按下想要的键或组合键。F8 固定用于结束录制，不能占用。")
        hk_hint.setProperty("role", "tiny")
        hk_hint.setWordWrap(True)
        root.addWidget(hk_hint)

        root.addWidget(divider())
        root.addWidget(section_label("图像识别"))
        scan_row = QHBoxLayout()
        scan_row.setSpacing(10)
        scan_label = QLabel("扫描间隔")
        scan_label.setFixedWidth(170)
        scan_row.addWidget(scan_label)
        self.scan_spin = make_spin(0.02, 2.0, self._settings.scan_interval, decimals=2,
                                   step=0.05, suffix=" 秒", width=110)
        self.scan_spin.setMinimumWidth(110)
        scan_row.addWidget(self.scan_spin)
        scan_row.addStretch(1)
        root.addLayout(scan_row)
        scan_hint = QLabel("等待图片出现时，每隔多久重新看一次屏幕。")
        scan_hint.setProperty("role", "tiny")
        scan_hint.setWordWrap(True)
        root.addWidget(scan_hint)

        root.addWidget(divider())
        root.addWidget(section_label("录制"))
        self.moves_cb = QCheckBox("录制时记录鼠标移动轨迹（会生成很多移动步骤）")
        self.moves_cb.setChecked(self._settings.record_mouse_move)
        root.addWidget(self.moves_cb)

        root.addWidget(divider())
        root.addWidget(section_label("软件更新"))
        update_label = QLabel("更新源（已内置 GitHub，通常无需修改）")
        update_label.setProperty("role", "small")
        root.addWidget(update_label)
        initial_source = self._settings.update_source or default_update_source()
        self.update_edit = QLineEdit(initial_source)
        self.update_edit.setCursorPosition(0)
        self.update_edit.setToolTip(initial_source)
        self.update_edit.setPlaceholderText("https://example.com/keyflow/latest.json 或 D:\\分享\\keyflow\\latest.json")
        root.addWidget(self.update_edit)
        update_hint = QLabel(
            "已内置 GitHub Releases 更新源，其他用户不需要填写；留空也会自动使用它。"
            "只有想改用其他更新源时才需要修改。安装版也可以直接运行新版本安装包原地升级。")
        update_hint.setProperty("role", "tiny")
        update_hint.setWordWrap(True)
        root.addWidget(update_hint)
        update_row = QHBoxLayout()
        update_row.setSpacing(8)
        check_update = make_button("检查更新…", "", "download")
        check_update.clicked.connect(self._request_update_check)
        update_row.addWidget(check_update)
        update_row.addStretch(1)
        root.addLayout(update_row)

        root.addWidget(divider())
        row = QHBoxLayout()
        row.setSpacing(8)
        reset = make_button("恢复默认热键", "link")
        reset.clicked.connect(self._reset_hotkeys)
        open_dir = make_button("打开数据目录", "", "folder")
        open_dir.clicked.connect(open_data_dir)
        row.addWidget(reset)
        row.addWidget(open_dir)
        row.addStretch(1)
        root.addLayout(row)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addStretch(1)
        cancel = make_button("取消")
        cancel.clicked.connect(self.reject)
        save = make_button("保存设置", "primary")
        save.clicked.connect(self._save)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        root.addLayout(bottom)

    @staticmethod
    def _hotkey_edit(text: str) -> QKeySequenceEdit:
        edit = QKeySequenceEdit()
        edit.setKeySequence(QKeySequence(text) if text else QKeySequence())
        prepare_hotkey_edit(edit)
        return edit

    def _reset_hotkeys(self) -> None:
        self.start_edit.setKeySequence(QKeySequence(DEFAULTS.global_start_hotkey))
        self.stop_edit.setKeySequence(QKeySequence(DEFAULTS.global_stop_hotkey))

    @staticmethod
    def _tokens(edit: QKeySequenceEdit) -> tuple[str, ...]:
        text = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return tuple(keymap.qt_to_keys(text))

    def _save(self) -> None:
        start_text = self.start_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        stop_text = self.stop_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        error = self._validate_hotkeys(start_text, stop_text)
        if error:
            QMessageBox.warning(self, "热键不可用", error)
            return
        self._settings = WorkspaceSettings(
            global_start_hotkey=start_text,
            global_stop_hotkey=stop_text,
            scan_interval=float(self.scan_spin.value()),
            record_mouse_move=bool(self.moves_cb.isChecked()),
            update_source=self.update_edit.text().strip(),
        )
        self.accept()

    def _request_update_check(self) -> None:
        self.check_updates_requested = True
        self._save()
        if self.result() != QDialog.DialogCode.Accepted:
            self.check_updates_requested = False

    def _validate_hotkeys(self, start_text: str, stop_text: str) -> str | None:
        for label, text in (("启动/暂停热键", start_text), ("停止热键", stop_text)):
            if not text:
                return f"{label}不能为空。"
            if not keymap.hotkey_valid(text):
                return f"{label}格式无效。请使用 F1–F12 等功能键，或“修饰键+主键”的组合（例如 Ctrl+Alt+1）。"
            tokens = tuple(keymap.qt_to_keys(text))
            if tokens == ("f8",):
                return f"{label}不能使用 F8，F8 固定用于结束录制。"
        start_tokens = tuple(keymap.qt_to_keys(start_text))
        stop_tokens = tuple(keymap.qt_to_keys(stop_text))
        if start_tokens == stop_tokens:
            return "启动/暂停热键和停止热键不能相同。"
        for tokens, name in self._project_hotkeys:
            if tokens in (start_tokens, stop_tokens):
                return f"该热键已被项目「{name}」用作启动热键，请先修改或清除该项目的启动热键。"
        return None

    def settings(self) -> WorkspaceSettings:
        return self._settings
