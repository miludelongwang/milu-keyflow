"""Global input recording and conversion of raw events into editable steps."""
from __future__ import annotations

import math
import threading
import time
from typing import Any

from .. import keymap
from ..model import Step, make_step, point


def _btn_name(button: Any) -> str:
    name = getattr(button, "name", None) or str(button)
    name = str(name).lower()
    if "right" in name:
        return "right"
    if "middle" in name:
        return "middle"
    return "left"


class RecorderService:
    """Runs global mouse/keyboard listeners while the main window is hidden.

    The service only ends when stop() is called (by the UI after F8 was seen)
    or when stop_requested becomes true.
    """

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._mouse_listener = None
        self._keyboard_listener = None
        self._active = False
        self.stop_requested = False
        self.record_mouse_move = False
        self._active_keys: set[str] = set()
        self._last_move_record = 0.0
        self.error: str | None = None
        self._seq = 0

    @staticmethod
    def _now() -> float:
        return time.perf_counter()

    def _append(self, event: dict[str, Any]) -> None:
        # Timestamp and sequence number are assigned together under the lock so
        # mouse and keyboard listener threads can never produce a jumbled order.
        with self._lock:
            event["t"] = time.perf_counter()
            event["seq"] = self._seq
            self._seq += 1
            if len(self._events) < 200000:
                self._events.append(event)

    def start(self, record_mouse_move: bool = False) -> None:
        if self._active:
            return
        try:
            from pynput import keyboard as kb
            from pynput import mouse as ms
        except Exception as exc:  # pragma: no cover - depends on host
            raise RuntimeError(f"无法启动键盘鼠标监听：{exc}") from exc
        self._events = []
        self._seq = 0
        self._active_keys = set()
        self._last_move_record = 0.0
        self.stop_requested = False
        self.error = None
        self.record_mouse_move = bool(record_mouse_move)
        self._active = True

        def on_move(x, y):
            if not self.record_mouse_move:
                return
            now = self._now()
            if now - self._last_move_record >= 0.04:
                self._last_move_record = now
                self._append({"kind": "move", "x": int(x), "y": int(y)})

        def on_click(x, y, button, pressed):
            self._append({
                "kind": "down" if pressed else "up",
                "x": int(x), "y": int(y),
                "button": _btn_name(button),
            })

        def on_scroll(x, y, dx, dy):
            self._append({
                "kind": "scroll", "x": int(x), "y": int(y),
                "dx": int(dx), "dy": int(dy),
            })

        def on_press(key):
            name = keymap.normalize_pynput_key(key)
            if not name:
                return
            if name == "f8":
                self.stop_requested = True
                return
            if name in self._active_keys:
                return
            self._active_keys.add(name)
            self._append({"kind": "key_down", "key": name})

        def on_release(key):
            name = keymap.normalize_pynput_key(key)
            if not name or name == "f8":
                return
            self._active_keys.discard(name)
            self._append({"kind": "key_up", "key": name})

        try:
            self._mouse_listener = ms.Listener(on_move=on_move, on_click=on_click, on_scroll=on_scroll)
            self._keyboard_listener = kb.Listener(on_press=on_press, on_release=on_release)
            self._mouse_listener.daemon = True
            self._keyboard_listener.daemon = True
            self._keyboard_listener.start()
            self._mouse_listener.start()
        except Exception as exc:  # pragma: no cover - depends on host
            self.error = f"无法启动录制：{exc}"
            self._stop_listeners()
            self._active = False
            raise RuntimeError(self.error) from exc

    @property
    def active(self) -> bool:
        return self._active

    def request_stop(self) -> None:
        self.stop_requested = True

    def _stop_listeners(self) -> None:
        for listener in (self._mouse_listener, self._keyboard_listener):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass
        self._mouse_listener = None
        self._keyboard_listener = None

    def finish(self) -> list[dict[str, Any]]:
        """Stop listeners and return a copy of the recorded events."""
        if self._active:
            self._stop_listeners()
            self._active = False
            self.stop_requested = True
        with self._lock:
            events = list(self._events)
        return events

    def cancel(self) -> None:
        self._stop_listeners()
        self._active = False
        with self._lock:
            self._events = []


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------
def _op(start: float, end: float, steps: list[Step]) -> dict[str, Any]:
    return {"start": float(start), "end": float(end), "steps": steps}


