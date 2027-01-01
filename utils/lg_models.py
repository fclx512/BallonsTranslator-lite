"""neavo LG 系列（LinguaGacha）三个 ONNX 模型的纯推理封装。

只依赖 numpy / cv2 / onnxruntime，不导入 Qt 与 torch；会话由调用方创建
（``utils/onnx_session.py::create_session``）后传入。三个模型各管一段：

- ``predict_layout``（LGLayout-20270101）：整页 ``bubble`` / ``block`` /
  ``panel`` 检测，气泡带实例掩膜。输出坐标已换算回原图。
- ``predict_text_mask``（LGTextMask-20270101）：粗选区 → ``erase`` / ``core``
  / ``stroke`` 三路概率 + 方向；``sample_text_colors`` 按模型卡阈值从
  ``core`` / ``stroke`` 概率取填充色与描边色。
- ``inpaint_lg``（LGInpaint-20270101）：脏蒙版容忍修复；输入图像必须保持
  **未挖空**，模型自己在 12px 方形包络内决定擦什么、留什么。

数值口径照模型卡：RGB 进 RGB 出、reflect/zero 补边对齐 stride、``mask``
输入取 ``>0`` 为 1（不要求 0/255）。样本不足时宁可返回 None，不猜色。
"""

import math
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from .color_extract import CHROMA_LOW, color_difference_lab

LAYOUT_CLASS_NAMES = {0: "bubble", 1: "block", 2: "panel"}
LAYOUT_THRESHOLDS = {0: 0.35, 1: 0.35, 2: 0.45}

TEXTMASK_ERASE_THRESHOLD = 0.42
TEXTMASK_CORE_THRESHOLDS = (0.72, 0.55, 0.35)
TEXTMASK_CORE_MIN_PIXELS = 6
TEXTMASK_STROKE_THRESHOLDS = (0.72, 0.55)
TEXTMASK_STROKE_MIN_PIXELS = 16
TEXTMASK_STROKE_MIN_CORE_RATIO = 0.08
TEXTMASK_STROKE_MIN_DE = 24.0

INPAINT_ENVELOPE_RADIUS = 12

# LGTextMask 固定输入方形边长。ORT CUDA EP 在动态形状切换时会重新准备卷积
# 内核（实测每次 ~280ms），多开会话吃显存且曾触发 GPU 驱动 TDR（0x116）——
# 改用单会话 + 固定输入形状：小于该边长 reflect 补齐，大于则等比缩小后推理、
# 概率再放回原尺寸。640 覆盖实测样张 96% 的块（最大 676，无一块 >768），实测
# GPU 稳态 ~20ms/块；取色 dE 中位 0，大块 erase IoU 均值 0.918。
TEXTMASK_INPUT_SIZE = 640


def _to_rgb_u8(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    elif img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_RGBA2RGB)
    return np.ascontiguousarray(img[:, :, :3]).astype(np.uint8)


# ── LGLayout-20270101 ──────────────────────────────────────────────────────


def preprocess_layout(
    rgb: np.ndarray,
    min_long: int = 320,
    max_edge: int = 1024,
    max_upscale: float = 4.0,
    stride: int = 32,
):
    """整页图 → NCHW float32 张量；返回 ``(tensor, scale, (nh, nw), (ph, pw))``。"""
    rgb = _to_rgb_u8(rgb)
    h, w = rgb.shape[:2]
    long_edge = max(h, w)
    scale = min(1.0, max_edge / long_edge)
    if long_edge < min_long:
        scale = min(max_upscale, min_long / long_edge)
    nh, nw = max(1, round(h * scale)), max(1, round(w * scale))
    resized = cv2.resize(
        rgb,
        (nw, nh),
        interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR,
    )
    pad_b, pad_r = (-nh) % stride, (-nw) % stride
    padded = cv2.copyMakeBorder(
        resized, 0, pad_b, 0, pad_r, cv2.BORDER_CONSTANT, value=(114, 114, 114)
    )
    tensor = (padded.transpose(2, 0, 1)[None].astype(np.float32)) / 255.0
    return tensor, scale, (nh, nw), (nh + pad_b, nw + pad_r)


