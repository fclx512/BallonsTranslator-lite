"""泛用工作台回归：任务适配层 + 面板接线。

覆盖 D20（三段式：任务导航 → 候选列表 → 执行）、D23／D11（审批预览
100% 原比例）、D26（跳转信号）、D27（批量告知弹窗）、D33d（误聚组
默认不勾选）、D35（整批一条撤回），以及 2026-12-01 的收敛：工作台只剩
合并与简单背景修复两个批量任务，人工标签与待办队列已退役。

Run:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_workbench_panel.py -q
"""

import os
import os.path as osp
import sys
import tempfile
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_API", "pyqt6")
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from qtpy.QtWidgets import QApplication, QWidget  # noqa: E402

from ui.batch_ops import BatchOperation  # noqa: E402
from ui.workbench_tasks import (  # noqa: E402
    CLEANUP_TASK_IDS,
    GLOSSARY,
    MERGE,
    SIMPLE_INPAINT,
    STORY,
    build_batch_tasks,
)
from utils.block_tags import LOW_CONF_ID, set_tag  # noqa: E402
from utils.config import pcfg  # noqa: E402
from utils.proj_imgtrans import ProjImgTrans  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402

PAGE_A = "a.png"
PAGE_B = "b.png"


def _blk(text, xyxy):
    blk = TextBlock(xyxy=list(xyxy), text=[text])
    blk._bounding_rect = [xyxy[0], xyxy[1], xyxy[2] - xyxy[0], xyxy[3] - xyxy[1]]
    return blk


