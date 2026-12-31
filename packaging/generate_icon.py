"""Generate the application .ico and PNG preview from the vector brand icon.

Run from the project root with a Python that can import PySide6 and Pillow,
for example:

    set PYTHONPATH=C:\\Users\\Lenovo\\Desktop\\脚本\\KeyFlow\\.venv\\Lib\\site-packages
    C:\\Users\\Lenovo\\AppData\\Local\\Programs\\Python\\Python313\\python.exe packaging\\generate_icon.py
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from keyflow.ui.icons import render_app_icon  # noqa: E402

SIZES = [16, 24, 32, 48, 64, 128, 256]


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication([])
    _ = app
    assets = ROOT / "keyflow" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    rendered = {}
    for size in SIZES:
        image = render_app_icon(size)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise RuntimeError(f"无法渲染图标 {size}px")
        data = bytes(buffer.data())
        buffer.close()
        rendered[size] = Image.open(io.BytesIO(data)).convert("RGBA")
    ico = assets / "app.ico"
    rendered[256].save(ico, format="ICO", sizes=[(s, s) for s in SIZES])
    rendered[256].save(assets / "app_icon.png")
    # Also keep the rendered 32 px preview for quick inspection.
    rendered[32].save(assets / "app_icon_32.png")
    print(ico)
    print(assets / "app_icon.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
