"""Canonical key names shared by validation, recording and Windows input."""
from __future__ import annotations

MODIFIERS = ("ctrl", "shift", "alt", "win")

# canonical name -> (virtual key, extended)
SPECIAL_KEYS: dict[str, tuple[int, bool]] = {
    "enter": (0x0D, False),
    "esc": (0x1B, False),
    "tab": (0x09, False),
    "space": (0x20, False),
    "backspace": (0x08, False),
    "delete": (0x2E, True),
    "insert": (0x2D, True),
    "home": (0x24, True),
    "end": (0x23, True),
    "page_up": (0x21, True),
    "page_down": (0x22, True),
    "up": (0x26, True),
    "down": (0x28, True),
    "left": (0x25, True),
    "right": (0x27, True),
    "caps_lock": (0x14, False),
    "num_lock": (0x90, True),
    "scroll_lock": (0x91, False),
    "print_screen": (0x2C, True),
    "pause": (0x13, False),
    "ctrl": (0xA2, False),
    "shift": (0xA0, False),
    "alt": (0xA4, False),
    "win": (0x5B, True),
}
for _i in range(1, 25):
    SPECIAL_KEYS[f"f{_i}"] = (0x6F + _i, False)

LABELS: dict[str, str] = {
    "enter": "Enter",
    "esc": "Esc",
    "tab": "Tab",
    "space": "空格",
    "backspace": "Backspace",
    "delete": "Delete",
    "insert": "Insert",
    "home": "Home",
    "end": "End",
    "page_up": "PageUp",
    "page_down": "PageDown",
    "up": "↑",
    "down": "↓",
    "left": "←",
    "right": "→",
    "caps_lock": "CapsLock",
    "num_lock": "NumLock",
    "scroll_lock": "ScrollLock",
    "print_screen": "PrintScreen",
    "pause": "Pause",
    "ctrl": "Ctrl",
    "shift": "Shift",
    "alt": "Alt",
    "win": "Win",
}

# Order used in the inspector drop-downs.
KEY_OPTIONS: list[str] = [
    "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m",
    "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z",
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "enter", "space", "tab", "esc", "backspace", "delete", "insert",
    "home", "end", "page_up", "page_down", "up", "down", "left", "right",
    "ctrl", "shift", "alt", "win", "caps_lock", "num_lock", "scroll_lock",
    "print_screen", "pause",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
]

_PYNPUT_ALIASES = {
    "return": "enter",
    "escape": "esc",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "insert": "insert",
    "home": "home",
    "end": "end",
    "page_up": "page_up",
    "page_down": "page_down",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "caps_lock": "caps_lock",
    "num_lock": "num_lock",
    "scroll_lock": "scroll_lock",
    "print_screen": "print_screen",
    "pause": "pause",
    "tab": "tab",
    "ctrl_l": "ctrl", "ctrl_r": "ctrl",
    "shift_l": "shift", "shift_r": "shift",
    "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt",
    "cmd": "win", "cmd_l": "win", "cmd_r": "win",
}

_QT_ALIASES = {
    "ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt",
    "meta": "win", "win": "win", "super": "win",
    "return": "enter", "enter": "enter", "esc": "esc", "escape": "esc",
    "tab": "tab", "space": "space", "backspace": "backspace",
    "del": "delete", "delete": "delete", "ins": "insert", "insert": "insert",
    "home": "home", "end": "end", "pgup": "page_up", "pageup": "page_up",
    "pgdown": "page_down", "pagedown": "page_down",
    "up": "up", "down": "down", "left": "left", "right": "right",
    "capslock": "caps_lock", "numlock": "num_lock", "scrolllock": "scroll_lock",
    "print": "print_screen", "printscreen": "print_screen", "pause": "pause",
}


def label(key: str) -> str:
    return LABELS.get(key, key.upper() if len(key) == 1 else key)


def keys_label(keys: list[str]) -> str:
    return "+".join(label(k) for k in keys)


def normalize_name(raw: str) -> str | None:
    """Return a canonical key name or None for unsupported keys."""
    if raw is None:
        return None
    key = str(raw).strip().lower()
    if len(key) == 1:
        return key
    if key in SPECIAL_KEYS:
        return key
    return _PYNPUT_ALIASES.get(key)


def normalize_pynput_key(key) -> str | None:
    """Convert a pynput key / keycode into our canonical name."""
    if key is None:
        return None
    char = getattr(key, "char", None)
    if char and len(char) == 1:
        code = ord(char)
        # pynput turns Ctrl+letter into a control character (Ctrl+C -> '\x03').
        if 1 <= code <= 26:
            return chr(code + 96)
        if code == 0:
            return "space"
        if code < 32:
            return None
        return char.lower() if char.isalpha() else char
    name = getattr(key, "name", None)
    if name:
        return normalize_name(name)
    return None


