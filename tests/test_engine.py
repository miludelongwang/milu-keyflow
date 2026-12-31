import queue
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from keyflow.engine.executor import ScreenFrame, ScreenSource
from keyflow.engine.inputs import Cancelled
from keyflow.engine.session import AutomationSession
from keyflow.engine import ocr as ocr_mod
from keyflow.model import (
    Project, WorkspaceSettings, bound, make_step, point, text_bound,
)


class FakeInput:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.held = set()
        self.released = 0
        self.fail_click = False
        self.block_drag = threading.Event()

    def _add(self, name, *args):
        entry = (name, args[0] if len(args) == 1 else args)
        with self.lock:
            self.calls.append(entry)

    def count(self, name):
        with self.lock:
            return sum(1 for c in self.calls if c[0] == name)

    def move_to(self, x, y):
        self._add("move", (x, y))

    def click(self, button, clicks=1):
        if self.fail_click:
            raise OSError("simulated input failure")
        self._add("click", (button, clicks))

    def drag(self, start, end, button, duration, stop_event=None):
        self._add("drag", (tuple(start), tuple(end), button, round(duration, 3)))
        waited = 0.0
        while waited < min(duration, 0.2):
            if stop_event is not None and stop_event.is_set():
                raise Cancelled()
            time.sleep(0.005)
            waited += 0.005
        self._add("drag_end", (button,))

    def scroll(self, amount):
        self._add("scroll", (amount,))

    def mouse_down(self, button):
        with self.lock:
            self.held.add(("mouse", button))
        self._add("mouse_down", (button,))

    def mouse_up(self, button):
        with self.lock:
            self.held.discard(("mouse", button))
        self._add("mouse_up", (button,))

    def key_press(self, key):
        self._add("key", (key,))

    def hotkey(self, keys):
        self._add("hotkey", (tuple(keys),))

    def type_text(self, text, stop_event=None):
        self._add("text", (text,))

    def key_down(self, key):
        with self.lock:
            self.held.add(("key", key))
        self._add("key_down", (key,))

    def key_up(self, key):
        with self.lock:
            self.held.discard(("key", key))
        self._add("key_up", (key,))

    def release_all(self):
        with self.lock:
            self.released += 1
            self.held.clear()
        self._add("release_all")


class FakeScreen(ScreenSource):
    def __init__(self, frame=None):
        self.frame = frame
        if frame is None:
            self.frame = np.full((80, 100, 3), 128, dtype=np.uint8)
        self.origin = (0, 0)
        self.grabs = 0
        self.closed = False

    def grab(self):
        self.grabs += 1
        return ScreenFrame(self.frame.copy(), self.origin)

    def close(self):
        self.closed = True


def _drain_until_finished(session, timeout=3.0):
    events = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            event = session.events.get(timeout=0.02)
        except queue.Empty:
            if not session.is_alive():
                while True:
                    try:
                        events.append(session.events.get_nowait())
                    except queue.Empty:
                        break
                if any(e.kind == "finished" for e in events):
                    return events
            continue
        events.append(event)
        if event.kind == "finished":
            return events
    raise AssertionError("session did not finish in time")