class _WorkbenchTestCase(unittest.TestCase):
    """合成两页项目：A 页一行三框，B 页一行两框。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._limit = pcfg.batch_backup_versions
        pcfg.batch_backup_versions = 1
        self._tmp = tempfile.TemporaryDirectory()
        self.proj_dir = self._tmp.name
        image = np.full((200, 200, 3), 240, dtype=np.uint8)
        for name in (PAGE_A, PAGE_B):
            cv2.imwrite(osp.join(self.proj_dir, name), image)
        self.proj = ProjImgTrans(directory=self.proj_dir)
        self.proj.pages[PAGE_A] = [
            _blk("keep", (10, 10, 60, 40)),
            _blk("middle", (10, 42, 60, 72)),
            _blk("tail", (10, 74, 60, 104)),
        ]
        # B 页两框并排（同一行、左右相邻）：组内方向反转会真的改拼接顺序
        self.proj.pages[PAGE_B] = [
            _blk("hello", (10, 10, 40, 60)),
            _blk("world", (50, 10, 80, 60)),
        ]
        self.proj._image_info = {
            PAGE_A: {"width": 200, "height": 200},
            PAGE_B: {"width": 200, "height": 200},
        }
        self.proj.save()
        self.proj.set_current_img(PAGE_A)
        for name in (PAGE_A, PAGE_B):
            self.proj.save_mask(name, np.zeros((200, 200), dtype=np.uint8))
        self.window = QWidget()
        # 主窗口侧的两个调用口（设计 §8 的必传项：落盘 + 前置对齐）
        self.window._sync_block_data = lambda: None
        self.window._sync_and_commit_project = lambda force_sync=False: (
            self.proj.save()
        )
        self.window.show()

    def tearDown(self):
        pcfg.batch_backup_versions = self._limit
        self.window.close()
        self._tmp.cleanup()

    def _op(self):
        return BatchOperation(
            self.proj,
            commit=self.window._sync_and_commit_project,
            sync_block_data=self.window._sync_block_data,
        )

    def _tasks(self):
        return build_batch_tasks(self.proj, self._op())

    def _panel(self, *, show=True):
        from ui.glossary_agent_panel import GlossaryAgentPanel

        panel = GlossaryAgentPanel(self.proj, self.window)
        panel.resize(460, 800)
        if show:
            # show 会 `_ensure_worker` 起 QThread；addCleanup 保证它被收掉，
            # 否则解释器退出时残留线程会崩（替换 _worker 的用例改用 show=False）
            panel.show()
        self.app.processEvents()
        self.addCleanup(panel._shutdown)
        return panel

    def _texts(self, pagename):
        return [b.get_text() for b in self.proj.pages[pagename]]


# ── 任务适配层（无 QWidget）───────────────────────────────────────


class TaskAdapterTest(_WorkbenchTestCase):
    def test_merge_reverse_only_flips_build_order(self):
        """D32：反转只改拼接顺序，勾选范围与样式来源不变。"""
        task = self._tasks()[MERGE]
        row = [r for r in task.plan({})["rows"] if r.pagename == PAGE_B][0]
        before = task.apply([row.key], {})
        self.assertTrue(before["started"])
        self.assertEqual(self._texts(PAGE_B), ["hello world"])

    def test_merge_reverse_flips_text_order(self):
        task = self._tasks()[MERGE]
        row = [r for r in task.plan({})["rows"] if r.pagename == PAGE_B][0]
        options = {"flatten_lines": True}
        task.run_action("reverse", [row], options)
        self.assertEqual(options["reversed_groups"], {row.key})
        report = task.apply([row.key], options)
        self.assertTrue(report["started"])
        self.assertEqual(self._texts(PAGE_B), ["world hello"])

    def test_merge_default_checkbox_skips_oversize(self):
        """D33d：误聚组默认不勾选（此处用超小页把整页一组判成误聚）。"""
        # 组包围盒 70x50；页 55x70 → 宽度超过 85%（D33d 的阈值）
        self.proj._image_info[PAGE_B] = {"width": 55, "height": 70}
        task = self._tasks()[MERGE]
        rows = [r for r in task.plan({})["rows"] if r.pagename == PAGE_B]
        self.assertTrue(rows and rows[0].payload["group"].oversize)
        self.assertFalse(rows[0].checked)
        self.assertIn("False grouping", rows[0].cells[3])

    def test_batch_family_is_two_tasks_and_retired_tasks_are_gone(self):
        """工作台只剩合并与简单背景修复；误识别/待办/框扩张都不再存在。"""
        from ui import workbench_tasks as wt

        self.assertEqual(set(self._tasks()), {MERGE, SIMPLE_INPAINT})
        self.assertEqual(set(wt.CLEANUP_TASK_IDS), set(self._tasks()))
        self.assertFalse(hasattr(wt, "ExpandTask"))
        self.assertFalse(hasattr(wt, "MisreadTask"))
        self.assertFalse(hasattr(wt, "ReviewQueueTask"))
        from utils.config import ProgramConfig

        self.assertNotIn("workbench_expand_px", ProgramConfig.__annotations__)

    def test_simple_inpaint_rows_are_pages(self):
        task = self._tasks()[SIMPLE_INPAINT]
        plan = task.plan({})
        for row in plan["rows"]:
            self.assertIsInstance(row.key, str)
            self.assertIsNone(row.block_index)
        self.assertIn("complex", plan["summary"])

    def test_confirm_html_mentions_consequences(self):
        """D27：每个批量任务的告知弹窗都要照实说后果。"""
        tasks = self._tasks()
        merge = tasks[MERGE].plan({})["rows"]
        html = tasks[MERGE].confirm_html(merge, {})
        self.assertIn("styles", html.lower())
        inpaint = tasks[SIMPLE_INPAINT].plan({})["rows"]
        html = tasks[SIMPLE_INPAINT].confirm_html(inpaint, {})
        self.assertIn("inpainted layer", html)


# ── 面板接线 ──────────────────────────────────────────────────────


class PanelTest(_WorkbenchTestCase):
    def test_nav_order_and_default_task(self):
        """四项导航：一行一个任务，顺序＝用户工作流顺序。"""
        from ui.glossary_agent_panel import WORKBENCH_ORDER

        panel = self._panel()
        self.assertEqual(WORKBENCH_ORDER, (
            MERGE, SIMPLE_INPAINT,
            # 取色调板＝翻译侧工具页（后续给色加角色标签辅译）
            "fg_palette",
            # 翻译准备是一个入口（术语与剧情是它的两个子页）
            "translation_prep",
        ))
        self.assertEqual(panel.pages.count(), 4)
        self.assertEqual(panel.current_task(), MERGE)
        self.assertTrue(panel.nav._buttons[MERGE].isChecked())
        # 组标题只是视觉分段：每个任务都有自己的钮，没有两级选择
        self.assertFalse(hasattr(panel.nav, "_category_buttons"))
        for task_id in WORKBENCH_ORDER:
            self.assertIn(task_id, panel.nav._buttons)

    def test_switching_plans_the_task_once(self):
        panel = self._panel()
        view = panel._batch_views[SIMPLE_INPAINT]
        self.assertFalse(view._planned)  # 还没切过去，没规划
        panel.nav.select(SIMPLE_INPAINT)
        self.app.processEvents()
        self.assertTrue(view._planned)
        self.assertNotIn(SIMPLE_INPAINT, panel._dirty_tasks)

    def test_nav_has_two_stable_rows(self):
        """切换任务、更新长计数时七个入口保持原位置，完整标签保留在 tooltip。"""
        from ui.glossary_agent_panel import WORKBENCH_ORDER
        panel = self._panel()
        nav = panel.nav
        self.app.processEvents()
        positions = {key: button.geometry() for key, button in nav._buttons.items()}
        self.assertEqual(len({rect.top() for rect in positions.values()}), 2)
        for task_id in WORKBENCH_ORDER:
            nav.select(task_id)
            nav.set_count(task_id, 12345, "groups")
            self.app.processEvents()
            self.assertEqual(positions, {key: b.geometry() for key, b in nav._buttons.items()})
            self.assertIn("12345", nav._buttons[task_id].text())
            self.assertIn(nav._buttons[task_id].text(), nav._buttons[task_id].toolTip())

    def test_activity_is_scoped_and_history_is_plain_text(self):
        from ui.workbench_tasks import TRANSLATION_PREP
        panel = self._panel()
        panel._append_log("deleted 2 blocks", MERGE)
        panel._append_log("<b>draft</b>\nsecond line", TRANSLATION_PREP)
        self.assertEqual(panel._latest_status.text(), "deleted 2 blocks")
        self.assertIn("<b>draft</b>", panel._log_view.toPlainText())
        self.assertTrue(panel._log_view.isHidden())
        panel._activity_toggle.click()
        self.assertFalse(panel._log_view.isHidden())
        panel.nav.select(TRANSLATION_PREP)
        self.assertEqual(panel._latest_status.text(), "<b>draft</b>")
        self.assertIn("second line", panel._latest_status.toolTip())
        panel._activity_toggle.click()
        self.assertTrue(panel._log_view.isHidden())
        self.assertIn("deleted 2 blocks", panel._log_view.toPlainText())

    def test_activity_history_does_not_pull_reader_to_bottom(self):
        panel = self._panel()
        panel._activity_toggle.setChecked(True)
        for i in range(50):
            panel._append_log("activity %s" % i, MERGE)
        self.app.processEvents()
        bar = panel._log_view.verticalScrollBar()
        bar.setValue(0)
        panel._append_log("last activity", MERGE)
        self.app.processEvents()
        self.assertEqual(bar.value(), 0)
        self.assertEqual(panel._latest_status.text(), "last activity")

    def test_palette_notifications_belong_to_palette(self):
        from unittest.mock import patch
        from ui.workbench_tasks import FG_PALETTE, TRANSLATION_PREP
        panel = self._panel(show=False)
        panel.nav.select(FG_PALETTE)
        panel._palette_view.notify_requested.emit("palette warning", "warning")
        self.assertEqual(panel._latest_activity[FG_PALETTE], "palette warning")
        self.assertNotIn(TRANSLATION_PREP, panel._latest_activity)
        with patch.object(panel, "_canvas", return_value=None), patch.object(panel, "_toast") as toast:
            self.assertFalse(panel.set_palette_sampling(True))
            self.assertEqual(toast.call_args.args[2], FG_PALETTE)

    def test_expanded_activity_does_not_force_other_pages_to_grow(self):
        panel = self._panel()
        panel.nav.select(MERGE)
        panel._activity_toggle.setChecked(True)
        self.app.processEvents()
        self.assertEqual(panel._page_scroll.verticalScrollBar().maximum(), 0)
        panel.nav.select("fg_palette")
        self.app.processEvents()
        panel.nav.select(MERGE)
        self.app.processEvents()
        self.assertEqual(panel._page_scroll.verticalScrollBar().maximum(), 0)

    def test_switch_task_resets_page_scroll(self):
        from ui.workbench_tasks import TRANSLATION_PREP
        panel = self._panel()
        panel.resize(420, 500)
        panel._activity_toggle.setChecked(True)
        panel.nav.select(TRANSLATION_PREP)
        self.app.processEvents()
        bar = panel._page_scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        panel.nav.select("fg_palette")
        self.app.processEvents()
        self.assertEqual(bar.value(), 0)

    def _chinese_nav_labels(self, english):
        """同一 source 的 ``zh_CN`` 译文；qm 还没编出来时返回 ``{}``（跳过该套）。"""
        from qtpy.QtCore import QCoreApplication, QTranslator

        from utils import shared

        translator = QTranslator()
        if not translator.load("zh_CN", shared.TRANSLATE_DIR):
            return {}
        self.app.installTranslator(translator)
        try:
            return {
                task_id: QCoreApplication.translate("GlossaryAgentPanel", label)
                for task_id, label in english.items()
            }
        finally:
            self.app.removeTranslator(translator)

    def test_nav_order_and_default_task(self):
        """四项导航（批次 C/D 基础上增取色调板）：chip 流按需换行，顺序＝用户工作流顺序。"""
        from ui.glossary_agent_panel import WORKBENCH_ORDER

        panel = self._panel()
        self.assertEqual(WORKBENCH_ORDER, (
            MERGE, SIMPLE_INPAINT,
            # 取色调板＝翻译侧工具页（后续给色加角色标签辅译）
            "fg_palette",
            # 翻译准备是一个入口（术语与剧情是它的两个子页）
            "translation_prep",
        ))
        self.assertEqual(panel.pages.count(), 4)
        self.assertEqual(panel.current_task(), MERGE)
        self.assertTrue(panel.nav._buttons[MERGE].isChecked())
        # 组标题只是视觉分段：每个任务都有自己的钮，没有两级选择
        self.assertFalse(hasattr(panel.nav, "_category_buttons"))
        for task_id in WORKBENCH_ORDER:
            self.assertIn(task_id, panel.nav._buttons)

    def test_plan_detail_line_is_visible(self):
        """plan 的 detail（原因/来源说明）落在页面可见的说明行，不再藏 tooltip。"""
        panel = self._panel()
        view = panel._batch_views[MERGE]
        view.replan()
        self.assertTrue(view._detail.isVisibleTo(view))
        self.assertTrue(view._detail.text())

    def test_preview_is_unscaled_and_handed_to_the_float(self):
        """D11／D23 口径不变：交给浮层的图是 100% 原比例（界面不缩不放）。

        D44：预览已不在任务页里（原先固定 120~280px 高，大图看不全），
        改由面板的浮层显示，选中行经 ``preview_requested`` 交接。
        标题只报"哪一页的哪个框"——图尺寸对审阅没有意义，缩放看浮层读数。
        """
        panel = self._panel()
        view = panel._batch_views[MERGE]
        seen = []
        view.preview_requested.connect(lambda pixmap, caption: seen.append((pixmap, caption)))
        view._table.setCurrentCell(0, 1)
        self.app.processEvents()
        self.assertEqual(len(seen), 1)
        pixmap, caption = seen[0]
        self.assertFalse(pixmap.isNull())
        self.assertIn(PAGE_A, caption)
        # 面板侧：浮层收到同一张图，且默认就是 100%（不自动适应窗口）
        self.assertIs(panel._preview_panel.canvas._pixmap, pixmap)
        self.assertEqual(panel._preview_panel.canvas.scale(), 1.0)
        self.assertTrue(panel._preview_panel.is_open())

    def test_switching_task_dismisses_the_float(self):
        """换任务即收起审批浮层（旧图对应的行已不在当前列表里）。"""
        panel = self._panel()
        view = panel._batch_views[MERGE]
        view._table.setCurrentCell(0, 1)
        self.app.processEvents()
        self.assertTrue(panel._preview_panel.is_open())
        panel.nav.select(SIMPLE_INPAINT)
        self.app.processEvents()
        self.assertFalse(panel._preview_panel.is_open())

    def test_nav_order_and_default_task(self):
        """四项导航：一行一个任务，顺序＝用户工作流顺序。"""
        from ui.glossary_agent_panel import WORKBENCH_ORDER

        panel = self._panel()
        self.assertEqual(WORKBENCH_ORDER, (
            MERGE, SIMPLE_INPAINT,
            # 取色调板＝翻译侧工具页（后续给色加角色标签辅译）
            "fg_palette",
            # 翻译准备是一个入口（术语与剧情是它的两个子页）
            "translation_prep",
        ))
        self.assertEqual(panel.pages.count(), 4)
        self.assertEqual(panel.current_task(), MERGE)
        self.assertTrue(panel.nav._buttons[MERGE].isChecked())
        # 组标题只是视觉分段：每个任务都有自己的钮，没有两级选择
        self.assertFalse(hasattr(panel.nav, "_category_buttons"))
        for task_id in WORKBENCH_ORDER:
            self.assertIn(task_id, panel.nav._buttons)

    def test_first_task_is_planned_when_workbench_opens_late(self):
        """打开项目时工作台还没开：首个任务不能"以为已规划过"。

        2026-09-18 实测：导航上写着待处理条数，点进去列表却是空的
        ——``refresh_project_state`` 在面板不可见时跳过规划，却已经把该任务
        从 ``_dirty_tasks`` 摘掉了，之后 ``showEvent`` 也不再补。
        """
        from ui.glossary_agent_panel import GlossaryAgentPanel

        hidden = GlossaryAgentPanel(self.proj, self.window)  # 不 show＝工作台还没开
        self.addCleanup(hidden._shutdown)
        hidden.refresh_project_state()
        self.assertIn(MERGE, hidden._dirty_tasks)  # 没规划过就不能算规划过
        hidden.show()
        self.app.processEvents()
        self.assertTrue(hidden._batch_views[MERGE]._rows)
        self.assertNotIn(MERGE, hidden._dirty_tasks)

    def test_unchecking_all_disables_execute(self):
        panel = self._panel()
        view = panel._batch_views[MERGE]
        for index in range(len(view._rows)):
            view._rows[index].checked = False
            view._on_check_toggled(index, False)
        self.assertFalse(view._execute_btn.isEnabled())

    def test_apply_records_version_and_marks_others_dirty(self):
        panel = self._panel()
        view = panel._batch_views[MERGE]
        view._confirm = lambda rows: True
        view._on_execute()
        self.assertEqual(len(self._texts(PAGE_A)), 1)
        self.assertIn("keep", self._texts(PAGE_A)[0])
        self.assertTrue(panel.rollback_btn.isEnabled())
        self.assertIsNotNone(panel._last_version_seq)
        # 版本号即本次写版本，可供「撤销上次批量」精确回滚（D35）
        self.assertEqual(panel._last_version_seq, 1)

    def test_rollback_restores_and_consumes_version(self):
        panel = self._panel()
        view = panel._batch_views[MERGE]
        view._confirm = lambda rows: True
        view._on_execute()
        panel._batch_tasks[MERGE].op.undo_last(expect_seq=panel._last_version_seq)
        panel.clear_batch_version()
        self.assertEqual(self._texts(PAGE_A), ["keep", "middle", "tail"])
        self.assertFalse(panel.rollback_btn.isEnabled())
        self.assertIsNone(panel._last_version_seq)

    def test_jump_signal_carries_page_and_block(self):
        panel = self._panel()
        seen = []
        panel.jump_requested.connect(lambda page, idx: seen.append((page, idx)))
        view = panel._batch_views[MERGE]
        view._table.setCurrentCell(0, 1)
        view._jump_btn.click()
        self.assertEqual(seen, [(PAGE_A, 0)])

    def test_jumping_steps_is_never_gated(self):
        """批次 C：跳步弹窗与 ``workbench_warn_skip_order`` 一并去掉。

        顺序仍按用户工作流排列（导航顺序即提示），但**不门禁、不弹窗**：
        前序队列里还有东西也照常切过去。
        """
        from utils.config import ProgramConfig
        from ui.glossary_agent_panel import GlossaryAgentPanel

        self.assertNotIn(
            "workbench_warn_skip_order", ProgramConfig.__annotations__
        )
        self.assertFalse(hasattr(GlossaryAgentPanel, "earlier_pending"))
        panel = self._panel()
        self.assertTrue(self._tasks()[MERGE].pending({}) > 0)  # 前序确有未处理
        panel.nav.select(SIMPLE_INPAINT)
        self.assertEqual(panel.current_task(), SIMPLE_INPAINT)

    def test_chat_is_gone_but_log_survives(self):
        """D19：砍 Chat；worker 日志改落底部日志条。"""
        panel = self._panel()
        self.assertFalse(hasattr(panel, "_chat_area"))
        self.assertFalse(hasattr(panel, "input_edit"))
        panel._append_log("hello from worker")
        self.assertIn("hello from worker", panel._log_view.toPlainText())

    def test_prepare_emits_instruction_without_bubble(self):
        """D19：翻译准备不再经 Chat 气泡链路，指令直接入队。"""
        from ui.glossary_agent_panel import GlossaryAgentWorker

        panel = self._panel(show=False)
        worker = GlossaryAgentWorker(self.proj)
        panel._worker = worker
        panel._wire_worker(worker)
        sent = []
        worker.instruction_requested.disconnect(worker.run_instruction)
        worker.instruction_requested.connect(sent.append)
        old = pcfg.workbench_confirm_costly
        pcfg.workbench_confirm_costly = False
        try:
            panel._on_prepare()
        finally:
            pcfg.workbench_confirm_costly = old
        self.assertEqual(len(sent), 1)
        self.assertIn("Prepare the drafts", sent[0])

    def test_no_project_keeps_empty_state(self):
        from ui.glossary_agent_panel import GlossaryAgentPanel

        proj = ProjImgTrans(directory=None)
        panel = GlossaryAgentPanel(proj, None)
        self.assertFalse(panel.has_project())
        self.assertEqual(panel._stack.currentIndex(), 0)

    def test_page_index_maps_every_task(self):
        """任务→页下标是显式登记，切任务必落到它自己那页。"""
        from ui.glossary_agent_panel import WORKBENCH_ORDER

        panel = self._panel()
        indices = [panel._page_index(task_id) for task_id in WORKBENCH_ORDER]
        self.assertEqual(len(set(indices)), len(WORKBENCH_ORDER))  # 一一对应
        for task_id in WORKBENCH_ORDER:
            panel.nav.select(task_id)
            self.app.processEvents()
            self.assertEqual(panel.pages.currentIndex(), panel._page_index(task_id))
            view = panel._batch_views.get(task_id)
            if view is not None:
                self.assertIs(panel.pages.widget(panel._page_index(task_id)), view)

    def test_log_lines_carry_their_task_label(self):
        """面板日志跨任务共用：批量行前缀自己的任务名，才分得清是谁干的。"""
        from ui.glossary_agent_panel import _TASK_LABELS

        panel = self._panel()
        panel._append_log("deleted 2 blocks", MERGE)
        # 署名与正文之间带分隔符，否则两段文字粘成一句
        self.assertIn(
            _TASK_LABELS[MERGE] + " · deleted 2 blocks",
            panel._log_view.toPlainText().replace("\xa0", " "),
        )
        # worker 的行（无任务归属）不缀前缀
        panel._append_log("Draft loaded.", "")
        self.assertIn("Draft loaded.", panel._log_view.toPlainText())

    # ── 刷新前置对齐 + 过时灯（2026-09-23 用户实测「刷新无效」）──────

    def test_replan_runs_pre_sync_before_plan(self):
        """刷新按钮的修复点：重扫**先对齐数据层再规划**——顺序反了等于没修
        （对齐跑在 plan 之后，plan 读到的仍是旧 proj.pages）。"""
        from ui.workbench_batch_view import BatchTaskView

        task = self._tasks()[MERGE]
        order = []
        original_plan = task.plan

        def spy_plan(options):
            order.append("plan")
            return original_plan(options)

        task.plan = spy_plan
        view = BatchTaskView(task, pre_replan=lambda: order.append("sync"))
        view.replan()
        self.assertEqual(order, ["sync", "plan"])
        # 无对齐口（离屏台场景）时重扫照常工作
        bare = BatchTaskView(task)
        bare.replan()
        self.assertTrue(bare._rows)

    # ── 非删除待办队列（批次 C 新增）───────────────────────────────

    def test_stale_light_lifecycle(self):
        """内容改动 → 已规划的页亮「列表可能过时」；replan 熄灯；未规划的
        页不打扰（没有可过时的列表）；换项目一并作废。"""
        panel = self._panel()
        planned = panel._batch_views[MERGE]
        unplanned = panel._batch_views[SIMPLE_INPAINT]
        self.assertTrue(planned._planned)
        self.assertFalse(unplanned._planned)

        panel.mark_content_changed()
        self.assertFalse(planned._stale_label.isHidden())  # 亮
        self.assertTrue(unplanned._stale_label.isHidden())  # 不打扰

        planned.replan()  # 刷新出口：灯灭、列表重建
        self.assertTrue(planned._stale_label.isHidden())
        # 灭灯后再改一次内容 → 再亮（灯不是一次性的）
        panel.mark_content_changed()
        self.assertFalse(planned._stale_label.isHidden())

        # 换项目：旧列表与灯一并作废
        planned.forget_plan()
        self.assertTrue(planned._stale_label.isHidden())
        panel.mark_content_changed()
        self.assertTrue(planned._stale_label.isHidden())


if __name__ == "__main__":
    unittest.main()