def predict_layout(
    session,
    rgb: np.ndarray,
    thresholds: Optional[Dict[int, float]] = None,
    nms_iou: float = 0.70,
    min_long: int = 320,
    max_edge: int = 1024,
    max_upscale: float = 4.0,
) -> List[Dict[str, object]]:
    """跑 LGLayout 前向并做逐类 NMS；气泡额外解码全分辨率概率掩膜。

    返回条目 ``{"class_id", "class_name", "score", "box_xyxy", "mask_prob"}``，
    ``mask_prob`` 仅 ``bubble`` 非 None、为原图分辨率的 sigmoid 概率 float32。
    """
    rgb = _to_rgb_u8(rgb)
    h, w = rgb.shape[:2]
    thresholds = thresholds or LAYOUT_THRESHOLDS
    tensor, scale, (nh, nw), (ph, pw) = preprocess_layout(
        rgb, min_long=min_long, max_edge=max_edge, max_upscale=max_upscale
    )
    output0, output1 = session.run(["output0", "output1"], {"images": tensor})

    preds = output0[0].T  # [anchors, 4 + 3 + 32]
    boxes_xywh = preds[:, :4]
    cls_scores = preds[:, 4:7]
    mask_coeffs = preds[:, 7:]
    protos = output1[0]  # [32, mh, mw]

    cls_ids = np.argmax(cls_scores, axis=1)
    confs = cls_scores[np.arange(len(cls_ids)), cls_ids]
    keep = np.array(
        [
            c >= thresholds.get(int(k), LAYOUT_THRESHOLDS.get(int(k), 0.5))
            for k, c in zip(cls_ids, confs)
        ],
        dtype=bool,
    )
    if not keep.any():
        return []
    boxes_xywh = boxes_xywh[keep]
    cls_ids = cls_ids[keep]
    confs = confs[keep]
    mask_coeffs = mask_coeffs[keep]

    xyxy = np.empty_like(boxes_xywh)
    xyxy[:, 0] = boxes_xywh[:, 0] - boxes_xywh[:, 2] / 2
    xyxy[:, 1] = boxes_xywh[:, 1] - boxes_xywh[:, 3] / 2
    xyxy[:, 2] = boxes_xywh[:, 0] + boxes_xywh[:, 2] / 2
    xyxy[:, 3] = boxes_xywh[:, 1] + boxes_xywh[:, 3] / 2

    detections: List[Dict[str, object]] = []
    for cid in (0, 1, 2):
        idx = np.where(cls_ids == cid)[0]
        if len(idx) == 0:
            continue
        b_xywh_cv = [
            [
                float(xyxy[i, 0]),
                float(xyxy[i, 1]),
                float(xyxy[i, 2] - xyxy[i, 0]),
                float(xyxy[i, 3] - xyxy[i, 1]),
            ]
            for i in idx
        ]
        kept = cv2.dnn.NMSBoxes(
            b_xywh_cv,
            confs[idx].tolist(),
            float(thresholds.get(cid, LAYOUT_THRESHOLDS[cid])),
            nms_iou,
        )
        if len(kept) == 0:
            continue
        for k in np.asarray(kept).reshape(-1):
            i = idx[k]
            box_orig = np.clip(
                xyxy[i] / scale, [0, 0, 0, 0], [w, h, w, h]
            ).astype(np.float64)
            mask_prob = None
            if cid == 0:  # 只有 bubble 解实例掩膜
                raw = np.tensordot(mask_coeffs[i], protos, axes=(0, 0))
                prob = 1.0 / (1.0 + np.exp(-np.clip(raw, -40.0, 40.0)))
                prob = cv2.resize(prob, (pw, ph), interpolation=cv2.INTER_LINEAR)
                prob = prob[:nh, :nw]
                mask_prob = cv2.resize(
                    prob, (w, h), interpolation=cv2.INTER_LINEAR
                ).astype(np.float32)
            detections.append(
                {
                    "class_id": int(cid),
                    "class_name": LAYOUT_CLASS_NAMES[cid],
                    "score": float(confs[i]),
                    "box_xyxy": box_orig,
                    "mask_prob": mask_prob,
                }
            )
    detections.sort(key=lambda d: (-float(d["score"]), d["class_id"]))
    return detections


