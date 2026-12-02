"""
Right-click context menu configuration system.

Provides:
- ``COMMAND_REGISTRY`` — all available context menu commands
- ``build_context_menu()`` — build and execute the menu from saved config
- ``ContextMenuCustomizeDialog`` — drag-drop reorder dialog for user customization

Usage (from ``Canvas.on_create_contextmenu``)::

    if self.textEditMode() and not self.creating_textblock:
        from .context_menu_config import build_context_menu
        build_context_menu(self, pos)
"""

from dataclasses import dataclass
from functools import partial
from typing import Callable, Dict, List, Optional

from qtpy.QtCore import QCoreApplication, QPoint, QSize, Qt
from qtpy.QtGui import QKeySequence
from qtpy.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from utils.block_actions import BLOCK_ACTIONS
from utils.block_tags import (
    MANUAL_TAG_DEFS,
    TAG_REGISTRY,
    has_active_review,
    has_tag,
    set_manual_tag,
    toggle_on_blocks,
)
from utils.config import pcfg, save_config

# ── Default layout (mirrors the current hardcoded order) ────
# This is the fallback used when ``pcfg.context_menu_order`` is empty / reset.
DEFAULT_ORDER: List[str] = [
    "copy", "paste", "delete",
    "copy_src", "paste_src",
    "---",
    "reset_angle", "squeeze",
    "auto_layout",
    "---",
    "align",
    "merge",
    "behavior",
    "---",
    QCoreApplication.translate("Canvas", "translate"), "ocr", "ocr_translate", "ocr_translate_inpaint",
    "---",
    "tags",
    "act_ocr_fix", "act_retranslate",
]

SEPARATOR_SENTINEL = "---"

# ── Command categories (pie-menu palette grouping) ──────────
CAT_BASIC = "basic"        # copy / paste / delete / undo / redo ...
CAT_TEXT = "text"          # reset_angle / squeeze / align directions
CAT_PIPELINE = "pipeline"  # translate / ocr / ocr_translate ...
CAT_VIEW = "view"          # fit to window / zoom / page navigation
CAT_TOGGLE = "toggle"      # checkbox-form canvas options (Snap Alignment ...)
CAT_TAGS = "tags"          # 块标签打标切换（utils/block_tags.py 标签体系）


# ── Command definition ──────────────────────────────────────

@dataclass
class CmdDef:
    """Descriptor for a single context-menu command.

    ``build_fn(menu, canvas)`` must add the relevant ``QAction``(s) to
    *menu* and connect their ``triggered`` signals.

    ``run_fn(mw)`` (optional) executes the command directly without
    building a QMenu — used by the pie menu (:func:`run_cmd`); receives the
    ``MainWindow`` so canvas-level (``mw.canvas``) and window-level
    (page navigation) commands share one signature.
    ``enabled_fn(mw)`` (optional) reports whether the command can run
    right now (pie menu gray-out / unselectable).
    ``category`` groups the command in the pie-menu palette (one of the
    ``CAT_*`` constants; empty = not shown in the palette).
    """

    id: str
    label_key: str = ""
    build_fn: Optional[Callable] = None
    hidden_in_customize: bool = False  # submenu leaf items
    run_fn: Optional[Callable] = None
    enabled_fn: Optional[Callable] = None
    category: str = ""
    is_toggle: bool = False            # checkbox-form command (pie menu renders a checkbox)
    checked_fn: Optional[Callable] = None  # mw -> bool current state (toggle commands)


# ── Registry ────────────────────────────────────────────────

COMMAND_REGISTRY: Dict[str, CmdDef] = {}


def _reg(cmd: CmdDef) -> CmdDef:
    COMMAND_REGISTRY[cmd.id] = cmd
    return cmd


# ── Helpers ─────────────────────────────────────────────────

def _act(menu, canvas, label, shortcut=None, checkable=False,
         checked=False, enabled=True, connect=None):
    """Add a ``QAction`` to *menu* with standard setup.

    ``label`` must already be translated (``QCoreApplication.translate``
    at the literal site); canvas context lookup is not needed here.

    NOTE: ``menu.addAction(str)`` is used instead of ``QAction(str)`` +
    ``menu.addAction(act)`` because PyQt6 will garbage-collect the
    ``QAction`` when the Python reference is lost, even though
    ``addAction(act)`` was called.  ``addAction(str)`` returns an action
    that stays alive correctly.
    """
    act = menu.addAction(label)
    if shortcut is not None:
        act.setShortcut(shortcut)
    if checkable:
        act.setCheckable(True)
        act.setChecked(checked)
    act.setEnabled(enabled)
    if connect is not None:
        if checkable:
            # connect receives the checked bool directly
            act.triggered.connect(connect)
        else:
            # ignore the ``triggered(bool)`` argument
            act.triggered.connect(lambda _checked, fn=connect: fn())
    return act


