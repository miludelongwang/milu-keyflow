"""Entry point for 迷路的keyflow."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _install_excepthook(data_dir: Path) -> None:
    def hook(exc_type, exc, tb):
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            with open(data_dir / "error.log", "a", encoding="utf-8") as f:
                f.write("".join(traceback.format_exception(exc_type, exc, tb)))
                f.write("\n")
        except Exception:
            pass
        traceback.print_exception(exc_type, exc, tb)

    sys.excepthook = hook


def _self_check() -> int:
    """Quick packaging sanity check; never runs the normal UI or asks for UAC."""
    try:
        import cv2  # noqa: F401
        import mss  # noqa: F401
        import numpy  # noqa: F401
        import pynput  # noqa: F401
        import winrt.windows.media.ocr  # noqa: F401
        from PySide6.QtWidgets import QApplication

        from keyflow.engine.ocr import WindowsOcr
        from keyflow.ui import icons
        from keyflow.ui.theme import apply_theme

        app = QApplication.instance() or QApplication([])
        apply_theme(app)
        if icons.app_icon("idle").isNull():
            raise RuntimeError("应用图标为空")
        languages = WindowsOcr.available_languages()
        print("self-check ok")
        print("Qt", QApplication.applicationName() or "ready")
        print("OCR languages", ", ".join(languages) if languages else "none")
        return 0
    except Exception as exc:
        traceback.print_exc()
        print(f"self-check failed: {exc}")
        return 1


def main() -> int:
    from keyflow.model import APP_NAME, APP_VERSION

    if "--version" in sys.argv[1:]:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    if "--self-check" in sys.argv[1:]:
        return _self_check()

    # Global input recording, hotkeys and SendInput need an administrator token
    # on Windows. Relaunch elevated before importing Qt; this process then exits.
    from keyflow.elevation import ensure_admin
    if ensure_admin(script=Path(__file__).resolve()):
        return 0

    from PySide6.QtCore import QLockFile, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    from keyflow.storage import WorkspaceStore
    from keyflow.ui.main_window import MainWindow
    from keyflow.ui.theme import apply_theme

    # Qt's default on Windows is per-monitor DPI aware v2; this keeps Win32
    # input, mss screenshots and Qt widget geometry on the same physical pixels.
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("MiluDeKeyFlow")
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app)

    root = app_root()
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    _install_excepthook(data_dir)

    # One instance owns the workspace and global hotkeys at a time.
    lock = QLockFile(str(data_dir / "keyflow.lock"))
    lock.setStaleLockTime(10000)
    if not lock.tryLock(150):
        QMessageBox.information(None, APP_NAME, f"{APP_NAME} 已经在运行了。\n请查看系统托盘或已打开的窗口。")
        return 0
    try:
        store = WorkspaceStore(data_dir)
        window = MainWindow(store)
        window.show()
    except Exception as exc:
        traceback.print_exc()
        QMessageBox.critical(None, f"{APP_NAME}无法启动", f"启动时出错：\n{exc}\n\n详细信息已写入 data/error.log。")
        return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
