"""Rule-based default group selection for the canvas context menu.

The right-click menu opens in accordion mode: one group is expanded and the
rest stay as compact title bars.  Which group starts expanded is decided by a
small explicit rule table over the open-time selection state.  This keeps the
choice predictable and testable; adaptive menus that reorder or hide items by
usage history are deliberately out of scope (they hurt scanning and add churn).

Keep this module Qt-free so it can be unit-tested without launching QML.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

GROUP_EDIT = "edit"
GROUP_LAYOUT = "layout"
GROUP_ARRANGE = "arrange"
GROUP_ALIGN = "align"
GROUP_PIPELINE = "pipeline"


@dataclass(frozen=True)
class ContextMenuContext:
    """Open-time selection signals used by the default-group rules."""

    selected_count: int = 0
    selected_has_source: bool = False
    selected_has_translation: bool = False


def _first_available(preferred: Iterable[str], available: Sequence[str]) -> str:
    for key in preferred:
        if key in available:
            return key
    return available[0] if available else ""


def choose_default_group(
    context: ContextMenuContext,
    available_groups: Sequence[str],
) -> str:
    """Pick the group key that should start expanded.

    Rules, highest priority first:
    - 2+ blocks selected: `align` first (alignment/distribution is multi-select
      specific), then arrange/layout/pipeline/edit.
    - 1 block selected: `pipeline` when it has source or translation text
      (translate sentence / OCR / re-translate), otherwise `edit`.
    - No selection: `edit` (copy / paste / source clipboard); fall back through
      the usual groups when the user customised it away.
    """
    available = [str(key) for key in available_groups if str(key)]
    if not available:
        return ""
    if context.selected_count >= 2:
        return _first_available(
            (GROUP_ALIGN, GROUP_ARRANGE, GROUP_LAYOUT, GROUP_PIPELINE, GROUP_EDIT),
            available,
        )
    if context.selected_count == 1:
        if context.selected_has_source or context.selected_has_translation:
            return _first_available(
                (GROUP_PIPELINE, GROUP_LAYOUT, GROUP_EDIT, GROUP_ARRANGE, GROUP_ALIGN),
                available,
            )
        return _first_available(
            (GROUP_EDIT, GROUP_PIPELINE, GROUP_LAYOUT, GROUP_ARRANGE, GROUP_ALIGN),
            available,
        )
    return _first_available(
        (GROUP_EDIT, GROUP_PIPELINE, GROUP_LAYOUT, GROUP_ARRANGE, GROUP_ALIGN),
        available,
    )
