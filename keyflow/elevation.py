"""Elevation helper: 迷路的keyflow needs an administrator token for global hooks and SendInput.

Kept free of Qt so it can run before PySide6 is imported (and unit tested).
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

ELEVATE_DISABLE_ENV = "KEYFLOW_NO_ELEVATE"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _shell_execute_runas(executable: str, params: str, cwd: str) -> int:
    shell32 = ctypes.windll.shell32
    shell32.ShellExecuteW.argtypes = [
        wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.LPCWSTR, ctypes.c_int,
    ]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    result = shell32.ShellExecuteW(None, "runas", executable, params, cwd, 1)
    if result is None:
        return 0
    # ShellExecute returns a value <= 32 on failure.
    try:
        return int(result)
    except (TypeError, ValueError):
        return 33


def _native_error(message: str, title: str = "迷路的keyflow") -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    except Exception:
        pass


def ensure_admin(*, script: Path | None = None, argv: list[str] | None = None,
                 executable: str | None = None,
                 is_admin_fn=is_admin,
                 shell_execute_fn=_shell_execute_runas,
                 message_fn=_native_error) -> bool:
    """Ensure this process is elevated.

    Returns True when the caller should exit (a new elevated process was started,
    or elevation was refused/cancelled). Returns False when already elevated or
    when elevation is disabled for development/tests.
    """
    if os.environ.get(ELEVATE_DISABLE_ENV) == "1":
        return False
    if is_admin_fn():
        return False

    script = Path(script or Path(sys.argv[0])).resolve()
    argv = list(sys.argv[1:] if argv is None else argv)
    exe = executable or str(Path(sys.executable).resolve())
    cwd = str(script.parent)
    params = subprocess.list2cmdline([str(script), *argv])
    try:
        code = shell_execute_fn(exe, params, cwd)
    except Exception as exc:  # pragma: no cover - OS specific failure
        message_fn(
            "迷路的keyflow 需要管理员权限才能录制全局键鼠并操作其他程序。\n"
            f"请求管理员权限失败：{exc}\n请右键以管理员身份运行，或在此电脑上允许 UAC。",
        )
        return True

    if code <= 32:
        message_fn(
            "迷路的keyflow 需要管理员权限才能录制全局键鼠并操作其他程序。\n"
            "请在弹出“用户账户控制”时点击“是”；如果已取消，请重新启动并允许管理员权限。",
        )
    return True
