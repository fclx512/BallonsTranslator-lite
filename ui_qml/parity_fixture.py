"""Deterministic fixture project shared by legacy and QML parity captures.

Pure Pillow + JSON (no Qt imports) so both the PyQt6 capture script and the
PySide6/QML capture script can generate/load the exact same pages, blocks and
images from one place.
"""

from __future__ import annotations

import json
from pathlib import Path

PAGES_SPEC = [
    (
        "page_001.png",
        760,
        1040,
        [
            {
                "xyxy": [120, 120, 610, 320],
                "text": ["こんにちは、", "元気ですか？"],
                "translation": "你好，\n最近好吗？",
                "font_size": 34,
                "vertical": False,
                "alignment": 1,
            },
            {
                "xyxy": [150, 420, 390, 640],
                "text": ["これはテストです"],
                "translation": "这是测试文本",
                "font_size": 30,
                "vertical": True,
                "alignment": 1,
            },
            {
                "xyxy": [380, 700, 650, 880],
                "text": ["See you tomorrow!"],
                "translation": "明天见！",
                "font_size": 28,
                "vertical": False,
                "alignment": 1,
            },
        ],
    ),
    (
        "page_002.png",
        820,
        1120,
        [
            {
                "xyxy": [100, 150, 690, 380],
                "text": ["Second page", "translation demo"],
                "translation": "第二页\n翻译演示",
                "font_size": 36,
                "vertical": False,
                "alignment": 1,
            },
            {
                "xyxy": [160, 520, 620, 760],
                "text": ["テキストボックス"],
                "translation": "文本框示例",
                "font_size": 32,
                "vertical": True,
                "alignment": 1,
            },
        ],
    ),
    (
        "page_003.png",
        700,
        960,
        [
            {
                "xyxy": [120, 180, 580, 390],
                "text": ["The end!"],
                "translation": "完！",
                "font_size": 42,
                "vertical": False,
                "alignment": 1,
            }
        ],
    ),
]


def _quad_from_xyxy(xyxy: list[int]) -> list[list[int]]:
    x1, y1, x2, y2 = xyxy
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def fake_model_packages() -> list[dict]:
    """Stable fake model-file rows shared by both parity capture sides.

    The Models settings page normally reflects what weights happen to exist on
    this host and which Python packages are installed in the running
    interpreter (bundled PyQt6 vs. external QML venv differ).  Both capture
    scripts inject this deterministic list instead so screenshots and label
    inventories do not drift with the machine's model cache.
    """
    return [
        {
            "module_type": "textdetector",
            "key": "ysgyolo",
            "display_name": "YOLO Text Detector",
            "package_dir": "data/models",
            "size_hint": "about 100 MB",
            "size_bytes": 104857600,
            "missing": [],
            "missing_packages": [],
            "files": ["data/models/ysgyolo_demo.pt"],
            "download_file_list": [],
            "requires_gpu": False,
        },
        {
            "module_type": "ocr",
            "key": "paddleocr_v6_onnx",
            "display_name": "PaddleOCR v6 (ONNX)",
            "package_dir": "data/models/paddleocr",
            "size_hint": "about 200 MB",
            "size_bytes": 209715200,
            "missing": ["data/models/paddleocr/det.onnx"],
            "missing_packages": [],
            "files": [
                "data/models/paddleocr/det.onnx",
                "data/models/paddleocr/rec.onnx",
            ],
            "download_file_list": [],
            "requires_gpu": False,
        },
        {
            "module_type": "translator",
            "key": "manga_ocr_translator",
            "display_name": "Manga OCR Translator",
            "package_dir": None,
            "size_hint": None,
            "size_bytes": 0,
            "missing": ["data/models/translator_demo.bin"],
            "missing_packages": [],
            "files": ["data/models/translator_demo.bin"],
            "download_file_list": [],
            "requires_gpu": False,
        },
        {
            "module_type": "inpainter",
            "key": "lama_large_512px",
            "display_name": "LaMa Large",
            "package_dir": "data/models",
            "size_hint": None,
            "size_bytes": 0,
            "missing": [],
            "missing_packages": [],
            "files": ["data/models/lama_large_512px.ckpt"],
            "download_file_list": [],
            "requires_gpu": False,
        },
        {
            "module_type": "inpainter",
            "key": "patchmatch",
            "display_name": "PatchMatch",
            "package_dir": None,
            "size_hint": "about 5 MB",
            "size_bytes": 5242880,
            "missing": [],
            "missing_packages": [],
            "files": ["release_assets/patchmatch_inpaint.dll"],
            "download_file_list": [],
            "requires_gpu": False,
        },
    ]


