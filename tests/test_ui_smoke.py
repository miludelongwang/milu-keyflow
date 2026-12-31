import hashlib
import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QWheelEvent
from PySide6.QtWidgets import QApplication, QPushButton, QSpinBox

import keyflow.ui.main_window as mw_module
from keyflow.engine.executor import ScreenFrame
from keyflow.engine.inputs import virtual_screen_bounds
from keyflow.engine.session import AutomationSession as RealSession
from keyflow.model import (
    Project, Step, WorkspaceSettings, bound, make_step, point, text_bound,
)
from keyflow.storage import WorkspaceStore
from keyflow.ui.editor import AddStepDialog
from keyflow.ui.main_window import MainWindow
from keyflow.ui.settings_dialog import SettingsDialog
from keyflow.ui.update_dialog import UpdateDialog
from keyflow.updater import default_update_source
from keyflow.ui.theme import apply_theme


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app)
    return app


class MiniInput:
    def __init__(self):
        self.clicks = 0
        self.moves = []
        self.released = 0

    def move_to(self, x, y):
        self.moves.append((x, y))

    def click(self, button, clicks=1):
        self.clicks += 1

    def drag(self, start, end, button, duration, stop_event=None):
        pass

    def scroll(self, amount):
        pass

    def mouse_down(self, button):
        pass

    def mouse_up(self, button):
        pass

    def key_press(self, key):
        pass

    def hotkey(self, keys):
        pass

    def type_text(self, text, stop_event=None):
        pass

    def key_down(self, key):
        pass

    def key_up(self, key):
        pass

    def release_all(self):
        self.released += 1


class MiniScreen:
    def __init__(self):
        self.closed = False

    def grab(self):
        return ScreenFrame(np.full((40, 40, 3), 120, dtype=np.uint8))

    def close(self):
        self.closed = True


class FakeDialog:
    choice = None

    def __init__(self, label, parent=None):
        self.label = label

    def exec(self):
        return 1 if self.choice else 0


