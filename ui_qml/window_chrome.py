"""Native Windows window-chrome helpers for the PySide6/QML shell.

The main window is frameless (``Qt.Window | Qt.FramelessWindowHint``), so the
compositor does not draw the usual drop shadow / rounded corners.  On Windows
this module enables the DWM frame (1px extended frame => drop shadow) and asks
Windows 11 for rounded corners.  Every failure is swallowed and reported as
``False`` so callers can run the same code on Linux/macOS/offscreen.

Usage from the host (``ui_qml/main_window_demo.py``)::

    window.show()
    enable_window_shadow(window)

Call it after the window has been shown (or at least after ``winId()`` exists)
so the DWM attributes land on the final HWND.  The QML window must not set
``Qt.NoDropShadowWindowHint``; opaque ``color`` is fine, no translucent
background is required.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_ROUND = 2


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def _is_windows_platform() -> bool:
    """True only for a real Windows QPA platform (not offscreen/minimal)."""
    if sys.platform != "win32":
        return False
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is None:
            return False
        return QGuiApplication.platformName().lower() == "windows"
    except Exception:
        return False


def _dwm_api() -> Any:
    dwmapi = ctypes.WinDLL("dwmapi")
    dwmapi.DwmExtendFrameIntoClientArea.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_MARGINS),
    ]
    dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
    dwmapi.DwmSetWindowAttribute.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
    return dwmapi


def _hwnd_of(window: Any) -> int:
    try:
        win_id = window.winId()
    except Exception:
        return 0
    try:
        return int(win_id)
    except Exception:
        return 0


def enable_window_shadow(window: Any) -> bool:
    """Enable DWM drop shadow (and Win11 rounded corners) on ``window``.

    Returns ``True`` when ``DwmExtendFrameIntoClientArea`` succeeds, ``False``
    on non-Windows, offscreen/no-HWND targets, or any DWM/ctypes failure.  It
    never raises.  Safe to call repeatedly.
    """
    try:
        if window is None or not _is_windows_platform():
            return False
        hwnd = _hwnd_of(window)
        if not hwnd:
            return False
        dwmapi = _dwm_api()
        margins = _MARGINS(1, 1, 1, 1)
        result = dwmapi.DwmExtendFrameIntoClientArea(
            ctypes.c_void_p(hwnd), ctypes.byref(margins)
        )
        if result != 0:
            return False
        # Windows 11 rounded corners; harmless failure on older systems.
        try:
            preference = ctypes.c_int(_DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(_DWMWA_WINDOW_CORNER_PREFERENCE),
                ctypes.byref(preference),
                ctypes.c_uint(ctypes.sizeof(preference)),
            )
        except Exception:
            pass
        return True
    except Exception:
        return False