def _emit(menu, canvas, label, signal, *args, shortcut=None, enabled=True):
    """Shorthand for an action that emits a signal with positional args."""
    return _act(menu, canvas, label, shortcut=shortcut, enabled=enabled,
                connect=partial(signal.emit, *args))


# ── Submenu builders ────────────────────────────────────────

def _build_align(menu: QMenu, canvas):
    """Build the **Align** submenu contents."""
    n_selected = len(canvas.selected_text_items())
    enabled = n_selected >= 2

    sub = menu.addMenu(QCoreApplication.translate("Canvas", "Align"))
    sub.setEnabled(enabled)

    _act(sub, canvas, QCoreApplication.translate("Canvas", "Align Left Edges"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("left"))
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Align Right Edges"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("right"))
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Align Top Edges"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("top"))
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Align Bottom Edges"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("bottom"))
    sub.addSeparator()
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Align Horizontal Centers"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("hcenter"))
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Align Vertical Centers"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("vcenter"))
    sub.addSeparator()
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Distribute Horizontally"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("dist_h"))
    _act(sub, canvas, QCoreApplication.translate("Canvas", "Distribute Vertically"), enabled=enabled,
         connect=lambda: canvas.align_textblks.emit("dist_v"))


def _build_merge(menu: QMenu, canvas):
    """Merge selected text blocks in list order (by idx)."""
    n_selected = len(canvas.selected_text_items())
    _act(menu, canvas, QCoreApplication.translate("Canvas", "Merge"), enabled=n_selected >= 2,
         connect=canvas.merge_textblks.emit)


def _build_behavior(menu: QMenu, canvas):
    """吸附对齐——原「行为设置」子菜单的唯一成员，提为直接勾选项。"""
    _act(menu, canvas, QCoreApplication.translate("Canvas", "Snap Alignment"),
         checkable=True,
         checked=canvas.alignment_enabled,
         connect=lambda checked: setattr(canvas, "alignment_enabled", checked))


# ── Register all built-in commands ──────────────────────────

def _selected_count(canvas) -> int:
    return len(canvas.selected_text_items())


# --- Basic editing ---
_reg(CmdDef("copy", QCoreApplication.translate("Canvas", "Copy"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Copy"),
        shortcut=QKeySequence.StandardKey.Copy,
        connect=c.on_copy),
    run_fn=lambda mw: mw.canvas.on_copy(),
    enabled_fn=lambda mw: mw.canvas.have_selected_blkitem,
    category=CAT_BASIC))

_reg(CmdDef("paste", QCoreApplication.translate("Canvas", "Paste"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Paste"),
        shortcut=QKeySequence.StandardKey.Paste,
        connect=c.on_paste),
    run_fn=lambda mw: mw.canvas.on_paste(),
    category=CAT_BASIC))

_reg(CmdDef("delete", QCoreApplication.translate("Canvas", "Delete"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Delete"),
        shortcut=QKeySequence("Ctrl+D"),
        connect=lambda: c.delete_textblks.emit(0)),
    run_fn=lambda mw: mw.canvas.delete_textblks.emit(0),
    enabled_fn=lambda mw: mw.canvas.have_selected_blkitem,
    category=CAT_BASIC))

_reg(CmdDef("copy_src", QCoreApplication.translate("Canvas", "Copy source text"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Copy source text"),
        shortcut=QKeySequence("Ctrl+Shift+C"),
        connect=c.copy_src_signal.emit),
    run_fn=lambda mw: mw.canvas.copy_src_signal.emit(),
    category=CAT_BASIC))

_reg(CmdDef("paste_src", QCoreApplication.translate("Canvas", "Paste source text"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Paste source text"),
        shortcut=QKeySequence("Ctrl+Shift+V"),
        connect=c.paste_src_signal.emit),
    run_fn=lambda mw: mw.canvas.paste_src_signal.emit(),
    category=CAT_BASIC))

# --- Text manipulation ---
_reg(CmdDef("reset_angle", QCoreApplication.translate("Canvas", "Reset Angle"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Reset Angle"),
        connect=lambda: c.reset_angle.emit()),
    run_fn=lambda mw: mw.canvas.reset_angle.emit(),
    enabled_fn=lambda mw: mw.canvas.have_selected_blkitem,
    category=CAT_TEXT))

_reg(CmdDef("squeeze", QCoreApplication.translate("Canvas", "Squeeze"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Squeeze"),
        connect=lambda: c.squeeze_blk.emit()),
    run_fn=lambda mw: mw.canvas.squeeze_blk.emit(),
    enabled_fn=lambda mw: mw.canvas.have_selected_blkitem,
    category=CAT_TEXT))

_reg(CmdDef("auto_layout", QCoreApplication.translate("Canvas", "Auto layout"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "Auto layout"),
        connect=lambda: c.layout_textblks.emit()),
    run_fn=lambda mw: mw.canvas.layout_textblks.emit(),
    enabled_fn=lambda mw: mw.canvas.have_selected_blkitem,
    category=CAT_TEXT))