def _wait_for(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("condition was not reached")


def _settings():
    return WorkspaceSettings(scan_interval=0.01)


def _run(project, tmp_path, input_backend=None, screen=None, timeout=3.0):
    inp = input_backend or FakeInput()
    scr = screen or FakeScreen()
    session = AutomationSession(project, tmp_path, _settings(), inp, scr)
    session.start()
    events = _drain_until_finished(session, timeout)
    session.join(1.0)
    return session, inp, scr, events


def _template_pattern(seed=7):
    rng = np.random.default_rng(seed)
    return rng.integers(20, 235, size=(8, 12, 3), dtype=np.uint8)


def _background(seed=42, w=120, h=100):
    rng = np.random.default_rng(seed)
    return rng.integers(20, 235, size=(h, w, 3), dtype=np.uint8)


def _place_template(frame, template, x, y):
    h, w = template.shape[:2]
    frame[y:y + h, x:x + w] = template
    return frame


def _write_png(path, image):
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(buf.tobytes())


def _image_step(template_rel, children=None, **params):
    base = {"templates": [template_rel], "region": None, "threshold": 0.95,
            "timeout": 0.0, "on_miss": "continue", "multi": False}
    base.update(params)
    return make_step("image", base, children=children or [])


# ------------------------------------------------------------------ loops
def test_count_loop_runs_exact_times(tmp_path):
    p = Project(loop_mode="count", loop_count=3, loop_interval=0.0)
    p.steps = [make_step("click", {"target": point(100, 200), "button": "right", "clicks": 2})]
    session, inp, screen, events = _run(p, tmp_path)
    assert session.finish_reason == "completed"
    assert inp.calls == [
        ("move", (100, 200)), ("click", ("right", 2)),
        ("move", (100, 200)), ("click", ("right", 2)),
        ("move", (100, 200)), ("click", ("right", 2)),
        ("release_all", ()),
    ]
    assert inp.released == 1
    assert screen.closed is True
    assert any(e.kind == "finished" and e.payload["reason"] == "completed" for e in events)


def test_repeat_block_and_random_wait(tmp_path):
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [
        make_step("repeat", {"count": 3, "interval": 0.0}, children=[
            make_step("key", {"key": "a"}),
            make_step("random_wait", {"min": 0.0, "max": 0.001}),
        ]),
    ]
    session, inp, _, _ = _run(p, tmp_path)
    assert session.finish_reason == "completed"
    assert inp.count("key") == 3


def test_all_step_types_dispatch(tmp_path):
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [
        make_step("move", {"target": point(5, 6)}),
        make_step("scroll", {"amount": -2, "target": point(7, 8)}),
        make_step("key", {"key": "enter"}),
        make_step("hotkey", {"keys": ["ctrl", "shift", "s"]}),
        make_step("text", {"text": "你好\n"}),
        make_step("drag", {"start": point(1, 2), "end": point(3, 4), "duration": 0.01, "button": "left"}),
        make_step("mouse_down", {"button": "left", "target": point(9, 10)}),
        make_step("mouse_up", {"button": "left"}),
        make_step("key_down", {"key": "w"}),
        make_step("key_up", {"key": "w"}),
        make_step("wait", {"seconds": 0.0}),
        make_step("random_wait", {"min": 0.0, "max": 0.0}),
    ]
    session, inp, _, _ = _run(p, tmp_path, timeout=3.0)
    assert session.finish_reason == "completed"
    names = [c[0] for c in inp.calls]
    for expected in ("move", "scroll", "key", "hotkey", "text", "drag", "drag_end",
                     "mouse_down", "mouse_up", "key_down", "key_up", "release_all"):
        assert expected in names
    assert ("hotkey", (("ctrl", "shift", "s"),)) in inp.calls
    assert ("key", ("enter",)) in inp.calls
    assert ("text", ("你好\n",)) in inp.calls


def test_forever_stops_and_releases_inputs(tmp_path):
    p = Project(loop_mode="forever", loop_interval=0.0)
    p.steps = [make_step("key_down", {"key": "w"}), make_step("wait", {"seconds": 5})]
    inp = FakeInput()
    session = AutomationSession(p, tmp_path, _settings(), inp, FakeScreen())
    session.start()
    _wait_for(lambda: inp.count("key_down") == 1)
    session.stop()
    assert session.join(1.0)
    assert session.finish_reason == "stopped"
    assert inp.released == 1
    assert ("key", "w") not in inp.held


def test_stop_interrupts_long_wait_quickly(tmp_path):
    p = Project(loop_mode="forever", loop_interval=0.0)
    p.steps = [make_step("wait", {"seconds": 30}), make_step("click", {"target": point(1, 1)})]
    inp = FakeInput()
    session = AutomationSession(p, tmp_path, _settings(), inp, FakeScreen())
    session.start()
    time.sleep(0.05)
    started = time.monotonic()
    session.stop()
    assert session.join(1.0)
    elapsed = time.monotonic() - started
    assert elapsed < 0.5
    assert session.finish_reason == "stopped"
    assert inp.count("click") == 0
    assert inp.released == 1


def test_pause_and_resume(tmp_path):
    p = Project(loop_mode="forever", loop_interval=0.0)
    p.steps = [make_step("click", {"target": point(10, 10)}), make_step("wait", {"seconds": 0.02})]
    inp = FakeInput()
    session = AutomationSession(p, tmp_path, _settings(), inp, FakeScreen())
    session.start()
    _wait_for(lambda: inp.count("click") >= 2)
    session.pause()
    time.sleep(0.06)
    frozen = inp.count("click")
    time.sleep(0.12)
    assert inp.count("click") == frozen
    assert session.paused() is True
    session.resume()
    _wait_for(lambda: inp.count("click") > frozen)
    session.stop()
    assert session.join(1.0)
    assert session.finish_reason == "stopped"


def test_error_releases_inputs_and_reports(tmp_path):
    p = Project(loop_mode="forever", loop_interval=0.0)
    p.steps = [make_step("click", {"target": point(10, 10)})]
    inp = FakeInput()
    inp.fail_click = True
    session, inp, _, events = _run(p, tmp_path, inp, timeout=2.0)
    assert session.finish_reason == "error"
    assert "simulated input failure" in (session.error or "")
    assert inp.released == 1
    assert any(e.kind == "log" and e.level == "error" for e in events)


# ------------------------------------------------------------------ images
def test_image_hit_clicks_bound_target_with_offset(tmp_path):
    template = _template_pattern()
    frame = _background()
    _place_template(frame, template, 30, 20)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/t.png", children=[
        make_step("click", {"target": bound(2, 3), "button": "left", "clicks": 1}),
    ])]
    inp = FakeInput()
    session, inp, _, _ = _run(p, tmp_path, inp, FakeScreen(frame))
    assert session.finish_reason == "completed"
    moves = [c[1] for c in inp.calls if c[0] == "move"]
    assert (38, 27) in moves  # center 36,24 + offset 2,3


