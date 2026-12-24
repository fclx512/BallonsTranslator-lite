"""Global typography switches consumed by the QML text renderer.

The legacy QtWidgets renderer reads a handful of ``ProgramConfig`` switches
directly in its vertical/horizontal layout engine (``ui/text_engine``), and
substitutes corner brackets in horizontal documents at the text-item level.
The QML renderer paints glyphs itself, so it must apply the same rules in its
own measurement and glyph-planning code.

Keeping the ``pcfg`` reads and the punctuation character sets here gives the
layout and drawing passes one source of truth and makes the switches easy to
audit against legacy:

* ``punctuation_position`` - vertical stop-mark alignment only.  Legacy's
  horizontal layout never reads it (the enum comment about horizontal
  alignment is historical); Simplified aligns sentence-internal pause marks
  (``PUNSET_EDGE_ALIGN``) to the top-right of the cell, Traditional centers
  every stop mark.
* ``compact_vertical_punctuation_spacing`` - vertical layout only; shrinks a
  single punctuation cell from a full em to
  ``min(full_advance, max(ref_height / 2, visible_ink_advance))``.
* ``halfwidth_jp_corner_brackets`` - vertical layout: corner brackets
  ``「」『』`` keep their tight ink advance instead of the natural shaped
  advance, shrinking their vertical cells (with the legacy opening-bracket
  upward compensation).  With the horizontal sub-option it instead replaces
  ``「``/``」`` with ``｢``/``｣`` in horizontal text.
* ``halfwidth_jp_corner_brackets_horizontal`` - only meaningful together with
  the parent flag; see the horizontal substitution above.

Nothing here imports QtWidgets or the legacy ``ui`` package; ``utils.config``
is imported lazily so the renderer keeps its existing fallback behaviour.
"""

from __future__ import annotations

from dataclasses import dataclass


# ── Punctuation character sets mirrored from ui/text_engine/vertical_layout ──

PUNSET_HALF = {chr(index) for index in range(0x21, 0x7F)}
PUNSET_PAUSEORSTOP = {
    "。", "．", "，", "、", "：", "；", "！", "‼", "？", "⁇", "⁈", "⁉",
}
# Fork: Simplified edge alignment covers sentence-internal pause marks only;
# exclamation/question/colon/semicolon center in both modes.
PUNSET_EDGE_ALIGN = {"。", "．", "，", "、"}
PUNSET_ALIGNCENTER = {"·", "・", "‧", "●", "•"}
PUNSET_BRACKETL = {
    "「", "『", "“", "‘", "‶", "（", "《", "〈", "【", "〖", "〔", "［", "｛", "(",
}
PUNSET_BRACKETR = {
    "」", "』", "”", "’", "〟", "″", "）", "》", "〉", "】", "〗", "〕", "］", "｝", ")",
}
PUNSET_BRACKET = PUNSET_BRACKETL.union(PUNSET_BRACKETR)
PUNSET_COMPACT = PUNSET_PAUSEORSTOP.union(PUNSET_BRACKET)
PUNSET_CORNER_BRACKET = {"「", "」", "『", "』"}
PUNSET_INSEPARABLE_REPEAT = {"—", "―", "‥", "…", "⋯"}
PUNSET_NONBRACKET = {"⸺", "…", "⋯", "～", "-", "–", "—", "＿", "﹏", "~"}
PUNSET_VERNEEDROTATE = (
    PUNSET_NONBRACKET
    | PUNSET_BRACKET
    | PUNSET_HALF
    | PUNSET_INSEPARABLE_REPEAT
)
PUNSET_STANDARD_VERTICAL_ROMAN = (
    PUNSET_VERNEEDROTATE - PUNSET_HALF
) | PUNSET_NONBRACKET
# Closing marks hug the column left edge; opening marks hug the right edge.
PUNSET_ROTATE_ALIGNL = {"」", "』", "”", "’", "〟", "″"}
PUNSET_ROTATE_ALIGNR = {"「", "『", "“", "‘", "‶"}

# Legacy ui/textitem.py::_HW_CORNER_MAP only substitutes these two glyphs.
HORIZONTAL_HALFWIDTH_CORNER_MAP = {"「": "｢", "」": "｣"}


@dataclass(frozen=True)
class TypographyRules:
    punctuation_position: int = 1
    compact_vertical_punctuation: bool = True
    halfwidth_jp_corner_brackets: bool = False
    halfwidth_jp_corner_brackets_horizontal: bool = False
    bubble_margin_ratio: float = 0.75

    @property
    def simplified_punctuation_position(self) -> bool:
        return int(self.punctuation_position) == 1

    @property
    def horizontal_halfwidth_corner_brackets(self) -> bool:
        return (
            self.halfwidth_jp_corner_brackets
            and self.halfwidth_jp_corner_brackets_horizontal
        )


def read_typography_rules() -> TypographyRules:
    """Read the global typography switches from ``pcfg`` for one paint pass."""
    try:
        from utils.config import pcfg
    except Exception:
        return TypographyRules()
    return TypographyRules(
        punctuation_position=int(
            getattr(pcfg, "punctuation_position", 1) or 0
        ),
        compact_vertical_punctuation=bool(
            getattr(pcfg, "compact_vertical_punctuation_spacing", True)
        ),
        halfwidth_jp_corner_brackets=bool(
            getattr(pcfg, "halfwidth_jp_corner_brackets", False)
        ),
        halfwidth_jp_corner_brackets_horizontal=bool(
            getattr(pcfg, "halfwidth_jp_corner_brackets_horizontal", False)
        ),
        bubble_margin_ratio=max(
            0.0,
            min(
                1.0,
                float(
                    getattr(pcfg, "bubble_margin_ratio", 0.75)
                    if getattr(pcfg, "bubble_margin_ratio", 0.75) is not None
                    else 0.75
                ),
            ),
        ),
    )


def typography_render_key(rules: TypographyRules | None = None) -> tuple:
    """Stable cache-key fragment for renderers that cache painted textures.

    The QML controller currently keys block textures by
    ``(project_serial, page, row)`` and invalidates them on text edits; once a
    controller chooses to include global typography state it can append this
    tuple.  The renderer itself does not cache across calls.
    """
    rules = rules if rules is not None else read_typography_rules()
    return (
        int(rules.punctuation_position),
        bool(rules.compact_vertical_punctuation),
        bool(rules.halfwidth_jp_corner_brackets),
        bool(rules.halfwidth_jp_corner_brackets_horizontal),
        round(float(rules.bubble_margin_ratio), 4),
    )


def map_horizontal_halfwidth_corner_brackets(text: str) -> str:
    """Apply legacy horizontal ``「」 -> ｢｣`` substitution (both flags on)."""
    if not text:
        return text
    if not any(char in HORIZONTAL_HALFWIDTH_CORNER_MAP for char in text):
        return text
    return "".join(
        HORIZONTAL_HALFWIDTH_CORNER_MAP.get(char, char) for char in text
    )