# --- Align submenu ---
_reg(CmdDef("align", QCoreApplication.translate("Canvas", "Align"),
    build_fn=_build_align))

# --- Align direction leaves (pie menu direct commands) -------
# Single-direction actions usable by the pie menu; hidden from the
# customize dialog (the right-click QCoreApplication.translate("Canvas", "Align") submenu remains the entry
# point there).
_ALIGN_DIRECTIONS = [
    ("align_left", QCoreApplication.translate("Canvas", "Align Left Edges"), "left"),
    ("align_right", QCoreApplication.translate("Canvas", "Align Right Edges"), "right"),
    ("align_top", QCoreApplication.translate("Canvas", "Align Top Edges"), "top"),
    ("align_bottom", QCoreApplication.translate("Canvas", "Align Bottom Edges"), "bottom"),
    ("align_hcenter", QCoreApplication.translate("Canvas", "Align Horizontal Centers"), "hcenter"),
    ("align_vcenter", QCoreApplication.translate("Canvas", "Align Vertical Centers"), "vcenter"),
]

for _cid, _label, _op in _ALIGN_DIRECTIONS:

    def _align_cmd(cid, label, op):
        def _build(m, c):
            _act(m, c, label, enabled=_selected_count(c) >= 2,
                 connect=lambda: c.align_textblks.emit(op))

        def _run(mw):
            mw.canvas.align_textblks.emit(op)

        return CmdDef(cid, label, build_fn=_build, hidden_in_customize=True,
                      run_fn=_run, category=CAT_TEXT,
                      enabled_fn=lambda mw: _selected_count(mw.canvas) >= 2)

    _reg(_align_cmd(_cid, _label, _op))

# --- Merge action (single click, respects global direction) ---
_reg(CmdDef("merge", QCoreApplication.translate("Canvas", "Merge"),
    build_fn=_build_merge,
    run_fn=lambda mw: mw.canvas.merge_textblks.emit(),
    enabled_fn=lambda mw: _selected_count(mw.canvas) >= 2,
    category=CAT_TEXT))

# --- Behavior (snap alignment, single checkable item) ---
_reg(CmdDef("behavior", QCoreApplication.translate("Canvas", "Snap Alignment"),
    build_fn=_build_behavior))

# --- Pipeline actions ---
_reg(CmdDef(QCoreApplication.translate("Canvas", "translate"), QCoreApplication.translate("Canvas", "translate"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "translate"),
        connect=lambda: c.run_blktrans.emit(-1)),
    run_fn=lambda mw: mw.canvas.run_blktrans.emit(-1),
    category=CAT_PIPELINE))

_reg(CmdDef("ocr", QCoreApplication.translate("Canvas", "OCR"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "OCR"),
        connect=lambda: c.run_blktrans.emit(0)),
    run_fn=lambda mw: mw.canvas.run_blktrans.emit(0),
    category=CAT_PIPELINE))

_reg(CmdDef("ocr_translate", QCoreApplication.translate("Canvas", "OCR and translate"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "OCR and translate"),
        connect=lambda: c.run_blktrans.emit(1)),
    run_fn=lambda mw: mw.canvas.run_blktrans.emit(1),
    category=CAT_PIPELINE))

_reg(CmdDef("ocr_translate_inpaint", QCoreApplication.translate("Canvas", "OCR, translate and inpaint"),
    build_fn=lambda m, c: _act(m, c, QCoreApplication.translate("Canvas", "OCR, translate and inpaint"),
        connect=lambda: c.run_blktrans.emit(2)),
    run_fn=lambda mw: mw.canvas.run_blktrans.emit(2),
    category=CAT_PIPELINE))

