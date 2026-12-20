"""Smoke test for the QML settings window.

Renders the four built-in theme variants, checks the window background reacts
to the theme bridge, verifies controller -> pcfg wiring and representative
QML bindings for every settings page, and fails on any QML loading/binding
warning.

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


PAGES = (
    ("interface", "interfacePage"),
    ("project", "projectPage"),
    ("typesetting", "typesettingPage"),
    ("config_mgmt", "appPage"),
    ("workbench_temp", "workbenchPage"),
    ("models", "modelsPage"),
    ("pipeline", "pipelinePage"),
    ("llm_profile", "llmProfilePage"),
    ("shortcuts", "shortcutsPage"),
    ("quick_menus", "quickMenusPage"),
)


def _require(condition: bool, message: str) -> bool:
    if not condition:
        print(message, file=sys.stderr)
        return False
    return True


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

    if not _require(
        ctx.project is not None
        and ctx.typesetting is not None
        and ctx.fonts is not None
        and ctx.app_settings is not None
        and ctx.workbench is not None
        and ctx.models is not None
        and ctx.pipeline is not None
        and ctx.llm is not None
        and ctx.shortcuts is not None
        and ctx.quick_menus is not None,
        "one or more page controllers were not created",
    ):
        return 1

    # ── Controller -> pcfg wiring (persist disabled) ───────────────
    old_fit = pcfg.open_image_fit_window
    ctx.controller.setFitWindow(not old_fit)
    assert pcfg.open_image_fit_window == (not old_fit)
    ctx.controller.setFitWindow(old_fit)

    old_undo = pcfg.undo_steps_limit
    ctx.controller.setUndoStepsLimit(42)
    assert pcfg.undo_steps_limit == 42
    ctx.controller.setUndoStepsLimit(old_undo)

    old_format = pcfg.imgsave_ext
    old_auto = pcfg.imgsave_auto_format
    ctx.project.setImgsaveFormat(1)
    assert pcfg.imgsave_ext == ".jpg"
    ctx.project.setImgsaveAutoFormat(True)
    assert pcfg.imgsave_auto_format is True
    ctx.project.setImgsaveAutoFormat(old_auto)
    desired_format = old_format.replace(".", "").upper()
    fmt_index = {"PNG": 0, "JPG": 1, "WEBP": 2, "JXL": 3}.get(desired_format, 0)
    ctx.project.setImgsaveFormat(fmt_index)

    old_max_font = pcfg.max_font_size
    ctx.typesetting.setMaxFontSize(321)
    assert pcfg.max_font_size == 321
    ctx.typesetting.setMaxFontSize(old_max_font)

    old_threshold = pcfg.workbench_merge_oversize_ratio
    ctx.workbench.setMergeOversizePercent(70)
    assert abs(pcfg.workbench_merge_oversize_ratio - 0.70) < 1e-6
    ctx.workbench.setMergeOversizePercent(int(round(old_threshold * 100)))

    old_ps = pcfg.drawpanel.photoshop_path
    ctx.app_settings.setPhotoshopPath("/tmp/photoshop.exe")
    assert pcfg.drawpanel.photoshop_path == "/tmp/photoshop.exe"
    ctx.app_settings.setPhotoshopPath(old_ps)

    old_load = pcfg.module.load_model_on_demand
    ctx.models.setLoadModelOnDemand(not old_load)
    assert pcfg.module.load_model_on_demand == (not old_load)
    ctx.models.setLoadModelOnDemand(old_load)

    detect_state = ctx.pipeline._stages["textdetector"]
    original_detect = pcfg.module.textdetector
    original_detect_index = detect_state.module_index
    if detect_state.keys:
        target_index = 0 if original_detect_index != 0 else 1
        if target_index < len(detect_state.keys):
            ctx.pipeline.setModule("textdetector", target_index)
            assert pcfg.module.textdetector == detect_state.keys[target_index]
            ctx.pipeline.setModule("textdetector", original_detect_index)
            assert pcfg.module.textdetector == original_detect

    old_raw = pcfg.module.model_profiles
    old_default = pcfg.module.default_profile
    profile_name = ctx.llm.profileModel.rows()[0]["name"]
    vision_before = ctx.llm.profileModel.rows()[0]["visionSupport"]
    ctx.llm.toggleVision(profile_name)
    assert pcfg.module.model_profiles != old_raw
    ctx.llm.toggleVision(profile_name)
    pcfg.module.model_profiles = old_raw
    pcfg.module.default_profile = old_default

    old_shortcuts = dict(pcfg.shortcuts or {})
    ctx.shortcuts.clearAction("prev_page")
    assert pcfg.shortcuts["prev_page"] == []
    ctx.shortcuts.resetAction("prev_page")
    assert "A" in ctx.shortcuts._get_keys("prev_page")
    pcfg.shortcuts = old_shortcuts
    ctx.shortcuts._rebuild()

    old_menus = list(pcfg.pie_menus or [])
    ctx.quick_menus.setStyleIndex(1)
    assert pcfg.pie_menus[0]["layout"] == "list"
    ctx.quick_menus.setStyleIndex(0)
    ctx.quick_menus.setDirectionIndex(1)
    assert pcfg.pie_menus[0]["direction"] == "left"
    ctx.quick_menus.setDirectionIndex(0)
    pcfg.pie_menus = old_menus

    # ── Controller -> QML binding checks ───────────────────────────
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

    # Project quality editability follows the output format / auto-format.
    quality = window.findChild(QObject, "qualityField")
    if quality is None:
        print("qualityField not found", file=sys.stderr)
        return 1
    ctx.project.setImgsaveAutoFormat(False)
    ctx.project.setImgsaveFormat(0)
    _wait(80)
    if bool(quality.property("enabled")):
        print("quality field should be disabled for PNG", file=sys.stderr)
        return 1
    ctx.project.setImgsaveFormat(1)
    _wait(80)
    if not bool(quality.property("enabled")):
        print("quality field should be enabled for JPG", file=sys.stderr)
        return 1
    ctx.project.setImgsaveFormat(fmt_index)
    ctx.project.setImgsaveAutoFormat(old_auto)

    # ── Theme rendering ─────────────────────────────────────────────
    # Animations do not tick when the window is driven by a bare QEventLoop
    # without a continuous frame loop, so turn them off for deterministic
    # theme assertions / screenshots and restore afterwards.
    old_anim_mode = ctx.controller.animationMode
    ctx.controller.setAnimationMode(3)
    _wait(120)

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

    # ── Render every page in light and dark and ensure it is visible ──
    for key, object_name in PAGES:
        window.setProperty("currentPage", key)
        _wait(120)
        page_obj = window.findChild(QObject, object_name)
        if page_obj is None:
            print(f"page {key}: {object_name} not found", file=sys.stderr)
            return 1
        if not bool(page_obj.property("visible")):
            print(f"page {key}: {object_name} is not visible", file=sys.stderr)
            return 1
        for theme_label, family, dark in (
            ("light", 0, False),
            ("dark", 0, True),
        ):
            ctx.controller.setThemeFamily(family)
            ctx.controller.setDarkMode(dark)
            _wait(120)
            image = window.grabWindow()
            if image.isNull():
                print(f"page {key} ({theme_label}): grabWindow returned null", file=sys.stderr)
                return 1
            target = out_dir / f"page-{key}-{theme_label}.png"
            if not image.save(str(target)):
                print(f"page {key}: failed to save {target}", file=sys.stderr)
                return 1
        results.append(f"page {key}: rendered light+dark")

    ctx.controller.setAnimationMode(old_anim_mode)
    ctx.controller.setThemeFamily(0)
    ctx.controller.setDarkMode(False)

    if ctx.warnings:
        print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    print("\n".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
