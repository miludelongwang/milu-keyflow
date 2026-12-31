"""Windows input backend built on SendInput, with cancellation safety."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from .. import keymap

# ---------------------------------------------------------------- structures
ULONG_PTR = ctypes.c_size_t
ULONG = wintypes.ULONG
DWORD = wintypes.DWORD
WORD = wintypes.WORD
LONG = wintypes.LONG

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_UNICODE = 0x0004

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", LONG),
        ("dy", LONG),
        ("mouseData", DWORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", WORD),
        ("wScan", WORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", DWORD), ("u", _INPUTUNION)]


class Cancelled(Exception):
    """Raised when a running action is interrupted by Stop."""


_BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

_user32 = None


def _api():
    global _user32
    if _user32 is None:
        _user32 = ctypes.windll.user32
        _user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        _user32.SendInput.restype = wintypes.UINT
        _user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
        _user32.MapVirtualKeyW.restype = wintypes.UINT
        _user32.VkKeyScanW.argtypes = (wintypes.WORD,)
        _user32.VkKeyScanW.restype = ctypes.c_short
    return _user32


def set_dpi_awareness() -> None:
    """Call once before QApplication is created."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    try:
        _api()  # initialise prototypes
        _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass


def primary_screen_bounds() -> tuple[int, int, int, int]:
    """(left, top, width, height) of the primary monitor in physical pixels."""
    try:
        api = _api()
        return 0, 0, int(api.GetSystemMetrics(0)), int(api.GetSystemMetrics(1))
    except Exception:
        return 0, 0, 1920, 1080


def virtual_screen_bounds() -> tuple[int, int, int, int]:
    """(left, top, width, height) of the whole virtual desktop."""
    try:
        api = _api()
        left = int(api.GetSystemMetrics(76))
        top = int(api.GetSystemMetrics(77))
        width = int(api.GetSystemMetrics(78))
        height = int(api.GetSystemMetrics(79))
        if width > 0 and height > 0:
            return left, top, width, height
    except Exception:
        pass
    return primary_screen_bounds()


def _is_stopped(stop_event) -> bool:
    return stop_event is not None and stop_event.is_set()


class InputBackend:
    """Interface description for the engine; real and fake implementations match."""

    def move_to(self, x: int, y: int) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def click(self, button: str, clicks: int = 1) -> None:
        raise NotImplementedError

    def drag(self, start: tuple[int, int], end: tuple[int, int], button: str,
             duration: float, stop_event=None) -> None:
        raise NotImplementedError

    def scroll(self, amount: int) -> None:
        raise NotImplementedError

    def mouse_down(self, button: str) -> None:
        raise NotImplementedError

    def mouse_up(self, button: str) -> None:
        raise NotImplementedError

    def key_press(self, key: str) -> None:
        raise NotImplementedError

    def hotkey(self, keys: list[str]) -> None:
        raise NotImplementedError

    def type_text(self, text: str, stop_event=None) -> None:
        raise NotImplementedError

    def key_down(self, key: str) -> None:
        raise NotImplementedError

    def key_up(self, key: str) -> None:
        raise NotImplementedError

    def release_all(self) -> None:
        raise NotImplementedError