# --- Undo / Redo (no longer offered in the pie palette 2026-08-14: they
# have universal Ctrl+Z / Ctrl+Y shortcuts, so menu slots are wasted) ---
def _undo_enabled(mw) -> bool:
    c = mw.canvas
    if c.textEditMode():
        return c.text_undo_stack.canUndo()
    if c.drawMode():
        # 与 canvas.undo 同路由：涂鸦栈优先，空则全局栈（3b 跨模态回退）
        return c.draw_undo_stack.canUndo() or c.text_undo_stack.canUndo()
    return False


def _redo_enabled(mw) -> bool:
    c = mw.canvas
    if c.textEditMode():
        return c.text_undo_stack.canRedo()
    if c.drawMode():
        return c.draw_undo_stack.canRedo() or c.text_undo_stack.canRedo()
    return False


_reg(CmdDef("undo", QCoreApplication.translate("Canvas", "Undo"),
    run_fn=lambda mw: mw.canvas.undo(),
    enabled_fn=_undo_enabled,
    hidden_in_customize=True))

_reg(CmdDef("redo", QCoreApplication.translate("Canvas", "Redo"),
    run_fn=lambda mw: mw.canvas.redo(),
    enabled_fn=_redo_enabled,
    hidden_in_customize=True))

# --- View actions (pie-menu pool only) ---
# fit_window dropped from the palette (2026-08-15): it only rescales to the
# viewport size, which the user found useless.  Stays registered so menus
# saved before the change keep triggering it.
_reg(CmdDef("fit_window", QCoreApplication.translate("Canvas", "Fit to Window"),
    run_fn=lambda mw: mw.canvas.fitToWindow(),
    hidden_in_customize=True))

# Zoom / page navigation stay registered for existing configs but are no
# longer offered in the palette (wheel / Ctrl+wheel / PgUp / PgDn cover them).

_reg(CmdDef("zoom_in", QCoreApplication.translate("Canvas", "Zoom In"),
    run_fn=lambda mw: mw.canvas.scaleUp(),
    hidden_in_customize=True))

_reg(CmdDef("zoom_out", QCoreApplication.translate("Canvas", "Zoom Out"),
    run_fn=lambda mw: mw.canvas.scaleDown(),
    hidden_in_customize=True))

_reg(CmdDef("prev_page", QCoreApplication.translate("Canvas", "Previous Page"),
    run_fn=lambda mw: mw.shortcutBefore(),
    hidden_in_customize=True))

_reg(CmdDef("next_page", QCoreApplication.translate("Canvas", "Next Page"),
    run_fn=lambda mw: mw.shortcutNext(),
    hidden_in_customize=True))

# --- Canvas toggle options (checkbox commands, pie palette only) ---
def _snap_alignment_run(mw):
    canvas = mw.canvas
    canvas.alignment_enabled = not canvas.alignment_enabled
    pcfg.snap_alignment = canvas.alignment_enabled
    mw.save_config()


def _snap_alignment_checked(mw) -> bool:
    return bool(mw.canvas.alignment_enabled)


_reg(CmdDef("snap_alignment", QCoreApplication.translate("Canvas", "Snap Alignment"),
    run_fn=_snap_alignment_run,
    checked_fn=_snap_alignment_checked,
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))


# --- Canvas display toggles (checkbox commands, pie palette only) ---
# These mirror the titlebar View-menu actions / settings-panel checkboxes;
# reusing the MainWindow handlers keeps the checkbox states in sync.
def _seq_badge_run(mw):
    mw.on_seq_badge_menu_toggled(not pcfg.show_seq_badge)


def _clip_overflow_run(mw):
    mw.on_clip_overflow_menu_toggled(not pcfg.clip_text_overflow)


def _overflow_mode_run(mw):
    mw.on_overflow_triggered(not pcfg.overflow_mode)


def _drag_decorations_run(mw):
    checked = not pcfg.show_decorations_during_drag
    pcfg.show_decorations_during_drag = checked
    panel = getattr(mw, "configPanel", None)
    checker = getattr(panel, "drag_decorations_checker", None)
    if checker is not None:
        checker.blockSignals(True)
        checker.setChecked(checked)
        checker.blockSignals(False)


_reg(CmdDef("seq_badge", QCoreApplication.translate("Canvas", "Sequence Badge"),
    run_fn=_seq_badge_run,
    checked_fn=lambda mw: bool(pcfg.show_seq_badge),
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))


def _tag_badge_run(mw):
    mw.on_tag_badge_menu_toggled(not pcfg.show_tag_badge)


_reg(CmdDef("tag_badge", QCoreApplication.translate("Canvas", "Tag Badge"),
    run_fn=_tag_badge_run,
    checked_fn=lambda mw: bool(pcfg.show_tag_badge),
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))


