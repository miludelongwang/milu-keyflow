from keyflow.engine.recorder import convert_events
from keyflow import keymap


def ev(t, kind, **kw):
    d = {"t": float(t), "kind": kind}
    d.update(kw)
    return d


def types(steps):
    return [s.type for s in steps]


def test_empty_recording():
    assert convert_events([]) == []


def test_single_click_and_wait_between_events():
    events = [
        ev(0.0, "down", x=10, y=20, button="left"),
        ev(0.08, "up", x=10, y=20, button="left"),
        ev(0.53, "down", x=10, y=20, button="left"),
        ev(0.58, "up", x=10, y=20, button="left"),
    ]
    steps = convert_events(events)
    assert types(steps) == ["click", "wait", "click"]
    assert steps[0].params["target"] == {"kind": "point", "x": 10, "y": 20}
    assert steps[0].params["clicks"] == 1
    assert steps[1].params["seconds"] == 0.45


def test_double_click_is_merged():
    events = [
        ev(0.1, "down", x=50, y=60, button="left"),
        ev(0.14, "up", x=50, y=60, button="left"),
        ev(0.28, "down", x=51, y=60, button="left"),
        ev(0.32, "up", x=51, y=60, button="left"),
    ]
    steps = convert_events(events)
    assert types(steps) == ["click"]
    assert steps[0].params["clicks"] == 2
    assert steps[0].params["target"] == {"kind": "point", "x": 50, "y": 60}


def test_slow_clicks_are_not_merged():
    events = [
        ev(0.1, "down", x=50, y=60, button="left"),
        ev(0.14, "up", x=50, y=60, button="left"),
        ev(0.60, "down", x=50, y=60, button="left"),
        ev(0.65, "up", x=50, y=60, button="left"),
    ]
    steps = convert_events(events)
    assert [s.params["clicks"] for s in steps if s.type == "click"] == [1, 1]


def test_right_and_middle_buttons():
    events = [
        ev(0.0, "down", x=1, y=2, button="right"),
        ev(0.05, "up", x=1, y=2, button="right"),
        ev(0.5, "down", x=3, y=4, button="middle"),
        ev(0.55, "up", x=3, y=4, button="middle"),
    ]
    clicks = [s for s in convert_events(events) if s.type == "click"]
    assert [c.params["button"] for c in clicks] == ["right", "middle"]


def test_drag_recognized_when_pointer_moves():
    events = [
        ev(0.0, "down", x=100, y=100, button="left"),
        ev(0.10, "move", x=140, y=100),
        ev(0.25, "move", x=180, y=150),
        ev(0.40, "up", x=200, y=160, button="left"),
    ]
    steps = convert_events(events)
    assert types(steps) == ["drag"]
    d = steps[0].params
    assert d["start"] == {"kind": "point", "x": 100, "y": 100}
    assert d["end"] == {"kind": "point", "x": 200, "y": 160}
    assert d["duration"] == 0.4
    assert d["button"] == "left"


def test_long_mouse_press_becomes_down_wait_up():
    events = [
        ev(0.0, "down", x=30, y=40, button="left"),
        ev(0.9, "up", x=30, y=40, button="left"),
    ]
    steps = convert_events(events)
    assert types(steps) == ["mouse_down", "wait", "mouse_up"]
    assert steps[0].params["target"] == {"kind": "point", "x": 30, "y": 40}
    assert steps[1].params["seconds"] == 0.89
    assert steps[2].params["button"] == "left"


def test_wheel_notches_merge_same_direction():
    events = [
        ev(0.0, "scroll", x=200, y=200, dx=0, dy=-1),
        ev(0.15, "scroll", x=200, y=200, dx=0, dy=-1),
        ev(0.30, "scroll", x=200, y=200, dx=0, dy=-1),
        ev(0.90, "scroll", x=200, y=200, dx=0, dy=1),
    ]
    steps = convert_events(events)
    assert types(steps) == ["scroll", "wait", "scroll"]
    assert steps[0].params["amount"] == -3
    assert steps[2].params["amount"] == 1
    assert steps[2].params["target"]["x"] == 200


def test_simple_key_and_hotkey():
    events = [
        ev(0.0, "key_down", key="a"),
        ev(0.08, "key_up", key="a"),
        ev(0.50, "key_down", key="ctrl"),
        ev(0.55, "key_down", key="c"),
        ev(0.60, "key_up", key="c"),
        ev(0.65, "key_up", key="ctrl"),
    ]
    steps = convert_events(events)
    keysteps = [s for s in steps if s.type in ("key", "hotkey")]
    assert keysteps[0].type == "key" and keysteps[0].params["key"] == "a"
    assert keysteps[1].type == "hotkey"
    assert keysteps[1].params["keys"] == ["ctrl", "c"]
    # ctrl must not also be recorded as a standalone key
    assert not any(s.type == "key" and s.params["key"] == "ctrl" for s in steps)


def test_long_key_becomes_down_wait_up():
    events = [
        ev(0.0, "key_down", key="w"),
        ev(1.0, "key_up", key="w"),
    ]
    steps = convert_events(events)
    assert types(steps) == ["key_down", "wait", "key_up"]
    assert steps[0].params["key"] == "w"
    assert steps[1].params["seconds"] == 0.99
    assert steps[2].params["key"] == "w"


