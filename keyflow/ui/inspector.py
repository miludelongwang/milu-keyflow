"""Right-hand property panel for a project or the selected step."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout,
    QKeySequenceEdit, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .. import keymap
from ..model import (
    Project, Step, bound, describe_step, point, step_detail, step_title, text_bound,
)
from . import icons
from .step_cards import thumbnail_pixmap
from .theme import C, make_button
from .widgets import IconTile, make_combobox, make_spin, section_label, divider, prepare_hotkey_edit

_BUTTON_ITEMS = [("左键", "left"), ("右键", "right"), ("中键", "middle")]


def _image_preview_dialog(path: Path, parent=None) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle("图片预览")
    lay = QVBoxLayout(dialog)
    lay.setContentsMargins(16, 16, 16, 16)
    label = QLabel()
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    pm = QPixmap(str(path))
    if pm.isNull():
        label.setText("图片无法读取")
    else:
        max_w, max_h = 820, 560
        if pm.width() > max_w or pm.height() > max_h:
            pm = pm.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        label.setPixmap(pm)
    lay.addWidget(label)
    close = make_button("关闭", "primary")
    close.clicked.connect(dialog.accept)
    lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
    dialog.exec()


class TargetEditor(QWidget):
    """Fixed screen point, or the current image/text hit + offset in a block."""

    def __init__(self, target: dict | None, scope: str | None,
                 on_change: Callable[[dict], None],
                 on_pick: Callable[[], tuple[int, int] | None] | None,
                 parent=None):
        super().__init__(parent)
        self._scope = scope if scope in ("image", "text") else None
        self._bound_kind = "bound" if self._scope == "image" else "text_bound"
        self._on_change = on_change
        self._on_pick = on_pick
        self._target = dict(target) if target else point(0, 0)
        if self._scope is None and self._target.get("kind") in ("bound", "text_bound"):
            self._target = point(0, 0)
        self._updating = False
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._build()

    def _set(self, target: dict, notify: bool = True) -> None:
        self._target = dict(target)
        if notify:
            self._on_change(dict(self._target))

    def _make_bound(self, dx: int, dy: int) -> dict:
        return bound(dx, dy) if self._scope == "image" else text_bound(dx, dy)

    def _build(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        kind = self._target.get("kind", "point")
        if self._scope and kind != self._bound_kind:
            kind = "point"
        if not self._scope:
            kind = "point"
        if self._scope:
            seg = QFrame()
            seg.setStyleSheet(f"QFrame {{ background: {C['surface_alt']}; border-radius: 8px; }}")
            sh = QHBoxLayout(seg)
            sh.setContentsMargins(3, 3, 3, 3)
            sh.setSpacing(2)
            group = QButtonGroup(self)
            self._group = group
            group.setExclusive(True)
            b_point = make_button("固定坐标", "segment")
            b_bound = make_button(
                "识别到的图像" if self._scope == "image" else "识别到的文字", "segment",
            )
            for b in (b_point, b_bound):
                b.setCheckable(True)
                group.addButton(b)
                sh.addWidget(b, 1)
            b_point.setChecked(kind == "point")
            b_bound.setChecked(kind == self._bound_kind)
            b_point.clicked.connect(lambda: self._switch_kind("point"))
            b_bound.clicked.connect(lambda: self._switch_kind(self._bound_kind))
            self._layout.addWidget(seg)
        self._updating = True
        if kind == self._bound_kind:
            row = QHBoxLayout()
            row.setSpacing(8)
            dx = make_spin(-100000, 100000, int(self._target.get("dx", 0)), width=88)
            dy = make_spin(-100000, 100000, int(self._target.get("dy", 0)), width=88)
            dx.valueChanged.connect(lambda v: self._update_bound(int(dx.value()), int(dy.value())))
            dy.valueChanged.connect(lambda v: self._update_bound(int(dx.value()), int(dy.value())))
            row.addWidget(QLabel("X 偏移")); row.addWidget(dx)
            row.addWidget(QLabel("Y 偏移")); row.addWidget(dy)
            row.addStretch(1)
            self._layout.addLayout(row)
            what = "命中图像" if self._scope == "image" else "匹配文字"
            hint = QLabel(f"以{what}的中心为原点，正数向右、向下。")
            hint.setProperty("role", "small")
            hint.setWordWrap(True)
            self._layout.addWidget(hint)
        else:
            row = QHBoxLayout()
            row.setSpacing(6)
            x = make_spin(-100000, 100000, int(self._target.get("x", 0)), width=70)
            y = make_spin(-100000, 100000, int(self._target.get("y", 0)), width=70)
            x.valueChanged.connect(lambda v: self._update_point(int(x.value()), int(y.value())))
            y.valueChanged.connect(lambda v: self._update_point(int(x.value()), int(y.value())))
            row.addWidget(QLabel("X")); row.addWidget(x)
            row.addWidget(QLabel("Y")); row.addWidget(y)
            pick = make_button("拾取", "", "pointer")
            pick.setIcon(icons.icon("pointer", C["muted"], 15))
            pick.setIconSize(QSize(15, 15))
            pick.setToolTip("在屏幕上单击要点击的位置")
            pick.setEnabled(self._on_pick is not None)
            pick.clicked.connect(self._pick)
            row.addWidget(pick)
            row.addStretch(1)
            self._layout.addLayout(row)
        self._updating = False

    def _switch_kind(self, kind: str) -> None:
        if kind == self._target.get("kind") and kind in ("point", "bound", "text_bound"):
            return
        if kind in ("bound", "text_bound"):
            self._set(self._make_bound(0, 0))
        else:
            self._set(point(0, 0))
        self._build()

    def _update_point(self, x: int, y: int) -> None:
        if self._updating:
            return
        self._set(point(x, y))

    def _update_bound(self, dx: int, dy: int) -> None:
        if self._updating:
            return
        self._set(self._make_bound(dx, dy))

    def _pick(self) -> None:
        if self._on_pick is None:
            return
        result = self._on_pick()
        if result is None:
            return
        self._set(point(int(result[0]), int(result[1])))
        self._build()


class Inspector(QWidget):
    def __init__(self, callbacks: dict[str, Callable], parent=None):
        super().__init__(parent)
        self.setObjectName("Inspector")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(320)
        self.cb = callbacks
        self.project: Project | None = None
        self.step: Step | None = None
        self.scope: str | None = None
        self._content_widget: QWidget | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self.scroll)

    # ------------------------------------------------------------- public API
    def show_project(self, project: Project | None, issues: list, readonly: bool) -> None:
        self.project = project
        self.step = None
        self.scope = None
        self._build(project, None, None, issues, readonly)

    def show_step(self, project: Project, step: Step, scope: str | None, issues: list,
                  readonly: bool) -> None:
        self.project = project
        self.step = step
        self.scope = scope
        self._build(project, step, scope, issues, readonly)

    # --------------------------------------------------------------- builders
    def _reset(self) -> QVBoxLayout:
        content = QWidget()
        content.setObjectName("ScrollContent")
        self._content_widget = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 18, 26)
        layout.setSpacing(12)
        self.scroll.setWidget(content)
        return layout

    def _build(self, project: Project | None, step: Step | None, scope: str | None,
               issues: list, readonly: bool) -> None:
        content = QWidget()
        content.setObjectName("ScrollContent")
        self._content_widget = content
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 18, 26)
        layout.setSpacing(11)
        self.scroll.setWidget(content)
        self.scroll.verticalScrollBar().setValue(0)

        if project is None:
            self._empty(layout, "没有选中项目", "从左侧新建或选择一个脚本项目。")
            return
        if step is None:
            self._build_project(layout, project, issues)
        else:
            self._build_step(layout, project, step, scope, issues)
        if readonly:
            content.setEnabled(False)

    def _empty(self, layout: QVBoxLayout, title: str, body: str) -> None:
        t = QLabel(title)
        t.setProperty("role", "title")
        layout.addWidget(t)
        b = QLabel(body)
        b.setProperty("role", "muted")
        b.setWordWrap(True)
        b.setFixedWidth(260)
        layout.addWidget(b)
        layout.addStretch(1)

    def _header(self, layout: QVBoxLayout, title: str, subtitle: str,
                back: bool = False) -> None:
        if back:
            back_btn = make_button("项目设置", "link")
            back_btn.setIcon(icons.icon("undo", C["primary"], 14))
            back_btn.setIconSize(QSize(14, 14))
            back_btn.setToolTip("返回项目设置")
            back_btn.clicked.connect(self.cb["select_project"])
            layout.addWidget(back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        t = QLabel(title)
        t.setProperty("role", "title")
        t.setWordWrap(True)
        layout.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setProperty("role", "small")
            s.setWordWrap(True)
            layout.addWidget(s)

    def _error_banner(self, layout: QVBoxLayout, issues: list) -> None:
        if not issues:
            return
        frame = QFrame()
        frame.setObjectName("ErrorBanner")
        v = QVBoxLayout(frame)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(4)
        for item in issues[:5]:
            lbl = QLabel("· " + item.message)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(lbl)
        if len(issues) > 5:
            more = QLabel(f"还有 {len(issues) - 5} 项，启动时会提示。")
            more.setWordWrap(True)
            v.addWidget(more)
        layout.addWidget(frame)

    def _field(self, layout: QVBoxLayout, label: str, widget: QWidget,
               hint: str | None = None) -> None:
        lab = QLabel(label)
        lab.setProperty("role", "small")
        layout.addWidget(lab)
        layout.addWidget(widget)
        if hint:
            h = QLabel(hint)
            h.setProperty("role", "tiny")
            h.setWordWrap(True)
            layout.addWidget(h)

    def _paired(self, first: QWidget, second: QWidget) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(first)
        h.addWidget(second)
        return w

    def _compact_spin(self, spin) -> None:
        spin.setFixedWidth(100)
        spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        spin.setMinimumWidth(84)
        spin.setMaximumWidth(140)

    # ------------------------------------------------------------ region editor
    def _screen_bounds(self) -> tuple[int, int, int, int]:
        try:
            bounds = self.cb["screen_bounds"]()
            left, top, width, height = (int(v) for v in bounds)
            return left, top, max(1, width), max(1, height)
        except Exception:
            return 0, 0, 1920, 1080

    def _region_editor(self, layout: QVBoxLayout, project: Project, step: Step) -> None:
        """Region controls shared by image blocks and OCR blocks.

        The numeric fields are locked so the wheel or a stray click cannot
        change them. "修改" enables a draft; "完成" commits it and "取消"
        discards it. While the step is full-screen the fields show the virtual
        desktop bounds and commit only if a value is actually changed.
        """
        layout.addWidget(section_label("查找范围"))
        region = step.params.get("region")
        full_bounds = [int(v) for v in self._screen_bounds()]
        full_bounds[2] = max(1, full_bounds[2])
        full_bounds[3] = max(1, full_bounds[3])

        def _current_values() -> list[int]:
            current = step.params.get("region")
            if current is None:
                return list(full_bounds)
            try:
                values = [int(v) for v in current]
                values[2] = max(1, values[2])
                values[3] = max(1, values[3])
                return values[:4]
            except (TypeError, ValueError, IndexError):
                return list(full_bounds)

        state = QLabel()
        state.setProperty("role", "small")
        state.setWordWrap(True)
        layout.addWidget(state)

        initial = _current_values()
        x_spin = make_spin(-100000, 100000, initial[0], width=96)
        y_spin = make_spin(-100000, 100000, initial[1], width=96)
        w_spin = make_spin(1, 100000, initial[2], width=96)
        h_spin = make_spin(1, 100000, initial[3], width=96)
        x_spin.setObjectName("RegionX")
        y_spin.setObjectName("RegionY")
        w_spin.setObjectName("RegionW")
        h_spin.setObjectName("RegionH")
        x_spin.setToolTip("查找范围左上角的 X 坐标（虚拟桌面物理像素，可为负数）")
        y_spin.setToolTip("查找范围左上角的 Y 坐标（虚拟桌面物理像素，可为负数）")
        w_spin.setToolTip("查找范围的宽度（物理像素）")
        h_spin.setToolTip("查找范围的高度（物理像素）")
        spins = (x_spin, y_spin, w_spin, h_spin)
        for spin in spins:
            spin.setEnabled(False)

        edit_btn = make_button("修改", "soft")
        edit_btn.setObjectName("RegionEditButton")
        edit_btn.setToolTip("点击后才能修改 X/Y/宽/高，防止滚轮和鼠标误触")
        apply_btn = make_button("完成", "primary")
        apply_btn.setObjectName("RegionApplyButton")
        cancel_btn = make_button("取消", "link")
        cancel_btn.setObjectName("RegionCancelButton")
        apply_btn.hide()
        cancel_btn.hide()

        range_row = QHBoxLayout()
        range_row.setSpacing(6)
        pick_range = make_button("框选范围", "", "pointer")
        pick_range.setIcon(icons.icon("pointer", C["muted"], 15))
        pick_range.setIconSize(QSize(15, 15))
        pick_range.clicked.connect(lambda _=False: self.cb["pick_region"](project, step))
        full = make_button("使用全部屏幕", "link")
        full.setEnabled(region is not None)
        full.clicked.connect(lambda _=False: self.cb["clear_region"](project, step))
        range_row.addWidget(pick_range)
        range_row.addWidget(full)
        range_row.addStretch(1)

        editing = False

        def _set_editing(flag: bool) -> None:
            nonlocal editing
            editing = flag
            for spin in spins:
                spin.setEnabled(flag)
            edit_btn.setVisible(not flag)
            apply_btn.setVisible(flag)
            cancel_btn.setVisible(flag)
            pick_range.setEnabled(not flag)
            full.setEnabled(not flag and step.params.get("region") is not None)
            current = step.params.get("region")
            if flag:
                state.setText("正在修改查找范围，改完后点“完成”。")
            elif current is None:
                state.setText("当前：全屏（全部屏幕）")
            else:
                state.setText("当前：指定范围（点“修改”可编辑数值或重新框选）")

        def _load_current() -> None:
            values = _current_values()
            for spin, value in zip(spins, values):
                spin.setValue(value)

        def _start_edit(*_args) -> None:
            if editing:
                return
            _set_editing(True)
            x_spin.setFocus(Qt.FocusReason.OtherFocusReason)
            x_spin.selectAll()

        def _apply_edit(*_args) -> None:
            if not editing:
                return
            draft = [
                int(x_spin.value()), int(y_spin.value()),
                int(w_spin.value()), int(h_spin.value()),
            ]
            current = step.params.get("region")
            if current is None:
                changed = draft != full_bounds
            else:
                changed = draft != _current_values()
            if changed:
                self._set_param(step, "region", draft)
            _set_editing(False)

        def _cancel_edit(*_args) -> None:
            if not editing:
                return
            _load_current()
            _set_editing(False)

        edit_btn.clicked.connect(_start_edit)
        apply_btn.clicked.connect(_apply_edit)
        cancel_btn.clicked.connect(_cancel_edit)

        for first, second in ((x_spin, y_spin), (w_spin, h_spin)):
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(QLabel("X" if first is x_spin else "宽"))
            row.addWidget(first)
            row.addWidget(QLabel("Y" if second is y_spin else "高"))
            row.addWidget(second)
            row.addStretch(1)
            layout.addLayout(row)
        edit_row = QHBoxLayout()
        edit_row.setSpacing(6)
        edit_row.addWidget(edit_btn)
        edit_row.addWidget(apply_btn)
        edit_row.addWidget(cancel_btn)
        edit_row.addStretch(1)
        layout.addLayout(edit_row)
        layout.addLayout(range_row)
        _set_editing(False)
        hint = QLabel("数值默认锁定，点“修改”后才能编辑；框选后也可微调，需要整屏时点“使用全部屏幕”。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    # --------------------------------------------------------------- project
    def _build_project(self, layout: QVBoxLayout, project: Project, issues: list) -> None:
        self._header(layout, "项目设置", "循环、启动方式和录制时的行为。")
        self._error_banner(layout, issues)
        layout.addWidget(divider())

        layout.addWidget(section_label("循环"))
        mode = make_combobox([("无限循环", "forever"), ("循环指定次数", "count")], project.loop_mode)
        mode.currentIndexChanged.connect(lambda idx: self._project_loop_mode(mode, project))
        self._field(layout, "运行方式", mode)
        self.count_spin = make_spin(1, 999999, project.loop_count, width=110)
        self.count_spin.setSuffix(" 次")
        self.count_spin.setEnabled(project.loop_mode == "count")
        self.count_spin.valueChanged.connect(lambda v: self._project_field(project, "loop_count", int(v)))
        self._field(layout, "每轮执行完之后", self.count_spin)
        interval = make_spin(0.0, 86400.0, project.loop_interval, decimals=2, step=0.1, suffix=" 秒", width=110)
        interval.valueChanged.connect(lambda v: self._project_field(project, "loop_interval", float(v)))
        self._field(layout, "循环间隔", interval, "每轮之间等待的时间。")

        layout.addWidget(divider())
        layout.addWidget(section_label("启动"))
        hk_row = QWidget()
        hk_row.setStyleSheet("background: transparent;")
        hk = QHBoxLayout(hk_row)
        hk.setContentsMargins(0, 0, 0, 0)
        hk.setSpacing(6)
        key_edit = QKeySequenceEdit()
        key_edit.setKeySequence(QKeySequence(project.start_hotkey) if project.start_hotkey else QKeySequence())
        prepare_hotkey_edit(key_edit)
        key_edit.editingFinished.connect(lambda: self._project_hotkey(key_edit, project))
        clear = make_button("", "icon", "x")
        clear.setIcon(icons.icon("x", C["muted"], 15))
        clear.setIconSize(QSize(15, 15))
        clear.setFixedSize(28, 28)
        clear.setToolTip("清除启动热键")
        def _clear():
            key_edit.clear()
            self._project_hotkey(key_edit, project)
        clear.clicked.connect(_clear)
        hk.addWidget(key_edit, 1)
        hk.addWidget(clear)
        self._field(layout, "项目启动热键", hk_row, "空闲时按下可启动这个项目；留空则只能从界面启动。")
        countdown = make_spin(0.0, 10.0, project.countdown, decimals=1, step=0.5, suffix=" 秒", width=110)
        countdown.valueChanged.connect(lambda v: self._project_field(project, "countdown", float(v)))
        self._field(layout, "启动倒计时", countdown, "给切换到目标窗口留出时间；0 表示立即开始。")
        tray = QCheckBox("运行项目时收进系统托盘")
        tray.setChecked(project.hide_to_tray)
        tray.toggled.connect(lambda checked: self._project_field(project, "hide_to_tray", bool(checked)))
        layout.addWidget(tray)
        tray_hint = QLabel("默认不收进托盘，改为最小化到任务栏；勾选后收进系统托盘。运行结束、停止或出错后都会恢复窗口。")
        tray_hint.setProperty("role", "tiny")
        tray_hint.setWordWrap(True)
        layout.addWidget(tray_hint)
        layout.addStretch(1)

    def _project_loop_mode(self, combo, project: Project) -> None:
        project.loop_mode = combo.currentData()
        if hasattr(self, "count_spin"):
            self.count_spin.setEnabled(project.loop_mode == "count")
        self.cb["project_changed"]()

    def _project_field(self, project: Project, field: str, value: Any) -> None:
        if getattr(project, field) == value:
            return
        setattr(project, field, value)
        self.cb["project_changed"]()

    def _project_hotkey(self, key_edit: QKeySequenceEdit, project: Project) -> None:
        text = key_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        if text == project.start_hotkey:
            return
        project.start_hotkey = text
        self.cb["project_changed"]()

    # ------------------------------------------------------------------ step
    def _build_step(self, layout: QVBoxLayout, project: Project, step: Step,
                    scope: str | None, issues: list) -> None:
        self._header(layout, step_title(step), step_detail(step), back=True)
        self._error_banner(layout, issues)
        layout.addWidget(divider())
        handler = getattr(self, f"_form_{step.type}", None)
        if handler is None:
            self._empty(layout, "未知步骤", "无法编辑这个步骤。")
        else:
            handler(layout, project, step, scope)
        layout.addStretch(1)

    def _changed(self, step: Step) -> None:
        self.cb["step_changed"](step)

    def _target_rows(self, layout: QVBoxLayout, label: str, step: Step, key: str,
                     scope: str | None, optional: bool = False) -> None:
        if optional:
            enabled = step.params.get(key) is not None
            cb = QCheckBox("指定位置（不勾选则使用鼠标当前位置）")
            cb.setChecked(enabled)
            def _toggle(checked: bool):
                if checked:
                    step.params[key] = point(400, 300)
                else:
                    step.params[key] = None
                self._changed(step)
                self._rebuild_step_soon()
            cb.toggled.connect(_toggle)
            layout.addWidget(cb)
            if not enabled:
                return
        layout.addWidget(section_label(label))
        target = TargetEditor(
            step.params.get(key), scope,
            on_change=lambda t: self._set_target(step, key, t),
            on_pick=lambda: self.cb["pick_point"](),
        )
        layout.addWidget(target)

    def _set_target(self, step: Step, key: str, target: dict) -> None:
        step.params[key] = target
        self._changed(step)

    def _rebuild_step_soon(self) -> None:
        # Let the checkbox finish its own signal before rebuilding the panel.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.cb["rebuild_inspector"])

    def _form_click(self, layout, project, step, scope):
        self._field(layout, "鼠标按键", make_combobox(_BUTTON_ITEMS, step.params.get("button", "left")))
        # replace the just-added combo's handler: build manually for clarity
        self._replace_last_combo(lambda v: self._set_param(step, "button", v), step.params.get("button", "left"), _BUTTON_ITEMS)
        clicks = make_combobox([("单击", 1), ("双击", 2)], int(step.params.get("clicks", 1)))
        clicks.currentIndexChanged.connect(lambda idx: self._set_param(step, "clicks", int(clicks.currentData())))
        self._field(layout, "点击次数", clicks)
        self._target_rows(layout, "目标位置", step, "target", scope)

    def _replace_last_combo(self, handler, current, items) -> None:
        layout = self._content_widget.layout()
        combo = layout.itemAt(layout.count() - 1).widget()
        if combo is None:
            return
        from PySide6.QtWidgets import QComboBox
        if not isinstance(combo, QComboBox):
            # [label, combo] means the combo is the last item
            return
        combo.currentIndexChanged.connect(lambda idx: handler(combo.currentData()))

    def _form_move(self, layout, project, step, scope):
        self._target_rows(layout, "目标位置", step, "target", scope)

    def _form_drag(self, layout, project, step, scope):
        self._field(layout, "鼠标按键", make_combobox(_BUTTON_ITEMS, step.params.get("button", "left")))
        self._replace_last_combo(lambda v: self._set_param(step, "button", v), step.params.get("button", "left"), _BUTTON_ITEMS)
        dur = make_spin(0.01, 86400.0, float(step.params.get("duration", 0.5)), decimals=2, step=0.1, suffix=" 秒", width=110)
        dur.valueChanged.connect(lambda v: self._set_param(step, "duration", float(v)))
        self._field(layout, "持续时间", dur)
        self._target_rows(layout, "起点", step, "start", scope)
        self._target_rows(layout, "终点", step, "end", scope)

    def _form_scroll(self, layout, project, step, scope):
        amt = make_spin(-100, 100, int(step.params.get("amount", -3)), width=110)
        amt.setSuffix(" 格")
        amt.valueChanged.connect(lambda v: self._set_param(step, "amount", int(v)))
        self._field(layout, "滚动格数", amt, "正数向上，负数向下；1 格通常是滚轮的一档。")
        self._target_rows(layout, "滚动位置", step, "target", scope, optional=True)

    def _form_mouse_down(self, layout, project, step, scope):
        self._field(layout, "鼠标按键", make_combobox(_BUTTON_ITEMS, step.params.get("button", "left")))
        self._replace_last_combo(lambda v: self._set_param(step, "button", v), step.params.get("button", "left"), _BUTTON_ITEMS)
        self._target_rows(layout, "按下位置", step, "target", scope, optional=True)
        hint = QLabel("按住后，项目结束、停止或出错时会自动松开。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _form_mouse_up(self, layout, project, step, scope):
        self._field(layout, "鼠标按键", make_combobox(_BUTTON_ITEMS, step.params.get("button", "left")))
        self._replace_last_combo(lambda v: self._set_param(step, "button", v), step.params.get("button", "left"), _BUTTON_ITEMS)

    def _key_combo(self, current: str) -> QComboBox:
        from PySide6.QtWidgets import QComboBox
        combo = QComboBox()
        keys = list(keymap.KEY_OPTIONS)
        if current and current not in keys:
            keys.append(current)
        for k in keys:
            combo.addItem(keymap.label(k), k)
        idx = combo.findData(current)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.setCursor(Qt.CursorShape.PointingHandCursor)
        return combo

    def _form_key(self, layout, project, step, scope):
        combo = self._key_combo(str(step.params.get("key", "space")))
        combo.currentIndexChanged.connect(lambda idx: self._set_param(step, "key", combo.currentData()))
        self._field(layout, "按键", combo)

    def _form_key_down(self, layout, project, step, scope):
        self._form_key(layout, project, step, scope)
        hint = QLabel("按住后，项目结束、停止或出错时会自动松开。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _form_key_up(self, layout, project, step, scope):
        self._form_key(layout, project, step, scope)

    def _form_hotkey(self, layout, project, step, scope):
        edit = QKeySequenceEdit()
        keys = [str(k) for k in (step.params.get("keys") or [])]
        edit.setKeySequence(QKeySequence(keymap.keys_to_qt(keys)) if keys else QKeySequence())
        prepare_hotkey_edit(edit)
        def _done():
            new_keys = keymap.qt_to_keys(
                edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText))
            if new_keys != step.params.get("keys"):
                self._set_param(step, "keys", new_keys)
        edit.editingFinished.connect(_done)
        self._field(layout, "组合键", edit, "点击后直接按下组合键，例如 Ctrl+C；一次只能录一组。")

    def _form_text(self, layout, project, step, scope):
        edit = QPlainTextEdit()
        edit.setFixedHeight(92)
        edit.setPlaceholderText("要输入的文字，支持中文和换行")
        edit.setPlainText(str(step.params.get("text", "")))
        def _changed():
            text = edit.toPlainText()
            if text != step.params.get("text"):
                self._set_param(step, "text", text)
        edit.textChanged.connect(_changed)
        self._field(layout, "文本内容", edit, "发送到当前焦点窗口；部分游戏不接受中文输入。")

    def _form_wait(self, layout, project, step, scope):
        sec = make_spin(0.0, 86400.0, float(step.params.get("seconds", 0.5)), decimals=2, step=0.1, suffix=" 秒", width=110)
        sec.valueChanged.connect(lambda v: self._set_param(step, "seconds", float(v)))
        self._field(layout, "等待时间", sec)

    def _form_random_wait(self, layout, project, step, scope):
        lo = make_spin(0.0, 86400.0, float(step.params.get("min", 0.3)), decimals=2, step=0.1, suffix=" 秒", width=104)
        hi = make_spin(0.0, 86400.0, float(step.params.get("max", 0.8)), decimals=2, step=0.1, suffix=" 秒", width=104)
        lo.valueChanged.connect(lambda v: self._set_param(step, "min", float(v)))
        hi.valueChanged.connect(lambda v: self._set_param(step, "max", float(v)))
        layout.addWidget(section_label("等待范围"))
        layout.addWidget(self._paired(lo, hi))
        hint = QLabel("每次运行会在这个范围内取一个随机时长。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _form_repeat(self, layout, project, step, scope):
        count = make_spin(1, 9999, int(step.params.get("count", 3)), width=110)
        count.setSuffix(" 次")
        count.valueChanged.connect(lambda v: self._set_param(step, "count", int(v)))
        self._field(layout, "重复次数", count)
        interval = make_spin(0.0, 86400.0, float(step.params.get("interval", 0.0)), decimals=2, step=0.1, suffix=" 秒", width=110)
        interval.valueChanged.connect(lambda v: self._set_param(step, "interval", float(v)))
        self._field(layout, "每次间隔", interval, "在块内步骤之间等待；0 表示不等待。")
        hint = QLabel("要修改块内步骤，请在中间的步骤列表里点击它们。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    # ---------------------------------------------------------------- image
    def _form_ocr(self, layout, project, step, scope):
        edit = QLineEdit()
        edit.setPlaceholderText("例如：确认签到")
        edit.setText(str(step.params.get("text", "")))
        def _text_changed():
            if edit.text() != step.params.get("text"):
                self._set_param(step, "text", edit.text())
        edit.textChanged.connect(_text_changed)
        self._field(layout, "要查找的文字", edit,
                    "匹配时忽略文字之间的空格；块内鼠标步骤可选择“识别到的文字”。")
        match = make_combobox(
            [("包含这段文字", "contains"), ("整行完全一致", "exact")],
            step.params.get("match", "contains"),
        )
        match.currentIndexChanged.connect(lambda idx: self._set_param(step, "match", match.currentData()))
        self._field(layout, "匹配方式", match)
        ignore = QCheckBox("英文忽略大小写")
        ignore.setChecked(bool(step.params.get("ignore_case", True)))
        ignore.toggled.connect(lambda checked: self._set_param(step, "ignore_case", bool(checked)))
        layout.addWidget(ignore)

        layout.addWidget(divider())
        self._region_editor(layout, project, step)

        layout.addWidget(divider())
        timeout = make_spin(0.0, 86400.0, float(step.params.get("timeout", 5.0)),
                            decimals=1, step=0.5, suffix=" 秒", width=110)
        timeout.valueChanged.connect(lambda v: self._set_param(step, "timeout", float(v)))
        self._field(layout, "最长等待时间", timeout, "0 表示立即识别一次，不等待。")
        miss = make_combobox(
            [("继续下一步", "continue"), ("结束项目", "stop")],
            step.params.get("on_miss", "continue"),
        )
        miss.currentIndexChanged.connect(lambda idx: self._set_param(step, "on_miss", miss.currentData()))
        self._field(layout, "找不到文字时", miss)
        multi = QCheckBox("对每个匹配到的文字各执行一遍块内步骤")
        multi.setChecked(bool(step.params.get("multi", False)))
        multi.toggled.connect(lambda checked: self._set_param(step, "multi", bool(checked)))
        layout.addWidget(multi)
        hint = QLabel("使用 Windows 自带的文字识别，支持中文和英文；找不到时会记录本次识别结果，便于排查。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _form_image(self, layout, project, step, scope):
        templates = list(step.params.get("templates") or [])
        layout.addWidget(section_label(f"识别图片（{len(templates)} 张，任意一张命中即可）"))
        if not templates:
            box = QFrame()
            box.setObjectName("HintBanner")
            v = QVBoxLayout(box)
            v.setContentsMargins(10, 8, 10, 8)
            lbl = QLabel("还没有图片。点击下方「截取图片」框选屏幕上的目标。")
            lbl.setWordWrap(True)
            v.addWidget(lbl)
            layout.addWidget(box)
        for index, rel in enumerate(templates):
            row = QFrame()
            row.setObjectName("ImageThumb")
            rh = QHBoxLayout(row)
            rh.setContentsMargins(7, 7, 7, 7)
            rh.setSpacing(8)
            path = self.cb["resolve_asset"](project.id, rel)
            thumb = QLabel()
            thumb.setFixedSize(72, 44)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            pm = thumbnail_pixmap(path, 72, 44)
            if pm is not None:
                thumb.setPixmap(pm)
            else:
                thumb.setText("丢失")
                thumb.setStyleSheet(f"color: {C['danger']};")
            thumb.setToolTip("点击查看大图")
            thumb.mousePressEvent = (lambda ev, p=path: _image_preview_dialog(p, self))  # type: ignore[assignment]
            rh.addWidget(thumb)
            info = QVBoxLayout()
            info.setSpacing(2)
            name = QLabel(f"图片 {index + 1}")
            name.setProperty("role", "small")
            info.addWidget(name)
            btns = QHBoxLayout()
            btns.setSpacing(2)
            rep = make_button("替换", "link")
            rep.clicked.connect(lambda _=False, i=index: self.cb["replace_template"](project, step, i))
            rm = make_button("删除", "link")
            rm.clicked.connect(lambda _=False, i=index: self.cb["remove_template"](project, step, i))
            btns.addWidget(rep)
            btns.addWidget(rm)
            btns.addStretch(1)
            info.addLayout(btns)
            rh.addLayout(info, 1)
            layout.addWidget(row)
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        cap = make_button("截取图片", "soft", "image")
        cap.clicked.connect(lambda _=False: self.cb["add_template_capture"](project, step))
        add_file = make_button("从文件添加", "", "folder")
        add_file.clicked.connect(lambda _=False: self.cb["add_template_file"](project, step))
        add_row.addWidget(cap)
        add_row.addWidget(add_file)
        layout.addLayout(add_row)

        layout.addWidget(divider())
        self._region_editor(layout, project, step)

        layout.addWidget(divider())
        threshold = make_spin(0.5, 1.0, float(step.params.get("threshold", 0.9)), decimals=2, step=0.01, width=96)
        threshold.valueChanged.connect(lambda v: self._set_param(step, "threshold", float(v)))
        self._field(layout, "相似度阈值", threshold, "越高越严格；通常 0.85–0.95，界面变化大时适当降低。")
        timeout = make_spin(0.0, 86400.0, float(step.params.get("timeout", 5.0)), decimals=1, step=0.5, suffix=" 秒", width=110)
        timeout.valueChanged.connect(lambda v: self._set_param(step, "timeout", float(v)))
        self._field(layout, "最长等待时间", timeout, "0 表示立即判断一次，不等待。")
        miss = make_combobox([("继续下一步", "continue"), ("结束项目", "stop")], step.params.get("on_miss", "continue"))
        miss.currentIndexChanged.connect(lambda idx: self._set_param(step, "on_miss", miss.currentData()))
        self._field(layout, "找不到图片时", miss)
        multi = QCheckBox("对每个命中的图像各执行一遍块内步骤")
        multi.setChecked(bool(step.params.get("multi", False)))
        multi.toggled.connect(lambda checked: self._set_param(step, "multi", bool(checked)))
        layout.addWidget(multi)
        hint = QLabel("块内步骤可以点击“识别到的图像”，块内添加步骤请用卡片上的入口。")
        hint.setProperty("role", "tiny")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    # ------------------------------------------------------------- mutation
    def _set_param(self, step: Step, key: str, value: Any) -> None:
        if step.params.get(key) == value:
            return
        step.params[key] = value
        self._changed(step)
