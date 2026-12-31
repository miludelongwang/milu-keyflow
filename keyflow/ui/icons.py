"""Small bundled line-icon set rendered from inline SVG (no network needed)."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush, QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap,
)
from PySide6.QtSvg import QSvgRenderer

# Each entry is the body of a 24x24 stroke icon. Shapes follow the familiar
# Lucide/Feather vocabulary (ISC/MIT); colours are injected per render.
_PATHS: dict[str, str] = {
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    "play": '<path d="M8 5.5v13l10.5-6.5Z" fill="currentColor" stroke="none"/>',
    "pause": '<path d="M8 5v14M16 5v14" stroke-width="3"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.8" fill="currentColor" stroke="none"/>',
    "record": '<circle cx="12" cy="12" r="6.5" fill="currentColor" stroke="none"/>',
    "more": '<circle cx="5" cy="12" r="1.3" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.3" fill="currentColor" stroke="none"/>',
    "pointer": '<path d="M6 3.5 18.5 11l-5.4 1.4-2.5 5.4Z"/><path d="m13.5 13.5 5 5"/>',
    "keyboard": '<rect x="2.5" y="6" width="19" height="12" rx="2.2"/><path d="M6 10h.01M9.5 10h.01M13 10h.01M16.5 10h.01M7 14h10"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "image": '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><circle cx="8.3" cy="9.5" r="1.5"/><path d="m4 17 4.7-4.2 3.2 2.7 2.5-2.1 5.6 4.2"/>',
    "repeat": '<path d="M17 3.5 20.5 7 17 10.5"/><path d="M4 11V9a2 2 0 0 1 2-2h14"/><path d="M7 20.5 3.5 17 7 13.5"/><path d="M20 13v2a2 2 0 0 1-2 2H4"/>',
    "grip": '<circle cx="9" cy="6" r="1.1" fill="currentColor" stroke="none"/><circle cx="15" cy="6" r="1.1" fill="currentColor" stroke="none"/><circle cx="9" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="15" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="9" cy="18" r="1.1" fill="currentColor" stroke="none"/><circle cx="15" cy="18" r="1.1" fill="currentColor" stroke="none"/>',
    "trash": '<path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l.8 13h9.4l.8-13M10 11v5M14 11v5"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "chevron-right": '<path d="m9 5 7 7-7 7"/>',
    "chevron-down": '<path d="m5 9 7 7 7-7"/>',
    "settings": '<circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06-2.83 2.83-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21h-4v-.09a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06-2.83-2.83.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.55-1H3v-4h.09a1.7 1.7 0 0 0 1.55-1 1.7 1.7 0 0 0-.34-1.87l-.06-.06 2.83-2.83.06.06a1.7 1.7 0 0 0 1.87.34 1.7 1.7 0 0 0 1-1.55V3h4v.09a1.7 1.7 0 0 0 1 1.55 1.7 1.7 0 0 0 1.87-.34l.06-.06 2.83 2.83-.06.06A1.7 1.7 0 0 0 19.4 9a1.7 1.7 0 0 0 1.55 1H21v4h-.09a1.7 1.7 0 0 0-1.51 1Z"/>',
    "log": '<path d="M5 4.5h14v15H5zM8.5 9h7M8.5 12.5h7M8.5 16h4"/>',
    "x": '<path d="m6 6 12 12M18 6 6 18"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "warning": '<path d="M12 3.8 21.2 19.5H2.8Z"/><path d="M12 9.5v4.3M12 16.6h.01"/>',
    "upload": '<path d="M12 16V4M7.5 8.5 12 4l4.5 4.5M5 15v4.5h14V15"/>',
    "download": '<path d="M12 4v12M7.5 11.5 12 16l4.5-4.5M5 15v4.5h14V15"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16Z"/><path d="m13.5 6.5 4 4"/>',
    "undo": '<path d="M9 7 4 12l5 5"/><path d="M4 12h10a5 5 0 0 1 0 10h-1"/>',
    "redo": '<path d="m15 7 5 5-5 5"/><path d="M20 12H10a5 5 0 0 0 0 10h1"/>',
    "arrow-up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "arrow-down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "mouse-down": '<path d="M6 3.5 18.5 11l-5.4 1.4-2.5 5.4Z"/>',
    "mouse-up": '<path d="M6 3.5 18.5 11l-5.4 1.4-2.5 5.4Z"/>',
    "move": '<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "drag": '<path d="M5 5h5v5H5zM14 14h5v5h-5z"/><path d="M10 7.5h4a2.5 2.5 0 0 1 2.5 2.5v4"/>',
    "scroll": '<rect x="7.5" y="2.5" width="9" height="19" rx="4.5"/><path d="M12 7v4M10 9l2-2 2 2"/>',
    "hotkey": '<path d="M4 6h16v12H4z"/><path d="M7.5 10h.01M11 10h.01M14.5 10h.01M8 14h8"/>',
    "text": '<path d="M5 6h14M12 6v13M8.5 19h7"/>',
    "hold": '<path d="M8 12V6.5a1.5 1.5 0 0 1 3 0V11m0-1V5a1.5 1.5 0 0 1 3 0v6m0-4.5a1.5 1.5 0 0 1 3 0V13c0 4-2.5 7.5-6.5 7.5S8 18 6.5 15L4.8 11.5a1.6 1.6 0 0 1 2.7-1.6L8 11"/>',
    "release": '<path d="M8 12V6.5a1.5 1.5 0 0 1 3 0V11m0-1V5a1.5 1.5 0 0 1 3 0v6m0-4.5a1.5 1.5 0 0 1 3 0V13c0 4-2.5 7.5-6.5 7.5S8 18 6.5 15L4.8 11.5a1.6 1.6 0 0 1 2.7-1.6L8 11"/>',
    "wait": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "random": '<path d="M3 7h3c5 0 7 10 12 10h3M3 17h3c2 0 3.2-1.6 4.3-3.5M15 7h6M18 4l3 3-3 3M18 14l3 3-3 3"/>',
    "window": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 8h18"/>',
    "folder-open": '<path d="M3 8a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v1H3Z"/><path d="M3 11h19l-2 8H5Z"/>',
}


def _svg(name: str, color: str, stroke: float = 1.8) -> bytes:
    body = _PATHS.get(name, _PATHS["check"]).replace("currentColor", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    ).encode("utf-8")


def pixmap(name: str, color: str, size: int = 20, stroke: float = 1.8) -> QPixmap:
    scale = 2
    pm = QPixmap(QSize(size * scale, size * scale))
    pm.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(_svg(name, color, stroke)))
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pm.setDevicePixelRatio(scale)
    return pm


def icon(name: str, color: str, size: int = 20, stroke: float = 1.8) -> QIcon:
    return QIcon(pixmap(name, color, size, stroke))


def _draw_app_icon(painter: QPainter, size: float, status: str | None) -> None:
    """Draw the brand mark: a winding key that got lost on the way.

    The key ring sits at the top-right, its shaft winds down to the lower-left
    like an S-shaped road, and a warm dot marks the ring's centre.  Everything
    is vector-drawn so the same design is used for the app window, tray,
    generated .ico and installer.
    """
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    margin = size * 0.02
    radius = size * 0.225
    rect = QRectF(margin, margin, size - margin * 2, size - margin * 2)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor("#168573"))
    gradient.setColorAt(0.55, QColor("#0F6B5C"))
    gradient.setColorAt(1.0, QColor("#0A4B41"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawRoundedRect(rect, radius, radius)

    # Subtle inner rim gives the squircle a tactile edge.
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(255, 255, 255, 42), max(1.0, size * 0.018)))
    painter.drawRoundedRect(rect.adjusted(size * 0.045, size * 0.045,
                                          -size * 0.045, -size * 0.045),
                            radius * 0.82, radius * 0.82)

    # Winding key shaft.
    stroke = max(1.25, size * 0.092)
    white = QPen(QColor("#FFFFFF"), stroke, Qt.PenStyle.SolidLine,
                 Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(white)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    ring_center = QPointF(size * 0.635, size * 0.325)
    ring_radius = size * 0.122
    painter.drawEllipse(ring_center, ring_radius, ring_radius)

    shaft = QPainterPath()
    shaft.moveTo(ring_center.x() - ring_radius * 0.70, ring_center.y() + ring_radius * 0.70)
    shaft.cubicTo(size * 0.455, size * 0.485, size * 0.565, size * 0.605,
                  size * 0.345, size * 0.715)
    painter.drawPath(shaft)

    # Two key teeth near the end of the road.
    tooth = max(1.1, size * 0.078)
    painter.setPen(QPen(QColor("#FFFFFF"), tooth, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawLine(QPointF(size * 0.455, size * 0.635),
                     QPointF(size * 0.510, size * 0.745))
    painter.drawLine(QPointF(size * 0.388, size * 0.680),
                     QPointF(size * 0.443, size * 0.785))

    # Warm dot in the key ring marks the lost place.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#FFB020"))
    painter.drawEllipse(ring_center, size * 0.047, size * 0.047)

    if status is not None:
        dot_colors = {"idle": "#C9D3CD", "running": "#43D18A",
                      "paused": "#F3B64A", "recording": "#FF5A4F"}
        color = dot_colors.get(status, "#C9D3CD")
        dot_center = QPointF(size * 0.795, size * 0.795)
        dot_radius = size * 0.105
        painter.setPen(QPen(QColor("#0A4B41"), size * 0.055))
        painter.setBrush(QColor(color))
        painter.drawEllipse(dot_center, dot_radius, dot_radius)


def app_pixmap(status: str = "idle", size: int = 64) -> QPixmap:
    scale = 2
    pm = QPixmap(QSize(size * scale, size * scale))
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.scale(scale, scale)
    _draw_app_icon(painter, float(size), status)
    painter.end()
    pm.setDevicePixelRatio(scale)
    return pm


def render_app_icon(size: int = 256, status: str | None = None) -> QImage:
    """Render the brand icon at 1:1 for the release icon generator."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    _draw_app_icon(painter, float(size), status)
    painter.end()
    return image


def app_icon(status: str = "idle") -> QIcon:
    icon_ = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon_.addPixmap(app_pixmap(status, s))
    return icon_
