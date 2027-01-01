"""Support for the QML color picker: editable palette + desktop eyedropper.

Mirrors legacy ``ui/custom_widget/color_picker.py`` palette I/O
(``config/palette.json``, 10-column grid, right-click stores the current color)
and ``ui/custom_widget/screen_picker.py`` screen capture, but stays inside the
PySide6-only QML process (no QtWidgets / qtpy imports).

Screen capture freezes the whole virtual desktop once so the QML picker window
can sample from the frozen frame without re-capturing per mouse move.  All
coordinates crossing the boundary are logical (device-independent) desktop
pixels; sampling converts them to device pixels with the captured DPR.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from PySide6.QtCore import QRectF, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

PALETTE_PATH = Path(__file__).resolve().parent.parent / "config" / "palette.json"
DEFAULT_PALETTE = [
    "#000000", "#434343", "#6B6B6B", "#969696", "#C2C2C2",
    "#E0E0E0", "#F5F5F5", "#FFFFFF", "#FF0000", "#CC3300",
    "#FF6600", "#FF9900", "#FFCC00", "#FFFF00", "#99CC00",
    "#66CC00", "#33CC33", "#00CC66", "#009999", "#006699",
    "#0033CC", "#0000FF", "#3333FF", "#6633CC", "#9933CC",
    "#CC33CC", "#FF3399", "#FF6699", "#CC6666", "#996633",
]


def _normalize_hex(value: object) -> str | None:
    color = QColor(str(value))
    if not color.isValid():
        return None
    return color.name(QColor.NameFormat.HexRgb).upper()


def load_palette(path: str | Path = PALETTE_PATH) -> list[str]:
    """Load the user palette; fall back to the built-in default palette."""
    try:
        file_path = Path(path)
        if file_path.is_file():
            data = json.loads(file_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                colors = [
                    hex_value
                    for item in data
                    if isinstance(item, str)
                    for hex_value in (_normalize_hex(item),)
                    if hex_value is not None
                ]
                if colors:
                    return colors
    except Exception:
        pass
    return list(DEFAULT_PALETTE)


def save_palette(colors: list[str], path: str | Path = PALETTE_PATH) -> bool:
    try:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            hex_value
            for item in colors
            for hex_value in (_normalize_hex(item),)
            if hex_value is not None
        ]
        file_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception:
        return False


class DesktopScreenPicker:
    """One frozen capture of the virtual desktop, sampled in logical pixels."""

    def __init__(self) -> None:
        self.image: QImage | None = None
        self.origin_x = 0
        self.origin_y = 0
        self.dpr = 1.0
        self.preview_path = ""

    def capture(self) -> dict:
        """Grab every screen into one image; return geometry + preview URL."""
        primary = QGuiApplication.primaryScreen()
        if primary is None:
            return {}
        screens = QGuiApplication.screens()
        virtual = primary.virtualGeometry()
        if virtual.isEmpty():
            virtual = primary.geometry()
        if virtual.isEmpty():
            return {}
        dpr = float(primary.devicePixelRatio() or 1.0)
        width = max(1, int(round(virtual.width() * dpr)))
        height = max(1, int(round(virtual.height() * dpr)))
        canvas = QImage(width, height, QImage.Format.Format_RGB32)
        canvas.fill(QColor("#000000"))
        painter = QPainter(canvas)
        captured = False
        for screen in screens:
            try:
                pixmap = screen.grabWindow(0)
            except Exception:
                continue
            if pixmap is None or pixmap.isNull():
                continue
            geo = screen.geometry()
            target = QRectF(
                (geo.x() - virtual.x()) * dpr,
                (geo.y() - virtual.y()) * dpr,
                geo.width() * dpr,
                geo.height() * dpr,
            )
            painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
            captured = True
        painter.end()
        if not captured:
            return {}
        self.image = canvas
        self.origin_x = virtual.x()
        self.origin_y = virtual.y()
        self.dpr = dpr
        preview = Path(tempfile.gettempdir()) / "bt_color_picker_desktop.png"
        try:
            canvas.save(str(preview), "PNG")
            self.preview_path = str(preview)
        except Exception:
            self.preview_path = ""
        return {
            "ok": True,
            "x": self.origin_x,
            "y": self.origin_y,
            "width": virtual.width(),
            "height": virtual.height(),
            "dpr": dpr,
            "file": QUrl.fromLocalFile(self.preview_path).toString(),
        }

    def sample(self, gx: float, gy: float) -> QColor:
        """Sample the captured frame at logical desktop position (gx, gy)."""
        if self.image is None or self.image.isNull():
            return QColor()
        lx = (float(gx) - self.origin_x) * self.dpr
        ly = (float(gy) - self.origin_y) * self.dpr
        px = max(0, min(self.image.width() - 1, int(round(lx))))
        py = max(0, min(self.image.height() - 1, int(round(ly))))
        return self.image.pixelColor(px, py)