def pump(app, predicate=None, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate is not None and predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return predicate() if predicate is not None else True


def make_window(qapp, store, monkeypatch):
    monkeypatch.setattr(mw_module.HotkeyService, "set_bindings", lambda self, bindings: None)
    win = MainWindow(store)
    win.show()
    qapp.processEvents()
    return win


def close_window(qapp, win):
    win._poll_timer.stop()
    win._countdown_timer.stop()
    if win._tray is not None:
        win._tray.hide()
    win.close()
    qapp.processEvents()


def test_workspace_empty_state_and_new_project(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    assert win._project() is None
    assert not win.topbar.primary_btn.isEnabled()
    assert win.inspector.step is None

    win._on_new_project()
    pump(qapp)
    project = win._project()
    assert project is not None and project.name == "未命名脚本"
    assert win.editor.name_edit.isEnabled()
    assert win.topbar.primary_btn.isEnabled()

    win._on_name_edited("每日签到")
    pump(qapp)
    assert win._project().name == "每日签到"
    assert win.sidebar.count_lbl.text() == "1 个项目"
    assert "每日签到" in win.windowTitle()

    # A second project gets a unique name and can be selected independently.
    win._on_new_project()
    pump(qapp)
    assert win._project().name == "未命名脚本"
    assert win.ws.projects[0].name == "每日签到"
    first_id = win.ws.projects[0].id
    win._select_project(first_id)
    pump(qapp)
    assert win._project().id == first_id
    close_window(qapp, win)


def test_add_edit_undo_redo_and_delete_step(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    context = {"after_id": None, "block_id": None, "scope_image_id": None, "label": "项目末尾"}

    monkeypatch.setattr(mw_module, "AddStepDialog", FakeDialog)
    FakeDialog.choice = "wait"
    win._on_add_step_requested(context)
    pump(qapp)
    assert [s.type for s in project.steps] == ["wait"]
    step = project.steps[0]
    assert win.selected_step_id == step.id
    assert win.inspector.step is step

    # Editing through the inspector callback registers undo history.
    step.params["seconds"] = 1.25
    win._on_step_changed(step)
    pump(qapp)
    assert win._undo.get(project.id)
    assert win.editor._top_cards[0].detail_label.text() == "1.25 秒"

    win._undo_action()
    pump(qapp)
    assert win._project().steps[0].params["seconds"] == 0.5
    win._redo_action()
    pump(qapp)
    assert win._project().steps[0].params["seconds"] == 1.25

    # Add a second step after the selected one, then move and duplicate.
    FakeDialog.choice = "key"
    win._on_add_step_requested({"after_id": step.id, "block_id": None, "scope_image_id": None, "label": "当前步骤之后"})
    pump(qapp)
    p = win._project()
    assert [s.type for s in p.steps] == ["wait", "key"]
    key_id = p.steps[1].id
    win._on_move_step(key_id, -1)
    pump(qapp)
    assert [s.type for s in win._project().steps] == ["key", "wait"]
    win._on_duplicate_step(key_id)
    pump(qapp)
    assert [s.type for s in win._project().steps] == ["key", "key", "wait"]
    win._on_delete_step(win._project().steps[0].id)
    pump(qapp)
    assert [s.type for s in win._project().steps] == ["key", "wait"]
    assert win.inspector.step is None  # deleted step clears selection

    win._on_toggle_step(win._project().steps[0].id, False)
    pump(qapp)
    assert win._project().steps[0].enabled is False
    close_window(qapp, win)


def test_add_image_step_from_mocked_capture(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    image = QImage(24, 16, QImage.Format.Format_RGB888)
    image.fill(Qt.GlobalColor.darkCyan)
    monkeypatch.setattr(mw_module, "AddStepDialog", FakeDialog)
    monkeypatch.setattr(mw_module, "capture_with_overlay",
                        lambda parent, mode, template_size=None: {"image": image, "region": [10, 10, 60, 60]})
    FakeDialog.choice = "image_click"
    win._on_add_step_requested({"after_id": None, "block_id": None, "scope_image_id": None, "label": "项目末尾"})
    pump(qapp)
    p = win._project()
    assert [s.type for s in p.steps] == ["image"]
    image_step = p.steps[0]
    assert image_step.params["region"] == [10, 10, 60, 60]
    assert len(image_step.params["templates"]) == 1
    rel = image_step.params["templates"][0]
    assert store.resolve_asset(p.id, rel).is_file()
    assert len(image_step.children) == 1
    child = image_step.children[0]
    assert child.type == "click" and child.params["target"] == bound(0, 0)
    assert win.selected_step_id == image_step.id
    assert win.inspector.step is image_step
    assert win._issues_for(p) == []

    # Undo removes the block but the saved asset remains for redo.
    win._undo_action()
    pump(qapp)
    assert win._project().steps == []
    win._redo_action()
    pump(qapp)
    assert [s.type for s in win._project().steps] == ["image"]
    close_window(qapp, win)


def test_add_child_inside_image_block_gets_bound_target(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    project.steps = [make_step("image", {"templates": ["assets/x.png"]})]
    win._sync_shadow(project)
    win._refresh_all(selected=project.steps[0].id)
    monkeypatch.setattr(mw_module, "AddStepDialog", FakeDialog)
    FakeDialog.choice = "click"
    context = win.editor.add_context()
    assert context["block_id"] == project.steps[0].id
    assert context["scope_image_id"] == project.steps[0].id
    win._on_add_step_requested(context)
    pump(qapp)
    child = win._project().steps[0].children[0]
    assert child.type == "click"
    assert child.params["target"] == bound(0, 0)
    close_window(qapp, win)


def test_region_numbers_are_locked_until_modify_clicked(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    p = win._project()
    image = make_step("image", {"templates": [], "region": None})
    ocr = make_step("ocr", {"text": "确认签到", "region": None})
    p.steps = [image, ocr]
    left, top, width, height = virtual_screen_bounds()

    def spin(name):
        return win.inspector.findChild(QSpinBox, name)

    def button(name):
        return win.inspector.findChild(QPushButton, name)

    def show(step):
        win.selected_step_id = step.id
        win._refresh_all(selected=step.id, rebuild_inspector=True)
        pump(qapp)

    def wheel_event():
        return QWheelEvent(
            QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False,
        )

    show(image)
    names = ("RegionX", "RegionY", "RegionW", "RegionH")
    assert [spin(n).value() for n in names] == [left, top, width, height]
    assert image.params["region"] is None
    # Locked by default: wheel/typing does not change the fields or the step.
    assert all(not spin(n).isEnabled() for n in names)
    before = spin("RegionX").value()
    QApplication.sendEvent(spin("RegionX"), wheel_event())
    pump(qapp)
    assert spin("RegionX").value() == before
    assert not button("RegionEditButton").isHidden()
    assert button("RegionApplyButton").isHidden() and button("RegionCancelButton").isHidden()

    # "修改" opens a draft; editing the draft does not change the step yet.
    button("RegionEditButton").click()
    pump(qapp)
    assert all(spin(n).isEnabled() for n in names)
    assert button("RegionEditButton").isHidden()
    assert not button("RegionApplyButton").isHidden() and not button("RegionCancelButton").isHidden()
    spin("RegionX").setValue(left + 10)
    pump(qapp)
    assert image.params["region"] is None
    button("RegionCancelButton").click()
    pump(qapp)
    assert image.params["region"] is None
    assert spin("RegionX").value() == left
    assert not spin("RegionX").isEnabled()
    assert not button("RegionEditButton").isHidden()
    assert button("RegionApplyButton").isHidden() and button("RegionCancelButton").isHidden()

    # Applying commits the draft, then locks the fields again.
    button("RegionEditButton").click()
    pump(qapp)
    spin("RegionX").setValue(left + 10)
    spin("RegionW").setValue(300)
    pump(qapp)
    assert image.params["region"] is None
    button("RegionApplyButton").click()
    pump(qapp)
    assert image.params["region"] == [left + 10, top, 300, height]
    assert not spin("RegionX").isEnabled()
    assert not button("RegionEditButton").isHidden()
    assert button("RegionApplyButton").isHidden() and button("RegionCancelButton").isHidden()

    # Existing custom ranges, including negative coordinates, load locked and
    # only change after "修改" ... "完成".
    ocr.params["region"] = [-100, -50, 640, 480]
    show(ocr)
    assert [spin(n).value() for n in names] == [-100, -50, 640, 480]
    assert all(not spin(n).isEnabled() for n in names)
    button("RegionEditButton").click()
    pump(qapp)
    spin("RegionY").setValue(-60)
    pump(qapp)
    assert ocr.params["region"] == [-100, -50, 640, 480]
    button("RegionApplyButton").click()
    pump(qapp)
    assert ocr.params["region"] == [-100, -60, 640, 480]

    # Applying without changing any value keeps full-screen mode as null.
    ocr.params["region"] = None
    show(ocr)
    button("RegionEditButton").click()
    pump(qapp)
    button("RegionApplyButton").click()
    pump(qapp)
    assert ocr.params["region"] is None
    assert [spin(n).value() for n in names] == [left, top, width, height]

    # Switching to another step discards an uncommitted draft.
    show(image)
    button("RegionEditButton").click()
    pump(qapp)
    spin("RegionX").setValue(left + 99)
    pump(qapp)
    show(ocr)
    assert image.params["region"] == [left + 10, top, 300, height]
    show(image)
    assert not spin("RegionX").isEnabled()
    assert spin("RegionX").value() == left + 10
    close_window(qapp, win)


def test_add_ocr_step_and_children_use_text_scope(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    monkeypatch.setattr(mw_module, "AddStepDialog", FakeDialog)
    FakeDialog.choice = "ocr_click"
    win._on_add_step_requested({"after_id": None, "block_id": None, "scope_kind": None,
                                "scope_block_id": None, "scope_image_id": None, "label": "项目末尾"})
    pump(qapp)
    p = win._project()
    assert [s.type for s in p.steps] == ["ocr"]
    block = p.steps[0]
    assert block.children and block.children[0].type == "click"
    assert block.children[0].params["target"] == text_bound(0, 0)
    assert win.selected_step_id == block.id
    assert win.inspector.step is block
    # Empty lookup text is blocked by validation until it is filled in.
    assert any("请输入要查找的文字" in i.message for i in win._issues_for(p))
    block.params["text"] = "确认签到"
    win._on_step_changed(block)
    pump(qapp)
    assert win._issues_for(win._project()) == []
    assert "确认签到" in win.editor._top_cards[0].detail_label.text()

    # Adding a click inside an OCR block defaults its target to "identified text".
    block = win._project().steps[0]
    context = win.editor.add_context()
    assert context["scope_kind"] == "text"
    assert context["scope_block_id"] == block.id
    FakeDialog.choice = "click"
    win._on_add_step_requested(context)
    pump(qapp)
    p = win._project()
    assert [c.type for c in p.steps[0].children] == ["click", "click"]
    assert p.steps[0].children[1].params["target"] == text_bound(0, 0)
    assert win._issues_for(p) == []
    win._undo_action()
    pump(qapp)
    assert len(win._project().steps[0].children) == 1
    close_window(qapp, win)


def test_all_step_inspectors_build(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    steps = [
        make_step("click"), make_step("move"), make_step("drag"),
        make_step("scroll"), make_step("mouse_down"), make_step("mouse_up"),
        make_step("key"), make_step("hotkey"), make_step("text"),
        make_step("key_down"), make_step("key_up"), make_step("wait"),
        make_step("random_wait"), make_step("repeat"), make_step("image"),
        make_step("ocr", {"text": "确认签到"}),
    ]
    for step in steps:
        win.inspector.show_step(project, step, None, [], False)
        qapp.processEvents()
        app = win.inspector._content_widget
        assert app is not None
    # Inside image scope the bound target editor appears without error.
    win.inspector.show_step(project, make_step("click", {"target": bound(1, 2)}), "image", [], False)
    qapp.processEvents()
    win.inspector.show_step(project, make_step("click", {"target": text_bound(1, 2)}), "text", [], False)
    qapp.processEvents()
    # Project settings and empty project inspector.
    win.inspector.show_project(project, [], False)
    qapp.processEvents()
    win.inspector.show_project(None, [], False)
    qapp.processEvents()
    close_window(qapp, win)


def test_add_step_and_settings_dialogs_construct(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    dialog = AddStepDialog("项目末尾", win)
    assert dialog.windowTitle() == "添加步骤"
    dialog.deleteLater()
    settings = SettingsDialog(WorkspaceSettings(), [(("f1",), "项目甲")],
                              lambda: None, win)
    assert settings.update_edit.text() == default_update_source()
    assert settings._validate_hotkeys("F9", "F10") is None
    assert settings._validate_hotkeys("F8", "F10") is not None
    assert settings._validate_hotkeys("F9", "F9") is not None
    assert settings._validate_hotkeys("F1", "F10") is not None
    settings.update_edit.setText("D:/share/keyflow/latest.json")
    settings._request_update_check()
    assert settings.result() == SettingsDialog.DialogCode.Accepted
    assert settings.check_updates_requested is True
    assert settings.settings().update_source == "D:/share/keyflow/latest.json"
    settings.deleteLater()
    close_window(qapp, win)


def test_update_dialog_checks_and_downloads_from_folder(qapp, tmp_path):
    installer = tmp_path / "mi-lu-keyflow-Setup.exe"
    payload = b"verified installer payload"
    installer.write_bytes(payload)
    manifest = {
        "version": "9.9.9",
        "url": installer.name,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "notes": "测试更新",
        "size": len(payload),
    }
    (tmp_path / "latest.json").write_text(json.dumps(manifest), encoding="utf-8")
    saved = []
    dialog = UpdateDialog(str(tmp_path), saved.append, download_dir=tmp_path / "download")
    assert not dialog.source_edit.isHidden()
    assert dialog.source_info.isHidden()
    dialog._on_check()
    assert pump(qapp, lambda: dialog._manifest is not None and dialog._worker is None, 3.0)
    assert "发现新版本 9.9.9" in dialog.status_label.text()
    assert not dialog.install_btn.isHidden() and dialog.install_btn.isEnabled()
    assert "测试更新" in dialog.notes_label.text()

    dialog.install_btn.click()
    assert pump(qapp, lambda: dialog.installer_path is not None and dialog._worker is None, 5.0)
    assert dialog.installer_path and os.path.isfile(dialog.installer_path)
    assert saved[-1] == str(tmp_path)
    dialog.deleteLater()
    qapp.processEvents()

    empty = UpdateDialog("", saved.append)
    empty._on_check()
    assert "请先填写更新源" in empty.status_label.text()
    empty.deleteLater()
    qapp.processEvents()

    builtin = UpdateDialog(default_update_source(), saved.append)
    assert builtin.source_edit.isHidden()
    assert not builtin.source_info.isHidden()
    assert builtin.source == default_update_source()
    builtin.deleteLater()
    qapp.processEvents()


def test_start_pause_resume_stop_with_fake_session(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    project.countdown = 0.0
    project.hide_to_tray = False
    project.steps = [
        make_step("click", {"target": point(10, 10)}),
        make_step("wait", {"seconds": 0.02}),
    ]
    monkeypatch.setattr(mw_module, "AddStepDialog", FakeDialog)
    created = []

    def factory(proj, project_dir, settings):
        inp = MiniInput()
        scr = MiniScreen()
        session = RealSession(proj, project_dir, settings, inp, scr)
        session.test_input = inp
        session.test_screen = scr
        created.append(session)
        return session

    monkeypatch.setattr(mw_module, "AutomationSession", factory)
    win.selected_step_id = ""
    win._refresh_all()
    win._start_project(project.id)
    assert pump(qapp, lambda: win._state() == "running", 2.0)
    assert created and created[0].test_input is not None
    assert win._busy() is True
    assert not win.editor.record_btn.isEnabled()

    assert pump(qapp, lambda: created[0].test_input.clicks >= 2, 2.0)
    win._on_hotkey("toggle")
    assert win._state() == "paused"
    pump(qapp, lambda: False, 0.15)
    frozen = created[0].test_input.clicks
    pump(qapp, lambda: False, 0.12)
    assert created[0].test_input.clicks == frozen

    win._on_hotkey("toggle")
    assert win._state() == "running"
    assert pump(qapp, lambda: created[0].test_input.clicks > frozen, 2.0)
    win._on_hotkey("stop")
    assert pump(qapp, lambda: win._state() == "idle", 2.0)
    assert created[0].test_input.released >= 1
    assert created[0].test_screen.closed is True
    assert win.editor.record_btn.isEnabled()
    assert win._session is None
    close_window(qapp, win)


def test_countdown_and_validation_failure(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    project.countdown = 0.35
    project.steps = [make_step("wait", {"seconds": 0.01})]
    win._sync_shadow(project)
    win._refresh_all()

    win._start_project(project.id)
    assert win._state() == "run_countdown"
    assert win._countdown_active
    assert pump(qapp, lambda: win._state() == "running", 2.0)
    win._on_hotkey("stop")
    assert pump(qapp, lambda: win._state() == "idle", 2.0)

    # Cancel countdown with F10 / stop.
    win._start_project(project.id)
    assert win._state() == "run_countdown"
    win._on_hotkey("stop")
    assert win._state() == "idle"
    assert project is not None

    # Invalid step: start is blocked and the offending step is selected.
    bad = make_step("text", {"text": ""})
    project.steps = [make_step("wait", {"seconds": 0.1}), bad]
    win._sync_shadow(project)
    win._refresh_all()
    win._start_project(project.id)
    pump(qapp)
    assert win._state() == "idle"
    assert win.selected_step_id == bad.id
    assert win.inspector.step is bad
    close_window(qapp, win)


def test_recording_appends_editable_steps_and_supports_undo(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    project.steps = [make_step("wait", {"seconds": 0.4})]
    win._sync_shadow(project)
    win._refresh_all()

    class FakeRecorder:
        instances = []

        def __init__(self):
            self.stop_requested = False
            self.started = False
            self.record_mouse_move = None
            self.finished = False
            FakeRecorder.instances.append(self)

        def start(self, record_mouse_move=False):
            self.started = True
            self.record_mouse_move = record_mouse_move

        def request_stop(self):
            self.stop_requested = True

        def finish(self):
            self.finished = True
            return [
                {"kind": "down", "t": 1.00, "x": 120, "y": 240, "button": "left"},
                {"kind": "up", "t": 1.06, "x": 120, "y": 240, "button": "left"},
                {"kind": "key_down", "t": 1.50, "key": "a"},
                {"kind": "key_up", "t": 1.56, "key": "a"},
            ]

        def cancel(self):
            pass

    monkeypatch.setattr(mw_module, "RecorderService", FakeRecorder)
    win._start_countdown(project, "record", 0.35)
    assert win._state() == "rec_countdown"
    assert pump(qapp, lambda: win._state() == "recording", 3.0)
    assert FakeRecorder.instances and FakeRecorder.instances[0].started
    assert FakeRecorder.instances[0].record_mouse_move is False
    assert not win.editor.record_btn.isEnabled()

    win._request_stop_recording()
    assert pump(qapp, lambda: win._state() == "idle", 3.0)
    p = win._project()
    assert [s.type for s in p.steps] == ["wait", "click", "wait", "key"]
    assert p.steps[1].params["target"] == {"kind": "point", "x": 120, "y": 240}
    assert win.selected_step_id == p.steps[1].id
    assert win.inspector.step is p.steps[1]
    assert win.editor.record_btn.isEnabled()

    win._undo_action()
    pump(qapp)
    assert [s.type for s in win._project().steps] == ["wait"]
    close_window(qapp, win)


def test_overlay_coordinate_mapping_across_scaled_screens(qapp):
    from keyflow.ui.overlay import _OverlayState, _OverlayWindow

    class FakeScreen:
        def __init__(self, rect):
            self._rect = rect

        def geometry(self):
            return self._rect

    image = QImage(1600, 1200, QImage.Format.Format_RGB888)
    image.fill(Qt.GlobalColor.black)
    win = _OverlayWindow(FakeScreen(QRect(0, 0, 800, 600)), (100, 50, 1600, 1200), image, _OverlayState("image"))
    assert win._scale() == (2.0, 2.0)
    assert win.physical_at(QPointF(10, 20)) == (120, 90)
    assert win.physical_local_rect(QRectF(10, 20, 100, 50)) == (20, 40, 200, 100)
    win.deleteLater()

    # Secondary display at 150% scaling with a negative virtual-desktop origin.
    image2 = QImage(1920, 1080, QImage.Format.Format_RGB888)
    image2.fill(Qt.GlobalColor.black)
    win2 = _OverlayWindow(FakeScreen(QRect(0, 0, 1280, 720)), (-1920, 0, 1920, 1080), image2, _OverlayState("image"))
    assert win2._scale() == (1.5, 1.5)
    assert win2.physical_at(QPointF(100, 100)) == (-1770, 150)
    assert win2.physical_local_rect(QRectF(100, 100, 200, 100)) == (150, 150, 300, 150)
    win2.deleteLater()

    # The 15x10 pixel inspector samples raw pixels around the pointer, padding
    # out-of-screen cells instead of crashing.
    from keyflow.ui.overlay import _CursorLayer
    assert (_CursorLayer.SAMPLE_W, _CursorLayer.SAMPLE_H) == (15, 10)
    assert (_CursorLayer.CELL, _CursorLayer.PANEL_W, _CursorLayer.PANEL_H) == (10, 164, 136)
    img = QImage(100, 80, QImage.Format.Format_RGB888)
    img.fill(Qt.GlobalColor.black)
    img.setPixelColor(50, 40, QColor("#ff0000"))
    win3 = _OverlayWindow(FakeScreen(QRect(0, 0, 100, 80)), (0, 0, 100, 80), img, _OverlayState("region"))
    patch = win3.sample_patch(QPointF(50, 40), 15, 10)
    assert len(patch) == 10 and all(len(row) == 15 for row in patch)
    # The cursor pixel stays at column 7 / row 5, the intersection of the blue row/column.
    assert (_CursorLayer.SEL_COL, _CursorLayer.SEL_ROW) == (7, 5)
    assert patch[5][7].name() == "#ff0000"
    edge = win3.sample_patch(QPointF(0, 0), 15, 10)
    assert edge[5][7] is not None and edge[5][6] is None and edge[4][7] is None
    win3.deleteLater()


def test_magnifier_row_and_column_highlight(qapp):
    from keyflow.ui.overlay import _CursorLayer, _OverlayState, _OverlayWindow

    class FakeScreen:
        def __init__(self, rect):
            self._rect = rect

        def geometry(self):
            return self._rect

    base = QColor("#808080")
    image = QImage(700, 500, QImage.Format.Format_RGB888)
    image.fill(base)
    win = _OverlayWindow(FakeScreen(QRect(0, 0, 700, 500)), (0, 0, 700, 500), image, _OverlayState("region"))
    layer = win._layer
    win.show()
    qapp.processEvents()
    pos = QPointF(350, 250)
    layer.set_position(pos, "350, 250")
    rendered = layer.grab().toImage()
    panel = layer._panel_rect(pos)
    inner = panel.adjusted(layer.PAD, layer.PAD, -layer.PAD, -layer.PAD)
    grid = QRect(
        inner.x(), inner.y() + layer.HEADER_H + layer.GAP,
        layer.SAMPLE_W * layer.CELL, layer.SAMPLE_H * layer.CELL,
    )

    def center(col, row):
        return (
            grid.x() + col * layer.CELL + layer.CELL // 2,
            grid.y() + row * layer.CELL + layer.CELL // 2,
        )

    # The selected pixel keeps its raw colour; its row/column neighbours are blue.
    selected = rendered.pixelColor(*center(layer.SEL_COL, layer.SEL_ROW))
    assert selected.name() == base.name()
    row_cell = rendered.pixelColor(*center(0, layer.SEL_ROW))
    col_cell = rendered.pixelColor(*center(layer.SEL_COL, 0))
    assert row_cell.name() != base.name() and row_cell.blue() > row_cell.red()
    assert col_cell.name() != base.name() and col_cell.blue() > col_cell.red()
    # A cell outside the selected row and column is untouched.
    other = rendered.pixelColor(*center(0, 0))
    assert other.name() == base.name()
    win.close()
    win.deleteLater()


def test_brand_name_and_app_icon(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QLabel

    from keyflow.model import APP_NAME, APP_VERSION
    from keyflow.ui import icons

    assert APP_NAME == "迷路的keyflow"
    assert APP_VERSION == "1.1.4"
    for status in ("idle", "running", "paused", "recording"):
        pm = icons.app_pixmap(status, 32)
        assert not pm.isNull()
    image = icons.render_app_icon(64)
    assert image.width() == 64 and not image.isNull()
    assert not icons.app_icon("idle").isNull()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ico = os.path.join(root, "keyflow", "assets", "app.ico")
    png = os.path.join(root, "keyflow", "assets", "app_icon.png")
    assert os.path.getsize(ico) > 1000
    assert QImage(png).width() == 256
    assert not QIcon(ico).isNull()
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    assert "迷路的keyflow" in win.windowTitle()
    assert any(label.text() == "迷路的keyflow" for label in win.topbar.findChildren(QLabel))
    close_window(qapp, win)


def test_project_changes_register_undo_and_hotkey_validation(qapp, tmp_path, monkeypatch):
    store = WorkspaceStore(tmp_path / "data")
    win = make_window(qapp, store, monkeypatch)
    win._on_new_project()
    project = win._project()
    project.steps = [make_step("wait", {"seconds": 0.1})]
    win._sync_shadow(project)
    win._refresh_all()
    project.loop_mode = "count"
    project.loop_count = 4
    win._on_project_changed()
    pump(qapp)
    assert win._project().loop_mode == "count"
    win._undo_action()
    pump(qapp)
    assert win._project().loop_mode == "forever"

    p = win._project()
    p.start_hotkey = "F9"
    win._sync_shadow(p)
    issues = win._issues_for(p)
    assert any("与全局热键冲突" in i.message for i in issues)
    assert win._state() == "idle"
    close_window(qapp, win)
