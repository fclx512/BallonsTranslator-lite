"""Compare official PaddleOCR-VL-1.8 with the manga-ft GGUF engine.

Both engines recognize the same detector-provided block crops from a project;
the probe prints per-block text, timing, exact/NFKC-equal rates, and writes a
UTF-8 markdown report to ``tmp/vl18_manga_ft_compare.md``. Read-only: it never
saves the project. Needs the official model directory and the manga-ft GGUF
package (including its bundled llama.cpp runtime) on disk; no network access.

Run from the repo root:

    ballontrans_pylibs_win\\python.exe scripts/probes/ocr_vl18_manga_compare.py [project_dir]
"""

import argparse
import difflib
import os
import os.path as osp
import statistics
import sys
import time
import unicodedata

PROGRAM_PATH = osp.abspath(osp.join(osp.dirname(__file__), "..", ".."))
sys.path.insert(0, PROGRAM_PATH)

DEFAULT_PROJECT = r"D:\汉化\施工区"
REPORT = osp.join(PROGRAM_PATH, "tmp", "vl18_manga_ft_compare.md")


def _norm_text(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _run_one(module, crop):
    t0 = time.perf_counter()
    lines = module._run_batch([crop])[0]
    return lines, time.perf_counter() - t0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", nargs="?", default=DEFAULT_PROJECT)
    parser.add_argument("--pages", type=int, default=3, help="pages with the most blocks to sample")
    parser.add_argument("--blocks", type=int, default=12, help="max blocks per page")
    args = parser.parse_args()

    import torch

    from modules.ocr.ocr_vl18 import PaddleOCRVL18
    from modules.ocr.ocr_vl18_manga_ft import PaddleOCRVL18MangaFT
    from utils.proj_imgtrans import ProjImgTrans

    lines_out = []

    def emit(text=""):
        lines_out.append(text)

    proj = ProjImgTrans(directory=args.project_dir)
    pages = proj.pages
    selected = sorted(pages, key=lambda k: (-len(pages[k]), k))[: max(1, args.pages)]
    emit("# PaddleOCR-VL-1.8 官方 vs manga-ft (GGUF) 逐块对照")
    emit()
    emit(f"- 样本工程：`{args.project_dir}`（{len(pages)} 页）")
    emit(f"- 取样页（块数最多前 {len(selected)} 页）：" + "、".join(f"`{p}` ({len(pages[p])} 块)" for p in selected))
    emit(f"- ocr_vl18 官方设备：`{torch.cuda.is_available() and 'cuda' or 'cpu'}` / torch {torch.__version__}")
    emit(f"- 采样上限：每页前 {args.blocks} 块（跳过无有效四边形的块）")
    emit()

    official = PaddleOCRVL18()
    t0 = time.perf_counter()
    official.load_model()
    official_load = time.perf_counter() - t0
    gguf = PaddleOCRVL18MangaFT()
    t0 = time.perf_counter()
    gguf.load_model()
    gguf_load = time.perf_counter() - t0
    emit("## 1. 模型加载")
    emit(f"- 官方 VL18：**{official_load:.2f}s**（设备 `{official._device}`）")
    emit(f"- manga-ft GGUF：**{gguf_load:.2f}s**（llama-server `{gguf.model.base_url}`）")
    emit()

    total = 0
    exact = 0
    nfkc_equal = 0
    diff_rows = []
    old_same_official = 0
    old_same_gguf = 0
    combine_times = {"official": [], "gguf": []}
    ocr2_nonempty = 0
    empty_official = 0
    empty_gguf = 0
    first_official = None
    first_gguf = None

    for page in selected:
        blks = pages[page]
        img = proj.read_img(page)
        emit(f"## 页 `{page}`（{len(blks)} 块，取前 {min(args.blocks, len(blks))} 块）")
        emit()
        for index, block in enumerate(blks[: args.blocks]):
            crop = official.crop_block(img, block)
            if crop is None:
                continue
            old_text = "".join(block.text) if block.text else ""
            off_lines, off_s = _run_one(official, crop)
            gg_lines, gg_s = _run_one(gguf, crop)
            sub_lines = gguf.model.recognize(
                crop, prompt="OCR2:", max_tokens=int(gguf.get_param_value("max_new_tokens"))
            )
            if first_official is None:
                first_official = off_s
                first_gguf = gg_s
            else:
                combine_times["official"].append(off_s)
                combine_times["gguf"].append(gg_s)
            off_text = "".join(off_lines)
            gg_text = "".join(gg_lines)
            sub_text = "".join(sub_lines)
            if sub_text:
                ocr2_nonempty += 1
            if not off_text:
                empty_official += 1
            if not gg_text:
                empty_gguf += 1
            total += 1
            is_exact = off_text == gg_text
            is_nfkc = _norm_text(off_text) == _norm_text(gg_text)
            exact += int(is_exact)
            nfkc_equal += int(is_nfkc)
            old_same_official += int(old_text == off_text)
            old_same_gguf += int(old_text == gg_text)
            status = "一致" if is_exact else ("仅全半角/空白差" if is_nfkc else "**不同**")
            emit(f"### 块 {index}　crop {crop.shape[1]}x{crop.shape[0]}　{status}")
            emit(f"- 官方：`{off_text or '(空)'}`　{off_s * 1000:.0f}ms")
            emit(f"- GGUF：`{gg_text or '(空)'}`　{gg_s * 1000:.0f}ms")
            if sub_text:
                emit(f"- GGUF OCR2（副文本）：`{sub_text}`")
            if old_text:
                emit(f"- 项目既有文本：`{old_text}`")
            if not is_exact:
                ratio = difflib.SequenceMatcher(None, off_text, gg_text).ratio()
                diff_rows.append((page, index, off_text, gg_text, ratio))
            emit()

    emit("## 汇总")
    emit(f"- 对比块数：**{total}**")
    emit(f"- 逐字一致：**{exact}/{total}**（{exact / max(1, total) * 100:.1f}%）")
    emit(f"- NFKC/去空白后一致：**{nfkc_equal}/{total}**（{nfkc_equal / max(1, total) * 100:.1f}%）")
    emit(f"- 差于项目既有文本的块：官方 {total - old_same_official} 块、GGUF {total - old_same_gguf} 块（既有文本不是标准答案）")
    emit(f"- OCR2 返回非空的块：{ocr2_nonempty}/{total}")
    emit(f"- 输出为空的块：官方 {empty_official}、GGUF {empty_gguf}")
    if combine_times["official"]:
        emit(f"- 单块耗时（不含首块预热）：官方中位 {statistics.median(combine_times['official']) * 1000:.0f}ms"
             f"（首块 {first_official * 1000:.0f}ms）；GGUF 中位 {statistics.median(combine_times['gguf']) * 1000:.0f}ms"
             f"（首块 {first_gguf * 1000:.0f}ms）")
    emit()
    if diff_rows:
        emit("## 差异块清单")
        emit()
        emit("| 页 | 块 | 官方 | GGUF | 相似度 |")
        emit("| --- | ---: | --- | --- | ---: |")
        for page, index, off_text, gg_text, ratio in diff_rows:
            emit(f"| `{page}` | {index} | `{off_text or '(空)'}` | `{gg_text or '(空)'}` | {ratio:.2f} |")
    else:
        emit("无文本差异。")

    official.unload_model(empty_cache=True)
    gguf.unload_model(empty_cache=True)

    os.makedirs(osp.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as stream:
        stream.write("\n".join(lines_out) + "\n")
    print("report written:", REPORT)
    print(f"blocks={total} exact={exact} nfkc={nfkc_equal} diffs={len(diff_rows)} ocr2={ocr2_nonempty}")
    print(f"load official={official_load:.2f}s gguf={gguf_load:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
