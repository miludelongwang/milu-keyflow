"""Frozen multi-monitor capture overlay with a large high-contrast crosshair.

Every connected display gets its own frameless window showing a frozen copy of
that display.  All windows share one state so a template can be picked on one
monitor and its search region on another.  Results are always in physical
virtual-desktop pixels, matching mss.screens[0] and SendInput coordinates.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Any

import numpy as np
from PySide6.QtCore import (
    QEventLoop, QPoint, QPointF, QRect, QRectF, Qt, QTimer,
)
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QImage, QKeyEvent,
    QPainter, QPainterPath, QPen, QPixmap, QRegion,
)
from PySide6.QtWidgets import QApplication, QWidget

from .theme import C

# ------------------------------------------------------------------ Win32 map
class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


def _physical_monitors() -> list[tuple[str, bool, tuple[int, int, int, int]]]:
    """[(device name, is_primary, (left, top, width, height))] in physical px."""
    out: list[tuple[str, bool, tuple[int, int, int, int]]] = []
    try:
        user32 = ctypes.windll.user32
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        proc_type = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
            ctypes.POINTER(wintypes.RECT), wintypes.LPARAM,
        )

        def callback(hmonitor, hdc, lprect, lparam):
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                r = info.rcMonitor
                out.append((
                    str(info.szDevice), bool(info.dwFlags & 1),
                    (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)),
                ))
            return True

        user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
    except Exception:
        pass
    return out


def capture_screen_images() -> list[tuple[Any, tuple[int, int, int, int], QImage]]:
    """Capture each Qt screen in physical pixels.

    Returns [(QScreen, physical rect, QImage)] with the primary screen first.
    Windows device names map Qt screens to physical monitor rects so mixed-DPI
    setups still get the right pixel size for each display.
    """
    try:
        import mss
        screens = list(QGuiApplication.screens())
        if not screens:
            return []
        primary = QGuiApplication.primaryScreen()
        screens.sort(key=lambda s: 0 if s is primary else 1)
        infos = _physical_monitors()
        by_name = {name.upper(): rect for name, _primary, rect in infos}
        fallback = [rect for _n, _p, rect in sorted(infos, key=lambda x: 0 if x[1] else 1)]
        result: list[tuple[Any, tuple[int, int, int, int], QImage]] = []
        with mss.mss() as sct:
            for index, screen in enumerate(screens):
                name = ""
                try:
                    name = str(screen.name() or "")
                except Exception:
                    pass
                rect = by_name.get(name.upper())
                if rect is None and index < len(fallback):
                    rect = fallback[index]
                if rect is None:
                    continue
                left, top, width, height = rect
                if width <= 0 or height <= 0:
                    continue
                try:
                    raw = np.asarray(sct.grab({
                        "left": left, "top": top, "width": width, "height": height,
                    }))
                except Exception:
                    continue
                if raw.ndim != 3 or raw.shape[0] == 0 or raw.shape[1] == 0:
                    continue
                rgb = raw[:, :, [2, 1, 0]].copy()
                h, w = rgb.shape[:2]
                image = QImage(
                    rgb.data, w, h, int(rgb.strides[0]), QImage.Format.Format_RGB888,
                ).copy()
                result.append((screen, (left, top, w, h), image))
        return result
    except Exception:
        return []


# ------------------------------------------------------------------ shared state
class _OverlayState:
    def __init__(self, mode: str):
        self.mode = mode                       # image | template | region | point
        self.phase = "template" if mode in ("image", "template") else mode
        self.template_image: QImage | None = None
        self.template_size: tuple[int, int] | None = None
        self.template_window: "_OverlayWindow | None" = None
        self.template_rect_local: QRectF | None = None
        self.windows: list["_OverlayWindow"] = []
        self.active_window: "_OverlayWindow | None" = None
        self.dragging = False
        self.result: dict[str, Any] | None = None
        self.finished = False
        self.loop: QEventLoop | None = None

    def activate_window(self, window: "_OverlayWindow | None") -> None:
        if self.finished or window is None or self.dragging:
            return
        if self.active_window is window:
            return
        self.active_window = window
        try:
            window.raise_()
            window.activateWindow()
            window.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
            window.grabKeyboard()
        except Exception:
            pass

    def phase_changed(self) -> None:
        for window in self.windows:
            window.reset_transient()

    def finish(self, result: dict[str, Any] | None) -> None:
        if self.finished:
            return
        self.finished = True
        self.result = result
        for window in self.windows:
            try:
                window.releaseKeyboard()
            except Exception:
                pass
            window.hide()
        if self.loop is not None:
            self.loop.quit()


# ------------------------------------------------------------------ cursor layer
class _CursorLayer(QWidget):
    """Transparent child: full-screen dashed crosshair and 15x10 pixel magnifier."""

    SAMPLE_W = 15
    SAMPLE_H = 10
    SEL_COL = SAMPLE_W // 2
    SEL_ROW = SAMPLE_H // 2
    CELL = 10
    PAD = 7
    HEADER_H = 19
    GAP = 3
    PANEL_W = SAMPLE_W * CELL + 2 * PAD       # 164 logical px
    PANEL_H = PAD + HEADER_H + GAP + SAMPLE_H * CELL + PAD
    DASH = 12.0
    DASH_GAP = 7.0

    def __init__(self, parent: "_OverlayWindow"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")
        self._pos: QPointF | None = None
        self._text = ""
        self._coord_font = QFont("Microsoft YaHei UI")
        self._coord_font.setPixelSize(12)
        self._coord_font.setBold(True)
        self._small_font = QFont("Microsoft YaHei UI")
        self._small_font.setPixelSize(10)
        self._parent_window = parent
        self.show()

    # ----------------------------------------------------------- invalidation
    def _panel_rect(self, pos: QPointF) -> QRect:
        x = pos.x() + 24
        y = pos.y() + 24
        if x + self.PANEL_W > self.width() - 6:
            x = pos.x() - 24 - self.PANEL_W
        if y + self.PANEL_H > self.height() - 6:
            y = pos.y() - 24 - self.PANEL_H
        x = max(6.0, min(x, self.width() - self.PANEL_W - 6))
        y = max(6.0, min(y, self.height() - self.PANEL_H - 6))
        return QRect(int(round(x)), int(round(y)), self.PANEL_W, self.PANEL_H)

    def _dirty_region(self, pos: QPointF | None) -> QRegion:
        if pos is None:
            return QRegion()
        x, y = int(round(pos.x())), int(round(pos.y()))
        region = QRegion()
        # Thin strips for the horizontal/vertical dashed lines.
        region += QRegion(0, max(0, y - 3), max(1, self.width()), 7)
        region += QRegion(max(0, x - 3), 0, 7, max(1, self.height()))
        # The magnifier and its drop shadow area.
        region += QRegion(self._panel_rect(pos).adjusted(-3, -3, 3, 3))
        return region

    def set_position(self, pos: QPointF | None, text: str = "") -> None:
        old = self._dirty_region(self._pos)
        self._pos = QPointF(pos) if pos is not None else None
        self._text = text
        new = self._dirty_region(self._pos)
        dirty = old + new
        if not dirty.isEmpty():
            self.update(dirty)

    def resizeEvent(self, event) -> None:
        self._pos = None
        super().resizeEvent(event)

    # ---------------------------------------------------------------- painting
    def _dash_segments(self, center: float, extent: float) -> list[tuple[float, float]]:
        dash, step = self.DASH, self.DASH + self.DASH_GAP
        halves = dash / 2.0
        segments: list[tuple[float, float]] = [(center - halves, center + halves)]
        left = center - halves - step
        while left + dash > 0:
            segments.append((left, left + dash))
            left -= step
        right = center + halves + step
        while right < extent:
            segments.append((right, right + dash))
            right += step
        return segments

    def _draw_crosshair(self, painter: QPainter) -> None:
        assert self._pos is not None
        x, y = self._pos.x(), self._pos.y()
        w, h = float(self.width()), float(self.height())
        h_segments = self._dash_segments(x, w)
        v_segments = self._dash_segments(y, h)
        # Thick black dashes underneath, crisp white dashes on top.
        for color, width in ((QColor(0, 0, 0, 215), 4.4), (QColor(255, 255, 255, 248), 1.8)):
            painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            for a, b in h_segments:
                a2, b2 = max(0.0, a), min(w, b)
                if b2 > a2:
                    painter.drawLine(QPointF(a2, y), QPointF(b2, y))
            for a, b in v_segments:
                a2, b2 = max(0.0, a), min(h, b)
                if b2 > a2:
                    painter.drawLine(QPointF(x, a2), QPointF(x, b2))

    def _draw_panel(self, painter: QPainter, panel: QRect) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(14, 20, 17, 246))
        painter.drawRoundedRect(QRectF(panel), 8, 8)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 135), 1))
        painter.drawRoundedRect(QRectF(panel).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

        inner = panel.adjusted(self.PAD, self.PAD, -self.PAD, -self.PAD)
        header = QRect(inner.x(), inner.y(), inner.width(), self.HEADER_H)
        painter.setFont(self._coord_font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(header, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._text)
        painter.setFont(self._small_font)
        painter.setPen(QColor(185, 200, 191))
        painter.drawText(header, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "15×10")

        grid = QRect(
            inner.x(), header.bottom() + 1 + self.GAP,
            self.SAMPLE_W * self.CELL, self.SAMPLE_H * self.CELL,
        )
        patch = self._parent_window.sample_patch(self._pos, self.SAMPLE_W, self.SAMPLE_H)
        for row in range(self.SAMPLE_H):
            for col in range(self.SAMPLE_W):
                cell = QRect(
                    grid.x() + col * self.CELL, grid.y() + row * self.CELL,
                    self.CELL, self.CELL,
                )
                color = patch[row][col]
                if color is None:
                    painter.fillRect(
                        cell,
                        QColor("#1C241F") if (row + col) % 2 == 0 else QColor("#2B342E"),
                    )
                else:
                    painter.fillRect(cell, color)
        # The whole selected row and column turn light blue. The pixel at their
        # intersection is the selected source pixel and keeps its real colour.
        highlight = QColor(148, 208, 255, 135)
        for col in range(self.SAMPLE_W):
            if col == self.SEL_COL:
                continue
            painter.fillRect(
                QRect(
                    grid.x() + col * self.CELL,
                    grid.y() + self.SEL_ROW * self.CELL,
                    self.CELL, self.CELL,
                ),
                highlight,
            )
        for row in range(self.SAMPLE_H):
            if row == self.SEL_ROW:
                continue
            painter.fillRect(
                QRect(
                    grid.x() + self.SEL_COL * self.CELL,
                    grid.y() + row * self.CELL,
                    self.CELL, self.CELL,
                ),
                highlight,
            )
        painter.setPen(QPen(QColor(10, 15, 12, 130), 1))
        for col in range(self.SAMPLE_W + 1):
            xx = grid.x() + col * self.CELL
            painter.drawLine(xx, grid.y(), xx, grid.bottom() + 1)
        for row in range(self.SAMPLE_H + 1):
            yy = grid.y() + row * self.CELL
            painter.drawLine(grid.x(), yy, grid.right() + 1, yy)
        painter.setPen(QPen(QColor(255, 255, 255, 115), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(grid.adjusted(0, 0, -1, -1))

    def paintEvent(self, event) -> None:
        if self._pos is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Keep the instruction HUD clean: the crosshair does not draw over it.
        clip = QRegion(self.rect())
        hud = self._parent_window.hud_rect()
        if not hud.isEmpty():
            clip -= QRegion(hud.adjusted(-2, -2, 2, 2))
        painter.setClipRegion(clip)
        self._draw_crosshair(painter)
        painter.setClipping(False)
        self._draw_panel(painter, self._panel_rect(self._pos))
        painter.end()


# ------------------------------------------------------------------ overlay window
class _OverlayWindow(QWidget):
    def __init__(self, screen, rect: tuple[int, int, int, int], image: QImage,
                 state: _OverlayState):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("框选屏幕")
        self.screen_info = screen
        self.physical_rect = rect
        self.origin = (rect[0], rect[1])
        self.image = image
        self._pixmap = QPixmap.fromImage(image)
        self._pixmap.setDevicePixelRatio(1.0)
        self.state = state
        self.setGeometry(screen.geometry())
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._selection: QRectF | None = None
        self._drag_start: QPointF | None = None
        self._mouse_down = False
        self._layer = _CursorLayer(self)
        self._layer.setGeometry(self.rect())

    # --------------------------------------------------------------- mapping
    def _scale(self) -> tuple[float, float]:
        w = max(1, self.width())
        h = max(1, self.height())
        return self.image.width() / w, self.image.height() / h

    def background_rect(self) -> QRectF:
        return QRectF(0, 0, self.width(), self.height())

    def physical_at(self, pos: QPointF) -> tuple[int, int]:
        sx, sy = self._scale()
        px = int(round(pos.x() * sx))
        py = int(round(pos.y() * sy))
        px = max(0, min(self.image.width(), px))
        py = max(0, min(self.image.height(), py))
        return self.origin[0] + px, self.origin[1] + py

    def physical_local_rect(self, rect: QRectF) -> tuple[int, int, int, int]:
        sx, sy = self._scale()
        x = int(round(rect.x() * sx))
        y = int(round(rect.y() * sy))
        w = int(round(rect.width() * sx))
        h = int(round(rect.height() * sy))
        x = max(0, min(self.image.width(), x))
        y = max(0, min(self.image.height(), y))
        w = max(0, min(self.image.width() - x, w))
        h = max(0, min(self.image.height() - y, h))
        return x, y, w, h

    def _clamp_pos(self, pos: QPointF) -> QPointF:
        return QPointF(
            max(0.0, min(float(self.width()), pos.x())),
            max(0.0, min(float(self.height()), pos.y())),
        )

    # -------------------------------------------------------------- lifecycle
    def reset_transient(self) -> None:
        self._selection = None
        self._drag_start = None
        self._mouse_down = False
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._layer.setGeometry(self.rect())
        self._layer.raise_()
        local = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(local):
            self._update_cursor(QPointF(local))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_layer"):
            self._layer.setGeometry(self.rect())

    # ---------------------------------------------------------------- events
    def enterEvent(self, event) -> None:
        if not self.state.dragging:
            self.state.activate_window(self)
        local = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(local):
            self._update_cursor(QPointF(local))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._layer.set_position(None, "")
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.state.finish(None)
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.state.phase == "region":
                if self.state.mode == "image":
                    self.state.finish({"image": self.state.template_image, "region": None})
                else:
                    self.state.finish({"region": None})
                return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = self._clamp_pos(event.position())
        self.state.activate_window(self)
        if self.state.mode == "point":
            self.state.finish({"point": self.physical_at(pos)})
            return
        if self.state.phase in ("template", "region"):
            self._mouse_down = True
            self.state.dragging = True
            self._drag_start = pos
            self._selection = QRectF(pos, pos)
            self._layer.set_position(pos, self._cursor_text(pos))
            self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = self._clamp_pos(event.position())
        if self._mouse_down and self._drag_start is not None:
            self._selection = QRectF(self._drag_start, pos).normalized()
            self.update()
        self._update_cursor(pos)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._mouse_down:
            return
        self._mouse_down = False
        self.state.dragging = False
        rect = self._selection
        if rect is None or rect.width() < 4 or rect.height() < 4:
            self._selection = None
            self.update()
            return
        px, py, pw, ph = self.physical_local_rect(rect)
        if pw < 3 or ph < 3:
            self._selection = None
            self.update()
            return
        if self.state.phase == "template":
            crop = self.image.copy(px, py, pw, ph)
            if self.state.mode == "template":
                self.state.finish({"image": crop, "size": (pw, ph)})
                return
            self.state.template_image = crop
            self.state.template_size = (pw, ph)
            self.state.template_window = self
            self.state.template_rect_local = QRectF(rect)
            self.state.phase = "region"
            self.state.phase_changed()
            return
        region = [self.origin[0] + px, self.origin[1] + py, pw, ph]
        if self.state.mode == "image":
            self.state.finish({"image": self.state.template_image, "region": region})
        else:
            self.state.finish({"region": region})

    # ---------------------------------------------------------------- cursor
    def _cursor_text(self, pos: QPointF) -> str:
        px, py = self.physical_at(pos)
        return f"{px}, {py}"

    def _update_cursor(self, pos: QPointF) -> None:
        clamped = self._clamp_pos(pos)
        self._layer.set_position(clamped, self._cursor_text(clamped))

    def sample_patch(self, pos: QPointF | None, cols: int = 15,
                     rows: int = 10) -> list[list[QColor | None]]:
        """Physical pixels of the frozen monitor image around the pointer."""
        if pos is None or self.image.isNull():
            return [[None] * cols for _ in range(rows)]
        sx, sy = self._scale()
        iw, ih = self.image.width(), self.image.height()
        px = max(0, min(iw - 1, int(round(pos.x() * sx))))
        py = max(0, min(ih - 1, int(round(pos.y() * sy))))
        x0 = px - cols // 2
        y0 = py - rows // 2
        patch: list[list[QColor | None]] = []
        for row in range(rows):
            yy = y0 + row
            line: list[QColor | None] = []
            for col in range(cols):
                xx = x0 + col
                if 0 <= xx < iw and 0 <= yy < ih:
                    line.append(self.image.pixelColor(xx, yy))
                else:
                    line.append(None)
            patch.append(line)
        return patch

    # ----------------------------------------------------------------- paint
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.drawPixmap(self.rect(), self._pixmap)
        painter.fillRect(self.rect(), QColor(8, 16, 12, 78))

        phase = self.state.phase
        if self._selection is not None and phase in ("template", "region"):
            self._dim_outside(painter, self._selection)
            color = QColor(C["primary"]) if phase == "template" else QColor(C["warning"])
            fill = QColor(color)
            fill.setAlpha(38)
            painter.fillRect(self._selection, fill)
            painter.setPen(QPen(color, 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._selection)
            self._draw_size_tag(painter, self._selection, color)

        if (phase == "region" and self is self.state.template_window
                and self.state.template_rect_local is not None):
            rect = self.state.template_rect_local
            painter.setPen(QPen(QColor("#5EE0B0"), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            self._tag(painter, rect.topLeft() + QPointF(0, -26), "识别图片", QColor("#146B5A"))

        self._draw_hud(painter)

    @staticmethod
    def _dim_outside(painter: QPainter, rect: QRectF) -> None:
        path = QPainterPath()
        path.addRect(QRectF(0, 0, 100000, 100000))
        inner = QPainterPath()
        inner.addRect(rect)
        painter.fillPath(path.subtracted(inner), QColor(4, 10, 8, 110))

    def _draw_size_tag(self, painter: QPainter, rect: QRectF, color: QColor) -> None:
        sx, sy = self._scale()
        text = f"{int(round(rect.width() * sx))} × {int(round(rect.height() * sy))}"
        self._tag(painter, rect.bottomRight() + QPointF(0, 6), text, color)

    def _tag(self, painter: QPainter, pos: QPointF, text: str, color: QColor) -> None:
        painter.save()
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        tw = metrics.horizontalAdvance(text) + 14
        th = 22.0
        x = min(max(6.0, pos.x()), self.width() - tw - 6)
        y = min(max(6.0, pos.y()), self.height() - th - 6)
        box = QRectF(x, y, tw, th)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _hud_texts(self) -> tuple[str, str]:
        phase = self.state.phase
        if phase == "point":
            return "拾取屏幕位置", "在任意屏幕单击选择坐标    ·    Esc 取消"
        if phase == "template":
            return "框选要识别的图像", "在任意屏幕拖动框选    ·    多屏都可以选    ·    Esc 取消"
        if self.state.mode == "image":
            return "框选查找范围", "在任意屏幕拖动框选    ·    Enter 使用全部屏幕    ·    Esc 取消"
        return "框选识别范围", "在任意屏幕拖动框选    ·    Enter 使用全部屏幕    ·    Esc 取消"

    def _hud_box(self) -> tuple[str, str, QRectF]:
        title, hint = self._hud_texts()
        title_font = QFont("Microsoft YaHei UI")
        title_font.setPixelSize(15)
        title_font.setBold(True)
        hint_font = QFont("Microsoft YaHei UI")
        hint_font.setPixelSize(12)
        title_w = QFontMetrics(title_font).horizontalAdvance(title)
        hint_w = QFontMetrics(hint_font).horizontalAdvance(hint)
        box_w = min(float(self.width() - 24), max(title_w, hint_w) + 36.0)
        box = QRectF((self.width() - box_w) / 2, 24, box_w, 72)
        return title, hint, box

    def hud_rect(self) -> QRect:
        if self.width() <= 0 or self.height() <= 0:
            return QRect()
        _title, _hint, box = self._hud_box()
        return box.toAlignedRect().adjusted(-3, -3, 3, 3)

    def _draw_hud(self, painter: QPainter) -> None:
        title, hint, box = self._hud_box()
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(20, 28, 24, 234))
        painter.drawRoundedRect(box, 12, 12)
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(15)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(QRectF(box.x(), box.y() + 10, box.width(), 24),
                         Qt.AlignmentFlag.AlignCenter, title)
        font.setPixelSize(12)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#C9D8D0"))
        painter.drawText(QRectF(box.x(), box.y() + 39, box.width(), 22),
                         Qt.AlignmentFlag.AlignCenter, hint)
        painter.restore()

    def closeEvent(self, event) -> None:
        if not self.state.finished:
            self.state.finish(None)
        event.accept()


# ------------------------------------------------------------------ public API
def capture_with_overlay(parent_window, mode: str,
                         template_size: tuple[int, int] | None = None) -> dict[str, Any] | None:
    """Hide the main window, freeze all screens, then restore the window."""
    was_visible = parent_window.isVisible()
    if was_visible:
        parent_window.hide()
    QApplication.processEvents()
    time.sleep(0.16)
    QApplication.processEvents()

    state = _OverlayState(mode)
    loop = QEventLoop()
    state.loop = loop
    try:
        sources = capture_screen_images()
        if not sources:
            return None
        for screen, rect, image in sources:
            window = _OverlayWindow(screen, rect, image, state)
            state.windows.append(window)
        for window in state.windows:
            window.show()
            window.raise_()
        # Start keyboard focus on the screen under the pointer (or the primary one).
        cursor_pos = QCursor.pos()
        initial = state.windows[0]
        for window in state.windows:
            if window.geometry().contains(cursor_pos):
                initial = window
                break
        QTimer.singleShot(0, lambda w=initial: state.activate_window(w))
        loop.exec()
        return state.result
    finally:
        for window in state.windows:
            try:
                window.releaseKeyboard()
            except Exception:
                pass
            try:
                window.close()
                window.deleteLater()
            except Exception:
                pass
        state.windows = []
        if was_visible:
            parent_window.showNormal()
            parent_window.raise_()
            parent_window.activateWindow()
        QApplication.processEvents()
