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
import subprocess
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
    QDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QVBoxLayout,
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
    try:
        # Keep the Models settings page independent of this host's model cache.
        import modules as modules_mod
        from ui_qml.parity_fixture import fake_model_packages

        modules_mod.GET_MODEL_PACKAGES = fake_model_packages
    except Exception as exc:  # pragma: no cover - diagnostic only
        print(f"legacy fake model list skipped: {exc}", flush=True)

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


SETTINGS_SIZE = (1000, 700)
RUN_PIPELINE_SIZE = (480, 580)
ABOUT_SIZE = (520, 320)
NORMALIZE_BREAKS_SIZE = (460, 540)
WHOLE_BOOK_ALIGN_SIZE = (500, 540)
WORKBENCH_SIZE = (680, 580)
COLOR_PALETTE_SIZE = (560, 560)
TRANSLATION_PREP_SIZE = (760, 640)
FONT_STYLE_SIZE = (900, 640)

# Scene id -> ConfigPanel nav section key (legacy and QML share these keys).
SETTINGS_PAGE_KEYS = {
    "settings.interface": "interface",
    "settings.project": "project",
    "settings.typesetting": "typesetting",
    "settings.models": "models",
    "settings.pipeline": "pipeline",
    "settings.llm_profile": "llm_profile",
    "settings.app": "config_mgmt",
    "settings.workbench": "workbench_temp",
    "settings.shortcuts": "shortcuts",
    "settings.quick_menus": "quick_menus",
}

SKIP_SCENES = {
    "dialogs.path_reorder": (
        "legacy Path Reorder has no standalone dialog window; it is a canvas "
        "mode plus a modal QMessageBox after the stroke"
    ),
    "dialogs.pair_no_text": (
        "legacy launches the external tools/无字图配对工具.py process from the "
        "menu instead of an in-window dialog"
    ),
}


def _show_aux_window(widget: QWidget, size: tuple[int, int]) -> QWidget:
    widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    try:
        widget.setWindowOpacity(1.0)
    except Exception:
        pass
    widget.resize(*size)
    widget.show()
    widget.raise_()
    _wait(300)
    return widget


def _git_app_info() -> tuple[str, str]:
    commit = "?"
    branch = "main"
    for argv, key in (
        (["git", "rev-parse", "--short=8", "HEAD"], "commit"),
        (["git", "rev-parse", "--abbrev-ref", "HEAD"], "branch"),
    ):
        try:
            result = subprocess.run(
                argv, cwd=str(ROOT), capture_output=True, text=True, timeout=4
            )
            if result.returncode == 0 and result.stdout.strip():
                if key == "commit":
                    commit = result.stdout.strip()
                else:
                    branch = result.stdout.strip()
        except Exception:
            pass
    return commit, branch


def _setup_settings_page(win, section_key: str):
    panel = win.configPanel
    _show_aux_window(panel, SETTINGS_SIZE)
    item = panel.configNav.section_items.get(section_key)
    if item is not None:
        item.click()
        _wait(220)
    try:
        area = panel.pageStack.currentWidget()
        if hasattr(area, "verticalScrollBar"):
            area.verticalScrollBar().setValue(0)
    except Exception:
        pass
    _wait(120)
    return panel


def _setup_run_pipeline_main(win):
    dialog = win.run_pipeline_dialog
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    try:
        index = dialog.task_combo.findData("recognize")
        if index >= 0:
            dialog.task_combo.setCurrentIndex(index)
        dialog.activate_task_mode()
    except Exception:
        pass
    dialog.refresh_project_state()
    dialog.set_scope("all")
    if not dialog.isVisible():
        dialog.sync_runtime_options()
    try:
        win._sync_run_dialog_translator(dialog)
    except Exception:
        pass
    return _show_aux_window(dialog, RUN_PIPELINE_SIZE)


def _setup_about(win):
    from ui.update_checker import AboutDialog
    from utils.version import APP_VERSION

    dialog = getattr(win, "_parity_about_dialog", None)
    if dialog is None:
        commit, branch = _git_app_info()
        dialog = AboutDialog(win, version=APP_VERSION, commit=commit, branch=branch)
        win._parity_about_dialog = dialog
    return _show_aux_window(dialog, ABOUT_SIZE)


def _setup_normalize_breaks(win):
    _ensure_project(win, win._parity_project)
    try:
        win.st_manager.updateTextBlkList()
    except Exception:
        pass
    from ui.normalize_breaks_dialog import NormalizeBreaksDialog

    dialog = NormalizeBreaksDialog(win.imgtrans_proj, win.st_manager, win)
    win._parity_normalize_dialog = dialog
    return _show_aux_window(dialog, NORMALIZE_BREAKS_SIZE)


def _setup_whole_book_align(win):
    _ensure_project(win, win._parity_project)
    from ui.point_align_dialog import PointAlignDialog

    dialog = PointAlignDialog(
        win.imgtrans_proj, win.st_manager, win.canvas, win
    )
    win._parity_align_dialog = dialog
    return _show_aux_window(dialog, WHOLE_BOOK_ALIGN_SIZE)