def test_image_hit_respects_region_and_origin(tmp_path):
    template = _template_pattern()
    frame = _background()
    _place_template(frame, template, 80, 50)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/t.png", region=[70, 40, 50, 50], children=[
        make_step("click", {"target": bound(0, 0)}),
    ])]
    inp = FakeInput()
    scr = FakeScreen(frame)
    scr.origin = (0, 0)
    session, inp, _, _ = _run(p, tmp_path, inp, scr)
    assert session.finish_reason == "completed"
    assert (86, 54) in [c[1] for c in inp.calls if c[0] == "move"]


def test_image_miss_with_timeout_continues_to_next_step(tmp_path):
    template = _template_pattern(seed=7)
    frame = _background(seed=99)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [
        _image_step("assets/t.png", timeout=0.06, on_miss="continue"),
        make_step("click", {"target": point(11, 22)}),
    ]
    inp = FakeInput()
    scr = FakeScreen(frame)
    started = time.monotonic()
    session, inp, _, events = _run(p, tmp_path, inp, scr)
    elapsed = time.monotonic() - started
    assert session.finish_reason == "completed"
    assert elapsed >= 0.05
    assert scr.grabs >= 2
    assert ("move", (11, 22)) in inp.calls
    image_logs = [e for e in events if e.kind == "log" and "image" in e.payload]
    assert image_logs and image_logs[-1].payload["image"]
    assert image_logs[-1].payload["image"][:2] == b"\xff\xd8"


def test_image_miss_stop_ends_project_and_skips_following_steps(tmp_path):
    template = _template_pattern(seed=7)
    frame = _background(seed=99)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="forever", loop_interval=0.0)
    p.steps = [
        _image_step("assets/t.png", timeout=0.0, on_miss="stop"),
        make_step("click", {"target": point(33, 44)}),
    ]
    inp = FakeInput()
    session, inp, _, events = _run(p, tmp_path, inp, FakeScreen(frame))
    assert session.finish_reason == "completed"
    assert inp.count("click") == 0
    assert any(e.kind == "log" and e.level == "error" and "image" in e.payload for e in events)
    assert session.iterations == 0


