"""Persistent top run bar with state pill and primary controls."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import icons
from .theme import C, make_button, repolish
from .widgets import vdivider

_STATE_TEXT = {
    "idle": "待机",
    "run_countdown": "倒计时",
    "starting_run": "即将启动",
    "running": "运行中",
    "paused": "已暂停",
    "rec_countdown": "录制倒计时",
    "starting_rec": "即将录制",
    "recording": "录制中",
}

_STATE_ROLE = {
    "run_countdown": "pillPaused",
    "starting_run": "pillRun",
    "running": "pillRun",
    "paused": "pillPaused",
    "rec_countdown": "pillRecord",
    "starting_rec": "pillRecord",
    "recording": "pillRecord",
    "idle": "pill",
}


class TopBar(QWidget):
    primaryClicked = Signal()
    stopClicked = Signal()
    logToggled = Signal()
    updateClicked = Signal()
    settingsClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(68)
        self._state = "idle"

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 0, 18, 0)
        root.setSpacing(12)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(34, 34)
        self.icon_label.setPixmap(icons.app_pixmap("idle", 34))
        self.icon_label.setScaledContents(True)
        root.addWidget(self.icon_label)

        brand = QVBoxLayout()
        brand.setSpacing(0)
        b = QLabel("迷路的keyflow")
        b.setProperty("role", "brand")
        brand.addWidget(b)
        sub = QLabel("键鼠自动化")
        sub.setProperty("role", "tiny")
        brand.addWidget(sub)
        root.addLayout(brand)
        root.addSpacing(4)
        root.addWidget(vdivider())
        root.addSpacing(4)

        current = QVBoxLayout()
        current.setSpacing(3)
        self.project_label = QLabel("未选择项目")
        self.project_label.setProperty("role", "stepTitle")
        current.addWidget(self.project_label)
        pill_row = QHBoxLayout()
        pill_row.setSpacing(8)
        self.status_pill = QLabel("待机")
        self.status_pill.setProperty("role", "pill")
        pill_row.addWidget(self.status_pill)
        self.detail_label = QLabel("从左侧新建一个项目，或选择已有项目")
        self.detail_label.setProperty("role", "small")
        pill_row.addWidget(self.detail_label)
        pill_row.addStretch(1)
        current.addLayout(pill_row)
        root.addLayout(current, 1)

        self.primary_btn = make_button("启动  F9", "primary", "play")
        self.primary_btn.setMinimumHeight(40)
        self.primary_btn.setMinimumWidth(122)
        self.primary_btn.clicked.connect(self.primaryClicked)
        root.addWidget(self.primary_btn)

        self.stop_btn = make_button("停止  F10", "danger", "stop")
        self.stop_btn.setMinimumHeight(40)
        self.stop_btn.clicked.connect(self.stopClicked)
        root.addWidget(self.stop_btn)

        root.addSpacing(2)
        root.addWidget(vdivider())
        root.addSpacing(2)

        self.log_btn = make_button("日志", "ghost", "log")
        self.log_btn.setIcon(icons.icon("log", C["muted"], 17))
        self.log_btn.setIconSize(QSize(17, 17))
        self.log_btn.setToolTip("展开或收起运行日志")
        self.log_btn.clicked.connect(self.logToggled)
        root.addWidget(self.log_btn)

        self.update_btn = make_button("", "ghost", "download")
        self.update_btn.setIcon(icons.icon("download", C["muted"], 18))
        self.update_btn.setIconSize(QSize(18, 18))
        self.update_btn.setFixedSize(36, 36)
        self.update_btn.setToolTip("检查更新")
        self.update_btn.clicked.connect(self.updateClicked)
        root.addWidget(self.update_btn)

        self.settings_btn = make_button("", "ghost", "settings")
        self.settings_btn.setIcon(icons.icon("settings", C["muted"], 18))
        self.settings_btn.setIconSize(QSize(18, 18))
        self.settings_btn.setFixedSize(36, 36)
        self.settings_btn.setToolTip("设置")
        self.settings_btn.clicked.connect(self.settingsClicked)
        root.addWidget(self.settings_btn)

    def _button_style(self, btn, text: str, variant: str, icon_name: str, enabled: bool) -> None:
        btn.setText(text)
        btn.setEnabled(enabled)
        btn.setProperty("variant", variant)
        if variant == "primary":
            color = "#FFFFFF"
        elif variant == "soft":
            color = C["primary_hover"]
        else:
            color = C["muted"]
        btn.setIcon(icons.icon(icon_name, color, 16))
        repolish(btn)

    def set_state(self, state: str, project_name: str | None, countdown: float = 0.0,
                  has_project: bool = True, log_open: bool = False) -> None:
        self._state = state
        self.project_label.setText(project_name or "未选择项目")
        self.project_label.setToolTip(project_name or "")
        self.icon_label.setPixmap(icons.app_pixmap(
            "running" if state in ("running", "starting_run") else
            "paused" if state == "paused" else
            "recording" if state in ("recording", "rec_countdown", "starting_rec") else "idle",
            34,
        ))
        text = _STATE_TEXT.get(state, "待机")
        detail = ""
        if state == "run_countdown":
            text = f"倒计时 {max(0, int(countdown + 0.999))} 秒"
            detail = "结束后开始运行，可按 F10 取消"
        elif state == "rec_countdown":
            text = f"录制倒计时 {max(0, int(countdown + 0.999))} 秒"
            detail = "结束后开始录制，按 F8 可结束"
        elif state == "starting_run":
            text = "即将开始"
            detail = "正在把鼠标和键盘交给项目"
        elif state == "starting_rec":
            text = "即将录制"
            detail = "正在隐藏窗口并开始监听键鼠"
        elif state == "running":
            detail = "F9 暂停 · F10 停止"
        elif state == "paused":
            detail = "F9 继续 · F10 停止"
        elif state == "recording":
            detail = "按 F8 或托盘菜单结束录制"
        elif state == "idle":
            detail = ("选择项目后启动，或在左侧点击项目上的运行按钮"
                      if has_project else "从左侧新建一个项目开始")
        self.status_pill.setText(text)
        self.status_pill.setProperty("role", _STATE_ROLE.get(state, "pill"))
        repolish(self.status_pill)
        self.detail_label.setText(detail)

        if state == "idle":
            self._button_style(self.primary_btn, "启动  F9", "primary", "play",
                               bool(has_project))
            self._button_style(self.stop_btn, "停止  F10", "danger", "stop", False)
        elif state == "run_countdown":
            self._button_style(self.primary_btn, "取消启动  F9", "soft", "x", True)
            self._button_style(self.stop_btn, "停止  F10", "danger", "stop", True)
        elif state == "rec_countdown":
            self._button_style(self.primary_btn, "录制倒计时", "soft", "record", False)
            self._button_style(self.stop_btn, "取消录制  F10", "danger", "x", True)
        elif state in ("starting_run", "starting_rec"):
            self._button_style(self.primary_btn, "请稍候…", "soft", "clock", False)
            self._button_style(self.stop_btn, "停止  F10", "danger", "stop", False)
        elif state == "running":
            self._button_style(self.primary_btn, "暂停  F9", "soft", "pause", True)
            self._button_style(self.stop_btn, "停止  F10", "danger", "stop", True)
        elif state == "paused":
            self._button_style(self.primary_btn, "继续  F9", "primary", "play", True)
            self._button_style(self.stop_btn, "停止  F10", "danger", "stop", True)
        elif state == "recording":
            self._button_style(self.primary_btn, "录制中  F8 结束", "soft", "record", False)
            self._button_style(self.stop_btn, "停止  F10", "danger", "stop", False)
        self.settings_btn.setEnabled(state == "idle")
        self.update_btn.setEnabled(state == "idle")

        self.log_btn.setProperty("variant", "soft" if log_open else "ghost")
        self.log_btn.setIcon(icons.icon("log", C["primary_hover"] if log_open else C["muted"], 17))
        repolish(self.log_btn)