def resolve_bubble_masks(
    detections: List[Dict[str, object]], page_shape: Tuple[int, int]
) -> List[Dict[str, object]]:
    """连体气泡去重：重叠像素归 ``mask_prob * confidence`` 最大且 ≥0.5 的实例。

    在传入列表上为每个 bubble 写入 ``binary_mask``（uint8 0/255，互斥）；
    非 bubble 条目不动。没有气泡时零开销。
    """
    bubbles = [d for d in detections if d.get("class_id") == 0]
    if not bubbles:
        return detections
    h, w = page_shape
    best = np.zeros((h, w), np.float32)
    owner = np.full((h, w), -1, np.int32)
    for index, det in enumerate(bubbles):
        prob = det.get("mask_prob")
        if prob is None:
            continue
        valid = prob >= 0.50
        score = prob * float(det.get("score", 0.0))
        better = valid & (score > best)
        best[better] = score[better]
        owner[better] = index
    for index, det in enumerate(bubbles):
        det["binary_mask"] = np.where(owner == index, 255, 0).astype(np.uint8)
    return detections


# ── LGTextMask-20270101 ────────────────────────────────────────────────────


def predict_text_mask(
    session,
    rgb: np.ndarray,
    prompt_mask: np.ndarray,
    stride: int = 32,
    input_size: int = TEXTMASK_INPUT_SIZE,
) -> Dict[str, object]:
    """局部 RGB 裁块 + 粗选区 → 三路概率与方向（固定方形输入，单会话）。

    ``rgb`` uint8 HxWx3（RGB），``prompt_mask`` 与裁块同形（非零即选区，
    输入内部统一二值化为 0/1）。输出概率已放大回原裁块尺寸。
    """
    rgb = _to_rgb_u8(rgb)
    h, w = rgb.shape[:2]
    prompt = (np.asarray(prompt_mask) > 0).astype(np.uint8)
    if prompt.shape[:2] != (h, w):
        prompt = cv2.resize(prompt, (w, h), interpolation=cv2.INTER_NEAREST)
    side = max(32, int(input_size))
    if stride:
        side += (-side) % stride
    scale = min(1.0, side / float(max(h, w)))
    if scale < 1.0:
        nh, nw = max(1, int(round(h * scale))), max(1, int(round(w * scale)))
        rgb_work = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
        prompt_work = cv2.resize(prompt, (nw, nh), interpolation=cv2.INTER_NEAREST)
    else:
        nh, nw = h, w
        rgb_work, prompt_work = rgb, prompt
    if nh < side or nw < side:
        rgb_work = np.pad(
            rgb_work, ((0, side - nh), (0, side - nw), (0, 0)), mode="reflect"
        )
        prompt_work = np.pad(
            prompt_work, ((0, side - nh), (0, side - nw)), mode="constant",
            constant_values=0,
        )
    x = np.concatenate(
        [
            rgb_work.transpose(2, 0, 1).astype(np.float32) / 255.0,
            prompt_work[None, ...].astype(np.float32),
        ],
        axis=0,
    )[None, ...].astype(np.float32)
    mask, orient = session.run(["mask", "orient"], {"input": x})
    probs = mask[0, :, :nh, :nw]
    if scale < 1.0:
        probs = np.stack(
            [
                cv2.resize(p, (w, h), interpolation=cv2.INTER_LINEAR)
                for p in probs
            ],
            axis=0,
        )
    sin_t, cos_t = float(orient[0, 1]), float(orient[0, 2])
    return {
        "erase_prob": probs[0].astype(np.float32),
        "core_prob": probs[1].astype(np.float32),
        "stroke_prob": probs[2].astype(np.float32),
        "is_vertical": float(orient[0, 0]) > 0.5,
        "angle_deg": math.degrees(math.atan2(sin_t, cos_t)),
    }


def make_erase_mask(
    erase_prob: np.ndarray, threshold: float = TEXTMASK_ERASE_THRESHOLD
):
    """``erase`` 概率 → uint8 0/255 擦除掩膜（模型卡推荐阈值 0.42）。"""
    return np.where(erase_prob >= threshold, 255, 0).astype(np.uint8)