def ensure_parity_project(directory: str | Path, *, page_footer: bool = True) -> Path:
    """Create the fixture project if missing and return its directory."""
    from PIL import Image, ImageDraw, ImageFont

    out = Path(directory)
    project_json = out / f"imgtrans_{out.name}.json"
    if project_json.exists():
        # Older fixture copies were generated with empty ``lines``; legacy
        # TextBlock.bounding_rect() requires at least one polygon, so backfill
        # it from ``xyxy`` in place instead of crashing the legacy capture.
        try:
            payload = json.loads(project_json.read_text(encoding="utf-8"))
            changed = False
            for blocks in payload.get("pages", {}).values():
                for blk in blocks:
                    if not blk.get("lines") and blk.get("xyxy"):
                        blk["lines"] = [_quad_from_xyxy(blk["xyxy"])]
                        changed = True
            if changed:
                project_json.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        except Exception:
            pass
        return out
    out.mkdir(parents=True, exist_ok=True)
    (out / "inpainted").mkdir(exist_ok=True)
    (out / "mask").mkdir(exist_ok=True)

    def _font(size: int):
        for candidate in (
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/msyhbd.ttc",
            "C:/Windows/Fonts/simsun.ttc",
        ):
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
        return ImageFont.load_default()

    json_pages: dict[str, list[dict]] = {}
    image_info: dict[str, dict] = {}
    for page_index, (name, width, height, blocks) in enumerate(PAGES_SPEC):
        original = Image.new("RGB", (width, height), (248, 246, 240))
        draw = ImageDraw.Draw(original)
        for y in range(0, height, 80):
            draw.line([(0, y), (width, y)], fill=(238, 234, 224), width=1)
        for x in range(0, width, 80):
            draw.line([(x, 0), (x, height)], fill=(238, 234, 224), width=1)
        draw.rectangle([20, 20, width - 20, height - 20], outline=(190, 182, 168), width=2)
        if page_footer:
            draw.text(
                (28, height - 44),
                f"Demo page {page_index + 1} / {len(PAGES_SPEC)}",
                fill=(120, 112, 100),
                font=_font(18),
            )

        inpainted = original.copy()
        inpaint_draw = ImageDraw.Draw(inpainted)
        title_font = _font(26)
        for spec in blocks:
            x1, y1, x2, y2 = spec["xyxy"]
            draw.rounded_rectangle(
                [x1, y1, x2, y2], radius=36, fill=(255, 255, 255), outline=(40, 40, 40), width=3
            )
            source_text = (
                "\n".join(spec["text"]) if not spec["vertical"] else "|".join(spec["text"])
            )
            draw.multiline_text(
                ((x1 + x2) / 2, (y1 + y2) / 2),
                source_text,
                fill=(20, 20, 20),
                font=title_font,
                anchor="mm",
                align="center",
                spacing=8,
            )
            inpaint_draw.rounded_rectangle(
                [x1, y1, x2, y2], radius=36, fill=(255, 255, 255), outline=(40, 40, 40), width=3
            )

        original.save(out / name)
        inpainted.save(out / "inpainted" / name)
        image_info[name] = {"width": width, "height": height, "finish_code": 0}
        raw_blocks = []
        for spec in blocks:
            raw_blocks.append(
                {
                    "xyxy": list(spec["xyxy"]),
                    "lines": [_quad_from_xyxy(spec["xyxy"])],
                    "language": "ja",
                    "angle": 0,
                    "text": list(spec["text"]),
                    "translation": spec["translation"],
                    "rich_text": "",
                    "fontformat": {
                        "font_family": "Microsoft YaHei UI",
                        "font_size": spec["font_size"],
                        "vertical": spec["vertical"],
                        "alignment": spec["alignment"],
                        "frgb": [24, 24, 24],
                        "srgb": [255, 255, 255],
                        "stroke_width": 0.0,
                        "opacity": 1.0,
                        "line_spacing": 1.2,
                        "letter_spacing": 1.0,
                    },
                }
            )
        json_pages[name] = raw_blocks

    payload = {
        "directory": str(out.resolve()),
        "current_img": PAGES_SPEC[0][0],
        "pages": json_pages,
        "image_info": image_info,
        "base_styles": [],
    }
    project_json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out