def _tag_toolbar_run(mw):
    mw.on_tag_toolbar_menu_toggled(not pcfg.show_tag_toolbar)


_reg(CmdDef("tag_toolbar", QCoreApplication.translate("Canvas", "Tag Toolbar"),
    run_fn=_tag_toolbar_run,
    checked_fn=lambda mw: bool(pcfg.show_tag_toolbar),
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))

_reg(CmdDef("clip_overflow", QCoreApplication.translate("Canvas", "Overflow Clip"),
    run_fn=_clip_overflow_run,
    checked_fn=lambda mw: bool(pcfg.clip_text_overflow),
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))

_reg(CmdDef("overflow_mode", QCoreApplication.translate("Canvas", "Overflow Mode"),
    run_fn=_overflow_mode_run,
    checked_fn=lambda mw: bool(pcfg.overflow_mode),
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))


# --- Block tag toggles (right-click menu + pie palette, batch B) ---
# 打标作用于当前选中块；多选翻转语义（非全员带→全挂，否则全摘）。
# 标签显示名直接复用 TAG_REGISTRY 里已在字面量定义处翻译过的值。
def _make_tag_cmd(tag_id: str):
    def _run(mw):
        items = mw.canvas.selected_text_items()
        if not items:
            return
        toggle_on_blocks([it.blk for it in items], tag_id)
        for it in items:
            it.refresh_tag_badge()
        mw.canvas.setProjSaveState(True)
        toolbar = getattr(mw, "tagToolbar", None)
        if toolbar is not None:
            toolbar.sync_from_canvas()

    def _checked(mw) -> bool:
        items = mw.canvas.selected_text_items()
        return bool(items) and all(has_tag(it.blk, tag_id) for it in items)

    def _build(menu, canvas):
        items = canvas.selected_text_items()
        _act(menu, canvas, TAG_REGISTRY[tag_id].name,
             checkable=True,
             checked=bool(items) and all(has_tag(it.blk, tag_id) for it in items),
             enabled=bool(items),
             connect=lambda checked, tid=tag_id: _run_tag_checked(canvas, tid, checked))

    return CmdDef(f"tag_{tag_id}", TAG_REGISTRY[tag_id].name,
                  build_fn=_build,
                  run_fn=_run,
                  enabled_fn=lambda mw: bool(mw.canvas.selected_text_items()),
                  checked_fn=_checked,
                  is_toggle=True,
                  category=CAT_TAGS)


def _run_tag_checked(canvas, tag_id: str, checked: bool):
    """右键菜单勾选路径：按动作携带的目标值写入（非翻转）。

    写入统一走 ``utils/block_tags.py::set_manual_tag``：人工待办取消时连旧
    ID 一起清，否则旧项目里取消过、队列和徽标却还留着那条待办。
    """
    items = canvas.selected_text_items()
    if not items:
        return
    for it in items:
        set_manual_tag(it.blk, tag_id, checked)
        it.refresh_tag_badge()
    canvas.setProjSaveState(True)


for _tag in MANUAL_TAG_DEFS:
    # 程序专用标签（TagDef.program_only）不注册人工打标命令：不进右键菜单、
    # 也不进自定义菜单的可选列表（规划 D2／D38）
    _reg(_make_tag_cmd(_tag.id))


def _build_tags(menu: QMenu, canvas):
    """「打标」子菜单——五个标签切换收纳进一层，右键菜单尾部不再平铺。"""
    sub = menu.addMenu(QCoreApplication.translate("Canvas", "Tags"))
    for _tag in MANUAL_TAG_DEFS:
        cmd = COMMAND_REGISTRY.get(f"tag_{_tag.id}")
        if cmd is not None and cmd.build_fn is not None:
            cmd.build_fn(sub, canvas)


_reg(CmdDef("tags", QCoreApplication.translate("Canvas", "Tags"),
    build_fn=_build_tags))


# --- Block AI actions (frame-level, single-round; batch C) ---
def _make_action_cmd(action):
    def _run(mw):
        items = mw.canvas.selected_text_items()
        if len(items) != 1:
            return
        mw.start_block_action(action.id, items[0])

    def _build(menu, canvas):
        items = canvas.selected_text_items()
        _act(menu, canvas, action.name,
             enabled=len(items) == 1,
             connect=lambda: _run_from_canvas(canvas, action.id))

    def _enabled(mw) -> bool:
        return len(mw.canvas.selected_text_items()) == 1

    return CmdDef(action.id, action.name,
                  build_fn=_build,
                  run_fn=_run,
                  enabled_fn=_enabled,
                  category=CAT_TAGS)