def _chroma(rgb) -> float:
    arr = np.asarray(rgb, dtype=np.uint8).reshape(1, 1, 3)
    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).astype(np.float32)[0, 0]
    return float(np.linalg.norm(lab[1:] - 128.0))


def sample_text_colors(
    rgb: np.ndarray,
    core_prob: np.ndarray,
    stroke_prob: np.ndarray,
) -> Dict[str, object]:
    """按模型卡采样阈值取填充色（core）与描边色（stroke），并给出渲染用色。

    填充色：依次尝试 ``0.72 / 0.55 / 0.35``，取首个像素数 ≥6 的阈值内的
    中位 RGB；描边色：``0.72 / 0.55``，要求 ≥16 px、≥ core 面积 8%，且与
    填充色 LAB 色距 ≥24（排除抗锯齿/光晕），否则 ``stroke_rgb`` 为 None。

    ``fill_rgb`` 是给渲染前景色用的最终建议色：实测白描边彩字（彩色拟声词
    常见样式）上模型的 ``core`` 会落在白描边上、``stroke`` 落在彩色笔画上，
    照抄 core 会得到白字。这里复用既有取色器口径（``utils/color_extract.py``
    的 ``CHROMA_LOW``）：两色并立时有彩者为字色；都无彩时取更暗者（黑字白边
    → 黑）。只有一色可用时直接取它。
    """
    rgb = _to_rgb_u8(rgb)
    core_rgb = None
    core_area = 0
    for threshold in TEXTMASK_CORE_THRESHOLDS:
        mask = core_prob >= threshold
        area = int(mask.sum())
        if area >= TEXTMASK_CORE_MIN_PIXELS:
            median = np.median(rgb[mask], axis=0)
            core_rgb = [int(round(float(v))) for v in median]
            core_area = area
            break
    stroke_rgb = None
    stroke_area = 0
    if core_rgb is not None:
        for threshold in TEXTMASK_STROKE_THRESHOLDS:
            mask = stroke_prob >= threshold
            area = int(mask.sum())
            if area < TEXTMASK_STROKE_MIN_PIXELS:
                continue
            if area < core_area * TEXTMASK_STROKE_MIN_CORE_RATIO:
                continue
            median = np.median(rgb[mask], axis=0)
            candidate = [int(round(float(v))) for v in median]
            if color_difference_lab(core_rgb, candidate) < TEXTMASK_STROKE_MIN_DE:
                continue
            stroke_rgb = candidate
            stroke_area = area
            break
    fill_rgb = core_rgb
    if core_rgb is not None and stroke_rgb is not None:
        core_chroma = _chroma(core_rgb)
        stroke_chroma = _chroma(stroke_rgb)
        if stroke_chroma >= CHROMA_LOW > core_chroma:
            fill_rgb = stroke_rgb
        elif core_chroma < CHROMA_LOW and stroke_chroma < CHROMA_LOW:
            if sum(core_rgb) > sum(stroke_rgb):
                fill_rgb = stroke_rgb
    # 白描边彩字上模型会把白描边当 core、彩色笔画 stroke 置信度偏低（够不到
    # 0.55 的 stroke 采样门）。core 是亮无彩色而常规 stroke 又没取到时，用
    # 低阈值 stroke 概率兜底取一色，避免把前景色落成白色。
    if (
        core_rgb is not None
        and min(core_rgb) >= 200
        and _chroma(core_rgb) < CHROMA_LOW
        and fill_rgb == core_rgb
    ):
        for threshold in (0.30, 0.25, 0.20):
            mask = stroke_prob >= threshold
            if int(mask.sum()) < 32:
                continue
            median = np.median(rgb[mask], axis=0)
            candidate = [int(round(float(v))) for v in median]
            if (
                _chroma(candidate) >= CHROMA_LOW
                or color_difference_lab(core_rgb, candidate) >= 24.0
            ):
                fill_rgb = candidate
                break
    return {
        "core_rgb": core_rgb,
        "stroke_rgb": stroke_rgb,
        "fill_rgb": fill_rgb,
        "core_area": core_area,
        "stroke_area": stroke_area,
    }


