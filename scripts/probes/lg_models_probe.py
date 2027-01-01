#!/usr/bin/env python3
"""neavo LG 三模型接入实测探针（可复算，GPU 为主；支持 CPU 冒烟）。

覆盖：
- ``smoke``   ：三模型 GPU/CPU 推理冒烟 + 模块级 CPU 跑通；
- ``layout``  ：LGLayout 容器覆盖率 + ``LGLayoutDetector`` 全链路（ysgyolo 行检测）；
- ``textmask``：LGTextMask 取色/方向/擦除掩膜对照（黑白归档块 + 彩色页）；
- ``inpaint`` ：LGInpaint vs LaMa Large 在精确/欠遮/过遮/错位蒙版下的对照。

``layout`` / ``textmask`` / ``inpaint`` 需要样张目录：用 ``--archive <dir>``
传归档工程根（内含下方 ``PROJECTS`` 列出的三套工程目录），彩色样张用
``--color-page <image>`` 追加（可多次）。权重在 ``data/models/lg_*``。

Run:
    ./ballontrans_pylibs_win/python.exe scripts/probes/lg_models_probe.py --section smoke
    ./ballontrans_pylibs_win/python.exe scripts/probes/lg_models_probe.py --section all --archive <样张归档目录>
"""

import argparse
import gc
import json
import os
import os.path as osp
import sys
import time

APP_ROOT = osp.dirname(osp.dirname(osp.dirname(osp.abspath(__file__))))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from utils import shared  # noqa: E402

shared.cache_data = {}

from utils.color_extract import (  # noqa: E402
    color_difference_lab,
    extract_block_colors,
)
from utils.imgproc_utils import enlarge_window  # noqa: E402
from utils.lg_models import (  # noqa: E402
    make_erase_mask,
    predict_layout,
    predict_text_mask,
    resolve_bubble_masks,
    sample_text_colors,
)
from utils.onnx_session import create_session  # noqa: E402

ARCHIVE = ""
PROJECTS = [
    ("【黑暗特雷森】", "imgtrans_232000054154.json"),
    ("织姬嵌字【完成】", "imgtrans_织姬嵌字.json"),
    ("马娘[爱就在这里]", "imgtrans_施工区.json"),
]
COLOR_PAGES = []
OUT_DIR = "tmp/lg_models_probe"
LAYOUT_MODEL = "data/models/lg_layout/onnx/model.onnx"
TEXTMASK_MODEL = "data/models/lg_layout/text_mask/model.onnx"
INPAINT_MODEL = "data/models/lg_inpaint/onnx/model.onnx"


def _load_rgb(path):
    return np.array(Image.open(path).convert("RGB"))


def _load_mask(base, name):
    stem = osp.splitext(name)[0]
    for ext in (".png", ".jpg", ".jpeg"):
        path = osp.join(base, "mask", stem + ext)
        if osp.exists(path):
            return (np.array(Image.open(path).convert("L")) > 127).astype(np.uint8) * 255
    return None


