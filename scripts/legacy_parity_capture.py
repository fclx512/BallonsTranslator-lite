"""Legacy PyQt6 side of the legacy-vs-QML screen parity capture.

Runs under the bundled Python (``ballontrans_pylibs_win/python.exe``) and
drives the real ``ui/mainwindow.py::MainWindow`` with the canonical fixture
project.  Use ``scripts/ui_parity.py`` to capture both stacks and diff them.

Per scene writes ``<out>/<scene>.png`` (logical 1280x820 by default), plus
``<out>/<scene>.json`` with the visible widget/action inventory (texts,
tooltips, shortcuts, geometry) for comparison against the QML side.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from scripts.test_config_sandbox import install_config_sandbox  # noqa: E402

_SANDBOX = install_config_sandbox()

from qtpy.QtCore import QEventLoop, QPoint, QTimer, Qt  # noqa: E402
from qtpy.QtGui import QAction, QFont, QShortcut  # noqa: E402
from qtpy.QtTest import QTest  # noqa: E402
from qtpy.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)

TEXT_WIDGETS = (QLabel, QAbstractButton, QLineEdit, QTextEdit, QPlainTextEdit)


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _setup_app(args):
    from qtpy.QtCore import QTranslator
    from utils import config as config_mod
    from utils import profile_manager, shared
    from utils.config import load_config, pcfg

    app = QApplication([])
    font = QFont("Microsoft YaHei UI")
    app.setFont(font)

    config_mod.save_config = lambda *a, **k: None
    profile_manager.save_config = lambda *a, **k: None
    load_config()
    pcfg.open_recent_on_startup = False
    pcfg.check_update_on_startup = False
    pcfg.display_lang = "zh_CN"
    pcfg.darkmode = bool(args.dark)
    pcfg.light_theme = "antheia-light"
    pcfg.dark_theme = "antheia-dark"
    pcfg.animation_fps = -1

    try:
        from modules.base import init_module_registries

        init_module_registries()
    except Exception as exc:  # pragma: no cover - diagnostic only
        print(f"legacy registry init skipped: {exc}", flush=True)

    translator = QTranslator()
    if translator.load("zh_CN", shared.TRANSLATE_DIR):
        app.installTranslator(translator)
        app._parity_translator = translator
    return app, pcfg


def _click_canvas(win, pos: QPoint, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.mouseClick(win.canvas.gv.viewport(), Qt.MouseButton.LeftButton, modifiers, pos)
    _wait(160)


def _click_block(win, index: int, additive: bool = False) -> None:
    items = win.st_manager.textblk_item_list
    if index >= len(items):
        return
    center = items[index].sceneBoundingRect().center()
    view_pos = win.canvas.gv.mapFromScene(center)
    _click_canvas(
        win,
        view_pos,
        Qt.KeyboardModifier.ControlModifier if additive else Qt.KeyboardModifier.NoModifier,
    )


def _ensure_project(win, project: str) -> None:
    if win.imgtrans_proj.num_pages == 0:
        win.OpenProj(project)
        _wait(600)
    _wait(250)


def _reset_modes(win) -> None:
    if win.leftBar.globalSearchChecker.isChecked():
        win.leftBar.globalSearchChecker.click()
        _wait(120)
    if win.bottomBar.texteditChecker.isChecked():
        win.bottomBar.texteditChecker.click()
        _wait(120)
    if win.bottomBar.paintChecker.isChecked():
        win.bottomBar.paintChecker.click()
        _wait(120)
    _wait(80)


def _setup_text_edit(win) -> None:
    _reset_modes(win)
    _ensure_project(win, win._parity_project)
    if not win.leftBar.showPageListLabel.isChecked():
        win.leftBar.showPageListLabel.setChecked(True)
        win.pageLabelStateChanged()
    if not win.bottomBar.texteditChecker.isChecked():
        win.bottomBar.texteditChecker.click()
    _wait(350)
    win.canvas.gv.setFocus()
    win.canvas.fitToWindow()
    _click_block(win, 0)
    if win.canvas.selected_text_items():
        win.st_manager.on_incanvas_selection_changed()
    _wait(350)


def _setup_no_selection(win) -> None:
    _setup_text_edit(win)
    win.canvas.clearSelection()
    win.st_manager.on_incanvas_selection_changed()
    _wait(250)


def _setup_multi_select(win) -> None:
    _setup_text_edit(win)
    _click_block(win, 1, additive=True)
    _wait(250)


def _setup_paint(win) -> None:
    _reset_modes(win)
    _ensure_project(win, win._parity_project)
    if not win.leftBar.showPageListLabel.isChecked():
        win.leftBar.showPageListLabel.setChecked(True)
        win.pageLabelStateChanged()
    if not win.bottomBar.paintChecker.isChecked():
        win.bottomBar.paintChecker.click()
    _wait(350)
    win.canvas.fitToWindow()
    _wait(350)


def _setup_search(win) -> None:
    _reset_modes(win)
    _ensure_project(win, win._parity_project)
    if not win.leftBar.globalSearchChecker.isChecked():
        win.leftBar.globalSearchChecker.click()
    _wait(350)
    win.canvas.fitToWindow()
    _wait(350)


def _setup_paint_tool(win, tool: str) -> None:
    _setup_paint(win)
    win.drawingPanel.setCurrentToolByName(tool)
    _wait(350)


SCENES = {
    "main.text_edit": _setup_text_edit,
    "main.no_selection": _setup_no_selection,
    "main.multi_select": _setup_multi_select,
    "main.paint": _setup_paint,
    "main.paint.inpaint": lambda win: _setup_paint_tool(win, "inpaint"),
    "main.paint.rect": lambda win: _setup_paint_tool(win, "rect"),
    "main.paint.ai": lambda win: _setup_paint_tool(win, "ai"),
    "main.search": _setup_search,
    "menus.all": _setup_text_edit,
}


def _widget_text(widget: QWidget) -> str:
    texts: list[str] = []
    try:
        # Plain text editors hold user content (block text/search query), not
        # chrome labels; skip them so label parity stays meaningful.
        if isinstance(widget, (QLabel, QAbstractButton, QLineEdit)):
            if not isinstance(widget, QLineEdit):
                value = widget.text()
            else:
                value = ""
            if value:
                texts.append(str(value).replace("&", "").strip())
        if isinstance(widget, QComboBox):
            value = widget.currentText()
            if value:
                texts.append(str(value).strip())
    except Exception:
        pass
    return " | ".join(t for t in texts if t)


def _collect_inventory(win) -> list[dict]:
    entries: list[dict] = []
    widgets: list[QWidget] = [win]
    widgets.extend(win.findChildren(QWidget))
    seen: set[int] = set()
    for widget in widgets:
        if id(widget) in seen:
            continue
        seen.add(id(widget))
        try:
            visible = bool(widget.isVisible())
            enabled = bool(widget.isEnabled())
            same_window = (widget is win) or (widget.window() is win)
        except Exception:
            continue
        if not visible or not same_window:
            continue
        record: dict = {
            "kind": "widget",
            "class": type(widget).__name__,
            "visible": visible,
            "enabled": enabled,
        }
        name = widget.objectName()
        if name:
            record["objectName"] = name
        text = _widget_text(widget)
        if text:
            record["text"] = text
        tip = widget.toolTip().strip()
        if tip:
            record["tooltip"] = tip
        if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
            placeholder = widget.placeholderText().strip()
            if placeholder:
                record["placeholderText"] = placeholder
        try:
            local = widget.mapTo(win, QPoint(0, 0))
            geom = widget.geometry()
            if geom.width() <= 0 or geom.height() <= 0:
                continue
            record["geometry"] = [
                local.x(),
                local.y(),
                geom.width(),
                geom.height(),
            ]
            win_rect = win.rect()
            if not win_rect.intersects(
                __import__("qtpy.QtCore", fromlist=["QRect"]).QRect(local, geom.size())
            ):
                continue
        except Exception:
            pass
        entries.append(record)

    actions: list[QAction] = []
    actions.extend(win.findChildren(QAction))
    for action in actions:
        try:
            if action.isSeparator():
                continue
            text = action.text().replace("&", "").strip()
            if not text:
                continue
            record = {
                "kind": "action",
                "text": text,
                "enabled": bool(action.isEnabled()),
                "visible": bool(action.isVisible()),
                "checkable": bool(action.isCheckable()),
                "checked": bool(action.isChecked()),
            }
            shortcut = action.shortcut().toString()
            if shortcut:
                record["shortcut"] = shortcut
            # QAction.toolTip() auto-strips the text's trailing ellipsis; skip
            # that synthetic duplicate and keep only genuinely custom tooltips.
            tooltip = action.toolTip().strip()
            auto_tip = text.rstrip(".…").strip()
            if tooltip and tooltip != auto_tip and tooltip != text:
                record["tooltip"] = tooltip
            entries.append(record)
        except Exception:
            continue
    shortcuts: list[QShortcut] = win.findChildren(QShortcut)
    for shortcut in shortcuts:
        try:
            keys = shortcut.key().toString()
            if not keys:
                continue
            entries.append(
                {
                    "kind": "shortcut",
                    "class": "QShortcut",
                    "sequence": keys,
                    "enabled": bool(shortcut.isEnabled()),
                    "visible": True,
                }
            )
        except Exception:
            continue
    return entries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--scenes", default=",".join(SCENES))
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=820)
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(SCENES))
        return 0

    requested = [s.strip() for s in args.scenes.split(",") if s.strip()]
    unknown = [s for s in requested if s not in SCENES]
    if unknown:
        raise SystemExit(f"unknown scenes: {', '.join(unknown)}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    app, pcfg = _setup_app(args)
    from ui.mainwindow import MainWindow

    win = MainWindow(app, pcfg, open_dir=str(Path(args.project).resolve()))
    win._parity_project = str(Path(args.project).resolve())
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.resize(args.width, args.height)
    win.show()
    app.processEvents()
    _wait(300)

    for scene in requested:
        SCENES[scene](win)
        app.processEvents()
        _wait(180)
        pixmap = win.grab()
        if pixmap.isNull():
            raise RuntimeError(f"{scene}: grab returned null")
        shot_name = f"{scene}.png"
        pixmap.save(str(out / shot_name))
        payload = {
            "scene": scene,
            "shot": shot_name,
            "size": [args.width, args.height],
            "pixelSize": [pixmap.width(), pixmap.height()],
            "dpr": round(float(pixmap.devicePixelRatio()), 4),
            "inventory": _collect_inventory(win),
        }
        (out / f"{scene}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"captured legacy {scene} -> {out / shot_name}", flush=True)

    sys.stdout.flush()
    sys.stderr.flush()
    # Skip Qt teardown after the PNG/JSON outputs are already on disk.
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
