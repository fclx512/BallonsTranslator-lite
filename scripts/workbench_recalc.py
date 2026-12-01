#!/usr/bin/env python3
"""泛用工作台的参数复算台（只读）。

为什么常驻：C1／C2／C4 的判据与参数是"测出来的"——分组阈值、判据命中率都要
靠真实项目**反复复算**来调整（`ui/batch_merge.py::MergeConfig` 的阈值、
`ProgramConfig` 的工作台设置项）。本工具把这些复算收成一个入口，改判据前后
各跑一次即可对比。

子命令（全部只读；脚本末尾自证样本顶层文件 mtime 未变）：

    merge   [--sweep]                分组口径：组／框／对／rotated／
                                     oversize／suspect；--sweep 追加阈值敏感度扫描
    c1                               批量简单背景修复的判据命中率
                                     （simple／complex／unknown）
    list                             只打印样本概况（页数／块数／标签）

（原 ``expand`` 子命令随批量框扩张退役，2026-09-26；``queue``／``review``／
``hook`` 随人工标签与误识别筛选器退役，2026-12-01。）

用法：

    ./ballontrans_pylibs_win/python.exe scripts/workbench_recalc.py merge \\
        --project "D:\\汉化\\施工区" --sweep

需要 `ballontrans_pylibs_win` 的 Python（依赖 cv2／onnxruntime 等；`hook` 还要
识别模型）。样本目录约定为**只读**：本工具绝不写项目文件，写操作只在
`ui/batch_*.py` 的 `apply` 里发生。
"""

import argparse
import itertools
import json
import os
import os.path as osp
import sys
import time

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ── 通用：只读自证 ──────────────────────────────────────────────


def snapshot(directory: str) -> dict:
    """记录样本顶层文件的 mtime／size，跑完比对，自证只读。"""
    out = {}
    for name in os.listdir(directory):
        path = osp.join(directory, name)
        if osp.isfile(path):
            st = os.stat(path)
            out[name] = (st.st_mtime, st.st_size)
    return out


def assert_readonly(directory: str, before: dict) -> None:
    changed = []
    for name, (mtime, size) in before.items():
        path = osp.join(directory, name)
        if not osp.isfile(path):
            changed.append(name + " (gone)")
            continue
        st = os.stat(path)
        if (st.st_mtime, st.st_size) != (mtime, size):
            changed.append(name)
    backup = osp.isdir(osp.join(directory, ".bt_batch_backup"))
    print("")
    print("[只读自证] 样本顶层文件被改动 %d 个 %s" % (len(changed), changed or ""))
    print("[只读自证] 样本目录里出现 .bt_batch_backup：%s" % backup)


def load_project(directory: str):
    from utils.proj_imgtrans import ProjImgTrans

    return ProjImgTrans(directory=directory)


def project_stats(proj) -> dict:
    blocks = sum(len(b) for b in proj.pages.values())
    return {
        "pages": len(proj.pages),
        "blocks": blocks,
        "not_found": len(getattr(proj, "not_found_pages", {}) or {}),
    }


def _percentiles(values, quantiles):
    if not values:
        return [0 for _ in quantiles]
    values = sorted(values)
    n = len(values)
    out = []
    for q in quantiles:
        idx = n - 1 if q >= 1.0 else max(0, int(n * q) - 1)
        out.append(values[idx])
    return out


# ── merge：C2 分组口径 ─────────────────────────────────────────


def cmd_merge(args) -> int:
    from ui.batch_merge import BatchMerge, MergeConfig

    proj = load_project(args.project)
    stats = project_stats(proj)
    print("样本：%s" % args.project)
    print("页数=%d 块数=%d not_found=%d" % (stats["pages"], stats["blocks"], stats["not_found"]))
    info = proj._image_info
    have_size = sum(
        1
        for p in proj.pages
        if (info.get(p) or {}).get("width") and (info.get(p) or {}).get("height")
    )
    print("image_info 含宽高的页 = %d/%d" % (have_size, len(proj.pages)))

    def run(cfg):
        t0 = time.time()
        return BatchMerge(proj, config=cfg).plan(), time.time() - t0

    cfg = MergeConfig(
        oversize_ratio=float(args.oversize_ratio)
    ) if args.oversize_ratio is not None else MergeConfig()
    report, elapsed = run(cfg)
    print("")
    print("=== 默认口径（MergeConfig）===")
    print("耗时 %.1fs" % elapsed)
    print(
        "group_count=%d member_count=%d pair_count=%d excluded=%d rotated=%d "
        "oversize=%d suspect=%d apply_default=%d"
        % (
            report["group_count"], report["member_count"], report["pair_count"],
            report["excluded"], report["rotated"], report["oversize"],
            report["suspect"], report["apply_default"],
        )
    )
    print("（设计 §16 的旧口径记录：435 组 / 1323 框 / 1042 对，含全部块、无排除）")
    print("（实测报告 2026-09-16 默认口径：380 组 / 1173 框 / 1113 对）")
    if report["groups"]:
        sizes = {}
        for g in report["groups"]:
            sizes[g.size] = sizes.get(g.size, 0) + 1
        print("组大小分布（框数:组数）：%s" % ", ".join(
            "%d:%d" % (k, sizes[k]) for k in sorted(sizes)
        ))
        bases = {}
        for g in report["groups"]:
            bases[g.basis] = bases.get(g.basis, 0) + 1
        print("方向判定依据分布：%s" % bases)
        print("误聚组（D33d）：")
        for g in report["groups"]:
            if g.oversize:
                w = g.bbox[2] - g.bbox[0]
                h = g.bbox[3] - g.bbox[1]
                page = info.get(g.pagename) or {}
                print(
                    "  %s bbox=%s (%dx%d) 页=%sx%s 成员=%s"
                    % (g.pagename, g.bbox, w, h, page.get("width"),
                       page.get("height"), g.indices)
                )

    if args.sweep:
        print("")
        print("=== 阈值敏感度扫描（overlap_min × size_ratio_min × max_gap_ratio）===")
        print("overlap size gap | groups members pairs oversize suspect  秒")
        rows = []
        for ov, sr, mg in itertools.product(
            (0.5, 0.6, 0.7), (0.0, 0.6, 0.8), (0.6, 1.0, 1.5, 2.0)
        ):
            rep, el = run(
                MergeConfig(overlap_min=ov, size_ratio_min=sr, max_gap_ratio=mg)
            )
            rows.append((ov, sr, mg, rep["group_count"], rep["member_count"],
                         rep["pair_count"], rep["oversize"], rep["suspect"], el))
            print(
                "%7s %4s %3s | %6d %7d %5d %8d %7d %4.1f"
                % (ov, sr, mg, rep["group_count"], rep["member_count"],
                   rep["pair_count"], rep["oversize"], rep["suspect"], el)
            )
        groups = [r[3] for r in rows]
        print("组数范围 %d ~ %d（默认口径 %d，波动越小说明阈值越不敏感）"
              % (min(groups), max(groups), report["group_count"]))
        print("调参方向：组数偏高先调小 max_gap_ratio；size_ratio_min 是唯一有实质"
              "影响的门限（关掉它组数会明显上升）；overlap_min 几乎不起作用。")

    if args.json:
        print(json.dumps({
            "pages": stats["pages"],
            "blocks": stats["blocks"],
            "group_count": report["group_count"],
            "member_count": report["member_count"],
            "pair_count": report["pair_count"],
            "excluded": report["excluded"],
            "rotated": report["rotated"],
            "oversize": report["oversize"],
            "suspect": report["suspect"],
        }, ensure_ascii=False))
    return 0


