"""Per-screen legacy-vs-QML parity capture, side-by-side sheets and inventory diff.

Runs two isolated GUI subprocesses against one canonical fixture project:

* ``scripts/legacy_parity_capture.py`` (bundled Python / PyQt6 real MainWindow)
* ``ui_qml/parity_capture.py`` (external QML venv / PySide6 real MainWindow)

Outputs under ``--out`` (default ``tmp/ui_parity``)::

    fixture/                  canonical project fixture
    legacy/<scene>.png|json   legacy screenshots + visible control inventory
    qml/<scene>.png|json      QML screenshots + visible control inventory
    <scene>_compare.png       legacy | QML side-by-side sheet
    <scene>_diff.json         per-scene label/shortcut diff + size/control counts
    <scene>.skip.json         scene skipped on one/both sides + reason
    report.md                 label/shortcut coverage diff, control summary,
                              skipped scenes and reasons

Default scenes cover the 8 main-window states, all 10 settings pages, the run
pipeline dialog and all 10 Tools/Help dialogs (About + 9 tool windows).  Two
legacy dialog scenes (path reorder / pair no-text) are captured on the QML side
only and reported as skipped with their structural reason.  Label comparison
normalises rich text (HTML tags/entities stripped, ``<br>``/block tags split
into lines, ``Label: value`` split into label + value).

Typical use::

    ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py
    ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py --scenes main.text_edit,main.paint
    ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py --scenes settings.interface,settings.models,run_pipeline.main,dialogs.about
    ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py --list

QML interpreter defaults to ``../BallonsTranslator-lite-qml-env/Scripts/python.exe``
(override with ``--qml-python`` or ``QML_PYTHON``).
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_SCENES = (
    "main.text_edit",
    "main.no_selection",
    "main.multi_select",
    "main.paint",
    "main.paint.inpaint",
    "main.paint.rect",
    "main.paint.ai",
    "main.search",
    "settings.interface",
    "settings.project",
    "settings.typesetting",
    "settings.models",
    "settings.pipeline",
    "settings.llm_profile",
    "settings.app",
    "settings.workbench",
    "settings.shortcuts",
    "settings.quick_menus",
    "run_pipeline.main",
    "dialogs.about",
    "dialogs.normalize_breaks",
    "dialogs.whole_book_align",
    "dialogs.path_reorder",
    "dialogs.pair_no_text",
    "dialogs.workbench_merge",
    "dialogs.workbench_simple_inpaint",
    "dialogs.color_palette",
    "dialogs.translation_prep",
    "dialogs.font_style_manager",
)

LABEL_PROPS = (
    "text",
    "label",
    "title",
    "caption",
    "tip",
    "tooltip",
    "placeholderText",
    "accessibleName",
    "displayText",
)

# Block content from parity_fixture.PAGES_SPEC should not be treated as labels.
CONTENT_SKIP = {
    "こんにちは、",
    "元気ですか？",
    "你好，",
    "最近好吗？",
    "これはテストです",
    "这是测试文本",
    "See you tomorrow!",
    "明天见！",
    "Second page",
    "translation demo",
    "第二页",
    "翻译演示",
    "テキストボックス",
    "文本框示例",
    "The end!",
    "完！",
    "こんにちは、 元気ですか？",
    "See you tomorrow!",
}

_NUMERIC_RE = re.compile(r"^[\s\d.,%+\-–/]+$")
_NOISE_RE = re.compile(r"^(RGB\(.+\)\s*#[0-9A-Fa-f]+|停止|正在更新：|大小)$")
_BR_RE = re.compile(r"(?i)<br\s*/?>")
_BLOCK_TAG_RE = re.compile(r"(?i)</?(?:p|div|li|tr|h[1-6])\b[^>]*>")
_TAG_RE = re.compile(r"<[^>]+>")
_COLON_SPLIT_RE = re.compile(r"^([^:：]{1,24}[:：])\s+(.+)$")


def _norm_label(value: object) -> str:
    text = str(value or "").replace("&", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _label_tokens(raw: object) -> list[str]:
    """Normalise a label value into comparable pieces.

    Rich-text labels (legacy ``版本: ...<br>提交: ...`` QLabel, HTML notes /
    links) are converted to plain lines, HTML entities are decoded and block
    tags become line breaks.  A plain ``Label: value`` line is split into
    ``Label:`` + ``value`` so it matches QML's separate label/value Text items.
    """
    text = str(raw or "")
    text = _BR_RE.sub("\n", text)
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = html_lib.unescape(text)
    tokens: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        line = _norm_label(line)
        if not line:
            continue
        match = _COLON_SPLIT_RE.match(line)
        if match:
            tokens.extend([match.group(1).strip(), match.group(2).strip()])
        else:
            tokens.append(line)
    return tokens


def _extract_labels(records: list[dict], *, side: str, scene: str = "") -> set[str]:
    labels: set[str] = set()
    include_actions = scene == "menus.all"
    for record in records:
        if side == "legacy":
            kind = record.get("kind")
            if kind == "widget":
                pass
            elif kind == "action" and include_actions:
                if not record.get("visible", True):
                    continue
            else:
                continue
        else:
            if record.get("kind") not in ("item", "menu"):
                continue
        for prop in LABEL_PROPS:
            raw = record.get(prop)
            if not raw:
                continue
            for part in _label_tokens(raw):
                text = part
                if not text or len(text) > 60 or len(text) <= 1:
                    continue
                if text in CONTENT_SKIP or _NUMERIC_RE.match(text) or _NOISE_RE.match(text):
                    continue
                labels.add(text)
    return labels


def _normalize_sequence(value: object) -> str:
    text = re.sub(r"\s+", "", str(value or ""))
    if not text or text.lower() in ("none", "null", "undefined"):
        return ""
    if text == "Escape":
        text = "Esc"
    if text == "Delete":
        text = "Del"
    return text


def _shortcut_values(record: dict, *, side: str) -> list[str]:
    values: list[str] = []
    if side == "legacy":
        if record.get("kind") == "action":
            if not record.get("visible", True):
                return values
            if record.get("shortcut"):
                values.append(str(record["shortcut"]))
        elif record.get("kind") == "shortcut":
            if record.get("sequence"):
                values.append(str(record["sequence"]))
    elif side == "qml" and record.get("kind") == "shortcut":
        if record.get("sequences"):
            values.extend(str(item) for item in record["sequences"])
        elif record.get("sequence"):
            values.append(str(record["sequence"]))
    return values


def _extract_shortcuts(records: list[dict], *, side: str) -> set[str]:
    result: set[str] = set()
    for record in records:
        for value in _shortcut_values(record, side=side):
            text = _normalize_sequence(value)
            if text:
                result.add(text)
    return result


def _extract_disabled_qml_shortcuts(records: list[dict]) -> set[str]:
    result: set[str] = set()
    for record in records:
        if record.get("kind") != "shortcut" or record.get("enabled", True):
            continue
        for value in _shortcut_values(record, side="qml"):
            text = _normalize_sequence(value)
            if text:
                result.add(text)
    return result


def _inventory_summary(records: list[dict]) -> dict:
    by_kind: dict[str, int] = {}
    geometry = 0
    for record in records:
        kind = str(record.get("kind") or "unknown")
        by_kind[kind] = by_kind.get(kind, 0) + 1
        if isinstance(record.get("geometry"), list) and len(record["geometry"]) == 4:
            geometry += 1
    return {
        "total": len(records),
        "by_kind": dict(sorted(by_kind.items())),
        "geometry": geometry,
    }


def _format_inventory(summary: dict) -> str:
    kinds = ", ".join(f"{kind} {count}" for kind, count in summary["by_kind"].items())
    return (
        f"{summary['total']} ({kinds or 'none'}; geometry {summary['geometry']})"
    )


def _side_summary(data: dict) -> dict:
    return {
        "shot": data.get("shot", ""),
        "size": data.get("size", []),
        "pixelSize": data.get("pixelSize", []),
        "dpr": data.get("dpr"),
        "inventory": _inventory_summary(data.get("inventory", [])),
    }


def _compose_sheet(legacy_png: Path, qml_png: Path, out_png: Path, scene: str) -> None:
    from PIL import Image, ImageDraw

    legacy = Image.open(legacy_png).convert("RGB")
    qml = Image.open(qml_png).convert("RGB")
    if legacy.size != qml.size:
        legacy = legacy.resize(qml.size, Image.LANCZOS)
    width, height = qml.size
    sheet = Image.new("RGB", (width, height * 2 + 44), (32, 32, 32))
    draw = ImageDraw.Draw(sheet)
    draw.text((12, 8), f"{scene}  LEGACY (PyQt6)", fill=(240, 240, 240))
    sheet.paste(legacy, (0, 24))
    draw.text((12, height + 30), f"{scene}  QML (PySide6)", fill=(240, 240, 240))
    sheet.paste(qml, (0, height + 46))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)


def _read_skip(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return "skipped marker unreadable"
    reason = payload.get("reason") if isinstance(payload, dict) else None
    return str(reason or "skipped")


def _run_capture(cmd: list[str], *, env: dict[str, str], label: str) -> None:
    pretty = " ".join(str(part) for part in cmd)
    print(f"[{label}] {pretty}")
    result = subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        print(result.stdout[-4000:])
        print(result.stderr[-4000:], file=sys.stderr)
        raise SystemExit(f"{label} capture failed with code {result.returncode}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "tmp" / "ui_parity"))
    parser.add_argument(
        "--scenes",
        default=",".join(DEFAULT_SCENES),
        help="Comma-separated scene ids (see --list)",
    )
    parser.add_argument(
        "--legacy-python",
        default=str(ROOT / "ballontrans_pylibs_win" / "python.exe"),
    )
    parser.add_argument(
        "--qml-python",
        default=os.environ.get(
            "QML_PYTHON",
            str(ROOT.parent / "BallonsTranslator-lite-qml-env" / "Scripts" / "python.exe"),
        ),
    )
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=820)
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)

    if args.list:
        print("\n".join(DEFAULT_SCENES))
        return 0

    scenes = [item.strip() for item in str(args.scenes).split(",") if item.strip()]
    if not scenes:
        raise SystemExit("no scenes requested")
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    from ui_qml.parity_fixture import ensure_parity_project

    fixture = ensure_parity_project(out / "fixture")
    legacy_out = out / "legacy"
    qml_out = out / "qml"
    legacy_out.mkdir(exist_ok=True)
    qml_out.mkdir(exist_ok=True)

    base_env = os.environ.copy()
    base_env.pop("QT_QPA_PLATFORM", None)
    base_env.pop("QT_QUICK_BACKEND", None)
    base_env["PYTHONIOENCODING"] = "utf-8"
    qml_env = base_env.copy()
    if os.name == "nt":
        qml_env["QT_QPA_PLATFORM"] = "windows"

    common = [
        "--project",
        str(fixture),
        "--scenes",
        ",".join(scenes),
        "--width",
        str(args.width),
        "--height",
        str(args.height),
    ]
    if args.dark:
        common.append("--dark")

    _run_capture(
        [str(args.legacy_python), str(ROOT / "scripts" / "legacy_parity_capture.py"), "--out", str(legacy_out), *common],
        env=base_env,
        label="legacy",
    )
    _run_capture(
        [str(args.qml_python), "-m", "ui_qml.parity_capture", "--out", str(qml_out), *common],
        env=qml_env,
        label="qml",
    )

    report_lines = [
        "# UI parity report",
        "",
        "> Labels compare visible widget/item text, tooltips and placeholders "
        "(single-char/numeric/run footer noise filtered). Rich-text labels are "
        "normalised: HTML tags/entities stripped and `<br>`/block tags split "
        "into lines, `Label: value` split into label + value tokens.",
        "> Shortcuts compare defined bindings: legacy visible QAction shortcuts + "
        "QShortcut, QML Shortcut sequences (empty/`None` filtered); QML bindings "
        "disabled by the captured scene state are listed but kept in the diff. "
        "Per-scene geometry/count details are in `<scene>_diff.json`.",
        "",
    ]
    skipped_scenes: list[tuple[str, str | None, str | None]] = []
    for scene in scenes:
        legacy_png = legacy_out / f"{scene}.png"
        qml_png = qml_out / f"{scene}.png"
        legacy_json = legacy_out / f"{scene}.json"
        qml_json = qml_out / f"{scene}.json"
        legacy_skip = _read_skip(legacy_out / f"{scene}.skip.json")
        qml_skip = _read_skip(qml_out / f"{scene}.skip.json")
        if legacy_skip or qml_skip:
            skipped_scenes.append((scene, legacy_skip, qml_skip))
            skip_payload = {
                "scene": scene,
                "skipped": {"legacy": legacy_skip, "qml": qml_skip},
            }
            if legacy_skip is None and legacy_json.exists():
                skip_payload["legacy"] = _side_summary(
                    json.loads(legacy_json.read_text(encoding="utf-8"))
                )
            if qml_skip is None and qml_json.exists():
                skip_payload["qml"] = _side_summary(
                    json.loads(qml_json.read_text(encoding="utf-8"))
                )
            (out / f"{scene}_diff.json").write_text(
                json.dumps(skip_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            report_lines += [
                f"## {scene}",
                "",
            ]
            if legacy_skip:
                report_lines.append(f"- skipped legacy: {legacy_skip}")
            elif "legacy" in skip_payload:
                report_lines.append(
                    f"- legacy captured: size {skip_payload['legacy']['size']}, "
                    f"controls {_format_inventory(skip_payload['legacy']['inventory'])}"
                )
            if qml_skip:
                report_lines.append(f"- skipped qml: {qml_skip}")
            elif "qml" in skip_payload:
                report_lines.append(
                    f"- qml captured: size {skip_payload['qml']['size']}, "
                    f"controls {_format_inventory(skip_payload['qml']['inventory'])}"
                )
            report_lines.append("")
            print(
                f"{scene}: skipped "
                f"legacy={legacy_skip or 'captured'} qml={qml_skip or 'captured'}"
            )
            continue
        if not all(p.exists() for p in (legacy_png, qml_png, legacy_json, qml_json)):
            print(f"missing outputs for scene {scene}", file=sys.stderr)
            continue
        _compose_sheet(legacy_png, qml_png, out / f"{scene}_compare.png", scene)
        legacy_data = json.loads(legacy_json.read_text(encoding="utf-8"))
        qml_data = json.loads(qml_json.read_text(encoding="utf-8"))
        legacy_labels = _extract_labels(
            legacy_data.get("inventory", []), side="legacy", scene=scene
        )
        qml_labels = _extract_labels(
            qml_data.get("inventory", []), side="qml", scene=scene
        )
        legacy_only = sorted(legacy_labels - qml_labels)
        qml_only = sorted(qml_labels - legacy_labels)
        legacy_sc = _extract_shortcuts(legacy_data.get("inventory", []), side="legacy")
        qml_sc = _extract_shortcuts(qml_data.get("inventory", []), side="qml")
        qml_disabled = sorted(
            _extract_disabled_qml_shortcuts(qml_data.get("inventory", []))
        )
        legacy_summary = _side_summary(legacy_data)
        qml_summary = _side_summary(qml_data)
        diff_payload = {
            "scene": scene,
            "legacy": legacy_summary,
            "qml": qml_summary,
            "labels": {
                "legacy": sorted(legacy_labels),
                "qml": sorted(qml_labels),
                "legacy_only": legacy_only,
                "qml_only": qml_only,
            },
            "shortcuts": {
                "legacy": sorted(legacy_sc),
                "qml": sorted(qml_sc),
                "legacy_only": sorted(legacy_sc - qml_sc),
                "qml_only": sorted(qml_sc - legacy_sc),
                "qml_disabled_at_scene": qml_disabled,
            },
        }
        (out / f"{scene}_diff.json").write_text(
            json.dumps(diff_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        report_lines += [
            f"## {scene}",
            "",
            f"- sheet: `{out / f'{scene}_compare.png'}`",
            f"- size: legacy {legacy_summary['size']} (dpr {legacy_summary['dpr']}), "
            f"qml {qml_summary['size']} (dpr {qml_summary['dpr']})",
            f"- controls: legacy {_format_inventory(legacy_summary['inventory'])}; "
            f"qml {_format_inventory(qml_summary['inventory'])}",
            f"- labels: legacy {len(legacy_labels)}, qml {len(qml_labels)}; "
            f"legacy-only {len(legacy_only)}, qml-only {len(qml_only)}",
            f"- shortcuts: legacy {len(legacy_sc)}, qml {len(qml_sc)}; "
            f"legacy-only {sorted(legacy_sc - qml_sc)}, "
            f"qml-only {sorted(qml_sc - legacy_sc)}",
        ]
        if qml_disabled:
            report_lines.append(
                f"- qml shortcuts disabled at this scene: {qml_disabled}"
            )
        report_lines.append("")
        if legacy_only:
            report_lines.append("Legacy-only labels:")
            report_lines.extend(f"- {item}" for item in legacy_only[:60])
            if len(legacy_only) > 60:
                report_lines.append(f"- ... {len(legacy_only) - 60} more")
            report_lines.append("")
        if qml_only:
            report_lines.append("QML-only labels:")
            report_lines.extend(f"- {item}" for item in qml_only[:60])
            if len(qml_only) > 60:
                report_lines.append(f"- ... {len(qml_only) - 60} more")
            report_lines.append("")
        print(
            f"{scene}: labels legacy={len(legacy_labels)} qml={len(qml_labels)} "
            f"legacy_only={len(legacy_only)} qml_only={len(qml_only)} "
            f"controls legacy={legacy_summary['inventory']['total']} "
            f"qml={qml_summary['inventory']['total']} "
            f"shortcuts legacy_only={len(legacy_sc - qml_sc)} qml_only={len(qml_sc - legacy_sc)}"
        )
        if legacy_only:
            print("  legacy-only:", "; ".join(legacy_only[:20]))
        if qml_only:
            print("  qml-only:   ", "; ".join(qml_only[:20]))

    if skipped_scenes:
        report_lines += ["## Skipped scenes", ""]
        for scene, legacy_skip, qml_skip in skipped_scenes:
            parts = []
            if legacy_skip:
                parts.append(f"legacy: {legacy_skip}")
            if qml_skip:
                parts.append(f"qml: {qml_skip}")
            report_lines.append(f"- {scene}: {'; '.join(parts)}")
        report_lines.append("")
    report_path = out / "report.md"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print(f"report -> {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