# ── LGInpaint-20270101 ─────────────────────────────────────────────────────


def inpaint_lg(
    session,
    rgb: np.ndarray,
    mask: np.ndarray,
    stride: int = 64,
    envelope_radius: int = INPAINT_ENVELOPE_RADIUS,
    max_side: int = 0,
) -> np.ndarray:
    """脏蒙版容忍修复；返回与原图同尺寸的 RGB uint8。

    ``rgb`` 必须保持原样（**不要**先按 mask 挖空），``mask`` 非零即选区。
    仅在 ``mask`` 的 ``envelope_radius`` 方形膨胀包络内回贴模型输出，包络外
    与原图逐像素一致（模型输出本身也已在包络外等于输入）。``max_side > 0``
    时超限裁块先缩到该边长再推理、结果放大回贴（省显存，代价是细节）。
    """
    rgb = _to_rgb_u8(rgb)
    h, w = rgb.shape[:2]
    mask_bin = (np.asarray(mask) > 0).astype(np.uint8)
    if mask_bin.shape[:2] != (h, w):
        mask_bin = cv2.resize(mask_bin, (w, h), interpolation=cv2.INTER_NEAREST)

    work_rgb, work_mask = rgb, mask_bin
    scale = 1.0
    if max_side and max(h, w) > max_side:
        scale = max_side / float(max(h, w))
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        work_rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
        work_mask = cv2.resize(mask_bin, (nw, nh), interpolation=cv2.INTER_NEAREST)

    wh, ww = work_rgb.shape[:2]
    pad_h, pad_w = (-wh) % stride, (-ww) % stride
    img = (
        np.pad(
            work_rgb, ((0, pad_h), (0, pad_w), (0, 0)), mode="reflect"
        ).astype(np.float32)
        / 255.0
    )
    msk = np.pad(
        work_mask.astype(np.float32),
        ((0, pad_h), (0, pad_w)),
        mode="constant",
        constant_values=0.0,
    )
    img_in = img.transpose(2, 0, 1)[None, ...].astype(np.float32)
    msk_in = msk[None, None, ...].astype(np.float32)
    out = session.run(["inpainted"], {"image": img_in, "mask": msk_in})[0]
    pred = np.clip(
        out[0, :, :wh, :ww].transpose(1, 2, 0) * 255.0 + 0.5, 0, 255
    ).astype(np.uint8)
    if scale != 1.0:
        pred = cv2.resize(pred, (w, h), interpolation=cv2.INTER_LINEAR)

    kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (2 * envelope_radius + 1, 2 * envelope_radius + 1)
    )
    keep = cv2.dilate(mask_bin, kernel) > 0
    result = rgb.copy()
    result[keep] = pred[keep]
    return result


def crop_around_mask(
    rgb: np.ndarray,
    mask: np.ndarray,
    pad: int = 16,
    min_side: int = 64,
) -> Tuple[np.ndarray, np.ndarray, Tuple[int, int, int, int]]:
    """按 mask 外接框裁出带余量的局部块（整页级调用用，管线逐块已由基类裁好）。

    返回 ``(crop_rgb, crop_mask, (x1, y1, x2, y2))``；无 mask 像素时返回整图。
    """
    ys, xs = np.nonzero(np.asarray(mask) > 0)
    h, w = rgb.shape[:2]
    if xs.size == 0:
        return rgb, mask, (0, 0, w, h)
    x1 = max(0, int(xs.min()) - pad)
    y1 = max(0, int(ys.min()) - pad)
    x2 = min(w, int(xs.max()) + 1 + pad)
    y2 = min(h, int(ys.max()) + 1 + pad)
    if x2 - x1 < min_side or y2 - y1 < min_side:
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        half_w = max(min_side // 2, (x2 - x1) // 2)
        half_h = max(min_side // 2, (y2 - y1) // 2)
        x1, x2 = max(0, cx - half_w), min(w, cx + half_w)
        y1, y2 = max(0, cy - half_h), min(h, cy + half_h)
    return rgb[y1:y2, x1:x2], mask[y1:y2, x1:x2], (x1, y1, x2, y2)
