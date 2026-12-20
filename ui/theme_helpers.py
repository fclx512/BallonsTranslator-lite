"""Theme-aware color helpers."""

from qtpy.QtGui import QColor

from utils.config import pcfg


def is_dark_theme() -> bool:
    return pcfg.darkmode


def shortcut_styles() -> dict:
    """Return a dict of stylesheet strings for ShortcutEditor widgets.
    Colors adapt to current theme (light/dark).
    """
    dark = is_dark_theme()
    if dark:
        return {
            "pill_bg": "#2e2e33",
            "pill_text": "#e0e0e0",
            "pill": "_ShortcutPill { background: #2e2e33; border-radius: 4px; padding: 1px 2px; }",
            "card_bg": "#242427",
            "name_clr": "#e0e0e0",
            "btn_clr": "#8a8a90",
            "btn_hvr": "#ececec",
            "close_clr": "#8a8a90",
            "close_hvr": "#e06c66",
            "close_hvr_bg": "rgba(224,108,102,0.2)",
            "add_bdr": "#3a3a3f",
            "add_clr": "#a0a0a6",
            "add_hvr_bdr": "#8a8a90",
            "add_hvr_clr": "#ececec",
            "place_clr": "#8a8a90",
            "reset_hvr": "#ececec",
            "header_clr": "#e0e0e0",
            "disabled_clr": "#6e6e74",
            "disabled_bg": "#242427",
            "conflict_pill_bg": "#7d2b2b",
            "conflict_pill_text": "#ffd9d9",
        }
    else:
        return {
            "pill_bg": "#ececec",
            "pill_text": "#3a3a3a",
            "pill": "_ShortcutPill { background: #ececec; border-radius: 4px; padding: 1px 2px; }",
            "card_bg": "#f5f5f5",
            "name_clr": "#1f1f1f",
            "btn_clr": "#6b6b6b",
            "btn_hvr": "#1f1f1f",
            "close_clr": "#8a8a8a",
            "close_hvr": "#c94a43",
            "close_hvr_bg": "rgba(201,74,67,0.15)",
            "add_bdr": "#b0b0b0",
            "add_clr": "#6b6b6b",
            "add_hvr_bdr": "#8a8a8a",
            "add_hvr_clr": "#1f1f1f",
            "place_clr": "#9a9a9a",
            "reset_hvr": "#1f1f1f",
            "header_clr": "#1f1f1f",
            "disabled_clr": "#a3a3a3",
            "disabled_bg": "#ececec",
            "conflict_pill_bg": "#c94a43",
            "conflict_pill_text": "#ffffff",
        }


def scrollbar_colors():
    """Return QColor values for scrollbar groove and handle from active theme."""
    from ui.misc import get_theme_color

    groove = get_theme_color(key="@scrollBarBackground")
    handle = get_theme_color(key="@scrollBarColor")
    return groove, handle


def slider_colors():
    """Return color values for custom slider widgets."""
    dark = is_dark_theme()
    if dark:
        # Handle outer, groove
        return QColor(46, 46, 50), QColor(255, 255, 255, 115)
    else:
        return QColor(230, 230, 230), QColor(0, 0, 0, 100)