def test_image_multi_runs_children_per_hit_in_reading_order(tmp_path):
    template = _template_pattern(seed=3)
    frame = _background(seed=5)
    _place_template(frame, template, 70, 10)   # center (76, 14)
    _place_template(frame, template, 10, 70)   # center (16, 74)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/t.png", multi=True, children=[
        make_step("click", {"target": bound(0, 0)}),
    ])]
    inp = FakeInput()
    session, inp, _, _ = _run(p, tmp_path, inp, FakeScreen(frame))
    assert session.finish_reason == "completed"
    moves = [c[1] for c in inp.calls if c[0] == "move"]
    assert moves == [(76, 14), (16, 74)]


def test_image_multi_false_picks_single_best_hit(tmp_path):
    template = _template_pattern(seed=3)
    frame = _background(seed=5)
    _place_template(frame, template, 70, 10)
    _place_template(frame, template, 10, 70)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/t.png", multi=False, children=[
        make_step("click", {"target": bound(0, 0)}),
    ])]
    inp = FakeInput()
    session, inp, _, _ = _run(p, tmp_path, inp, FakeScreen(frame))
    assert session.finish_reason == "completed"
    moves = [c[1] for c in inp.calls if c[0] == "move"]
    assert len(moves) == 1 and moves[0] in ((76, 14), (16, 74))


def test_missing_template_is_reported_as_step_error(tmp_path):
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/missing.png")]
    inp = FakeInput()
    session, _, _, _ = _run(p, tmp_path, inp)
    assert session.finish_reason == "error"
    assert "图片文件不存在" in (session.error or "")
    assert inp.released == 1


# -------------------------------------------------------------------- OCR
class FakeOcr:
    def __init__(self, lines, text=None, error=None):
        self.lines = lines
        self.text = text if text is not None else " ".join(l.text for l in lines)
        self.error = error
        self.calls = 0
        self.regions = []

    def recognize(self, frame, region=None, origin=(0, 0)):
        self.calls += 1
        self.regions.append((region, origin))
        if self.error is not None:
            raise self.error
        return ocr_mod.OcrResult(lines=list(self.lines), text=self.text, scale=1.0)


def _ocr_line(text, x, y, w, h):
    return ocr_mod.OcrLine(text, [ocr_mod.OcrWord(text, x, y, w, h)])


def _ocr_project(children, loop_mode="count", **params):
    base = {"text": "确认签到", "match": "contains", "ignore_case": True,
            "region": None, "timeout": 0.0, "on_miss": "continue", "multi": False}
    base.update(params)
    p = Project(loop_mode=loop_mode, loop_count=1, loop_interval=0.0)
    p.steps = [make_step("ocr", base, children=children)]
    return p


def test_ocr_hit_clicks_text_center_with_offset(tmp_path, monkeypatch):
    fake = FakeOcr([ocr_mod.OcrLine("确认签到", [
        ocr_mod.OcrWord("确认", 10, 10, 20, 10),
        ocr_mod.OcrWord("签到", 30, 10, 20, 10),
    ])])
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = _ocr_project([make_step("click", {"target": text_bound(2, 3), "button": "left", "clicks": 1})])
    inp = FakeInput()
    session, inp, _, events = _run(p, tmp_path, inp, FakeScreen())
    assert session.finish_reason == "completed"
    # union 10..50 x 10..20 -> center (30, 15), offset -> (32, 18)
    assert ("move", (32, 18)) in inp.calls
    assert fake.calls == 1
    assert any(e.kind == "log" and "识别到文字" in e.message for e in events)


def test_ocr_multi_runs_children_for_every_match(tmp_path, monkeypatch):
    fake = FakeOcr([
        _ocr_line("确认签到", 10, 100, 40, 10),
        _ocr_line("确认签到", 10, 10, 40, 10),
    ])
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = _ocr_project([make_step("click", {"target": text_bound(0, 0)})], multi=True)
    inp = FakeInput()
    session, inp, _, _ = _run(p, tmp_path, inp, FakeScreen())
    assert session.finish_reason == "completed"
    moves = [c[1] for c in inp.calls if c[0] == "move"]
    # reading order (top first) and one action per occurrence
    assert moves == [(30, 15), (30, 105)]