def _run_from_canvas(canvas, action_id: str):
    items = canvas.selected_text_items()
    if len(items) != 1:
        return
    # build_fn 只有 canvas 上下文，经视图 widget 找回 MainWindow
    mw = canvas.gv.window()
    if hasattr(mw, "start_block_action"):
        mw.start_block_action(action_id, items[0])


for _action in BLOCK_ACTIONS:
    _reg(_make_action_cmd(_action))


# --- Pending-problem navigation (review loop, §8.6: scan → jump → resolve) ---
# 靶子＝活动待处理问题（人工待办 + 未驳回的程序问题），不是"块上有没有 tags"
# ——持久翻译指示不该被反复跳回来，已驳回/已完成的也不该再出现（交接 §4.1）。
_reg(CmdDef("next_tagged_block",
            QCoreApplication.translate("Canvas", "Next Pending Problem"),
    run_fn=lambda mw: mw.jump_to_tagged_block(backward=False),
    enabled_fn=lambda mw: any(
        has_active_review(blk)
        for blks in mw.imgtrans_proj.pages.values()
        for blk in blks
    ),
    hidden_in_customize=True,
    category=CAT_TAGS))

_reg(CmdDef("prev_tagged_block",
            QCoreApplication.translate("Canvas", "Previous Pending Problem"),
    run_fn=lambda mw: mw.jump_to_tagged_block(backward=True),
    enabled_fn=lambda mw: any(
        has_active_review(blk)
        for blks in mw.imgtrans_proj.pages.values()
        for blk in blks
    ),
    hidden_in_customize=True,
    category=CAT_TAGS))

_reg(CmdDef("drag_decorations", QCoreApplication.translate("Canvas", "Show decorations while resizing"),
    run_fn=_drag_decorations_run,
    checked_fn=lambda mw: bool(pcfg.show_decorations_during_drag),
    is_toggle=True,
    hidden_in_customize=True,
    category=CAT_TOGGLE))


# ── Menu builder ────────────────────────────────────────────

def _merge_default_order(saved: List[str]) -> List[str]:
    """Merge items from ``DEFAULT_ORDER`` missing in *saved*.

    Each missing item is inserted after its predecessor in ``DEFAULT_ORDER``
    (or at the end if the predecessor is not found).  This preserves the
    user's custom order while keeping related items grouped correctly.
    """
    known = set(cmd_id for cmd_id in saved if cmd_id != SEPARATOR_SENTINEL)
    new_items = [
        cmd_id for cmd_id in DEFAULT_ORDER
        if cmd_id != SEPARATOR_SENTINEL and cmd_id not in known
    ]
    if not new_items:
        return saved

    merged = list(saved)
    # Build a lookup: predecessor -> position in DEFAULT_ORDER
    prev = None
    pred_of = {}
    for cmd_id in DEFAULT_ORDER:
        if cmd_id == SEPARATOR_SENTINEL:
            continue
        pred_of[cmd_id] = prev
        prev = cmd_id

    for new_id in new_items:
        pred = pred_of.get(new_id)
        if pred is not None and pred in known:
            # Insert after the predecessor's last occurrence in saved
            try:
                pos = merged.index(pred) + 1
            except ValueError:
                pos = len(merged)
        else:
            # Predecessor not in saved order — append before pipeline
            try:
                pos = merged.index(QCoreApplication.translate("Canvas", "translate"))
            except ValueError:
                pos = len(merged)
        merged.insert(pos, new_id)
    return merged


def build_context_menu(canvas, pos: QPoint):
    """Build and execute the right-click context menu.

    Reads ``pcfg.context_menu_order`` for item order, builds a ``QMenu``
    using the ``COMMAND_REGISTRY``, and executes it.  No return value;
    actions are wired directly via their ``build_fn``.
    """
    order: List[str] = pcfg.context_menu_order
    if not order:
        order = DEFAULT_ORDER
    else:
        order = _merge_default_order(order)

    menu = QMenu(canvas.gv)
    prev_separator = True  # suppress leading separator

    for cmd_id in order:
        if cmd_id == SEPARATOR_SENTINEL:
            if not prev_separator:
                menu.addSeparator()
                prev_separator = True
            continue

        cmd = COMMAND_REGISTRY.get(cmd_id)
        if cmd is None:
            continue

        if cmd.build_fn is not None:
            cmd.build_fn(menu, canvas)
        prev_separator = False

    # Strip trailing separator if the menu ended with one
    if prev_separator:
        actions = menu.actions()
        if actions and actions[-1].isSeparator():
            menu.removeAction(actions[-1])

    menu.exec_(pos)


