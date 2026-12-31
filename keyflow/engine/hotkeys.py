"""Global hotkey listener independent of window focus."""
from __future__ import annotations

import threading
import time
from typing import Callable

from .. import keymap

try:
    from pynput import keyboard as _kb
except Exception:  # pragma: no cover - depends on host
    _kb = None


class HotkeyService:
    """Register key combinations and dispatch callbacks from the listener thread.

    Bindings are keyed by canonical tokens: ('f9',) or ('ctrl', 'f1').
    """

    def __init__(self) -> None:
        self._bindings: dict[tuple[str, ...], Callable[[], None]] = {}
        self._pressed: set[str] = set()
        self._active: set[tuple[str, ...]] = set()
        self._lock = threading.RLock()
        self._listener = None
        self._started = False

    def set_bindings(self, bindings: list[tuple[tuple[str, ...], Callable[[], None]]]) -> None:
        with self._lock:
            new_map: dict[tuple[str, ...], Callable[[], None]] = {}
            for combo, callback in bindings:
                combo = tuple(combo)
                if combo and combo not in new_map:
                    new_map[combo] = callback
            self._bindings = new_map
            self._active.clear()
        if not self._started:
            self._start()

    def _start(self) -> None:
        if self._started or _kb is None:
            return
        try:
            self._listener = _kb.Listener(on_press=self._on_press, on_release=self._on_release)
            self._listener.daemon = True
            self._listener.start()
            self._started = True
        except Exception:
            self._listener = None
            self._started = False

    def available(self) -> bool:
        return _kb is not None and self._started

    def _on_press(self, key) -> None:
        name = keymap.normalize_pynput_key(key)
        if not name:
            return
        with self._lock:
            self._pressed.add(name)
            pressed = set(self._pressed)
            to_call: list[Callable[[], None]] = []
            for combo, callback in self._bindings.items():
                if combo in self._active:
                    continue
                if set(combo).issubset(pressed):
                    # A single-key binding must not also fire while modifiers
                    # are held (Ctrl+F9 is not plain F9).
                    if len(combo) == 1 and pressed != set(combo):
                        continue
                    self._active.add(combo)
                    to_call.append(callback)
        for callback in to_call:
            try:
                callback()
            except Exception:
                pass

    def _on_release(self, key) -> None:
        name = keymap.normalize_pynput_key(key)
        if not name:
            return
        with self._lock:
            self._pressed.discard(name)
            for combo in list(self._active):
                if not set(combo).issubset(self._pressed):
                    self._active.discard(combo)

    def stop(self) -> None:
        self._started = False
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
        with self._lock:
            self._pressed.clear()
            self._active.clear()
