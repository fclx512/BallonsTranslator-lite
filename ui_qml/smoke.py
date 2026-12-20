"""Offscreen smoke test for the QML settings window.

Renders the four built-in theme variants, checks the window background reacts
to the theme bridge, verifies controller -> pcfg wiring, and fails on any QML
loading/binding warning.

    .venv/Scripts/python.exe -m ui_qml.smoke --out-dir tmp/qml_spike
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import QEventLoop, QObject, QTimer


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main(argv: list[str] | None = None) -> int:
    if "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(Path("tmp") / "qml_spike"),
        help="Where to write rendered PNGs",
    )
    args = parser.parse_args(argv)

    from .app import create_qml_app
    from utils.config import pcfg

    ctx = create_qml_app(["--lang", "zh_CN"], persist=False)
    window = ctx.window
    if window is None:
        print("no QML window root object", file=sys.stderr)
        return 1
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Controller -> pcfg wiring (persist disabled by create_qml_app(persist=False)).
    old_fit = pcfg.open_image_fit_window
    ctx.controller.setFitWindow(not old_fit)
    assert pcfg.open_image_fit_window == (not old_fit)
    ctx.controller.setFitWindow(old_fit)

    # Controller -> QML binding: toggling fitWindow controls the nested row.
    sub_row = window.findChild(QObject, "fitWindowPageSwitchRow")
    if sub_row is None:
        print("fitWindowPageSwitchRow not found", file=sys.stderr)
        return 1
    ctx.controller.setFitWindow(True)
    _wait(100)
    if not bool(sub_row.property("visible")):
        print("sub-option row did not become visible", file=sys.stderr)
        return 1
    ctx.controller.setFitWindow(False)
    _wait(100)
    if bool(sub_row.property("visible")):
        print("sub-option row did not hide", file=sys.stderr)
        return 1

    results = []
    for label, family, dark in (
        ("antheia-light", 0, False),
        ("antheia-dark", 0, True),
        ("eva-light", 1, False),
        ("eva-dark", 1, True),
    ):
        ctx.controller.setThemeFamily(family)
        ctx.controller.setDarkMode(dark)
        _wait(250)
        image = window.grabWindow()
        if image.isNull():
            print(f"{label}: grabWindow returned null", file=sys.stderr)
            return 1
        target = out_dir / f"{label}.png"
        if not image.save(str(target)):
            print(f"{label}: failed to save {target}", file=sys.stderr)
            return 1
        # The sidebar occupies the left column; check the rendered corner color.
        corner = image.pixelColor(4, image.height() - 4).name()
        expected = ctx.theme.bgSidebar.name()
        if corner != expected:
            print(f"{label}: sidebar color {corner} != {expected}", file=sys.stderr)
            return 1
        results.append(f"{label}: {image.width()}x{image.height()} sidebar={corner}")

    # Nav switch should render the placeholder page without QML warnings.
    window.setProperty("currentPage", "pipeline")
    _wait(200)
    image = window.grabWindow()
    image.save(str(out_dir / "pipeline-placeholder.png"))
    results.append("pipeline-placeholder saved")

    if ctx.warnings:
        print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    print("\n".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