def _archive_pages(per_project=8):
    for proj, json_name in PROJECTS:
        base = osp.join(ARCHIVE, proj)
        json_path = osp.join(base, json_name)
        if not osp.exists(json_path):
            continue
        with open(json_path, encoding="utf-8") as handle:
            data = json.load(handle)
        pages = [(name, blocks) for name, blocks in data["pages"].items() if blocks]
        step = max(1, len(pages) // per_project)
        for name, blocks in pages[::step][:per_project]:
            path = osp.join(base, name)
            if osp.exists(path):
                yield base, name, path, blocks


def _textmask_crop(img, block, pad_cap=64):
    height, width = img.shape[:2]
    xyxy = [int(round(float(v))) for v in block["xyxy"]]
    x1, y1 = max(0, xyxy[0]), max(0, xyxy[1])
    x2, y2 = min(width, xyxy[2]), min(height, xyxy[3])
    if x2 <= x1 or y2 <= y1:
        return None
    pad = max(16, min(pad_cap, int(0.15 * max(x2 - x1, y2 - y1))))
    cx1, cy1 = max(0, x1 - pad), max(0, y1 - pad)
    cx2, cy2 = min(width, x2 + pad), min(height, y2 + pad)
    crop = img[cy1:cy2, cx1:cx2]
    prompt = np.zeros(crop.shape[:2], np.uint8)
    for line in block.get("lines") or []:
        pts = np.asarray(line, dtype=np.float64).reshape(-1, 2) - [cx1, cy1]
        cv2.fillPoly(prompt, [np.round(pts).astype(np.int32).reshape(-1, 1, 2)], 255)
    if not prompt.any():
        cv2.rectangle(prompt, (x1 - cx1, y1 - cy1), (x2 - cx1 - 1, y2 - cy1 - 1), 255, -1)
    return crop, prompt, (cx1, cy1, cx2, cy2)


# ── smoke ──────────────────────────────────────────────────────────────────


def section_smoke(device):
    print("== smoke:", device)
    rng = np.random.default_rng(0)
    cases = [
        (
            "layout",
            LAYOUT_MODEL,
            {"images": rng.random((1, 3, 320, 320), dtype=np.float32)},
            ["output0", "output1"],
        ),
        (
            "textmask",
            TEXTMASK_MODEL,
            {"input": rng.random((1, 4, 128, 128), dtype=np.float32)},
            ["mask", "orient"],
        ),
        (
            "inpaint",
            INPAINT_MODEL,
            {
                "image": rng.random((1, 3, 128, 128), dtype=np.float32),
                "mask": (rng.random((1, 1, 128, 128)) > 0.5).astype(np.float32),
            },
            ["inpainted"],
        ),
    ]
    for name, path, feeds, outputs in cases:
        if not osp.exists(path):
            print("  skip", name, "missing", path)
            continue
        t0 = time.perf_counter()
        session = create_session(path, device=device)
        result = session.run(outputs, feeds)
        dt = (time.perf_counter() - t0) * 1000
        print(
            "  %-8s providers=%s ms=%.0f out=%s"
            % (name, session.get_providers(), dt, [o.shape for o in result])
        )

    # 模块级 CPU 路径（不经 GPU 也可用）
    if device == "cpu":
        from modules.inpaint.inpaint_lg import LGInpaintInpainter
        from modules.textdetector.detector_lg import LGLayoutDetector

        inpainter = LGInpaintInpainter(device="cpu", **{"max size": 1024})
        inpainter.load_model()
        image = np.full((96, 128, 3), 240, np.uint8)
        mask = np.zeros((96, 128), np.uint8)
        mask[32:64, 40:88] = 255
        t0 = time.perf_counter()
        out = inpainter._inpaint(image, mask)
        print(
            "  lg_inpaint module CPU ms=%.0f shape=%s"
            % ((time.perf_counter() - t0) * 1000, out.shape)
        )
        detector = LGLayoutDetector(device="cpu", **{"line detector": "none"})
        detector.load_model()
        page = np.full((480, 640, 3), 255, np.uint8)
        page[120:360, 200:440] = 30
        t0 = time.perf_counter()
        page_mask, blocks = detector.detect(page, None)
        print(
            "  lg_layout module CPU ms=%.0f blocks=%d mask_px=%d"
            % (
                (time.perf_counter() - t0) * 1000,
                len(blocks),
                int((page_mask > 0).sum()),
            )
        )


# ── layout ────────────────────────────────────────────────────────────────


def section_layout(device):
    print("== layout:", device)
    layout_session = create_session(LAYOUT_MODEL, device=device)
    total_ref = total_hit = 0
    times = []
    for base, name, path, refs in _archive_pages(per_project=8):
        img = _load_rgb(path)
        t0 = time.perf_counter()
        dets = predict_layout(layout_session, img)
        times.append((time.perf_counter() - t0) * 1000)
        resolve_bubble_masks(dets, img.shape[:2])
        hit = 0
        for ref in refs:
            x1, y1, x2, y2 = ref["xyxy"]
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            if any(
                d["class_id"] != 2
                and d["box_xyxy"][0] - 5 <= cx <= d["box_xyxy"][2] + 5
                and d["box_xyxy"][1] - 5 <= cy <= d["box_xyxy"][3] + 5
                for d in dets
            ):
                hit += 1
        total_ref += len(refs)
        total_hit += hit
    print(
        "  container center coverage %d/%d = %.3f  mean_ms=%.0f"
        % (total_hit, total_ref, total_hit / max(1, total_ref), np.mean(times))
    )
    del layout_session
    gc.collect()

    from modules.textdetector.detector_lg import LGLayoutDetector

    sample_paths = [
        (PROJECTS[0][0], "003.jpg"),
        (PROJECTS[0][0], "024.jpg"),
        (PROJECTS[1][0], "アドマイヤベガ is SUKI 2_087.jpg"),
        (PROJECTS[2][0], "010.jpeg"),
        (PROJECTS[2][0], "047.jpeg"),
    ]
    detector = LGLayoutDetector(device=device, **{"line detector": "ysgyolo"})
    detector.load_model()
    for proj, name in sample_paths:
        path = osp.join(ARCHIVE, proj, name)
        if not osp.exists(path):
            continue
        img = _load_rgb(path)
        t0 = time.perf_counter()
        mask, blocks = detector.detect(img, None)
        dt = time.perf_counter() - t0
        shapes = sum(1 for b in blocks if b.bubble_shape is not None)
        colors = sum(1 for b in blocks if list(b.fg_colors) not in ([0, 0, 0], []))
        print(
            "  %-32s blocks=%2d shapes=%2d colors=%2d mask_px=%6d %.2fs"
            % (name, len(blocks), shapes, colors, int((mask > 0).sum()), dt)
        )
    detector.unload_model()
    del detector
    gc.collect()


# ── textmask ──────────────────────────────────────────────────────────────


def section_textmask(device):
    print("== textmask:", device)
    from modules.textdetector.detector_paddlev6 import PPOCRv6Detector

    p6 = PPOCRv6Detector(device=device)
    p6.load_model()
    textmask_session = create_session(TEXTMASK_MODEL, device=device)

    stats = dict(
        blocks=0, both=0, agree=0, de=[], vert_total=0, vert_agree=0,
        stroke=0, erase_ratio=[], tm_ms=[],
    )
    for base, name, path, refs in _archive_pages(per_project=8):
        img = _load_rgb(path)
        _, prob = p6._forward_with_probmap(img)
        for block in refs:
            crop_info = _textmask_crop(img, block)
            if crop_info is None:
                continue
            crop, prompt, _ = crop_info
            t0 = time.perf_counter()
            result = predict_text_mask(textmask_session, crop, prompt)
            colors = sample_text_colors(
                crop, result["core_prob"], result["stroke_prob"]
            )
            stats["tm_ms"].append((time.perf_counter() - t0) * 1000)
            stats["blocks"] += 1
            fill = colors["fill_rgb"]
            current = extract_block_colors(img, block["xyxy"], prob=prob)
            if fill is not None and current is not None:
                stats["both"] += 1
                de = color_difference_lab(current.frgb, fill)
                stats["de"].append(de)
                if de < 20:
                    stats["agree"] += 1
            if colors["stroke_rgb"] is not None:
                stats["stroke"] += 1
            ref_v = bool(block.get("src_is_vertical"))
            stats["vert_total"] += 1
            if ref_v == bool(result["is_vertical"]):
                stats["vert_agree"] += 1
            erase = make_erase_mask(result["erase_prob"])
            if erase.any():
                stats["erase_ratio"].append(
                    float((erase > 0).sum()) / max(1, int((prompt > 0).sum()))
                )
    print(
        "  archive blocks=%d both=%d color agree(dE<20)=%d/%d=%.3f median dE=%.1f"
        % (
            stats["blocks"],
            stats["both"],
            stats["agree"],
            stats["both"],
            stats["agree"] / max(1, stats["both"]),
            float(np.median(stats["de"])) if stats["de"] else -1,
        )
    )
    print(
        "  orientation agree=%d/%d=%.3f stroke_blocks=%d erase/prompt_area median=%.3f"
        % (
            stats["vert_agree"],
            stats["vert_total"],
            stats["vert_agree"] / max(1, stats["vert_total"]),
            stats["stroke"],
            float(np.median(stats["erase_ratio"])) if stats["erase_ratio"] else -1,
        )
    )
    print(
        "  per-block ms median=%.1f p90=%.1f"
        % (
            float(np.median(stats["tm_ms"])),
            float(np.percentile(stats["tm_ms"], 90)),
        )
    )

    # 彩色页：当前取色器 vs TextMask fill_rgb
    color_both = color_agree = 0
    color_de = []
    for path in COLOR_PAGES:
        if not osp.exists(path):
            continue
        img = _load_rgb(path)
        boxes, prob = p6._forward_with_probmap(img)
        if boxes is None:
            continue
        for box in boxes:
            pts = np.asarray(box, dtype=np.float32)
            xyxy = [
                int(round(v))
                for v in (pts.min(0).tolist() + pts.max(0).tolist())
            ]
            if xyxy[2] - xyxy[0] < 6 or xyxy[3] - xyxy[1] < 6:
                continue
            current = extract_block_colors(img, xyxy, prob=prob)
            block = {"xyxy": xyxy, "lines": [pts.tolist()]}
            crop_info = _textmask_crop(img, block)
            if crop_info is None:
                continue
            crop, prompt, _ = crop_info
            result = predict_text_mask(textmask_session, crop, prompt)
            fill = sample_text_colors(
                crop, result["core_prob"], result["stroke_prob"]
            )["fill_rgb"]
            if current is not None and fill is not None:
                color_both += 1
                de = color_difference_lab(current.frgb, fill)
                color_de.append(de)
                if de < 25:
                    color_agree += 1
    print(
        "  color pages agree(dE<25)=%d/%d=%.3f median dE=%.1f"
        % (
            color_agree,
            color_both,
            color_agree / max(1, color_both),
            float(np.median(color_de)) if color_de else -1,
        )
    )
    del textmask_session, p6
    gc.collect()


# ── inpaint ───────────────────────────────────────────────────────────────


def _degrade_mask(mask, mode):
    if mode == "exact":
        return mask
    if mode == "under":
        return cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    if mode == "over":
        return cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
    if mode == "shift":
        matrix = np.float32([[1, 0, 6], [0, 1, 6]])
        return cv2.warpAffine(
            mask, matrix, (mask.shape[1], mask.shape[0]), borderValue=0
        )
    raise ValueError(mode)


def _run_inpaint(model, img, mask, blocks):
    out = img.copy()
    work_mask = mask.copy()
    height, width = img.shape[:2]
    for block in blocks:
        xyxy = [int(v) for v in block["xyxy"]]
        x1, y1 = min(xyxy[0], xyxy[2]), min(xyxy[1], xyxy[3])
        x2, y2 = max(xyxy[0], xyxy[2]), max(xyxy[1], xyxy[3])
        window = enlarge_window([x1, y1, x2, y2], width, height, ratio=1.7)
        crop = out[window[1] : window[3], window[0] : window[2]]
        crop_mask = work_mask[window[1] : window[3], window[0] : window[2]]
        if crop_mask.size and (crop_mask > 0).any():
            out[window[1] : window[3], window[0] : window[2]] = model._inpaint(
                crop, crop_mask
            )
        work_mask[y1:y2, x1:x2] = 0
    return out


def section_inpaint(device):
    print("== inpaint:", device)
    from modules.inpaint.base import LamaLarge
    from modules.inpaint.inpaint_lg import LGInpaintInpainter
    from modules.textdetector.detector_paddlev6 import PPOCRv6Detector

    lg = LGInpaintInpainter(device=device, **{"max size": 2048})
    lg.load_model()
    lama = LamaLarge(device=device, inpaint_size=1536, precision="fp32")
    lama.load_model()
    p6 = PPOCRv6Detector(device=device)
    p6.load_model()
    models = {"lg": lg, "lama": lama}

    cases = [
        (PROJECTS[0][0], "003.jpg"),
        (PROJECTS[0][0], "024.jpg"),
        (PROJECTS[1][0], "アドマイヤベガ is SUKI 2_087.jpg"),
        (PROJECTS[1][0], "アドマイヤベガ is SUKI 2_096.jpg"),
        (PROJECTS[2][0], "010.jpeg"),
        (PROJECTS[2][0], "047.jpeg"),
    ]
    for mode in ("exact", "over", "shift"):
        for model_name, model in models.items():
            ocr_res = pages = chroma = over_sum = over_n = edge_sum = edge_n = 0
            t_total = 0.0
            for proj, name in cases:
                base = osp.join(ARCHIVE, proj)
                path = osp.join(base, name)
                if not osp.exists(path):
                    continue
                img = _load_rgb(path)
                mask = _load_mask(base, name)
                blocks = json.load(open(
                    osp.join(base, next(j for p, j in PROJECTS if p == proj)),
                    encoding="utf-8",
                ))["pages"].get(name, [])
                if mask is None or not blocks:
                    continue
                cur_mask = _degrade_mask(mask, mode)
                t0 = time.perf_counter()
                out = _run_inpaint(model, img, cur_mask, blocks)
                t_total += time.perf_counter() - t0
                pages += 1
                height, width = img.shape[:2]
                boxes, _ = p6._forward_with_probmap(out)
                if boxes is not None:
                    for box in boxes:
                        pts = np.asarray(box)
                        cx, cy = float(pts[:, 0].mean()), float(pts[:, 1].mean())
                        if 0 <= int(cy) < height and 0 <= int(cx) < width:
                            if mask[int(cy), int(cx)] > 0:
                                ocr_res += 1
                is_bw = (
                    img.max(axis=2).astype(int) - img.min(axis=2).astype(int)
                ).mean() < 3
                if is_bw and (mask > 0).any():
                    out_sat = out.max(axis=2).astype(int) - out.min(axis=2).astype(int)
                    chroma = max(chroma, int(np.percentile(out_sat[mask > 0], 99.9)))
                if mode == "over":
                    over = _degrade_mask(mask, "over")
                    ring = (over > 0) & (mask == 0)
                    if ring.any():
                        diff = np.abs(
                            out.astype(np.float32) - img.astype(np.float32)
                        ).mean(axis=2)
                        over_sum += float(diff[ring].sum())
                        over_n += int(ring.sum())
                        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
                        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
                        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
                        edge = ring & (np.hypot(gx, gy) > 40)
                        if edge.any():
                            edge_sum += float(diff[edge].sum())
                            edge_n += int(edge.sum())
            line = "  %-5s %-4s pages=%d ocr_in_mask/page=%.2f bw_chroma_p99.9_max=%d sec/page=%.2f" % (
                mode,
                model_name,
                pages,
                ocr_res / max(1, pages),
                chroma,
                t_total / max(1, pages),
            )
            if mode == "over":
                line += " over_ring_diff=%.2f edge_diff=%.2f" % (
                    over_sum / max(1, over_n),
                    edge_sum / max(1, edge_n),
                )
            print(line)

    # under-mask：用 LGTextMask core（只覆盖字形填充）当“漏描边”的脏蒙版
    del p6
    gc.collect()
    textmask_session = create_session(TEXTMASK_MODEL, device=device)
    for proj, name in [
        (PROJECTS[0][0], "003.jpg"),
        (PROJECTS[0][0], "024.jpg"),
        (PROJECTS[1][0], "アドマイヤベガ is SUKI 2_087.jpg"),
    ]:
        base = osp.join(ARCHIVE, proj)
        path = osp.join(base, name)
        if not osp.exists(path):
            continue
        img = _load_rgb(path)
        height, width = img.shape[:2]
        blocks = json.load(open(
            osp.join(base, next(j for p, j in PROJECTS if p == proj)),
            encoding="utf-8",
        ))["pages"].get(name, [])
        core_page = np.zeros((height, width), np.uint8)
        erase_page = np.zeros((height, width), np.uint8)
        for block in blocks:
            crop_info = _textmask_crop(img, block)
            if crop_info is None:
                continue
            crop, prompt, (cx1, cy1, cx2, cy2) = crop_info
            result = predict_text_mask(textmask_session, crop, prompt)
            core = np.where(result["core_prob"] >= 0.55, 255, 0).astype(np.uint8)
            erase = make_erase_mask(result["erase_prob"])
            core_page[cy1:cy2, cx1:cx2] = np.maximum(
                core_page[cy1:cy2, cx1:cx2], core
            )
            erase_page[cy1:cy2, cx1:cx2] = np.maximum(
                erase_page[cy1:cy2, cx1:cx2], erase
            )
        ring = (erase_page > 0) & (core_page == 0)
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        orig_dark = (gray < 128) & ring
        orig_n = int(orig_dark.sum())
        for model_name, model in models.items():
            t0 = time.perf_counter()
            out = _run_inpaint(model, img, core_page, blocks)
            dt = time.perf_counter() - t0
            out_gray = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY)
            left = int(((out_gray < 128) & orig_dark).sum())
            print(
                "  under %-5s %-32s residual=%d/%d=%.3f %.2fs"
                % (model_name, name, left, orig_n, left / max(1, orig_n), dt)
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--section",
        choices=["all", "smoke", "layout", "textmask", "inpaint"],
        default="all",
    )
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    parser.add_argument(
        "--archive",
        default=os.environ.get("BT_LG_PROBE_ARCHIVE", ""),
        help="含 PROJECTS 三套归档工程的样张根目录（layout/textmask/inpaint 必需）",
    )
    parser.add_argument(
        "--color-page",
        action="append",
        default=[],
        help="彩色样张图片路径，可重复传入（textmask 用）",
    )
    args = parser.parse_args()
    global ARCHIVE, COLOR_PAGES
    ARCHIVE = args.archive
    COLOR_PAGES = list(args.color_page)
    needs_samples = any(s in ("layout", "textmask", "inpaint") for s in (
        ["smoke", "layout", "textmask", "inpaint"]
        if args.section == "all"
        else [args.section]
    ))
    if needs_samples and not ARCHIVE:
        parser.error("该 section 需要 --archive <样张归档目录>（或设 BT_LG_PROBE_ARCHIVE）")
    os.makedirs(OUT_DIR, exist_ok=True)
    sections = (
        ["smoke", "layout", "textmask", "inpaint"]
        if args.section == "all"
        else [args.section]
    )
    for section in sections:
        if section == "smoke":
            section_smoke(args.device)
            if args.device == "cuda":
                section_smoke("cpu")
        else:
            globals()["section_" + section](args.device)
        gc.collect()


if __name__ == "__main__":
    main()