def run_cmd(mw, cmd_id: str) -> bool:
    """Directly execute a context-menu command by id (no QMenu built).

    Used by the pie menu.  *mw* is the ``MainWindow`` (commands reach the
    canvas via ``mw.canvas``).  Returns False if the command is unknown or
    has no direct-execution hook (e.g. submenu-only commands like ``align``).
    """
    cmd = COMMAND_REGISTRY.get(cmd_id)
    if cmd is None or cmd.run_fn is None:
        return False
    cmd.run_fn(mw)
    return True


def cmd_enabled(mw, cmd_id: str) -> bool:
    """Whether *cmd_id* can run right now (pie-menu gray-out / unselectable)."""
    cmd = COMMAND_REGISTRY.get(cmd_id)
    if cmd is None or cmd.run_fn is None:
        return False
    if cmd.enabled_fn is None:
        return True
    return cmd.enabled_fn(mw)


def cmd_checked(mw, cmd_id: str) -> bool:
    """Current checked state of a toggle command (pie-menu checkbox rendering).

    Non-toggle commands report False; the runtime menu only asks for
    commands where ``is_toggle`` is set.
    """
    cmd = COMMAND_REGISTRY.get(cmd_id)
    if cmd is None or cmd.checked_fn is None:
        return False
    return bool(cmd.checked_fn(mw))


# ── Customization dialog ────────────────────────────────────