class WindowsInput(InputBackend):
    def __init__(self) -> None:
        self._held_buttons: list[str] = []
        self._held_keys: list[str] = []
        self._auto_shift: set[str] = set()

    # -------------------------------------------------------------- helpers
    @staticmethod
    def _send_mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        n = _api().SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if n != 1:
            raise OSError("SendInput 发送鼠标事件失败")
        time.sleep(0.006)

    @classmethod
    def _move_abs(cls, x: int, y: int) -> None:
        left, top, width, height = virtual_screen_bounds()
        nx = int(round((x - left) * 65535 / max(1, width - 1)))
        ny = int(round((y - top) * 65535 / max(1, height - 1)))
        nx = max(0, min(65535, nx))
        ny = max(0, min(65535, ny))
        cls._send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)

    @staticmethod
    def _send_scan(vk: int, extended: bool, keyup: bool) -> None:
        scan = int(_api().MapVirtualKeyW(vk, 0))
        flags = KEYEVENTF_SCANCODE
        if extended:
            flags |= KEYEVENTF_EXTENDEDKEY
        if keyup:
            flags |= KEYEVENTF_KEYUP
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki = KEYBDINPUT(0, scan, flags, 0, 0)
        n = _api().SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if n != 1:
            raise OSError("SendInput 发送键盘事件失败")
        time.sleep(0.008)

    @staticmethod
    def _send_unicode(unit: int) -> None:
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(0, unit, flags, 0, 0)
            if _api().SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
                raise OSError("SendInput 发送文本失败")
        time.sleep(0.004)

    @staticmethod
    def _resolve(key: str):
        resolved = keymap.resolve_key(key)
        if resolved is None:
            raise ValueError(f"不支持的按键：{key}")
        return resolved

    def _raw_down(self, key: str) -> None:
        vk, _, extended = self._resolve(key)
        self._send_scan(vk, extended, False)

    def _raw_up(self, key: str) -> None:
        vk, _, extended = self._resolve(key)
        self._send_scan(vk, extended, True)

    # --------------------------------------------------------------- mouse
    def move_to(self, x: int, y: int) -> None:
        self._move_abs(int(x), int(y))

    def click(self, button: str, clicks: int = 1) -> None:
        down, up = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
        for i in range(max(1, int(clicks))):
            self._send_mouse(down)
            time.sleep(0.025)
            self._send_mouse(up)
            if i + 1 < int(clicks):
                time.sleep(0.07)

    def drag(self, start: tuple[int, int], end: tuple[int, int], button: str,
             duration: float, stop_event=None) -> None:
        down, up = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
        sx, sy = int(start[0]), int(start[1])
        ex, ey = int(end[0]), int(end[1])
        duration = max(0.01, float(duration))
        self._move_abs(sx, sy)
        time.sleep(0.03)
        if _is_stopped(stop_event):
            raise Cancelled()
        self._send_mouse(down)
        try:
            distance = max(abs(ex - sx), abs(ey - sy))
            steps = max(4, min(180, distance // 8 + 2))
            delay = duration / steps
            for i in range(1, steps + 1):
                if _is_stopped(stop_event):
                    raise Cancelled()
                t = i / steps
                ease = t * t * (3 - 2 * t)
                nx = int(round(sx + (ex - sx) * ease))
                ny = int(round(sy + (ey - sy) * ease))
                self._move_abs(nx, ny)
                time.sleep(delay)
            if _is_stopped(stop_event):
                raise Cancelled()
        finally:
            try:
                self._send_mouse(up)
            except Exception:
                pass

    def scroll(self, amount: int) -> None:
        self._send_mouse(MOUSEEVENTF_WHEEL, data=int(amount) * 120 & 0xFFFFFFFF)

    def mouse_down(self, button: str) -> None:
        if button in self._held_buttons:
            return
        down, _ = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
        self._send_mouse(down)
        self._held_buttons.append(button)

    def mouse_up(self, button: str) -> None:
        _, up = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
        try:
            self._send_mouse(up)
        finally:
            if button in self._held_buttons:
                self._held_buttons.remove(button)

    # ------------------------------------------------------------ keyboard
    def _press_key_with_shift(self, key: str, stop_event=None) -> None:
        vk, needs_shift, extended = self._resolve(key)
        if needs_shift and key != "shift":
            self._raw_down("shift")
            try:
                self._send_scan(vk, extended, False)
                self._send_scan(vk, extended, True)
            finally:
                self._raw_up("shift")
        else:
            self._send_scan(vk, extended, False)
            self._send_scan(vk, extended, True)

    def key_press(self, key: str) -> None:
        self._press_key_with_shift(key)

    def hotkey(self, keys: list[str]) -> None:
        keys = [str(k) for k in keys if str(k)]
        if not keys:
            return
        needs_shift = any(self._resolve(k)[1] for k in keys)
        auto = needs_shift and "shift" not in keys and not (
            all(k in keymap.MODIFIERS for k in keys))
        pressed: list[str] = []
        try:
            if auto:
                self._raw_down("shift")
            for k in keys:
                self._raw_down(k)
                pressed.append(k)
                time.sleep(0.012)
        finally:
            for k in reversed(pressed):
                try:
                    self._raw_up(k)
                except Exception:
                    pass
            if auto:
                try:
                    self._raw_up("shift")
                except Exception:
                    pass

    def type_text(self, text: str, stop_event=None) -> None:
        text = str(text)
        for char in text:
            if _is_stopped(stop_event):
                raise Cancelled()
            if char == "\r":
                continue
            if char == "\n":
                self.key_press("enter")
                continue
            if char == "\t":
                self.key_press("tab")
                continue
            data = char.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = data[i] | (data[i + 1] << 8)
                self._send_unicode(unit)

    def key_down(self, key: str) -> None:
        key = str(key)
        if key in self._held_keys:
            return
        if keymap.is_modifier(key) and key in self._auto_shift:
            self._held_keys.append(key)
            return
        vk, needs_shift, extended = self._resolve(key)
        if needs_shift and key not in ("shift",) and "shift" not in self._held_keys:
            self._raw_down("shift")
            self._auto_shift.add(key)
        self._send_scan(vk, extended, False)
        self._held_keys.append(key)

    def key_up(self, key: str) -> None:
        key = str(key)
        if key not in self._held_keys:
            return
        try:
            vk, _, extended = self._resolve(key)
            self._send_scan(vk, extended, True)
        finally:
            try:
                self._held_keys.remove(key)
            except ValueError:
                pass
            if key in self._auto_shift:
                self._auto_shift.discard(key)
                if "shift" not in self._held_keys:
                    try:
                        self._raw_up("shift")
                    except Exception:
                        pass

    def release_all(self) -> None:
        for button in list(reversed(self._held_buttons)):
            try:
                self.mouse_up(button)
            except Exception:
                pass
        self._held_buttons.clear()
        for key in list(reversed(self._held_keys)):
            try:
                self.key_up(key)
            except Exception:
                pass
        self._held_keys.clear()
        if self._auto_shift:
            self._auto_shift.clear()
            try:
                self._raw_up("shift")
            except Exception:
                pass