def test_ocr_timeout_continues_and_keeps_diagnostic_frame(tmp_path, monkeypatch):
    fake = FakeOcr([_ocr_line("别的内容", 20, 20, 60, 20)], text="别的内容")
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [
        make_step("ocr", {"text": "确认签到", "timeout": 0.05, "on_miss": "continue"}),
        make_step("click", {"target": point(11, 22)}),
    ]
    inp = FakeInput()
    scr = FakeScreen()
    session, inp, _, events = _run(p, tmp_path, inp, scr)
    assert session.finish_reason == "completed"
    assert fake.calls >= 2
    assert scr.grabs >= 2
    assert ("move", (11, 22)) in inp.calls
    misses = [e for e in events if e.kind == "log" and "未找到文字" in e.message]
    assert misses and "别的内容" in misses[-1].message
    assert misses[-1].payload["image"][:2] == b"\xff\xd8"


def test_ocr_miss_stop_ends_project_and_reports(tmp_path, monkeypatch):
    fake = FakeOcr([], text="")
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = _ocr_project([make_step("click", {"target": text_bound(0, 0)})],
                     loop_mode="forever", on_miss="stop")
    p.steps.append(make_step("click", {"target": point(99, 99)}))
    inp = FakeInput()
    session, inp, _, events = _run(p, tmp_path, inp, FakeScreen())
    assert session.finish_reason == "completed"
    assert inp.count("click") == 0
    errors = [e for e in events if e.kind == "log" and "找到文字" in e.message]
    assert errors and errors[-1].level == "error" and "未识别到任何文字" in errors[-1].message
    assert errors[-1].payload["image"]


def test_ocr_unavailable_is_reported_as_error(tmp_path, monkeypatch):
    fake = FakeOcr([], error=ocr_mod.OcrUnavailable("未安装语言包"))
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = _ocr_project([])
    session, inp, _, _ = _run(p, tmp_path)
    assert session.finish_reason == "error"
    assert "文字识别不可用" in (session.error or "")
    assert inp.released == 1


def test_ocr_without_target_text_is_error(tmp_path, monkeypatch):
    fake = FakeOcr([])
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = _ocr_project([], text="   ")
    session, _, _, _ = _run(p, tmp_path)
    assert session.finish_reason == "error"
    assert "没有填写要查找的文字" in (session.error or "")
    assert fake.calls == 0


def test_text_bound_outside_text_block_is_step_error(tmp_path):
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [make_step("click", {"target": text_bound(0, 0)})]
    session, inp, _, _ = _run(p, tmp_path)
    assert session.finish_reason == "error"
    assert "识别到的文字" in (session.error or "")
    assert inp.count("click") == 0


def test_ocr_passes_region_and_origin_and_works_inside_image_block(tmp_path, monkeypatch):
    fake = FakeOcr([_ocr_line("确认签到", 500, 200, 60, 20)])
    monkeypatch.setattr(ocr_mod, "WindowsOcr", lambda: fake)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/t.png", children=[
        make_step("ocr", {"text": "确认签到", "region": [100, 200, 400, 100], "timeout": 0.0},
                  children=[make_step("click", {"target": text_bound(0, 0)})]),
    ])]
    template = _template_pattern()
    frame = _background()
    _place_template(frame, template, 30, 20)
    _write_png(tmp_path / "assets" / "t.png", template)
    inp = FakeInput()
    session, inp, _, _ = _run(p, tmp_path, inp, FakeScreen(frame))
    assert session.finish_reason == "completed"
    assert fake.regions and fake.regions[0][0] == [100, 200, 400, 100]
    assert ("move", (530, 210)) in inp.calls
    assert inp.released == 1


def test_image_origin_offset_is_applied_to_region_and_click(tmp_path):
    template = _template_pattern()
    frame = _background()
    _place_template(frame, template, 30, 20)
    _write_png(tmp_path / "assets" / "t.png", template)
    p = Project(loop_mode="count", loop_count=1, loop_interval=0.0)
    p.steps = [_image_step("assets/t.png", region=[100, 100, 60, 60], children=[
        make_step("click", {"target": bound(0, 0)}),
    ])]
    inp = FakeInput()
    scr = FakeScreen(frame)
    scr.origin = (100, 100)   # a secondary-origin frame; find must convert back
    session, inp, _, _ = _run(p, tmp_path, inp, scr)
    assert session.finish_reason == "completed"
    moves = [c[1] for c in inp.calls if c[0] == "move"]
    assert (136, 124) in moves