class ContextMenuCustomizeDialog(QDialog):
    """Drag-drop reorder dialog for the right-click context menu.

    Uses standard ``QListWidget`` rendering — inherits the global
    stylesheet so themes (light / dark) are applied correctly.
    Separators render as thin ``QFrame`` lines; commands show their
    translated label.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Customize Context Menu"))
        self.setMinimumSize(400, 460)

        self._build_ui()
        self._connect_signals()
        self._populate_from_config()

    # - UI construction ---------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # -- Menu preview list --------------------------------
        self.list_widget = QListWidget()
        self.list_widget.setDragDropMode(QListWidget.InternalMove)
        self.list_widget.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list_widget.setSpacing(0)
        # No custom delegate — standard QListWidget rendering
        # inherits the global stylesheet (background, color,
        # border) directly, adapting correctly to dark mode.
        self.list_widget.setStyleSheet("""
            QListWidget#ContextMenuPreview {
                border-radius: 6px;
                padding: 4px 0;
                outline: none;
            }
            QListWidget#ContextMenuPreview::item:hover {
                background: palette(midlight);
            }
            QListWidget#ContextMenuPreview::drop-indicator {
                width: 2px;
                background: palette(highlight);
            }
            QListWidget#ContextMenuPreview QScrollBar:horizontal { height: 0; }
        """)
        layout.addWidget(self.list_widget, 1)

        # -- Button bar ----------------------------------------
        btn_bar = QHBoxLayout()
        btn_bar.setContentsMargins(12, 8, 12, 4)
        btn_bar.setSpacing(4)

        self.add_btn = QPushButton(self.tr("+ Add"))
        self.add_btn.setObjectName("ConfigButton")
        self.add_sep_btn = QPushButton(self.tr("Add Separator"))
        self.add_sep_btn.setObjectName("ConfigButton")
        self.remove_btn = QPushButton(self.tr("Remove"))
        self.remove_btn.setObjectName("ConfigButton")

        btn_bar.addWidget(self.add_btn)
        btn_bar.addWidget(self.add_sep_btn)
        btn_bar.addWidget(self.remove_btn)
        btn_bar.addSpacing(8)

        # Move buttons for keyboard/precision reorder
        self.move_up_btn = QPushButton("↑")
        self.move_up_btn.setObjectName("ConfigButton")
        self.move_up_btn.setFixedWidth(32)
        self.move_up_btn.setToolTip(self.tr("Move up"))
        self.move_down_btn = QPushButton("↓")
        self.move_down_btn.setObjectName("ConfigButton")
        self.move_down_btn.setFixedWidth(32)
        self.move_down_btn.setToolTip(self.tr("Move down"))
        btn_bar.addWidget(self.move_up_btn)
        btn_bar.addWidget(self.move_down_btn)

        layout.addLayout(btn_bar)

        # -- Bottom bar: Reset + OK/Cancel ----------------------
        bottom_bar = QHBoxLayout()
        bottom_bar.setContentsMargins(12, 4, 12, 8)
        bottom_bar.setSpacing(6)

        self.reset_btn = QPushButton(self.tr("Reset to Default"))
        self.reset_btn.setObjectName("ConfigButton")

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )

        bottom_bar.addWidget(self.reset_btn)
        bottom_bar.addStretch()
        bottom_bar.addWidget(self.button_box)

        layout.addLayout(bottom_bar)

    def _connect_signals(self):
        self.add_btn.clicked.connect(self._on_add)
        self.add_sep_btn.clicked.connect(self._on_add_separator)
        self.remove_btn.clicked.connect(self._on_remove)
        self.move_up_btn.clicked.connect(self._on_move_up)
        self.move_down_btn.clicked.connect(self._on_move_down)
        self.reset_btn.clicked.connect(self._on_reset)
        self.button_box.accepted.connect(self._on_ok)
        self.button_box.rejected.connect(self.reject)

    # - Population --------------------------------------------

    def _populate_from_config(self):
        self.list_widget.clear()
        order = pcfg.context_menu_order
        if not order:
            order = DEFAULT_ORDER
        for cmd_id in order:
            self._add_list_item(cmd_id)

    def _add_list_item(self, cmd_id: str):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, cmd_id)
        if cmd_id == SEPARATOR_SENTINEL:
            item.setText("")
            item.setSizeHint(QSize(0, 12))
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            sep.setFrameShadow(QFrame.Shadow.Sunken)
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, sep)
        else:
            cmd = COMMAND_REGISTRY.get(cmd_id)
            if cmd is None:
                return
            # Drag-handle visual cue (⠿) lets users know items are
            # reorderable before they try to drag.
            item.setText("⠿ " + cmd.label_key)
            fm = self.list_widget.fontMetrics()
            item.setSizeHint(QSize(0, fm.height() + 12))
            self.list_widget.addItem(item)

    # - Slots -------------------------------------------------

    def _on_add(self):
        """Popup menu of available commands to add."""
        current_ids = {
            self.list_widget.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.list_widget.count())
        }

        menu = QMenu(self)
        available: List[tuple] = []
        for cmd_id, cmd in COMMAND_REGISTRY.items():
            if cmd_id not in current_ids and not cmd.hidden_in_customize:
                available.append((cmd_id, cmd.label_key))
        available.sort(key=lambda x: x[1].lower())

        if not available:
            act = menu.addAction(self.tr("(all commands added)"))
            act.setEnabled(False)

        for cmd_id, label_key in available:
            act = menu.addAction(label_key)
            act.setData(cmd_id)

        chosen = menu.exec(
            self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft())
        )
        if chosen:
            self._add_list_item(chosen.data())

    def _on_add_separator(self):
        """Insert a separator after the current selection, or at the end."""
        row = self.list_widget.currentRow()
        if row < 0:
            row = self.list_widget.count()  # append
        else:
            row += 1  # after selection
        item = QListWidgetItem()
        item.setText("")
        item.setData(Qt.ItemDataRole.UserRole, SEPARATOR_SENTINEL)
        item.setSizeHint(QSize(0, 12))
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        self.list_widget.insertItem(row, item)
        self.list_widget.setItemWidget(item, sep)

    def _on_remove(self):
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)

    def _on_move_up(self):
        row = self.list_widget.currentRow()
        if row > 0:
            item = self.list_widget.item(row)
            widget = self.list_widget.itemWidget(item)
            if widget:
                widget.setParent(None)  # detach so takeItem won't delete it
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row - 1, item)
            if widget:
                widget.setParent(self.list_widget)
                self.list_widget.setItemWidget(item, widget)
            self.list_widget.setCurrentRow(row - 1)

    def _on_move_down(self):
        row = self.list_widget.currentRow()
        count = self.list_widget.count()
        if 0 <= row < count - 1:
            item = self.list_widget.item(row)
            widget = self.list_widget.itemWidget(item)
            if widget:
                widget.setParent(None)
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row + 1, item)
            if widget:
                widget.setParent(self.list_widget)
                self.list_widget.setItemWidget(item, widget)
            self.list_widget.setCurrentRow(row + 1)

    def _on_reset(self):
        reply = QMessageBox.question(
            self,
            self.tr("Reset"),
            self.tr("Reset context menu to default layout?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.list_widget.clear()
            for cmd_id in DEFAULT_ORDER:
                self._add_list_item(cmd_id)

    def _on_ok(self):
        """Save order to config and close."""
        order: List[str] = []
        for i in range(self.list_widget.count()):
            cmd_id = self.list_widget.item(i).data(Qt.ItemDataRole.UserRole)
            order.append(cmd_id)
        pcfg.context_menu_order = order
        save_config()
        self.accept()
