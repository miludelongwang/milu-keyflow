from types import SimpleNamespace

from keyflow.engine.hotkeys import HotkeyService


def key(name):
    return SimpleNamespace(name=name, char=None)


def test_single_key_fires_once_until_released():
    svc = HotkeyService()
    svc._start = lambda: None
    fired = []
    svc.set_bindings([(("f9",), lambda: fired.append("toggle"))])
    svc._on_press(key("f9"))
    svc._on_press(key("f9"))       # auto-repeat while held
    assert fired == ["toggle"]
    svc._on_release(key("f9"))
    svc._on_press(key("f9"))
    assert fired == ["toggle", "toggle"]


def test_single_key_does_not_fire_with_modifier_held():
    svc = HotkeyService()
    svc._start = lambda: None
    fired = []
    svc.set_bindings([(("f9",), lambda: fired.append("toggle"))])
    svc._on_press(key("ctrl_l"))
    svc._on_press(key("f9"))
    assert fired == []
    svc._on_release(key("f9"))
    svc._on_release(key("ctrl_l"))


def test_modifier_combo_and_project_callbacks():
    svc = HotkeyService()
    svc._start = lambda: None
    fired = []
    svc.set_bindings([
        (("ctrl", "alt", "1"), lambda: fired.append("one")),
        (("f1",), lambda: fired.append("project")),
    ])
    svc._on_press(key("ctrl_l"))
    assert fired == []
    svc._on_press(key("alt_l"))
    svc._on_press(SimpleNamespace(name=None, char="1"))
    assert fired == ["one"]
    svc._on_release(SimpleNamespace(name=None, char="1"))
    svc._on_release(key("alt_l"))
    svc._on_release(key("ctrl_l"))
    svc._on_press(key("f1"))
    assert fired == ["one", "project"]


def test_plain_function_key_does_not_fire_inside_other_chord():
    svc = HotkeyService()
    svc._start = lambda: None
    fired = []
    svc.set_bindings([(("f1",), lambda: fired.append("project"))])
    svc._on_press(key("ctrl_l"))
    svc._on_press(key("f1"))
    assert fired == []