# ── c1：批量简单背景修复的判据命中率 ───────────────────────────


def cmd_c1(args) -> int:
    from ui.batch_inpaint import BatchSimpleInpaint

    proj = load_project(args.project)
    stats = project_stats(proj)
    print("样本：%s" % args.project)
    print("页数=%d 块数=%d" % (stats["pages"], stats["blocks"]))
    t0 = time.time()
    plan = BatchSimpleInpaint(proj, None).plan()
    total = plan["simple"] + plan["complex"] + plan["unknown"]
    print("")
    print("=== C1 判据命中率（classify_simple）===")
    print("耗时 %.1fs" % (time.time() - t0))
    print("simple=%d complex=%d unknown=%d 块数=%d" % (
        plan["simple"], plan["complex"], plan["unknown"], total))
    if total:
        print("占比：simple %.1f%% / complex %.1f%% / unknown %.1f%%" % (
            plan["simple"] / total * 100,
            plan["complex"] / total * 100,
            plan["unknown"] / total * 100,
        ))
    print("有可涂块的页=%d/%d" % (plan["page_count"], stats["pages"]))
    print("（基线：逐行框 8.3% simple / 85.9% unknown；合并成气泡级后 51.3% / 32.0%）")
    print(
        "判据要求「裁剪区内有一条盖住全部遮罩像素的闭合气泡轮廓」——命中率与"
        "框的粒度绑定：逐行框喂进去必然判不出，C2 合并之后再跑才有意义。"
    )
    if args.json:
        print(json.dumps({k: plan[k] for k in ("simple", "complex", "unknown", "page_count")},
                         ensure_ascii=False))
    return 0


# ── list ──────────────────────────────────────────────────────


def cmd_list(args) -> int:
    proj = load_project(args.project)
    stats = project_stats(proj)
    info = proj._image_info
    print("样本：%s" % args.project)
    print("页数=%d 块数=%d not_found=%d" % (stats["pages"], stats["blocks"], stats["not_found"]))
    det_models = {}
    tags = {}
    for blks in proj.pages.values():
        for blk in blks:
            det = getattr(blk, "det_model", None)
            if det:
                det_models[det] = det_models.get(det, 0) + 1
            for tid in (blk.tags or {}):
                tags[tid] = tags.get(tid, 0) + 1
    print("det_model 分布：%s" % det_models)
    print("标签分布：%s" % tags)
    have_size = sum(
        1 for p in proj.pages
        if (info.get(p) or {}).get("width") and (info.get(p) or {}).get("height")
    )
    print("image_info 含宽高的页=%d/%d" % (have_size, len(proj.pages)))
    return 0


# ── main ──────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(
        description="泛用工作台的参数复算台（只读）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("用法：")[-1],
    )
    parser.add_argument("command",
                        choices=["merge", "c1", "list"])
    parser.add_argument("--project", required=True,
                        help="项目目录（含 imgtrans_*.json 与图片）")
    parser.add_argument("--json", action="store_true",
                        help="额外打印一行机器可读 JSON")
    parser.add_argument("--sweep", action="store_true",
                        help="merge：追加阈值敏感度扫描")
    parser.add_argument("--oversize-ratio", type=float, default=None,
                        help="merge：误聚阈值（缺省取设置里的值）")
    args = parser.parse_args()

    if not osp.isdir(args.project):
        print("项目目录不存在：%s" % args.project)
        return 2

    before = snapshot(args.project)
    handlers = {
        "merge": cmd_merge, "c1": cmd_c1, "list": cmd_list,
    }
    try:
        code = handlers[args.command](args)
    finally:
        assert_readonly(args.project, before)
    return code


if __name__ == "__main__":
    sys.exit(main())
