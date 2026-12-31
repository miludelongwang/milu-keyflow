"""Main window and run controller for KeyFlow."""
from __future__ import annotations

import queue
import time
import os
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QImage, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .. import keymap
from ..engine import vision
from ..engine.executor import StepError
from ..engine.hotkeys import HotkeyService
from ..engine.inputs import virtual_screen_bounds
from ..engine.recorder import RecorderService, convert_events
from ..engine.session import AutomationSession, EngineEvent
from ..model import (
    APP_NAME, BLOCK_TYPES, Project, Step, WorkspaceSettings, bound, find_step,
    image_scope_for_new_child, insert_after, insert_into_block, make_step,
    parent_block_of, point, remove_step, step_title, text_bound,
)
from ..storage import WorkspaceStore
from ..updater import default_update_source, launch_installer
from ..validation import Issue, first_step_issue, issues_by_step, validate_project
from . import icons
from .editor import AddStepDialog, EditorWidget
from .inspector import Inspector
from .log_panel import LogDrawer
from .overlay import capture_with_overlay
from .settings_dialog import SettingsDialog
from .sidebar import Sidebar
from .step_cards import thumbnail_pixmap
from .theme import C, repolish
from .topbar import TopBar
from .update_dialog import UpdateDialog
from .widgets import Toast

HISTORY_LIMIT = 50


class HotkeyBridge(QObject):
    fired = Signal(str)


