"""块级低置信度标签：OCR 分数驱动的程序标签。

收敛口径（2026-12-01）：本模块只保留 ``ocr_low_conf`` 一个标签。

- 标签 = 块的持久属性 ``TextBlock.tags``（dict，键为类型 id），随
  ``TextBlock.to_dict``（vars 全量导出）自动随项目 JSON 保存；
- 唯一写入点 ``apply_ocr_confidence_tag``（报分数的 OCR 引擎按阈值自动挂/
  摘）与 ``apply_ocr_text_anomaly_tag``（确定性文本异常规则追加 ``reasons``）；
  人工没有打标入口；
- **人工编辑原文即知情**：原文被改写后清除全部程序标签
  （``prune_program_tags_after_source_edit`` 供原文面板链路用，写原文的
  框级动作命令直接调 ``clear_program_tags``）；
- 历史标签 id（人工待办、误识别、手写/拟声）读取时一律忽略、原样保留
  不重写——旧工程不迁移、不报废，但界面不再显示；
- 名称在字面量定义处用 ``QCoreApplication.translate`` 显式标注上下文
  （i18n 模块级翻译表规则），下游直接使用已翻译值。
  **加载顺序约束：** 本模块被 ``modules/ocr`` 等模块顶层导入，任何在
  启动翻译器安装前的导入（如模块 resolve() 探测）都会把名字冻结成
  英文——launch.py 的翻译器安装必须先于一切模块导入。
"""

from dataclasses import dataclass
from typing import Dict, List, Optional

from qtpy.QtCore import QCoreApplication

from .textblock import TextBlock

LOW_CONF_ID = "ocr_low_conf"


@dataclass(frozen=True)
class TagDef:
    id: str
    name: str  # 已翻译显示名
    glyph: str  # 画布徽标字形
    nature: str = "doubt"  # 保留字段：徽标取色仍按疑点暖色


TAG_DEFS = [
    TagDef(
        LOW_CONF_ID,
        QCoreApplication.translate("BlockTags", "Low OCR Confidence"),
        "!",
    ),
]

TAG_REGISTRY: Dict[str, TagDef] = {t.id: t for t in TAG_DEFS}


def sorted_tag_ids(blk: TextBlock) -> List[str]:
    """块上仍会被界面显示的标签 id（目前只有低置信度）。"""
    return [LOW_CONF_ID] if LOW_CONF_ID in blk.tags else []


def get_tag(blk: TextBlock, tag_id: str) -> Optional[dict]:
    return blk.tags.get(tag_id)


def set_tag(blk: TextBlock, tag_id: str, source: str, **extra) -> None:
    blk.tags[tag_id] = {"source": source, **extra}


def remove_tag(blk: TextBlock, tag_id: str) -> None:
    blk.tags.pop(tag_id, None)


def program_tag_ids(blk: TextBlock) -> List[str]:
    """块上全部程序来源标签 id（保序）。"""
    return [
        tid
        for tid, entry in blk.tags.items()
        if isinstance(entry, dict) and entry.get("source") == "program"
    ]


def clear_program_tags(blk: TextBlock) -> int:
    """清除该块全部程序来源临时标签（人工编辑即知情）。

    整条删除；返回删除的条目数。标签不进撤销栈——撤销文本编辑不会恢复
    被清标签（重跑 OCR 会重算）。
    """
    ids = program_tag_ids(blk)
    for tid in ids:
        remove_tag(blk, tid)
    return len(ids)


def prune_program_tags_after_source_edit(blk: TextBlock, panel_text: str) -> int:
    """原文面板内容变更后的清标签判据。

    ``panel_text`` 与该块**数据层原文**不一致 ＝ 存在尚未落盘的人工编辑，
    此时清除该块全部程序来源标签；两侧一致则是程序性面板回写（例如合并
    命令把并集文本同步回面板），**不清**。

    返回清除的条目数（未触发或无可清条目时为 0）。
    """
    if (panel_text or "") == (blk.get_text() or ""):
        return 0
    return clear_program_tags(blk)


def _program_entry_writable(blk: TextBlock, tag_id: str) -> bool:
    """程序挂标的前置判据：旧项目里人工挂的条目不覆写。"""
    entry = blk.tags.get(tag_id)
    if entry is None:
        return True
    return isinstance(entry, dict) and entry.get("source") == "program"


def clear_program_ocr_confidence_tag(blk: TextBlock) -> None:
    """Clear the program-owned low-confidence tag before a fresh OCR pass."""
    entry = blk.tags.get(LOW_CONF_ID)
    if isinstance(entry, dict) and entry.get("source") == "program":
        remove_tag(blk, LOW_CONF_ID)


def apply_ocr_confidence_tag(
    blk: TextBlock, score: Optional[float], threshold: float
) -> None:
    """按识别分数维护「OCR 置信度低」程序标签。

    - ``score`` 取该块各行的**最差**分数（min，由调用方聚合）；
    - 旧项目里人工挂的同名条目不覆写；
    - 分数回好后自动摘除程序标签，重跑 OCR 即可刷新。
    """
    if not _program_entry_writable(blk, LOW_CONF_ID):
        return
    if score is not None and score < threshold:
        set_tag(blk, LOW_CONF_ID, "program", score=round(float(score), 4))
    else:
        remove_tag(blk, LOW_CONF_ID)


def apply_ocr_text_anomaly_tag(blk: TextBlock, reasons: List[str]) -> None:
    """Attach/refresh deterministic text-anomaly reasons on ``ocr_low_conf``.

    The score-based tag written by the OCR engine is preserved; a reasons-only
    entry is also valid when an engine exposes no numeric confidence.  An empty
    reason list removes a stale reason-only entry.  Manual legacy entries are
    never overwritten.
    """
    if not _program_entry_writable(blk, LOW_CONF_ID):
        return
    current = blk.tags.get(LOW_CONF_ID)
    score: Optional[float] = None
    if isinstance(current, dict) and current.get("source") == "program":
        raw_score = current.get("score")
        if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
            score = round(float(raw_score), 4)
    clean: List[str] = []
    for reason in reasons or ():
        text = str(reason or "").strip()
        if text and text not in clean:
            clean.append(text)
    if not clean:
        if score is not None:
            set_tag(blk, LOW_CONF_ID, "program", score=score)
        else:
            remove_tag(blk, LOW_CONF_ID)
        return
    extra = {"reasons": clean}
    if score is not None:
        extra["score"] = score
    set_tag(blk, LOW_CONF_ID, "program", **extra)


def merge_ocr_low_conf_tags(entries) -> Dict[str, dict]:
    """Merge member low-confidence entries for a merged block.

    Keeps the worst numeric score and the union of deterministic reason codes;
    history/manual entries are ignored (same policy as block merge).
    """
    scores: List[float] = []
    reasons: List[str] = []
    seen: set = set()
    for entry in entries or ():
        if not isinstance(entry, dict) or entry.get("source") != "program":
            continue
        score = entry.get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            scores.append(float(score))
        for reason in entry.get("reasons") or ():
            text = str(reason or "").strip()
            if text and text not in seen:
                seen.add(text)
                reasons.append(text)
    if not scores and not reasons:
        return {}
    payload = {"source": "program"}
    if scores:
        payload["score"] = round(min(scores), 4)
    if reasons:
        payload["reasons"] = reasons
    return {LOW_CONF_ID: payload}