def test_multiple_keys_held_together_stay_ordered():
    events = [
        ev(0.0, "key_down", key="w"),
        ev(0.3, "key_down", key="d"),
        ev(0.4, "key_up", key="d"),
        ev(0.8, "key_up", key="w"),
    ]
    steps = convert_events(events)
    # W is held through D; execution order should be W down, D press, W up.
    sequence = [(s.type, s.params.get("key")) for s in steps if s.type != "wait"]
    assert sequence == [("key_down", "w"), ("key", "d"), ("key_up", "w")]
    assert [s.params["seconds"] for s in steps if s.type == "wait"] == [0.29, 0.4]


def test_f8_is_ignored_and_bad_events_are_tolerated():
    events = [
        ev(0.0, "key_down", key="f8"),
        ev(0.01, "key_up", key="f8"),
        ev(0.02, "up", x=1, y=1, button="left"),   # release without press
        ev(0.1, "key_up", key="z"),                 # release without press
        ev(0.2, "scroll", x=0, y=0, dx=0, dy=0),
        ev(0.3, "unknown"),
        ev(0.4, "key_down", key="a"),
        ev(0.45, "key_up", key="a"),
    ]
    steps = convert_events(events)
    assert types(steps) == ["key"]
    assert steps[0].params["key"] == "a"


def test_escape_is_recorded_and_f8_is_not():
    events = [
        ev(0.0, "key_down", key="esc", seq=0),
        ev(0.05, "key_up", key="esc", seq=1),
        ev(0.5, "key_down", key="f8", seq=2),
        ev(0.55, "key_up", key="f8", seq=3),
    ]
    steps = convert_events(events)
    assert types(steps) == ["key"]
    assert steps[0].params["key"] == "esc"


def test_mixed_actions_keep_chronological_order():
    events = [
        ev(0.00, "down", x=10, y=10, button="left"),
        ev(0.05, "up", x=10, y=10, button="left"),
        ev(0.30, "key_down", key="a"),
        ev(0.35, "key_up", key="a"),
        ev(0.80, "scroll", x=20, y=20, dx=0, dy=-1),
        ev(1.30, "key_down", key="enter"),
        ev(1.35, "key_up", key="enter"),
    ]
    steps = convert_events(events)
    non_wait = [s.type for s in steps if s.type != "wait"]
    assert non_wait == ["click", "key", "scroll", "key"]
    assert [s.params.get("key") for s in steps if s.type == "key"] == ["a", "enter"]
    waits = [s.params["seconds"] for s in steps if s.type == "wait"]
    assert waits == [0.25, 0.45, 0.50]


def test_same_timestamp_events_use_sequence_number():
    # Deliberately pass the list in reverse arrival order; seq decides order.
    events = [
        ev(1.0, "key_down", key="b", seq=3),
        ev(1.0, "key_up", key="b", seq=4),
        ev(1.0, "key_down", key="a", seq=1),
        ev(1.0, "key_up", key="a", seq=2),
    ]
    steps = convert_events(events)
    keys = [s.params["key"] for s in steps if s.type == "key"]
    assert keys == ["a", "b"]


def test_recorder_appends_timestamp_and_increasing_sequence():
    from keyflow.engine.recorder import RecorderService
    rec = RecorderService()
    rec._append({"kind": "key_down", "key": "a"})
    rec._append({"kind": "key_up", "key": "a"})
    rec._append({"kind": "key_down", "key": "esc"})
    with rec._lock:
        events = list(rec._events)
    assert [e["seq"] for e in events] == [0, 1, 2]
    assert events[0]["t"] <= events[1]["t"] <= events[2]["t"]


def test_pure_moves_added_only_when_enabled():
    events = [
        ev(0.0, "move", x=10, y=10),
        ev(0.12, "move", x=80, y=10),
        ev(0.24, "move", x=150, y=10),
        ev(0.5, "down", x=150, y=10, button="left"),
        ev(0.55, "up", x=150, y=10, button="left"),
    ]
    assert [s.type for s in convert_events(events, include_moves=False)] == ["click"]
    with_moves = convert_events(events, include_moves=True)
    assert "move" in [s.type for s in with_moves]


def test_keymap_control_char_and_qt_conversion():
    class K:
        def __init__(self, char):
            self.char = char
    assert keymap.normalize_pynput_key(K("\x03")) == "c"
    assert keymap.qt_to_keys("Ctrl+Alt+1") == ["ctrl", "alt", "1"]
    assert keymap.qt_to_keys("F9") == ["f9"]
    assert keymap.keys_to_qt(["ctrl", "shift", "s"]) == "Ctrl+Shift+S"
    assert keymap.hotkey_valid("F9")
    assert keymap.hotkey_valid("Ctrl+Alt+1")
    assert not keymap.hotkey_valid("Ctrl+Alt")
    assert not keymap.hotkey_valid("a")
    assert not keymap.hotkey_valid("1")
    assert not keymap.hotkey_valid("Space")
