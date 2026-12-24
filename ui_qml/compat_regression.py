"""QML ↔ legacy/upstream project compatibility regression.

Pins the project JSON contract between the PySide6/QML controller and the
legacy/upstream data layer (``utils.fontformat.FontFormat``,
``utils.text_effects``, ``utils.proj_imgtrans.ProjImgTrans``,
``utils.textblock.TextBlock``):

1. a legacy/upstream-style project (shared typing fields + fork fields +
   unknown/upstream-only fields) is opened by the QML controller;
2. one shared field (block font size) is edited and the project is saved;
3. the saved JSON keeps every shared field semantically intact, leaves
   untouched blocks byte-semantically unchanged, keeps fork-only and
   unknown/upstream-only fields, and re-loads identically in QML;
4. the bundled legacy interpreter opens the QML-saved JSON through
   ``ProjImgTrans.load_from_dict`` → ``TextBlock`` and reads the same values.

Run from the repo root:

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe \
        -m ui_qml.compat_regression
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.test_config_sandbox import install_config_sandbox

install_config_sandbox()

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402

from utils.fontformat import FontFormat  # noqa: E402

from .main_window_controller import MainWindowController  # noqa: E402
from .theme_bridge import ThemeBridge  # noqa: E402

PAGE = "page_001.png"
BUBBLE_GROUP = "0123456789abcdef0123456789abcdef"


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _fontformat(**overrides) -> dict:
    """Serialize a legacy ``FontFormat`` so the fixture is legacy-canonical."""
    ffmt = FontFormat(**overrides)
    return ffmt.to_serializable_dict()


def _effect_stack() -> dict:
    return {
        "overall_opacity": 0.88,
        "effects": [
            {
                "effect_type": "shadow",
                "enabled": True,
                "opacity": 0.7,
                "blend_mode": "multiply",
                "shadow_type": "drop",
                "paint": {"paint_type": "solid", "color": [10, 20, 30]},
                "angle": 45.0,
                "distance": 0.12,
                "blur": 0.2,
                "spread": 0.05,
            },
            {
                "effect_type": "stroke",
                "enabled": True,
                "opacity": 0.9,
                "blend_mode": "normal",
                "width": 0.18,
                "position": "outside",
                "paint": {"paint_type": "solid", "color": [240, 230, 220]},
            },
            {
                "effect_type": "stroke",
                "enabled": True,
                "opacity": 0.75,
                "blend_mode": "multiply",
                "width": 0.12,
                "position": "center",
                "paint": {"paint_type": "solid", "color": [200, 50, 50]},
            },
            {
                "effect_type": "stroke",
                "enabled": True,
                "opacity": 0.65,
                "blend_mode": "screen",
                "width": 0.08,
                "position": "inside",
                "paint": {"paint_type": "solid", "color": [20, 60, 200]},
            },
            {
                "effect_type": "glow",
                "enabled": True,
                "opacity": 0.6,
                "blend_mode": "screen",
                "glow_type": "outer",
                "paint": {"paint_type": "solid", "color": [255, 200, 0]},
                "size": 0.25,
                "spread": 0.1,
            },
            {"effect_type": "hollow", "enabled": True},
            {
                "effect_type": "text_fill",
                "enabled": True,
                "opacity": 0.9,
                "blend_mode": "multiply",
                "paint": {
                    "paint_type": "linear_gradient",
                    "stops": [
                        {"position": 0.0, "color": [255, 0, 0], "opacity": 1.0},
                        {"position": 0.5, "color": [0, 255, 0], "opacity": 0.9},
                        {"position": 1.0, "color": [0, 0, 255], "opacity": 1.0},
                    ],
                    "angle": 90.0,
                    "scale": 1.25,
                },
            },
            {
                "effect_type": "filter",
                "enabled": True,
                "filter_id": "builtin:noise",
                "schema_version": 2,
                "params": {"amount": 0.35, "seed": 7},
            },
            {
                # Upstream-only effect this build does not render.
                "effect_type": "synthetic_bold",
                "enabled": True,
                "x": 0.05,
                "y": 0.02,
                "strength": 0.3,
            },
        ],
    }


def _transform_stack() -> list[dict]:
    return [
        {
            "transform_type": "projective",
            "horizontal_scale": 1.1,
            "vertical_scale": 0.9,
            "horizontal_slant": 0.05,
            "vertical_slant": -0.04,
            "rotation_x": 3.0,
            "rotation_y": -2.0,
            "rotation_z": 6.0,
            "perspective": 0.1,
        },
        {"transform_type": "bend", "bend": 0.25},
        {
            "transform_type": "sine",
            "frequency_x": 3,
            "frequency_y": 1,
            "phase_x": 0.25,
            "phase_y": 0.5,
            "amplitude_x": 0.08,
            "amplitude_y": 0.06,
        },
        {
            "transform_type": "grid",
            "horizontal_divisions": 2,
            "vertical_divisions": 2,
            "interpolation": "bilinear",
            "control_points": [
                [0.0, 0.0],
                [0.5, 0.05],
                [1.0, 0.0],
                [0.05, 0.5],
                [0.5, 0.55],
                [0.95, 0.5],
                [0.0, 1.0],
                [0.5, 0.95],
                [1.0, 1.0],
            ],
        },
    ]


def _build_fixture(project_dir: Path) -> dict:
    fontformat = _fontformat(
        font_family="Noto Serif CJK SC",
        font_size=30.0,
        frgb=[17, 34, 51],
        stroke_color_custom=True,
        underline=True,
        strikeout=True,
        italic=True,
        alignment=1,
        vertical_alignment=2,
        vertical=True,
        standard_vertical_roman_alignment=False,
        font_weight=600,
        line_spacing=1.35,
        letter_spacing=1.08,
        ligature_common="enabled",
        ligature_discretionary="disabled",
        ligature_contextual="enabled",
        oldstyle_nums="enabled",
        line_spacing_type=1,
        glyph_slant_angle=4.5,
        text_effects=_effect_stack(),
        text_transform=_transform_stack(),
    )
    fontformat["unknown_fontformat_key"] = {"keep": [1, 2]}

    untouched_ff = _fontformat(
        font_family="SimSun",
        font_size=22.0,
        frgb=[60, 70, 80],
        alignment=0,
    )

    bubble = {
        "shape": "ellipse",
        "corner": 12.5,
        "fill": "#112233",
        "alpha": 180,
        "border": True,
        "border_width": 6.5,
        "border_color": "#445566",
        "tail": {"angle": 30.0, "length": 0.5, "width": 0.25},
        "region": [30.0, 50.0, 300.0, 220.0],
    }
    bubble_shape = {
        "frame": [40.0, 60.0, 320.0, 240.0],
        "nodes": [
            [0.0, 0.0, 0.0, 0.0, 0.1, 0.05],
            [1.0, 0.0, 0.9, 0.05, 1.0, 0.1],
            [1.0, 1.0, 1.0, 0.9, 0.95, 1.0],
            [0.0, 1.0, 0.05, 0.95, 0.0, 0.9],
        ],
    }

    base_style_ff = _fontformat(
        font_family="Noto Serif CJK SC",
        font_size=30.0,
        frgb=[17, 34, 51],
        vertical=True,
    )

    edited_block = {
        "xyxy": [40, 60, 360, 300],
        "angle": 5,
        "text": ["こんにちは、", "元気ですか？"],
        "translation": "旧译文",
        "rich_text": (
            '<p style="text-align:center">旧译文'
            "<ruby>漢字<rt>かんじ</rt></ruby></p>"
        ),
        "lines": [
            [[40, 60], [360, 60], [360, 300], [40, 300]],
            [[50, 70], [350, 70], [350, 280], [50, 280]],
        ],
        "merged": True,
        "det_model": "ysg",
        "_detected_font_size": 31.5,
        "_source_font_size": 29.25,
        "src_is_vertical": True,
        "text_layout_version": 1,
        "tags": {
            "ocr_low_conf": {"source": "program", "score": 0.42},
            "legacy_note": {"source": "manual", "text": "keep"},
        },
        "bubble": bubble,
        "bubble_shape": bubble_shape,
        "bubble_layout": True,
        "bubble_group": BUBBLE_GROUP,
        "text_alpha_mask": {
            "width": 4,
            "height": 4,
            "data": [0, 128, 255, 64],
        },
        "unknown_block_key": {"keep": "yes"},
        "fontformat": fontformat,
    }
    untouched_block = {
        "xyxy": [420, 620, 700, 860],
        "angle": 0,
        "text": ["Second block"],
        "translation": "第二块",
        "rich_text": "",
        "lines": [[[420, 620], [700, 620], [700, 860], [420, 860]]],
        "merged": False,
        "det_model": None,
        "_detected_font_size": -1,
        "_source_font_size": None,
        "src_is_vertical": False,
        "text_layout_version": 1,
        "unknown_block_key": {"keep": "second"},
        "fontformat": untouched_ff,
    }

    return {
        "directory": str(project_dir.resolve()),
        "pages": {PAGE: [edited_block, untouched_block]},
        "current_img": PAGE,
        "image_info": {PAGE: {"finish_code": 3, "width": 800, "height": 1000}},
        "base_styles": [
            {"name": "正文样式", "fontformat": base_style_ff},
        ],
        "fg_palette": [
            {"rgb": [12, 34, 56], "role": "A"},
            {"rgb": [200, 100, 50], "role": "B", "source": "manual"},
        ],
        "fg_palette_seq": 2,
        "unknown_project_key": {"keep": [1, 2, 3], "nested": {"a": True}},
    }


def _write_image(path: Path, width: int, height: int) -> None:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#f8f6f0"))
    if not image.save(str(path), "PNG"):
        raise RuntimeError(f"could not write fixture image: {path}")


def _create_project(root: Path) -> tuple[Path, Path, dict]:
    project_dir = root / "project"
    project_dir.mkdir(parents=True, exist_ok=True)
    _write_image(project_dir / PAGE, 800, 1000)
    raw = _build_fixture(project_dir)
    canonical = json.loads(json.dumps(raw, ensure_ascii=False))
    json_path = project_dir / "imgtrans_compat.json"
    json_path.write_text(
        json.dumps(canonical, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return project_dir, json_path, canonical


_LEGACY_READER = r'''
import json
import os
import sys
from dataclasses import asdict

root, json_path, out_path = sys.argv[1:4]
sys.path.insert(0, root)
os.chdir(root)
os.environ["QT_API"] = "pyqt6"
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from scripts.test_config_sandbox import install_config_sandbox

install_config_sandbox()

from utils.proj_imgtrans import ProjImgTrans

with open(json_path, "r", encoding="utf-8") as handle:
    data = json.load(handle)

proj = ProjImgTrans()
proj.directory = os.path.dirname(json_path)
proj.load_from_dict(data)

blocks = []
for blk in proj.pages.get("page_001.png", []):
    ff = blk.fontformat
    shape = blk.bubble_shape
    blocks.append(
        {
            "xyxy": [float(v) for v in blk.xyxy],
            "angle": blk.angle,
            "text": list(blk.text),
            "translation": blk.translation,
            "rich_text": blk.rich_text,
            "lines": blk.lines,
            "merged": bool(blk.merged),
            "det_model": blk.det_model,
            "detected_font_size": float(blk._detected_font_size),
            "source_font_size": blk._source_font_size,
            "src_is_vertical": blk.src_is_vertical,
            "tags": blk.tags,
            "bubble": blk.bubble,
            "bubble_shape": (
                None
                if shape is None
                else {
                    "frame": [float(v) for v in shape.frame],
                    "nodes": [[float(v) for v in node] for node in shape.nodes],
                }
            ),
            "bubble_layout": bool(blk.bubble_layout),
            "bubble_group": blk.bubble_group,
            "fontformat": {
                "font_family": ff.font_family,
                "font_size": float(ff.font_size),
                "frgb": list(ff.frgb),
                "srgb": list(ff.srgb),
                "stroke_width": float(ff.stroke_width),
                "stroke_color_custom": bool(ff.stroke_color_custom),
                "italic": bool(ff.italic),
                "underline": bool(ff.underline),
                "strikeout": bool(ff.strikeout),
                "alignment": int(ff.alignment),
                "vertical": bool(ff.vertical),
                "vertical_alignment": int(ff.vertical_alignment),
                "standard_vertical_roman_alignment": bool(
                    ff.standard_vertical_roman_alignment
                ),
                "font_weight": ff.font_weight,
                "line_spacing": float(ff.line_spacing),
                "letter_spacing": float(ff.letter_spacing),
                "ligature_common": ff.ligature_common,
                "ligature_discretionary": ff.ligature_discretionary,
                "ligature_contextual": ff.ligature_contextual,
                "oldstyle_nums": ff.oldstyle_nums,
                "line_spacing_type": int(ff.line_spacing_type),
                "glyph_slant_angle": float(ff.glyph_slant_angle),
                "opacity": float(ff.opacity),
                "text_effects": ff.text_effects.to_serializable_dict(),
                "text_transform": [
                    asdict(transform) for transform in ff.text_transform
                ],
            },
        }
    )

payload = {
    "page_keys": sorted(proj.pages.keys()),
    "blocks": blocks,
    "base_styles": [style.to_dict() for style in proj.base_styles],
    "fg_palette": proj.fg_palette,
    "fg_palette_seq": proj.fg_palette_seq,
}
with open(out_path, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, ensure_ascii=False)
'''


def _run_legacy_reader(
    legacy_python: Path, json_path: Path, out_path: Path
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["QT_API"] = "pyqt6"
    env["QT_QPA_PLATFORM"] = "offscreen"
    return subprocess.run(
        [
            str(legacy_python),
            "-c",
            _LEGACY_READER,
            str(ROOT),
            str(json_path),
            str(out_path),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--legacy-python",
        default=str(ROOT / "ballontrans_pylibs_win" / "python.exe"),
    )
    args = parser.parse_args(argv)

    if "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    checks: list[tuple[str, bool]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        checks.append((name, bool(condition)))
        print(
            ("PASS " if condition else "FAIL ")
            + name
            + (f": {detail}" if detail else "")
        )

    tmp_root = Path(tempfile.mkdtemp(prefix="qml_compat_", dir=str(ROOT / "tmp")))
    controller: MainWindowController | None = None
    reloaded: MainWindowController | None = None
    try:
        project_dir, json_path, fixture = _create_project(tmp_root)
        expected = copy.deepcopy(fixture)
        expected["pages"][PAGE][0]["fontformat"]["font_size"] = 36.0

        controller = MainWindowController(ThemeBridge(), persist=False)
        opened = controller.load_project(str(json_path))
        _wait(120)
        check("QML controller opens legacy fixture", opened)
        check(
            "fixture contains shared, fork-only and unknown fields",
            fixture["pages"][PAGE][0]["unknown_block_key"] == {"keep": "yes"}
            and fixture["pages"][PAGE][0]["text_alpha_mask"]
            == {"width": 4, "height": 4, "data": [0, 128, 255, 64]}
            and fixture["pages"][PAGE][0]["fontformat"]["unknown_fontformat_key"]
            == {"keep": [1, 2]}
            and fixture["unknown_project_key"] == {"keep": [1, 2, 3], "nested": {"a": True}}
            and fixture["base_styles"]
            and fixture["fg_palette"][1].get("source") == "manual"
            and any(
                effect["effect_type"] == "synthetic_bold"
                for effect in fixture["pages"][PAGE][0]["fontformat"]["text_effects"]["effects"]
            ),
        )

        controller.selectBlockOnly(0)
        block0 = controller._pages[0].blocks[0]
        block1 = controller._pages[0].blocks[1]
        check(
            "QML load parses shared block fields",
            block0.source_lines == ["こんにちは、", "元気ですか？"]
            and block0.translation == "旧译文"
            and block0.rich_text.endswith("<ruby>漢字<rt>かんじ</rt></ruby></p>")
            and block0.xyxy == [40.0, 60.0, 360.0, 300.0]
            and block0.angle == 5.0
            and block0.merged is True
            and block0.det_model == "ysg"
            and abs(block0._detected_font_size - 31.5) < 1e-6
            and abs(block0._source_font_size - 29.25) < 1e-6
            and block0.src_is_vertical is True
            and block0.tags == fixture["pages"][PAGE][0]["tags"]
            and block0.lines == fixture["pages"][PAGE][0]["lines"],
            f"trans={block0.translation!r} rich={block0.rich_text[:20]!r} "
            f"src_font={block0._source_font_size}",
        )
        check(
            "QML load parses fontformat, effects and transforms",
            block0.font_format.font_family == "Noto Serif CJK SC"
            and abs(block0.font_format.font_size - 30.0) < 1e-6
            and block0.font_format.font_weight == 600
            and block0.font_format.italic is True
            and block0.font_format.underline is True
            and block0.font_format.strikeout is True
            and block0.font_format.vertical is True
            and block0.font_format.alignment == 1
            and int(block0.font_format.vertical_alignment) == 2
            and block0.font_format.line_spacing_type == 1
            and abs(block0.font_format.glyph_slant_angle - 4.5) < 1e-6
            and len(block0.text_effects.effects) == 9
            and [effect.effect_type for effect in block0.text_effects.effects]
            == [
                "shadow",
                "stroke",
                "stroke",
                "stroke",
                "glow",
                "hollow",
                "text_fill",
                "filter",
                "synthetic_bold",
            ]
            and [transform.transform_type for transform in block0.text_transform]
            == ["projective", "bend", "sine", "grid"],
            f"effects={[e.effect_type for e in block0.text_effects.effects]} "
            f"transforms={[t.transform_type for t in block0.text_transform]}",
        )
        check(
            "QML load parses bubble and bubble shape",
            block0.bubble == fixture["pages"][PAGE][0]["bubble"]
            and block0.bubble_shape is not None
            and block0.bubble_shape.to_serializable_dict()
            == fixture["pages"][PAGE][0]["bubble_shape"]
            and block0.bubble_layout is True
            and block0.bubble_group == BUBBLE_GROUP,
            f"bubble={block0.bubble} shape={block0.bubble_shape is not None} "
            f"layout={block0.bubble_layout} group={block0.bubble_group}",
        )
        check(
            "QML load parses project base_styles and palette",
            controller._project_json.get("base_styles") == fixture["base_styles"]
            and controller._fg_palette == fixture["fg_palette"]
            and controller._fg_palette_seq == fixture["fg_palette_seq"]
            and block1.translation == "第二块",
            f"palette={controller._fg_palette}",
        )

        controller.setSelectedFontSize(36.0)
        check(
            "editing one shared field leaves sibling fields intact",
            abs(controller.selectedFontSize - 36.0) < 1e-6
            and abs(block0.font_format.font_size - 36.0) < 1e-6
            and block0.translation == "旧译文"
            and block0.rich_text == fixture["pages"][PAGE][0]["rich_text"]
            and len(block0.text_effects.effects) == 9
            and len(block0.text_transform) == 4
            and block0._source_font_size == 29.25,
        )

        saved = controller.save_project()
        _wait(80)
        saved_json = json.loads(json_path.read_text(encoding="utf-8"))
        leftovers = list(project_dir.glob("*.tmp")) + list(project_dir.glob(".*.tmp"))
        check(
            "QML save preserves every shared/fork/unknown field semantically",
            saved
            and not leftovers
            and saved_json == expected,
            f"saved={saved} leftovers={leftovers} "
            f"diff_keys={_diff_keys(saved_json, expected)}",
        )

        reloaded = MainWindowController(ThemeBridge(), persist=False)
        reloaded_ok = reloaded.load_project(str(json_path))
        _wait(120)
        reloaded.selectBlockOnly(0)
        rblk = reloaded._pages[0].blocks[0]
        check(
            "QML reload sees the same values",
            reloaded_ok
            and reloaded.selectedTranslationText == "旧译文"
            and abs(reloaded.selectedFontSize - 36.0) < 1e-6
            and reloaded.selectedRichText == fixture["pages"][PAGE][0]["rich_text"]
            and reloaded.selectedBubblePayload
            == fixture["pages"][PAGE][0]["bubble"]
            and reloaded.selectedBubbleShapeData
            == fixture["pages"][PAGE][0]["bubble_shape"]
            and reloaded.selectedBubbleLayout is True
            and rblk.bubble_group == BUBBLE_GROUP
            and abs(rblk._source_font_size - 29.25) < 1e-6
            and rblk.tags == fixture["pages"][PAGE][0]["tags"]
            and len(reloaded._pages[0].blocks[1].text_effects.effects) == 0,
            f"font={reloaded.selectedFontSize} group={rblk.bubble_group}",
        )

        legacy_python = Path(args.legacy_python)
        if not legacy_python.is_file():
            check(
                "legacy interpreter available for ProjImgTrans/TextBlock readback",
                False,
                str(legacy_python),
            )
        else:
            legacy_out = tmp_root / "legacy_readback.json"
            proc = _run_legacy_reader(legacy_python, json_path, legacy_out)
            legacy_ok = proc.returncode == 0 and legacy_out.is_file()
            legacy_data = (
                json.loads(legacy_out.read_text(encoding="utf-8"))
                if legacy_ok
                else {}
            )
            check(
                "legacy bundled Python loads QML-saved project without error",
                legacy_ok
                and legacy_data.get("page_keys") == [PAGE]
                and len(legacy_data.get("blocks", [])) == 2,
                f"rc={proc.returncode} stderr={proc.stderr[-400:]}",
            )
            if legacy_ok:
                lb0, lb1 = legacy_data["blocks"]
                sb0 = saved_json["pages"][PAGE][0]
                sb1 = saved_json["pages"][PAGE][1]
                legacy_ff = lb0["fontformat"]
                check(
                    "legacy TextBlock reads shared block fields from QML save",
                    _num_list_equal(lb0["xyxy"], sb0["xyxy"])
                    and lb0["angle"] == sb0["angle"]
                    and lb0["text"] == sb0["text"]
                    and lb0["translation"] == sb0["translation"]
                    and lb0["rich_text"] == sb0["rich_text"]
                    and lb0["lines"] == sb0["lines"]
                    and lb0["merged"] == sb0["merged"]
                    and lb0["det_model"] == sb0["det_model"]
                    and abs(lb0["detected_font_size"] - sb0["_detected_font_size"]) < 1e-6
                    and abs(lb0["source_font_size"] - sb0["_source_font_size"]) < 1e-6
                    and lb0["src_is_vertical"] == sb0["src_is_vertical"]
                    and lb0["tags"] == sb0["tags"]
                    and lb0["bubble"] == sb0["bubble"]
                    and lb0["bubble_shape"] == sb0["bubble_shape"]
                    and lb0["bubble_layout"] == sb0["bubble_layout"]
                    and lb0["bubble_group"] == sb0["bubble_group"],
                    f"trans={lb0['translation']!r} src_font={lb0['source_font_size']} "
                    f"group={lb0['bubble_group']} bubble={lb0['bubble'] == sb0['bubble']}",
                )
                sff = sb0["fontformat"]
                check(
                    "legacy FontFormat reads shared style/effects/transforms from QML save",
                    legacy_ff["font_family"] == sff["font_family"]
                    and abs(legacy_ff["font_size"] - sff["font_size"]) < 1e-6
                    and legacy_ff["frgb"] == sff["frgb"]
                    and legacy_ff["srgb"] == sff["srgb"]
                    and legacy_ff["italic"] == sff["italic"]
                    and legacy_ff["underline"] == sff["underline"]
                    and legacy_ff["strikeout"] == sff["strikeout"]
                    and legacy_ff["alignment"] == sff["alignment"]
                    and legacy_ff["vertical"] == sff["vertical"]
                    and legacy_ff["vertical_alignment"] == sff["vertical_alignment"]
                    and legacy_ff["font_weight"] == sff["font_weight"]
                    and abs(legacy_ff["line_spacing"] - sff["line_spacing"]) < 1e-6
                    and abs(legacy_ff["letter_spacing"] - sff["letter_spacing"]) < 1e-6
                    and legacy_ff["text_effects"] == sff["text_effects"]
                    and len(legacy_ff["text_transform"]) == len(sff["text_transform"])
                    and all(
                        _transform_equal(a, b)
                        for a, b in zip(
                            legacy_ff["text_transform"], sff["text_transform"]
                        )
                    ),
                    f"effects_equal={legacy_ff['text_effects'] == sff['text_effects']} "
                    f"transforms={len(legacy_ff['text_transform'])}",
                )
                check(
                    "legacy TextBlock reads untouched block unchanged",
                    _num_list_equal(lb1["xyxy"], sb1["xyxy"])
                    and lb1["translation"] == sb1["translation"]
                    and lb1["rich_text"] == sb1["rich_text"]
                    and lb1["fontformat"]["font_family"]
                    == sb1["fontformat"]["font_family"]
                    and abs(lb1["fontformat"]["font_size"] - 22.0) < 1e-6
                    and lb1["fontformat"]["text_effects"] == sb1["fontformat"]["text_effects"],
                )
                check(
                    "legacy project reads fork base_styles/palette",
                    legacy_data["base_styles"] == saved_json["base_styles"]
                    and legacy_data["fg_palette"]
                    == [
                        {"rgb": entry["rgb"], "role": entry["role"]}
                        for entry in saved_json["fg_palette"]
                    ]
                    and legacy_data["fg_palette_seq"] == saved_json["fg_palette_seq"],
                    f"base_styles={len(legacy_data['base_styles'])} "
                    f"palette={legacy_data['fg_palette']}",
                )

        passed = sum(1 for _name, ok in checks if ok)
        failed = len(checks) - passed
        print(f"\n{passed}/{len(checks)} checks passed" + (f", {failed} failed" if failed else ""))
        return 0 if failed == 0 else 1
    finally:
        for item in (controller, reloaded):
            if item is not None:
                item.deleteLater()
        app.processEvents()
        shutil.rmtree(tmp_root, ignore_errors=True)


def _num_list_equal(left, right) -> bool:
    if not isinstance(left, list) or not isinstance(right, list) or len(left) != len(right):
        return False
    return all(abs(float(a) - float(b)) < 1e-6 for a, b in zip(left, right))


def _transform_equal(left: dict, right: dict) -> bool:
    if set(left) != set(right):
        return False
    for key, value in left.items():
        other = right[key]
        if isinstance(value, (int, float)) and isinstance(other, (int, float)):
            if abs(float(value) - float(other)) > 1e-6:
                return False
        elif isinstance(value, (list, tuple)) and isinstance(other, (list, tuple)):
            flat_left = [
                item
                for row in value
                for item in (row if isinstance(row, (list, tuple)) else [row])
            ]
            flat_right = [
                item
                for row in other
                for item in (row if isinstance(row, (list, tuple)) else [row])
            ]
            if not all(
                abs(float(a) - float(b)) < 1e-6
                for a, b in zip(flat_left, flat_right)
            ) or len(flat_left) != len(flat_right):
                return False
        elif value != other:
            return False
    return True


def _diff_keys(actual, expected, path: str = "") -> str:
    """Return a compact list of mismatching paths for failure output."""
    diffs: list[str] = []

    def walk(left, right, cur: str) -> None:
        if len(diffs) >= 12:
            return
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(set(left) | set(right)):
                nxt = f"{cur}.{key}" if cur else str(key)
                if key not in left:
                    diffs.append(f"missing:{nxt}")
                elif key not in right:
                    diffs.append(f"extra:{nxt}")
                else:
                    walk(left[key], right[key], nxt)
            return
        if isinstance(left, list) and isinstance(right, list):
            if len(left) != len(right):
                diffs.append(f"len:{cur}:{len(left)}!={len(right)}")
                return
            for index, (a, b) in enumerate(zip(left, right)):
                walk(a, b, f"{cur}[{index}]")
            return
        if isinstance(left, (int, float)) and isinstance(right, (int, float)) and not isinstance(left, bool) and not isinstance(right, bool):
            if abs(float(left) - float(right)) > 1e-9:
                diffs.append(f"{cur}:{left!r}!={right!r}")
            return
        if left != right:
            diffs.append(f"{cur}:{left!r}!={right!r}")

    walk(actual, expected, path)
    return "; ".join(diffs) or "structured-equal"


if __name__ == "__main__":
    sys.exit(main())