class MainWindow(QMainWindow):
    def __init__(self, store: WorkspaceStore):
        super().__init__()
        self.store = store
        self.store.ensure_dirs()
        self.ws = self.store.load_workspace()
        self.selected_step_id = ""
        self._shadow: dict | None = None
        self._undo: dict[str, list[dict]] = {}
        self._redo: dict[str, list[dict]] = {}
        self._last_ckpt_key = None
        self._last_ckpt_time = 0.0
        self._save_status = "已保存"
        self._dirty_projects: set[str] = set()
        self._in_capture = False

        self._session: AutomationSession | None = None
        self._active_project_id: str | None = None
        self._pending_project_id: str | None = None
        self._countdown_active = False
        self._countdown_kind: str | None = None      # run | record
        self._countdown_deadline = 0.0
        self._starting = False
        self._starting_kind: str | None = None
        self._recorder: RecorderService | None = None
        self._recording_project_id: str | None = None
        self._record_undo_snapshot: dict | None = None
        self._finishing_recording = False
        self._log_open = False
        self._tray = None

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon("idle"))
        self.resize(1220, 800)
        self.setMinimumSize(1020, 680)

        self._build_ui()
        self._setup_timers()
        self._setup_tray()
        self._bridge = HotkeyBridge(self)
        self._bridge.fired.connect(self._on_hotkey)
        self._hotkeys = HotkeyService()
        self._connect_signals()
        self._initialize_view()
        self._refresh_hotkeys()
        self._refresh_all()
        self._poll_timer.start()
        if self.ws.warnings:
            for warning in self.ws.warnings:
                self.log_drawer.add("warning", warning)
            self._set_log_open(True)
            self.toast.show_message("部分数据已恢复，详情见运行日志")

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.topbar = TopBar()
        root.addWidget(self.topbar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.sidebar = Sidebar()
        self.editor = EditorWidget()
        self.inspector = Inspector(self._inspector_callbacks())
        body.addWidget(self.sidebar)
        body.addWidget(self.editor, 1)
        body.addWidget(self.inspector)
        root.addLayout(body, 1)

        self.log_drawer = LogDrawer()
        self.log_drawer.hide()
        root.addWidget(self.log_drawer)

        self.toast = Toast(self)

    def _setup_timers(self) -> None:
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(50)
        self._poll_timer.timeout.connect(self._poll)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(800)
        self._save_timer.timeout.connect(self._save_now)
        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(100)
        self._countdown_timer.timeout.connect(self._countdown_tick)

    def _connect_signals(self) -> None:
        self.topbar.primaryClicked.connect(self._on_primary_clicked)
        self.topbar.stopClicked.connect(self._on_stop_requested)
        self.topbar.logToggled.connect(lambda: self._set_log_open(not self._log_open))
        self.topbar.updateClicked.connect(self._open_update_dialog)
        self.topbar.settingsClicked.connect(self._open_settings)
        self.log_drawer.closeRequested.connect(lambda: self._set_log_open(False))

        self.editor.newProjectRequested.connect(self._on_new_project)
        self.editor.nameEdited.connect(self._on_name_edited)
        self.editor.selectionChanged.connect(self._on_selection_changed)
        self.editor.addStepRequested.connect(self._on_add_step_requested)
        self.editor.recordRequested.connect(self._start_recording)
        self.editor.undoRequested.connect(self._undo_action)
        self.editor.redoRequested.connect(self._redo_action)
        self.editor.toggleRequested.connect(self._on_toggle_step)
        self.editor.duplicateRequested.connect(self._on_duplicate_step)
        self.editor.deleteRequested.connect(self._on_delete_step)
        self.editor.moveRequested.connect(self._on_move_step)
        self.editor.dropRequested.connect(self._on_drop_step)

        self.sidebar.newRequested.connect(self._on_new_project)
        self.sidebar.importRequested.connect(self._on_import_project)
        self.sidebar.selectRequested.connect(self._select_project)
        self.sidebar.runRequested.connect(lambda pid: self._start_project(pid))
        self.sidebar.stopRequested.connect(self._on_stop_requested)
        self.sidebar.renameRequested.connect(self._on_rename_requested)
        self.sidebar.duplicateRequested.connect(self._on_duplicate_project)
        self.sidebar.exportRequested.connect(self._on_export_project)
        self.sidebar.deleteRequested.connect(self._on_delete_project)
        self.sidebar.moveRequested.connect(self._on_move_project)
        self.sidebar.reorderRequested.connect(self._on_reorder_projects)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        tray = QSystemTrayIcon(icons.app_icon("idle"), self)
        tray.setToolTip(APP_NAME)
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        self._tray_status = QAction("待机", self)
        self._tray_status.setEnabled(False)
        menu.addAction(self._tray_status)
        menu.addSeparator()
        self._tray_pause = QAction("暂停", self)
        self._tray_pause.triggered.connect(self._on_tray_pause)
        self._tray_stop = QAction("停止", self)
        self._tray_stop.triggered.connect(self._on_stop_requested)
        self._tray_end_record = QAction("结束录制（F8）", self)
        self._tray_end_record.triggered.connect(self._request_stop_recording)
        menu.addAction(self._tray_pause)
        menu.addAction(self._tray_stop)
        menu.addAction(self._tray_end_record)
        menu.addSeparator()
        show = QAction("显示主窗口", self)
        show.triggered.connect(self._show_window)
        menu.addAction(show)
        quit_action = QAction("退出", self)
        quit_action.triggered.connect(self.close)
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._tray_menu = menu

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_window()

    def _initialize_view(self) -> None:
        project = self.ws.selected()
        self.selected_step_id = ""
        self._shadow = project.clone().to_dict() if project else None
        self._last_ckpt_key = None

    # ---------------------------------------------------------- state helpers
    def _state(self) -> str:
        if self._countdown_active:
            return "rec_countdown" if self._countdown_kind == "record" else "run_countdown"
        if self._starting:
            return "starting_rec" if self._starting_kind == "record" else "starting_run"
        if self._recorder is not None:
            return "recording"
        if self._session is not None:
            try:
                return "paused" if self._session.paused() else "running"
            except Exception:
                return "running"
        return "idle"

    def _active_id(self) -> str | None:
        state = self._state()
        if state in ("rec_countdown", "starting_rec", "recording"):
            return self._recording_project_id
        if state in ("run_countdown", "starting_run", "running", "paused"):
            return self._active_project_id
        return None

    def _busy(self) -> bool:
        return self._state() != "idle"

    def _project(self) -> Project | None:
        return self.ws.selected()

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _show_window(self) -> None:
        self._restore_window()

    def _hotkey_hint(self) -> str:
        s = self.ws.settings
        start = keymap.keys_label(keymap.qt_to_keys(s.global_start_hotkey))
        stop = keymap.keys_label(keymap.qt_to_keys(s.global_stop_hotkey))
        return f"{start} 启动/暂停 · {stop} 停止 · F8 结束录制"

    # --------------------------------------------------------------- refresh
    def _refresh_chrome(self) -> None:
        state = self._state()
        project = self._project()
        self._refresh_sidebar()
        countdown = 0.0
        if self._countdown_active:
            countdown = max(0.0, self._countdown_deadline - time.monotonic())
        self.topbar.set_state(state, project.name if project else None, countdown,
                              has_project=project is not None, log_open=self._log_open)
        if project:
            status_text = self.topbar.status_pill.text()
            title = f"{project.name} — {APP_NAME}"
            if state != "idle":
                title = f"{status_text} · {project.name} — {APP_NAME}"
            self.setWindowTitle(title)
        else:
            self.setWindowTitle(APP_NAME)
        self._update_tray()

    def _refresh_sidebar(self) -> None:
        state = self._state()
        interactive = state == "idle"
        can_start_other = state not in ("recording", "rec_countdown", "starting_rec")
        self.sidebar.set_data(
            self.ws, self.ws.selected_id, self._active_id(), state, interactive,
            can_start_other, hint=self._hotkey_hint(),
        )

    def _update_tray(self) -> None:
        if self._tray is None:
            return
        state = self._state()
        project = self._project()
        name = project.name if project else "未选择项目"
        status = {
            "idle": "待机", "run_countdown": "即将启动", "starting_run": "即将启动",
            "running": "运行中", "paused": "已暂停", "rec_countdown": "即将录制",
            "starting_rec": "即将录制", "recording": "录制中",
        }.get(state, "待机")
        if state == "run_countdown":
            status = f"倒计时 {max(0, int(self._countdown_deadline - time.monotonic() + 0.999))} 秒"
        self._tray_status.setText(f"{status} · {name}")
        self._tray_pause.setText("继续" if state == "paused" else "暂停")
        self._tray_pause.setEnabled(state in ("running", "paused"))
        self._tray_stop.setEnabled(state in ("run_countdown", "rec_countdown", "running", "paused"))
        self._tray_end_record.setEnabled(self._recorder is not None)
        icon_name = {
            "run_countdown": "running", "starting_run": "running", "running": "running",
            "paused": "paused", "rec_countdown": "recording",
            "starting_rec": "recording", "recording": "recording",
        }.get(state, "idle")
        self._tray.setIcon(icons.app_icon(icon_name))
        self._tray.setToolTip(f"{APP_NAME} · {status}\n{name}")

    def _set_log_open(self, open_: bool) -> None:
        self._log_open = bool(open_)
        self.log_drawer.setVisible(self._log_open)
        self._refresh_chrome()

    def _set_save_status(self, text: str) -> None:
        self._save_status = text
        self.editor.set_save_status(text)

    def _other_hotkeys(self, project: Project) -> dict[tuple[str, ...], str]:
        result: dict[tuple[str, ...], str] = {}
        for other in self.ws.projects:
            if other.id == project.id or not other.start_hotkey:
                continue
            tokens = tuple(keymap.qt_to_keys(other.start_hotkey))
            if tokens:
                result[tokens] = other.name
        return result

    def _issues_for(self, project: Project) -> list[Issue]:
        try:
            bounds = virtual_screen_bounds()
        except Exception:
            bounds = None
        try:
            return validate_project(
                project, self.store.project_dir(project.id), self.ws.settings,
                self._other_hotkeys(project), bounds,
            )
        except Exception as exc:
            return [Issue(None, f"检查项目时出错：{exc}")]

    def _history_flags(self, project: Project) -> tuple[bool, bool]:
        return bool(self._undo.get(project.id)), bool(self._redo.get(project.id))

    def _refresh_all(self, selected: str | None = None, rebuild_inspector: bool = True) -> None:
        project = self._project()
        if project is None:
            self.selected_step_id = ""
        else:
            if selected is not None:
                self.selected_step_id = selected if (selected and find_step(project.steps, selected)) else ""
            elif self.selected_step_id and not find_step(project.steps, self.selected_step_id):
                self.selected_step_id = ""
        busy = self._busy()
        if project is None:
            self.editor.reload(None, Path("."), {}, busy, False, False, "", self._save_status)
            if rebuild_inspector:
                self.inspector.show_project(None, [], busy)
        else:
            issues = self._issues_for(project)
            can_undo, can_redo = self._history_flags(project)
            self.editor.reload(
                project, self.store.project_dir(project.id), issues_by_step(issues), busy,
                can_undo, can_redo, self.selected_step_id, self._save_status,
            )
            if rebuild_inspector:
                self._show_inspector_with(project, issues)
        self._refresh_chrome()

    def _refresh_editor_only(self) -> None:
        project = self._project()
        if project is None:
            return
        issues = self._issues_for(project)
        can_undo, can_redo = self._history_flags(project)
        self.editor.reload(
            project, self.store.project_dir(project.id), issues_by_step(issues), self._busy(),
            can_undo, can_redo, self.selected_step_id, self._save_status,
        )

    def _show_inspector(self) -> None:
        project = self._project()
        busy = self._busy()
        if project is None:
            self.inspector.show_project(None, [], busy)
            return
        issues = self._issues_for(project)
        self._show_inspector_with(project, issues)

    def _show_inspector_with(self, project: Project, issues: list[Issue]) -> None:
        busy = self._busy()
        if self.selected_step_id:
            found = find_step(project.steps, self.selected_step_id)
            if found:
                step = found[0]
                step_issues = [i for i in issues if i.step_id == step.id]
                scope_block = parent_block_of(project.steps, step.id)
                scope = None if scope_block is None else (
                    "image" if scope_block.type == "image" else "text"
                )
                self.inspector.show_step(project, step, scope, step_issues, busy)
                return
            self.selected_step_id = ""
        project_issues = [i for i in issues
                          if not i.step_id and not i.message.startswith("还没有步骤")]
        self.inspector.show_project(project, project_issues, busy)

    def _inspector_callbacks(self) -> dict:
        return {
            "step_changed": self._on_step_changed,
            "project_changed": self._on_project_changed,
            "pick_point": self._pick_point,
            "select_project": self._on_back_to_project,
            "rebuild_inspector": self._rebuild_inspector,
            "add_template_capture": self._add_template_capture,
            "replace_template": self._replace_template,
            "remove_template": self._remove_template,
            "add_template_file": self._add_template_file,
            "pick_region": self._pick_region,
            "clear_region": self._clear_region,
            "screen_bounds": virtual_screen_bounds,
            "resolve_asset": lambda pid, rel: self.store.resolve_asset(pid, rel),
        }

    def _rebuild_inspector(self) -> None:
        self._show_inspector()

    # --------------------------------------------------------------- history
    def _push_undo_snapshot(self, project_id: str, snapshot: dict,
                            coalesce_key=None, coalesce: bool = False) -> None:
        now = time.monotonic()
        if coalesce and coalesce_key is not None and coalesce_key == self._last_ckpt_key \
                and now - self._last_ckpt_time < 1.2:
            self._last_ckpt_time = now
            return
        stack = self._undo.setdefault(project_id, [])
        stack.append(snapshot)
        if len(stack) > HISTORY_LIMIT:
            del stack[: len(stack) - HISTORY_LIMIT]
        self._redo[project_id] = []
        self._last_ckpt_key = coalesce_key if coalesce else None
        self._last_ckpt_time = now

    def _structural_checkpoint(self, project: Project) -> None:
        self._push_undo_snapshot(project.id, project.clone().to_dict())

    def _inspector_checkpoint(self, project: Project, key) -> None:
        if self._shadow is not None and self._shadow.get("id") == project.id:
            self._push_undo_snapshot(project.id, self._shadow, coalesce_key=key, coalesce=True)
        self._shadow = project.clone().to_dict()

    def _sync_shadow(self, project: Project | None) -> None:
        self._shadow = project.clone().to_dict() if project else None

    def _undo_action(self) -> None:
        if self._busy() or self._in_capture:
            return
        project = self._project()
        if project is None:
            return
        stack = self._undo.get(project.id) or []
        if not stack:
            return
        redo = self._redo.setdefault(project.id, [])
        redo.append(project.clone().to_dict())
        if len(redo) > HISTORY_LIMIT:
            del redo[: len(redo) - HISTORY_LIMIT]
        data = stack.pop()
        try:
            restored = Project.from_dict(data)
        except Exception as exc:
            self.toast.show_message(f"无法撤销：{exc}")
            return
        restored.id = project.id
        idx = self.ws.projects.index(project)
        self.ws.projects[idx] = restored
        self.selected_step_id = self.selected_step_id if find_step(restored.steps, self.selected_step_id) else ""
        self._sync_shadow(restored)
        self._last_ckpt_key = None
        self._schedule_save(restored)
        self._refresh_hotkeys()
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    def _redo_action(self) -> None:
        if self._busy() or self._in_capture:
            return
        project = self._project()
        if project is None:
            return
        stack = self._redo.get(project.id) or []
        if not stack:
            return
        undo = self._undo.setdefault(project.id, [])
        undo.append(project.clone().to_dict())
        if len(undo) > HISTORY_LIMIT:
            del undo[: len(undo) - HISTORY_LIMIT]
        data = stack.pop()
        try:
            restored = Project.from_dict(data)
        except Exception as exc:
            self.toast.show_message(f"无法重做：{exc}")
            return
        restored.id = project.id
        idx = self.ws.projects.index(project)
        self.ws.projects[idx] = restored
        self.selected_step_id = self.selected_step_id if find_step(restored.steps, self.selected_step_id) else ""
        self._sync_shadow(restored)
        self._last_ckpt_key = None
        self._schedule_save(restored)
        self._refresh_hotkeys()
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    # ---------------------------------------------------------------- saving
    def _schedule_save(self, project: Project | None = None) -> None:
        if project is not None:
            self._dirty_projects.add(project.id)
        self._save_timer.start()
        self._set_save_status("保存中…")

    def _save_now(self) -> None:
        self._save_timer.stop()
        try:
            for pid in list(self._dirty_projects):
                project = self.ws.find(pid)
                if project is not None:
                    self.store.save_project(project)
                self._dirty_projects.discard(pid)
            self.store.save_workspace(self.ws)
            self._set_save_status("已保存 " + time.strftime("%H:%M"))
        except Exception as exc:
            self.log_drawer.add("error", f"保存失败：{exc}")
            self.toast.show_message("保存失败，详情见运行日志")

    def _save_workspace(self) -> None:
        try:
            self.store.save_workspace(self.ws)
        except Exception as exc:
            self.log_drawer.add("error", f"保存工作区失败：{exc}")

    # ---------------------------------------------------------- project list
    def _on_new_project(self) -> None:
        if self._busy() or self._in_capture:
            return
        project = self.store.create_project(self.ws)
        self.selected_step_id = ""
        self._sync_shadow(project)
        self._last_ckpt_key = None
        self._save_status = "已保存"
        self._refresh_all(selected="", rebuild_inspector=True)
        self.editor.focus_name()
        self.toast.show_message("已创建新项目，输入名称后按回车保存")

    def _select_project(self, project_id: str) -> None:
        if self._busy() or self._in_capture:
            return
        if self.ws.selected_id == project_id:
            return
        project = self.ws.find(project_id)
        if project is None:
            return
        self.ws.selected_id = project_id
        self.selected_step_id = ""
        self._sync_shadow(project)
        self._last_ckpt_key = None
        self._save_workspace()
        self._refresh_all(selected="", rebuild_inspector=True)

    def _on_name_edited(self, text: str) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        new_name = self.store.unique_name(text, self.ws, exclude_id=project.id)
        if new_name == project.name:
            self.editor.reload(
                project, self.store.project_dir(project.id),
                issues_by_step(self._issues_for(project)), self._busy(),
                *self._history_flags(project), self.selected_step_id, self._save_status,
            )
            return
        self._structural_checkpoint(project)
        project.name = new_name
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    def _on_selection_changed(self, step_id: str) -> None:
        self.selected_step_id = step_id
        self._show_inspector()

    def _on_back_to_project(self) -> None:
        self.editor.select_step("", emit=True, scroll=False)

    def _on_rename_requested(self, project_id: str) -> None:
        if self._busy():
            return
        if self.ws.selected_id != project_id:
            self._select_project(project_id)
        self.editor.focus_name()

    def _on_duplicate_project(self, project_id: str) -> None:
        if self._busy() or self._in_capture:
            return
        try:
            clone = self.store.duplicate_project(self.ws, project_id)
        except Exception as exc:
            self.toast.show_message(f"复制项目失败：{exc}")
            return
        if clone is None:
            return
        self.selected_step_id = ""
        self._sync_shadow(clone)
        self._last_ckpt_key = None
        self._undo.pop(clone.id, None)
        self._redo.pop(clone.id, None)
        self._refresh_hotkeys()
        self._refresh_all(selected="", rebuild_inspector=True)
        self.toast.show_message(f"已复制为「{clone.name}」")

    def _on_export_project(self, project_id: str) -> None:
        if self._busy() or self._in_capture:
            return
        project = self.ws.find(project_id)
        if project is None:
            return
        suggested = f"{project.name}.kfproj".replace("/", "_").replace("\\", "_")
        self._in_capture = True
        try:
            path, _ = QFileDialog.getSaveFileName(
                self, "导出项目", suggested, "迷路的keyflow 项目 (*.kfproj);;所有文件 (*)")
        finally:
            self._in_capture = False
        if not path:
            return
        try:
            if not path.lower().endswith(".kfproj"):
                path += ".kfproj"
            self.store.export_project(project, Path(path))
            self.toast.show_message(f"已导出：{Path(path).name}")
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", f"无法导出项目：\n{exc}")

    def _on_import_project(self) -> None:
        if self._busy() or self._in_capture:
            return
        self._in_capture = True
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "导入项目", "", "迷路的keyflow 项目 (*.kfproj);;所有文件 (*)")
        finally:
            self._in_capture = False
        if not path:
            return
        try:
            project = self.store.import_project(self.ws, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", f"无法导入项目：\n{exc}")
            return
        self.selected_step_id = ""
        self._sync_shadow(project)
        self._last_ckpt_key = None
        self._undo.pop(project.id, None)
        self._redo.pop(project.id, None)
        self._refresh_hotkeys()
        self._refresh_all(selected="", rebuild_inspector=True)
        self.toast.show_message(f"已导入「{project.name}」")

    def _on_delete_project(self, project_id: str) -> None:
        if self._busy() or self._in_capture:
            return
        project = self.ws.find(project_id)
        if project is None:
            return
        self._in_capture = True
        try:
            answer = QMessageBox.question(
                self, "删除项目",
                f"确定删除项目「{project.name}」吗？\n\n项目会被移到数据目录的回收站，可以从那里找回。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
        finally:
            self._in_capture = False
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.store.delete_project(self.ws, project_id)
        self._undo.pop(project_id, None)
        self._redo.pop(project_id, None)
        current = self._project()
        self.selected_step_id = ""
        self._sync_shadow(current)
        self._last_ckpt_key = None
        self._refresh_hotkeys()
        self._refresh_all(selected="", rebuild_inspector=True)
        self.toast.show_message("项目已移到回收站")

    def _on_move_project(self, project_id: str, delta: int) -> None:
        if self._busy():
            return
        ids = [p.id for p in self.ws.projects]
        if project_id not in ids:
            return
        i = ids.index(project_id)
        j = i + delta
        if j < 0 or j >= len(ids):
            return
        ids[i], ids[j] = ids[j], ids[i]
        self.store.reorder(self.ws, ids)
        self._refresh_sidebar()
        self._refresh_chrome()

    def _on_reorder_projects(self, source: str, target: str, after: bool) -> None:
        if self._busy() or source == target:
            return
        ids = [p.id for p in self.ws.projects]
        if source not in ids or target not in ids:
            return
        ids.remove(source)
        idx = ids.index(target)
        ids.insert(idx + (1 if after else 0), source)
        self.store.reorder(self.ws, ids)
        self._refresh_sidebar()
        self._refresh_chrome()

    # ----------------------------------------------------------- step editing
    def _insert_new_step(self, project: Project, context: dict, step: Step) -> None:
        block_id = context.get("block_id")
        if block_id:
            found = find_step(project.steps, block_id)
            if found and found[0].type in BLOCK_TYPES:
                found[0].children.append(step)
                return
        after_id = context.get("after_id")
        if after_id:
            found = find_step(project.steps, after_id)
            if found:
                _, siblings, index, _ = found
                siblings.insert(index + 1, step)
                return
        project.steps.append(step)

    def _on_add_step_requested(self, context: dict) -> None:
        project = self._project()
        if project is None or self._busy() or self._in_capture:
            return
        self._in_capture = True
        try:
            dialog = AddStepDialog(context.get("label", "项目末尾"), self)
            dialog.exec()
            kind = dialog.choice
        finally:
            self._in_capture = False
        if not kind:
            return
        if kind in ("image", "image_click"):
            self._add_image_step_from_capture(kind, context)
            return
        if kind in ("ocr", "ocr_click"):
            self._add_ocr_step(kind, context)
            return
        step = make_step(kind)
        scope_kind = context.get("scope_kind")
        if scope_kind:
            bound_target = bound(0, 0) if scope_kind == "image" else text_bound(0, 0)
            if kind in ("click", "move"):
                step.params["target"] = bound_target
            elif kind == "mouse_down":
                step.params["target"] = bound_target
            elif kind == "drag":
                step.params["start"] = bound_target
        self._structural_checkpoint(project)
        self._insert_new_step(project, context, step)
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = step.id
        self._refresh_all(selected=step.id, rebuild_inspector=True)
        self.editor.select_step(step.id, emit=False, scroll=True)

    def _add_ocr_step(self, kind: str, context: dict) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        step = make_step("ocr")
        if kind == "ocr_click":
            step.children.append(make_step("click", {
                "target": text_bound(0, 0), "button": "left", "clicks": 1,
            }))
        self._structural_checkpoint(project)
        self._insert_new_step(project, context, step)
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = step.id
        self._refresh_all(selected=step.id, rebuild_inspector=True)
        self.editor.select_step(step.id, emit=False, scroll=True)
        QTimer.singleShot(0, self._focus_inspector_text)
        self.toast.show_message(
            "已添加文字识别步骤，请在右侧填写要查找的文字" if kind == "ocr"
            else "已添加文字识别并点击步骤，请在右侧填写要查找的文字")

    def _focus_inspector_text(self) -> None:
        from PySide6.QtWidgets import QLineEdit
        edit = self.inspector.findChild(QLineEdit)
        if edit is not None and edit.isEnabled():
            edit.setFocus(Qt.FocusReason.OtherFocusReason)
            edit.selectAll()

    def _add_image_step_from_capture(self, kind: str, context: dict) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        result = self._run_overlay("image")
        if not result:
            return
        image = result.get("image")
        if image is None or image.isNull():
            self.toast.show_message("没有拿到截图，请重试")
            return
        rel = self._save_qimage(project, image)
        if rel is None:
            return
        step = make_step("image", {
            "templates": [rel],
            "region": result.get("region"),
            "threshold": 0.9,
            "timeout": 5.0,
            "on_miss": "continue",
            "multi": False,
        })
        if kind == "image_click":
            step.children.append(make_step("click", {
                "target": bound(0, 0), "button": "left", "clicks": 1,
            }))
        self._structural_checkpoint(project)
        self._insert_new_step(project, context, step)
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = step.id
        self._refresh_all(selected=step.id, rebuild_inspector=True)
        self.editor.select_step(step.id, emit=False, scroll=True)
        self.toast.show_message(
            "已添加图像步骤，找到后执行的步骤在块内" if kind == "image_click"
            else "已添加图像步骤，可在右侧调整阈值、等待时间和找不到时的处理")

    def _on_toggle_step(self, step_id: str, enabled: bool) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        found = find_step(project.steps, step_id)
        if not found:
            return
        step = found[0]
        if step.enabled == enabled:
            return
        self._structural_checkpoint(project)
        step.enabled = bool(enabled)
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    def _on_duplicate_step(self, step_id: str) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        found = find_step(project.steps, step_id)
        if not found:
            return
        step, siblings, index, _ = found
        clone = step.clone(fresh_ids=True)
        self._structural_checkpoint(project)
        siblings.insert(index + 1, clone)
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = clone.id
        self._refresh_all(selected=clone.id, rebuild_inspector=True)
        self.editor.select_step(clone.id, emit=False, scroll=True)

    def _on_delete_step(self, step_id: str) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        found = find_step(project.steps, step_id)
        if not found:
            return
        self._structural_checkpoint(project)
        remove_step(project.steps, step_id)
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = ""
        self._refresh_all(selected="", rebuild_inspector=True)
        self.toast.show_message("已删除步骤，可按 Ctrl+Z 撤销")

    def _on_move_step(self, step_id: str, delta: int) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        found = find_step(project.steps, step_id)
        if not found:
            return
        step, siblings, index, _ = found
        target = index + delta
        if target < 0 or target >= len(siblings):
            return
        self._structural_checkpoint(project)
        siblings[index], siblings[target] = siblings[target], siblings[index]
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = step_id
        self._refresh_all(selected=step_id, rebuild_inspector=True)
        self.editor.select_step(step_id, emit=False, scroll=True)

    def _on_drop_step(self, source_id: str, target_id: str, after: bool) -> None:
        project = self._project()
        if project is None or self._busy() or source_id == target_id:
            return
        source_found = find_step(project.steps, source_id)
        target_found = find_step(project.steps, target_id)
        if not source_found or not target_found:
            return
        source_step = source_found[0]
        target_step = target_found[0]
        # Cannot move a block relative to one of its own descendants.
        if any(s.id == target_id for s, _ in self._descendants(source_step)):
            return
        self._structural_checkpoint(project)
        remove_step(project.steps, source_id)
        tf = find_step(project.steps, target_id)
        if tf:
            _, siblings, index, _ = tf
            siblings.insert(index + (1 if after else 0), source_step)
        else:
            project.steps.append(source_step)
        self._sync_shadow(project)
        self._schedule_save(project)
        self.selected_step_id = source_id
        self._refresh_all(selected=source_id, rebuild_inspector=True)
        self.editor.select_step(source_id, emit=False, scroll=True)

    @staticmethod
    def _descendants(step: Step):
        for child in step.children:
            yield child, 0
            yield from MainWindow._descendants(child)

    # ---------------------------------------------------------- inspector edit
    def _on_step_changed(self, step: Step) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        self._inspector_checkpoint(project, ("step", project.id, step.id))
        self._schedule_save(project)
        self._refresh_editor_only()

    def _on_project_changed(self) -> None:
        project = self._project()
        if project is None or self._busy():
            return
        self._inspector_checkpoint(project, ("project", project.id))
        self._schedule_save(project)
        self._refresh_hotkeys()
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    # ------------------------------------------------------------ image edits
    def _run_overlay(self, mode: str, template_size=None):
        if self._in_capture:
            return None
        self._in_capture = True
        try:
            return capture_with_overlay(self, mode, template_size)
        finally:
            self._in_capture = False
            self._restore_window()

    def _save_qimage(self, project: Project, image: QImage) -> str | None:
        try:
            rel = self.store.next_asset_rel(project.id, ".png")
            path = self.store.resolve_asset(project.id, rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            if not image.save(str(path), "PNG"):
                raise OSError("写入图片失败")
            return rel
        except Exception as exc:
            self.toast.show_message(f"保存图片失败：{exc}")
            return None

    def _save_image_file(self, project: Project, path: str) -> str | None:
        image = QImage(path)
        if image.isNull():
            self.toast.show_message("这张图片无法读取")
            return None
        return self._save_qimage(project, image)

    def _add_template_capture(self, project: Project, step: Step) -> None:
        if self._busy():
            return
        result = self._run_overlay("template")
        if not result:
            return
        image = result.get("image")
        if image is None or image.isNull():
            return
        rel = self._save_qimage(project, image)
        if rel is None:
            return
        self._structural_checkpoint(project)
        step.params.setdefault("templates", []).append(rel)
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=step.id, rebuild_inspector=True)

    def _replace_template(self, project: Project, step: Step, index: int) -> None:
        if self._busy():
            return
        templates = step.params.get("templates") or []
        if index < 0 or index >= len(templates):
            return
        result = self._run_overlay("template")
        if not result:
            return
        image = result.get("image")
        if image is None or image.isNull():
            return
        rel = self._save_qimage(project, image)
        if rel is None:
            return
        self._structural_checkpoint(project)
        templates[index] = rel
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=step.id, rebuild_inspector=True)

    def _remove_template(self, project: Project, step: Step, index: int) -> None:
        if self._busy():
            return
        templates = step.params.get("templates") or []
        if index < 0 or index >= len(templates):
            return
        self._structural_checkpoint(project)
        templates.pop(index)
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=step.id, rebuild_inspector=True)

    def _add_template_file(self, project: Project, step: Step) -> None:
        if self._busy() or self._in_capture:
            return
        self._in_capture = True
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择识别图片", "", "图片 (*.png *.jpg *.jpeg *.bmp);;所有文件 (*)")
        finally:
            self._in_capture = False
        if not path:
            return
        rel = self._save_image_file(project, path)
        if rel is None:
            return
        self._structural_checkpoint(project)
        step.params.setdefault("templates", []).append(rel)
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=step.id, rebuild_inspector=True)

    def _pick_region(self, project: Project, step: Step) -> None:
        if self._busy():
            return
        result = self._run_overlay("region")
        if result is None:
            return
        self._structural_checkpoint(project)
        step.params["region"] = result.get("region")
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=step.id, rebuild_inspector=True)

    def _clear_region(self, project: Project, step: Step) -> None:
        if self._busy():
            return
        if step.params.get("region") is None:
            return
        self._structural_checkpoint(project)
        step.params["region"] = None
        self._sync_shadow(project)
        self._schedule_save(project)
        self._refresh_all(selected=step.id, rebuild_inspector=True)

    def _pick_point(self) -> tuple[int, int] | None:
        if self._busy():
            return None
        result = self._run_overlay("point")
        if not result:
            return None
        pt = result.get("point")
        if not pt:
            return None
        return int(pt[0]), int(pt[1])

    # ------------------------------------------------------------------ undo
    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.StandardKey.Undo):
            self._undo_action()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Redo):
            self._redo_action()
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------- running
    def _on_hotkey(self, action: str) -> None:
        if self._in_capture or QApplication.activeModalWidget() is not None \
                or QApplication.activePopupWidget() is not None:
            return
        state = self._state()
        if action == "toggle":
            if state == "idle":
                project = self._project()
                if project is not None:
                    self._start_project(project.id, from_hotkey=True)
            elif state == "run_countdown":
                self._cancel_countdown()
            elif state == "running":
                if self._session is not None:
                    self._session.pause()
                    self._refresh_chrome()
            elif state == "paused":
                if self._session is not None:
                    self._session.resume()
                    self._refresh_chrome()
        elif action == "stop":
            self._on_stop_requested()
        elif action.startswith("project:"):
            pid = action.split(":", 1)[1]
            if state in ("recording", "rec_countdown", "starting_rec", "starting_run"):
                return
            if pid == self._active_project_id:
                if state == "run_countdown":
                    self._cancel_countdown()
                    return
                if state == "running" and self._session is not None:
                    self._session.pause()
                    self._refresh_chrome()
                    return
                if state == "paused" and self._session is not None:
                    self._session.resume()
                    self._refresh_chrome()
                    return
            self._start_project(pid, from_hotkey=True)

    def _on_primary_clicked(self) -> None:
        state = self._state()
        if state == "idle":
            project = self._project()
            if project is not None:
                self._start_project(project.id)
        elif state == "run_countdown":
            self._cancel_countdown()
        elif state == "running":
            if self._session is not None:
                self._session.pause()
                self._refresh_chrome()
        elif state == "paused":
            if self._session is not None:
                self._session.resume()
                self._refresh_chrome()

    def _on_stop_requested(self) -> None:
        state = self._state()
        if state in ("run_countdown", "rec_countdown"):
            self._cancel_countdown()
        elif state == "recording":
            return  # F8 / tray ends recording; F10 is reserved for project runs
        elif state in ("running", "paused"):
            if self._session is not None:
                self._session.stop()
                self._refresh_chrome()
        elif state == "idle":
            return

    def _set_selected_for_start(self, project: Project) -> None:
        if self.ws.selected_id != project.id:
            self.ws.selected_id = project.id
            self.selected_step_id = ""
            self._sync_shadow(project)
            self._last_ckpt_key = None
            self._save_workspace()
        elif self._shadow is None:
            self._sync_shadow(project)

    def _start_project(self, project_id: str, from_hotkey: bool = False) -> None:
        if self._in_capture:
            return
        state = self._state()
        project = self.ws.find(project_id)
        if project is None:
            return
        if state in ("recording", "rec_countdown", "starting_rec"):
            self.toast.show_message("正在录制，先按 F8 结束录制")
            return
        if state == "starting_run" or state == "starting_rec" or state == "starting":
            return
        if state == "run_countdown":
            same = self._pending_project_id == project_id
            self._cancel_countdown(silent=True)
            if same and from_hotkey:
                return
            state = self._state()
        if state in ("running", "paused"):
            if self._session is not None:
                ok = self._stop_session_sync(allow_restore=False)
                if not ok:
                    self.toast.show_message("当前项目还没有停下来，请稍后再试")
                    return
            state = self._state()
        self._set_selected_for_start(project)
        issues = self._issues_for(project)
        if issues:
            first = first_step_issue(issues)
            selected = first.step_id if first else ""
            self._refresh_all(selected=selected, rebuild_inspector=True)
            if from_hotkey:
                self._restore_window()
            self.toast.show_message(
                f"还有 {len(issues)} 个问题需要处理" + (f"：{issues[0].message}" if len(issues) == 1 else "")
            )
            if selected:
                self.editor.select_step(selected, emit=False, scroll=True)
            return
        # Target validated and selected. Start (with countdown if configured).
        self.selected_step_id = self.selected_step_id if self.selected_step_id else ""
        if project.countdown > 0:
            self._start_countdown(project, "run", project.countdown)
        else:
            self._begin_session(project)

    def _start_countdown(self, project: Project, kind: str, seconds: float) -> None:
        self._countdown_active = True
        self._countdown_kind = kind
        self._countdown_deadline = time.monotonic() + max(0.0, seconds)
        if kind == "run":
            self._pending_project_id = project.id
            self._active_project_id = project.id
        else:
            self._recording_project_id = project.id
        self._countdown_timer.start()
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
        self._countdown_tick()

    def _countdown_tick(self) -> None:
        if not self._countdown_active:
            self._countdown_timer.stop()
            return
        remaining = self._countdown_deadline - time.monotonic()
        if remaining > 0:
            self._refresh_chrome()
            return
        self._countdown_timer.stop()
        kind = self._countdown_kind
        self._countdown_active = False
        self._countdown_kind = None
        if kind == "run":
            pid = self._pending_project_id
            self._pending_project_id = None
            project = self.ws.find(pid)
            if project is None:
                self._cleanup_aborted_state()
                return
            self._begin_session(project)
        else:
            self._begin_recording_actual()

    def _cancel_countdown(self, silent: bool = False) -> None:
        if not self._countdown_active:
            return
        kind = self._countdown_kind
        self._countdown_timer.stop()
        self._countdown_active = False
        self._countdown_kind = None
        self._pending_project_id = None
        self._active_project_id = None
        self._recording_project_id = None
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
        if not silent:
            self.toast.show_message("已取消录制" if kind == "record" else "已取消启动")

    def _cleanup_aborted_state(self) -> None:
        self._active_project_id = None
        self._recording_project_id = None
        self._starting = False
        self._starting_kind = None
        self._restore_window()
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    def _hide_window_for_run(self, project: Project) -> None:
        # Default is to minimize to the taskbar; only an explicit per-project
        # choice hides the window in the tray.
        if self._tray is not None and project.hide_to_tray:
            self.hide()
        else:
            self.showMinimized()
        QApplication.processEvents()
        time.sleep(0.12)

    def _begin_session(self, project: Project) -> None:
        self._starting = True
        self._starting_kind = "run"
        self._active_project_id = project.id
        self._update_tray()
        try:
            self._hide_window_for_run(project)
            session = AutomationSession(
                project, self.store.project_dir(project.id), self.ws.settings,
            )
        except Exception as exc:
            self._starting = False
            self._active_project_id = None
            self._restore_window()
            self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
            self.toast.show_message(f"无法启动运行：{exc}")
            return
        self.log_drawer.clear()
        self.log_drawer.set_status_hint(project.name)
        self._session = session
        session.start()
        self._starting = False
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    def _stop_session_sync(self, allow_restore: bool) -> bool:
        session = self._session
        if session is None:
            return True
        session.stop()
        joined = session.join(2.5)
        if not joined:
            return False
        self._drain_session_events(session, allow_restore=allow_restore)
        return True

    def _poll(self) -> None:
        session = self._session
        if session is not None:
            self._drain_session_events(session, allow_restore=True)
        recorder = self._recorder
        if recorder is not None and recorder.stop_requested and not self._finishing_recording:
            self._finish_recording()

    def _drain_session_events(self, session: AutomationSession, allow_restore: bool) -> None:
        finished: EngineEvent | None = None
        while True:
            try:
                event = session.events.get_nowait()
            except queue.Empty:
                break
            if event.kind == "log":
                self._handle_engine_log(event)
            elif event.kind == "finished":
                finished = event
        if finished is not None:
            self._on_session_finished(session, finished, allow_restore)

    def _handle_engine_log(self, event: EngineEvent) -> None:
        image = event.payload.get("image") if event.payload else None
        self.log_drawer.add(event.level, event.message, image=image)

    def _on_session_finished(self, session: AutomationSession, event: EngineEvent,
                             allow_restore: bool) -> None:
        if session is not self._session:
            return
        payload = event.payload or {}
        reason = payload.get("reason", "completed")
        error = payload.get("error")
        self._session = None
        self._active_project_id = None
        self._pending_project_id = None
        self._starting = False
        self._starting_kind = None
        project = self._project()
        self._sync_shadow(project)
        if allow_restore:
            self._restore_window()
        if reason == "error":
            self.toast.show_message("运行出错，详情见运行日志")
            if not self._log_open:
                self._set_log_open(True)
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
        if reason == "completed" and allow_restore:
            self.toast.show_message("项目运行完成")

    # ------------------------------------------------------------- recording
    def _start_recording(self) -> None:
        project = self._project()
        if project is None or self._busy() or self._in_capture:
            return
        self._start_countdown(project, "record", 3.0)

    def _begin_recording_actual(self) -> None:
        project = self._project()
        if project is None or self._busy():
            self._cleanup_aborted_state()
            return
        self._starting = True
        self._starting_kind = "rec"
        self._recording_project_id = project.id
        self._update_tray()
        try:
            self._hide_window_for_run(project)
            recorder = RecorderService()
            recorder.start(record_mouse_move=self.ws.settings.record_mouse_move)
        except Exception as exc:
            self._starting = False
            self._starting_kind = None
            self._recording_project_id = None
            self._restore_window()
            self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
            self.toast.show_message(f"无法开始录制：{exc}")
            return
        self._recorder = recorder
        self._record_undo_snapshot = project.clone().to_dict()
        self._finishing_recording = False
        self.log_drawer.clear()
        self.log_drawer.set_status_hint("录制中")
        self._starting = False
        self._starting_kind = None
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)

    def _request_stop_recording(self) -> None:
        if self._recorder is not None:
            self._recorder.request_stop()

    def _finish_recording(self) -> None:
        recorder = self._recorder
        if recorder is None or self._finishing_recording:
            return
        self._finishing_recording = True
        project = self.ws.find(self._recording_project_id or "") or self._project()
        try:
            events = recorder.finish()
            steps = convert_events(events, include_moves=self.ws.settings.record_mouse_move)
        except Exception as exc:
            self._recorder = None
            self._recording_project_id = None
            self._starting = False
            self._starting_kind = None
            self._finishing_recording = False
            self._restore_window()
            self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
            self.toast.show_message(f"处理录制结果失败：{exc}")
            self.log_drawer.add("error", f"处理录制结果失败：{exc}")
            return
        self._recorder = None
        self._recording_project_id = None
        self._starting = False
        self._starting_kind = None
        self._finishing_recording = False
        self._restore_window()
        if project is not None and steps:
            snapshot = self._record_undo_snapshot or project.clone().to_dict()
            self._push_undo_snapshot(project.id, snapshot)
            project.steps.extend(steps)
            self._sync_shadow(project)
            self._last_ckpt_key = None
            self._schedule_save(project)
            self._save_now()
            first_id = steps[0].id
            self.selected_step_id = first_id
            self._refresh_all(selected=first_id, rebuild_inspector=True)
            self.editor.select_step(first_id, emit=False, scroll=True)
            self.log_drawer.add("success", f"录制结束，生成了 {len(steps)} 个步骤，可继续编辑")
            self.toast.show_message(f"已录制 {len(steps)} 个步骤，可在右侧修改")
        else:
            self.selected_step_id = self.selected_step_id if self.selected_step_id else ""
            self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
            self.log_drawer.add("info", "录制结束，没有录到操作")
            self.toast.show_message("没有录到可用的操作")
        self._record_undo_snapshot = None

    # -------------------------------------------------------------- hotkeys
    def _refresh_hotkeys(self) -> None:
        settings = self.ws.settings
        used: set[tuple[str, ...]] = set()
        bindings: list[tuple[tuple[str, ...], callable]] = []

        def add(tokens: tuple[str, ...], action: str) -> bool:
            if not tokens or tokens == ("f8",) or tokens in used:
                return False
            if not keymap.hotkey_valid(keymap.keys_to_qt(list(tokens))):
                return False
            used.add(tokens)
            bindings.append((tokens, lambda a=action: self._bridge.fired.emit(a)))
            return True

        add(tuple(keymap.qt_to_keys(settings.global_start_hotkey)), "toggle")
        add(tuple(keymap.qt_to_keys(settings.global_stop_hotkey)), "stop")
        for project in self.ws.projects:
            if not project.start_hotkey:
                continue
            tokens = tuple(keymap.qt_to_keys(project.start_hotkey))
            if tokens in used or tokens == ("f8",):
                continue
            if not keymap.hotkey_valid(keymap.keys_to_qt(list(tokens))):
                continue
            used.add(tokens)
            pid = project.id
            bindings.append((tokens, lambda p=pid: self._bridge.fired.emit(f"project:{p}")))
        self._hotkeys.set_bindings(bindings)

    # -------------------------------------------------------------- settings
    def _open_data_dir(self) -> None:
        self.store.ensure_dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.root.resolve())))

    def _open_settings(self) -> None:
        if self._busy() or self._in_capture:
            return
        project_hotkeys: list[tuple[tuple[str, ...], str]] = []
        for project in self.ws.projects:
            if not project.start_hotkey:
                continue
            tokens = tuple(keymap.qt_to_keys(project.start_hotkey))
            if tokens:
                project_hotkeys.append((tokens, project.name))
        self._in_capture = True
        try:
            dialog = SettingsDialog(self.ws.settings, project_hotkeys, self._open_data_dir, self)
            if dialog.exec() != SettingsDialog.DialogCode.Accepted:
                return
            new_settings = dialog.settings()
        finally:
            self._in_capture = False
        self.ws.settings = new_settings
        self._save_workspace()
        self._refresh_hotkeys()
        self._refresh_all(selected=self.selected_step_id, rebuild_inspector=True)
        self.toast.show_message("设置已保存")
        if getattr(dialog, "check_updates_requested", False):
            QTimer.singleShot(0, self._open_update_dialog)

    # ---------------------------------------------------------------- update
    def _open_update_dialog(self) -> None:
        if self._busy() or self._in_capture:
            self.toast.show_message("请先停止运行、录制或倒计时，再检查更新")
            return
        def save_source(value: str) -> None:
            self.ws.settings.update_source = value
            self._save_workspace()

        source = self.ws.settings.update_source.strip() or default_update_source()
        self._in_capture = True
        try:
            dialog = UpdateDialog(source, save_source, self)
            if source.strip():
                QTimer.singleShot(0, dialog._on_check)
            result = dialog.exec()
        finally:
            self._in_capture = False
        if result == UpdateDialog.DialogCode.Accepted and dialog.installer_path:
            self._launch_update(dialog.installer_path)

    def _launch_update(self, installer_path: str) -> None:
        self._save_now()
        try:
            launch_installer(installer_path, wait_pid=os.getpid())
        except Exception as exc:
            QMessageBox.warning(self, "更新失败", f"无法启动安装程序：{exc}")
            return
        self.close()

    # ---------------------------------------------------------------- tray
    def _on_tray_pause(self) -> None:
        state = self._state()
        if self._session is None:
            return
        if state == "running":
            self._session.pause()
        elif state == "paused":
            self._session.resume()
        self._refresh_chrome()

    def _on_tray_activated_hijack(self) -> None:  # pragma: no cover
        pass

    # ----------------------------------------------------------------- close
    def closeEvent(self, event) -> None:
        state = self._state()
        if state != "idle":
            self._in_capture = True
            try:
                answer = QMessageBox.question(
                    self, "退出迷路的keyflow",
                    "当前有项目正在运行或录制。\n停止并退出吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
            finally:
                self._in_capture = False
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._poll_timer.stop()
        self._countdown_timer.stop()
        if self._countdown_active:
            self._countdown_timer.stop()
            self._countdown_active = False
            self._countdown_kind = None
        if self._recorder is not None:
            try:
                self._recorder.cancel()
            except Exception:
                pass
            self._recorder = None
        if self._session is not None:
            session = self._session
            session.stop()
            session.join(2.5)
            self._session = None
        self._save_timer.stop()
        try:
            for pid in list(self._dirty_projects):
                project = self.ws.find(pid)
                if project is not None:
                    self.store.save_project(project)
            self._dirty_projects.clear()
            self.store.save_workspace(self.ws)
        except Exception:
            pass
        try:
            self._hotkeys.stop()
        except Exception:
            pass
        if self._tray is not None:
            self._tray.hide()
        event.accept()
        QApplication.quit()