def _setup_workbench_tool(win, task_id: str):
    _ensure_project(win, win._parity_project)
    dialog = win._workbench_tool_dialog
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    try:
        dialog.setWindowOpacity(1.0)
    except Exception:
        pass
    dialog.resize(*WORKBENCH_SIZE)
    win.open_workbench_tool(task_id)
    _wait(450)
    return dialog


def _setup_font_style_manager(win):
    _ensure_project(win, win._parity_project)
    from ui.fontstyle_manager import FontStyleManager

    dialog = QDialog(win)
    dialog.setWindowTitle(win.tr("Font Style Manager"))
    fsm = FontStyleManager(dialog)
    fsm.set_project(win.imgtrans_proj, win.st_manager)
    fsm.refresh()
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(fsm)
    win._parity_fsm_dialog = dialog
    return _show_aux_window(dialog, FONT_STYLE_SIZE)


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
    "run_pipeline.main": _setup_run_pipeline_main,
    "dialogs.about": _setup_about,
    "dialogs.normalize_breaks": _setup_normalize_breaks,
    "dialogs.whole_book_align": _setup_whole_book_align,
    "dialogs.workbench_merge": lambda win: _setup_workbench_tool(win, "merge"),
    "dialogs.workbench_simple_inpaint": lambda win: _setup_workbench_tool(
        win, "simple_inpaint"
    ),
    "dialogs.color_palette": lambda win: _setup_workbench_tool(win, "fg_palette"),
    "dialogs.translation_prep": lambda win: _setup_workbench_tool(
        win, "translation_prep"
    ),
    "dialogs.font_style_manager": _setup_font_style_manager,
}
for _scene, _section_key in SETTINGS_PAGE_KEYS.items():
    SCENES[_scene] = (
        lambda win, key=_section_key: _setup_settings_page(win, key)
    )


def _write_skip(out: Path, scene: str, reason: str) -> None:
    (out / f"{scene}.skip.json").write_text(
        json.dumps(
            {"scene": scene, "skipped": True, "reason": str(reason)},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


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


def _collect_inventory(root: QWidget) -> list[dict]:
    entries: list[dict] = []
    widgets: list[QWidget] = [root]
    widgets.extend(root.findChildren(QWidget))
    seen: set[int] = set()
    for widget in widgets:
        if id(widget) in seen:
            continue
        seen.add(id(widget))
        try:
            visible = bool(widget.isVisible())
            enabled = bool(widget.isEnabled())
            same_window = (widget is root) or (widget.window() is root)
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
            local = widget.mapTo(root, QPoint(0, 0))
            geom = widget.geometry()
            if geom.width() <= 0 or geom.height() <= 0:
                continue
            record["geometry"] = [
                local.x(),
                local.y(),
                geom.width(),
                geom.height(),
            ]
            win_rect = root.rect()
            if not win_rect.intersects(
                __import__("qtpy.QtCore", fromlist=["QRect"]).QRect(local, geom.size())
            ):
                continue
        except Exception:
            pass
        entries.append(record)

    actions: list[QAction] = []
    actions.extend(root.findChildren(QAction))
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
    shortcuts: list[QShortcut] = root.findChildren(QShortcut)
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
        print(
            "\n".join(
                list(SCENES) + [s for s in SKIP_SCENES if s not in SCENES]
            )
        )
        return 0

    requested = [s.strip() for s in args.scenes.split(",") if s.strip()]
    unknown = [
        s for s in requested if s not in SCENES and s not in SKIP_SCENES
    ]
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
        if scene in SKIP_SCENES:
            _write_skip(out, scene, SKIP_SCENES[scene])
            print(f"skipped legacy {scene}: {SKIP_SCENES[scene]}", flush=True)
            continue
        target = None
        try:
            target = SCENES[scene](win) or win
            app.processEvents()
            _wait(180)
            pixmap = target.grab()
            if pixmap.isNull():
                raise RuntimeError("grab returned null")
            shot_name = f"{scene}.png"
            pixmap.save(str(out / shot_name))
            payload = {
                "scene": scene,
                "shot": shot_name,
                "size": [target.width(), target.height()],
                "pixelSize": [pixmap.width(), pixmap.height()],
                "dpr": round(float(pixmap.devicePixelRatio()), 4),
                "inventory": _collect_inventory(target),
            }
            (out / f"{scene}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                f"captured legacy {scene} -> {out / shot_name}", flush=True
            )
        except Exception as exc:
            reason = f"capture failed: {type(exc).__name__}: {exc}"
            _write_skip(out, scene, reason)
            print(f"skipped legacy {scene}: {reason}", flush=True)
        finally:
            if target is not None and target is not win:
                try:
                    if isinstance(target, QDialog):
                        target.reject()
                    else:
                        target.hide()
                    app.processEvents()
                    _wait(120)
                except Exception:
                    pass

    sys.stdout.flush()
    sys.stderr.flush()
    # Skip Qt teardown after the PNG/JSON outputs are already on disk.
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