def _point(x: int, y: int) -> dict[str, Any]:
    return point(int(round(x)), int(round(y)))


def _clicks(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ops: list[dict[str, Any]] = []
    active: dict[str, dict[str, Any]] = {}
    for ev in events:
        kind = ev.get("kind")
        if kind == "down":
            button = ev.get("button", "left")
            if button in active:
                continue
            active[button] = {"t": float(ev["t"]), "x": int(ev["x"]), "y": int(ev["y"])}
        elif kind == "up":
            button = ev.get("button", "left")
            down = active.pop(button, None)
            if down is None:
                continue
            t = float(ev["t"])
            x, y = int(ev["x"]), int(ev["y"])
            x0, y0 = down["x"], down["y"]
            duration = max(0.0, t - down["t"])
            distance = math.hypot(x - x0, y - y0)
            if distance > 5:
                drag = make_step("drag", {
                    "start": _point(x0, y0), "end": _point(x, y),
                    "duration": round(max(0.05, duration), 2), "button": button,
                })
                ops.append(_op(down["t"], t, [drag]))
            elif duration > 0.5:
                down_step = make_step("mouse_down", {"button": button, "target": _point(x0, y0)})
                up_step = make_step("mouse_up", {"button": button})
                ops.append(_op(down["t"], down["t"] + 0.01, [down_step]))
                ops.append(_op(t, t + 0.01, [up_step]))
            else:
                click = make_step("click", {
                    "target": _point(x0, y0), "button": button, "clicks": 1,
                })
                ops.append(_op(down["t"], t, [click]))
        elif kind == "scroll":
            amount = int(round(float(ev.get("dy", 0))))
            if amount == 0:
                continue
            t = float(ev["t"])
            scroll = make_step("scroll", {"amount": amount, "target": _point(ev["x"], ev["y"])})
            ops.append(_op(t, t, [scroll]))
    return ops


def _moves(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pure pointer movement samples outside of button presses."""
    ops: list[dict[str, Any]] = []
    buttons_down = 0
    last_t = -999.0
    last_xy: tuple[int, int] | None = None
    for ev in events:
        kind = ev.get("kind")
        if kind == "down":
            buttons_down += 1
        elif kind == "up":
            buttons_down = max(0, buttons_down - 1)
        elif kind == "move" and buttons_down == 0:
            t = float(ev["t"])
            x, y = int(ev["x"]), int(ev["y"])
            if last_xy is None:
                last_xy = (x, y)
                last_t = t
                continue
            distance = math.hypot(x - last_xy[0], y - last_xy[1])
            if distance >= 18 and t - last_t >= 0.07:
                move = make_step("move", {"target": _point(x, y)})
                ops.append(_op(t, t, [move]))
                last_xy = (x, y)
                last_t = t
    # Drop movement steps that merely duplicate the target of the next click.
    return ops


def _mods_for(down_time: float, mod_intervals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in mod_intervals
            if m["t0"] <= down_time + 0.001 and m["t1"] >= down_time - 0.001]


def _keys(events: list[dict[str, Any]], end_time: float) -> list[dict[str, Any]]:
    intervals: list[dict[str, Any]] = []
    active: dict[str, float] = {}
    for ev in events:
        kind = ev.get("kind")
        name = ev.get("key")
        if not name or name == "f8":
            continue
        t = float(ev["t"])
        if kind == "key_down":
            if name in active:
                continue
            active[name] = t
        elif kind == "key_up":
            if name not in active:
                continue
            start = active.pop(name)
            intervals.append({"key": name, "t0": start, "t1": max(t, start + 0.001)})
    for name, start in active.items():
        intervals.append({"key": name, "t0": start, "t1": max(end_time, start + 0.01)})
    intervals.sort(key=lambda i: (i["t0"], i["t1"]))

    mod_intervals = [i for i in intervals if keymap.is_modifier(i["key"])]
    consumed: set[int] = set()
    ops: list[dict[str, Any]] = []
    for item in intervals:
        key = item["key"]
        if keymap.is_modifier(key):
            continue
        t0, t1 = item["t0"], item["t1"]
        mods = _mods_for(t0, mod_intervals)
        if mods:
            keys = [m["key"] for m in mods]
            keys.append(key)
            keys = normalize_keys(keys)
            last = max([t1] + [m["t1"] for m in mods])
            for m in mods:
                consumed.add(id(m))
            hot = make_step("hotkey", {"keys": keys})
            ops.append(_op(t0, last, [hot]))
        elif t1 - t0 > 0.5:
            down = make_step("key_down", {"key": key})
            up = make_step("key_up", {"key": key})
            ops.append(_op(t0, t0 + 0.01, [down]))
            ops.append(_op(t1, t1 + 0.01, [up]))
        else:
            step = make_step("key", {"key": key})
            ops.append(_op(t0, t1, [step]))
    for item in mod_intervals:
        if id(item) in consumed:
            continue
        key, t0, t1 = item["key"], item["t0"], item["t1"]
        if t1 - t0 > 0.5:
            down = make_step("key_down", {"key": key})
            up = make_step("key_up", {"key": key})
            ops.append(_op(t0, t0 + 0.01, [down]))
            ops.append(_op(t1, t1 + 0.01, [up]))
        else:
            step = make_step("key", {"key": key})
            ops.append(_op(t0, t1, [step]))
    return ops


def normalize_keys(keys: list[str]) -> list[str]:
    mods = [m for m in keymap.MODIFIERS if m in keys]
    rest: list[str] = []
    for key in keys:
        if key not in mods and key not in rest:
            rest.append(key)
    return mods + rest


def convert_events(events: list[dict[str, Any]], include_moves: bool = False) -> list[Step]:
    """Convert raw recorder events into a flat list of editable steps."""
    selected = [ev for ev in events if ev.get("kind") in
                ("down", "up", "scroll", "move", "key_down", "key_up")]
    indexed = list(enumerate(selected))
    indexed.sort(key=lambda pair: (
        float(pair[1].get("t", 0.0)),
        int(pair[1].get("seq", pair[0])),
    ))
    cleaned = [ev for _, ev in indexed]
    if not cleaned:
        return []
    end_time = max(float(ev.get("t", 0.0)) for ev in cleaned) + 0.01
    ops: list[dict[str, Any]] = []
    ops += _clicks(cleaned)
    ops += _keys(cleaned, end_time)
    if include_moves:
        ops += _moves(cleaned)
    for i, op in enumerate(ops):
        op["seq"] = i
    ops.sort(key=lambda op: (op["start"], op["seq"]))

    # Merge double clicks and consecutive wheel notches.
    merged: list[dict[str, Any]] = []
    for op in ops:
        if merged:
            last = merged[-1]
            step = op["steps"][0]
            last_step = last["steps"][-1]
            gap = op["start"] - last["end"]
            if (step.type == "click" and last_step.type == "click"
                    and step.params.get("button") == last_step.params.get("button")
                    and int(last_step.params.get("clicks", 1)) == 1
                    and -0.02 <= gap <= 0.35):
                a = step.params["target"]
                b = last_step.params["target"]
                if (a.get("kind") == "point" and b.get("kind") == "point"
                        and math.hypot(int(a["x"]) - int(b["x"]),
                                       int(a["y"]) - int(b["y"])) <= 3):
                    last_step.params["clicks"] = 2
                    last["end"] = op["end"]
                    continue
            if (step.type == "scroll" and last_step.type == "scroll"
                    and -0.02 <= gap <= 0.3
                    and (int(step.params["amount"]) > 0) == (int(last_step.params["amount"]) > 0)):
                a = step.params.get("target") or {}
                b = last_step.params.get("target") or {}
                if (a.get("kind") == "point" and b.get("kind") == "point"
                        and math.hypot(int(a["x"]) - int(b["x"]),
                                       int(a["y"]) - int(b["y"])) <= 8):
                    last_step.params["amount"] = int(last_step.params["amount"]) + int(step.params["amount"])
                    last_step.params["target"] = step.params["target"]
                    last["end"] = op["end"]
                    continue
        merged.append(op)

    steps: list[Step] = []
    cursor: float | None = None
    for op in merged:
        if cursor is not None:
            gap = op["start"] - cursor
            if gap >= 0.08:
                seconds = round(gap, 2)
                if seconds >= 0.01:
                    steps.append(make_step("wait", {"seconds": seconds}))
        steps.extend(op["steps"])
        cursor = op["end"] if cursor is None else max(cursor, op["end"])
    return steps