def is_modifier(key: str) -> bool:
    return key in MODIFIERS


def normalize_combo(keys: list[str]) -> list[str]:
    mods = [m for m in MODIFIERS if m in keys]
    rest: list[str] = []
    for k in keys:
        if k not in mods and k not in rest:
            rest.append(k)
    return mods + rest


def resolve_key(key: str) -> tuple[int, bool, bool] | None:
    """Return (virtual_key, needs_shift, extended) for a canonical key."""
    if key in SPECIAL_KEYS:
        vk, ext = SPECIAL_KEYS[key]
        return vk, False, ext
    if len(key) == 1:
        if "a" <= key <= "z":
            return ord(key.upper()), False, False
        if "0" <= key <= "9":
            return ord(key), False, False
        try:
            import ctypes
            res = ctypes.windll.user32.VkKeyScanW(ord(key))
        except Exception:
            return None
        if res == -1:
            return None
        vk = res & 0xFF
        shift = bool((res >> 8) & 0x01)
        return vk, shift, False
    return None


def is_supported_key(key: str) -> bool:
    if not key:
        return False
    if key in SPECIAL_KEYS or ("a" <= key <= "z") or ("0" <= key <= "9"):
        return True
    if len(key) == 1:
        try:
            import ctypes
            return ctypes.windll.user32.VkKeyScanW(ord(key)) != -1
        except Exception:
            return False
    return False


def qt_to_keys(text: str) -> list[str]:
    """Convert a QKeySequence portable string such as 'Ctrl+Alt+1' to keys."""
    text = (text or "").strip()
    if not text:
        return []
    # QKeySequence uses ',' to separate multiple sequences.
    text = text.split(",")[0].strip()
    if text == "+":
        return ["+"]
    parts = text.split("+")
    if len(parts) > 1 and parts[-1] == "":
        parts = parts[:-1] + ["+"]
    out: list[str] = []
    for part in parts:
        token = part.strip().lower()
        if not token:
            continue
        key = _QT_ALIASES.get(token)
        if key is None:
            if token.startswith("f") and token[1:].isdigit():
                key = token
            elif len(token) == 1:
                key = token
            else:
                key = token
        if key not in out:
            out.append(key)
    return normalize_combo(out)


def keys_to_qt(keys: list[str]) -> str:
    """Build a QKeySequence-compatible portable string from keys."""
    parts: list[str] = []
    for k in normalize_combo(keys):
        if k == "ctrl":
            parts.append("Ctrl")
        elif k == "shift":
            parts.append("Shift")
        elif k == "alt":
            parts.append("Alt")
        elif k == "win":
            parts.append("Meta")
        elif k == "enter":
            parts.append("Return")
        elif k == "esc":
            parts.append("Esc")
        elif k == "delete":
            parts.append("Del")
        elif k == "insert":
            parts.append("Ins")
        elif k == "page_up":
            parts.append("PgUp")
        elif k == "page_down":
            parts.append("PgDown")
        elif k == "space":
            parts.append("Space")
        elif k == "caps_lock":
            parts.append("CapsLock")
        elif k == "num_lock":
            parts.append("NumLock")
        elif k == "scroll_lock":
            parts.append("ScrollLock")
        elif k == "print_screen":
            parts.append("Print")
        elif k == "backspace":
            parts.append("Backspace")
        elif k == "tab":
            parts.append("Tab")
        elif len(k) == 1:
            parts.append(k.upper())
        else:
            parts.append(k.replace("_", "").capitalize() if k.startswith("page") else k.capitalize())
    return "+".join(p for p in parts if p)


def hotkey_to_tokens(text: str) -> tuple[str, ...]:
    return tuple(qt_to_keys(text))


def hotkey_valid(text: str) -> bool:
    """Global/start hotkeys must be function keys or modifier + main key.

    Plain letters, digits and space would fire while typing in any program, so
    single-key bindings only allow function keys and a few dedicated keys.
    """
    keys = qt_to_keys(text)
    if not keys:
        return False
    if len(keys) == 1:
        key = keys[0]
        if is_modifier(key) or not is_supported_key(key):
            return False
        return (len(key) >= 2 and key.startswith("f") and key[1:].isdigit()) or key in {
            "pause", "print_screen", "scroll_lock",
        }
    if not all(is_modifier(k) for k in keys[:-1]):
        return False
    return is_supported_key(keys[-1]) and not is_modifier(keys[-1])
