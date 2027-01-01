"""菜单工具容器（设计见 docs/技术实现/AI辅助功能_设计与实现.md 的「菜单工具」部分）。

批量处置（合并、简单背景修复）与取色调板共用工具窗口。翻译准备（术语/剧情草稿）
已随 AgentTranslator 退役删除：术语与梗概改由外部 Agent 在工作目录维护。
GlossaryAgentPanel 持有批量事务与调板接线。运行配置独立在 ui/run_pipeline_dialog.py。

**定位**：任务共用固定导航、任务页与可展开活动区。导航标签与数量分行，
切换和计数更新不移动按钮。候选点行预览与勾选操作独立；任务说明可展开，
来源／跳过原因／过时提示直接显示。最近状态按任务归属，完整近期活动
跨任务保留（最多 200 个文本块），长内容按纯文本呈现。

**批量任务的接线纪律**（设计 §8／§18）：界面只做"调 ``plan``→收勾选
→把标识交回 ``apply``"，不自己写几何、不自己改 ``proj.pages``、不绕开
``ui/batch_ops.py``；引擎与适配层在 ``ui/workbench_tasks.py``（Qt-free）。
批量事务外壳（D35 版本 + D40 五步）在这里建好并注入，故版本快照会先落盘
当前面板编辑。

**入口**：主窗口工具菜单经 ``open_tool`` 选择任务，工具窗口是非模态的；
跳画布时隐藏窗口，关闭时解除取色并收起审批预览。
"""

import logging

from qtpy.QtCore import (
    QCoreApplication,
    QEvent,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from qtpy.QtGui import QColor, QFont, QFontMetrics, QPainter, QTextCursor
from qtpy.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui.custom_widget import ConfigTextEdit
from ui.misc import get_theme_color
from ui.workbench_batch_view import BatchTaskView
from ui.workbench_tasks import (
    CLEANUP_TASK_IDS,
    FG_PALETTE,
    MERGE,
    SIMPLE_INPAINT,
    build_batch_tasks,
)
from utils.design_tokens import SPACE_1, SPACE_2, SPACE_3

logger = logging.getLogger("glossary_agent_panel")

# 扁平工具导航：合并 → 简单背景修复 → 取色调板。
WORKBENCH_ORDER = (
    MERGE,
    SIMPLE_INPAINT,
    FG_PALETTE,
)

# 视觉分段：图像侧清理一段，翻译侧调板一段。组名随本组 chip 的 tooltip 露出。
# 组内顺序必须与 WORKBENCH_ORDER 一致（下面的断言防两处各自漂移）。
WORKBENCH_NAV_GROUPS = (
    (
        QCoreApplication.translate("WorkbenchTaskNav", "Source and image"),
        (MERGE, SIMPLE_INPAINT),
    ),
    (
        QCoreApplication.translate("WorkbenchTaskNav", "Translation"),
        (FG_PALETTE,),
    ),
)

assert WORKBENCH_ORDER == tuple(
    task_id for _title, task_ids in WORKBENCH_NAV_GROUPS for task_id in task_ids
), "workbench nav groups are out of sync with WORKBENCH_ORDER"

_TASK_LABELS = {
    MERGE: QCoreApplication.translate("GlossaryAgentPanel", "Merge text blocks"),
    SIMPLE_INPAINT: QCoreApplication.translate(
        "GlossaryAgentPanel", "Simple background fill"
    ),
    FG_PALETTE: QCoreApplication.translate("GlossaryAgentPanel", "Font color palette"),
}


def _with_count(label: str, count: int, unit: str = "") -> str:
    """导航钮文字＝标签 + 带单位的数量；0 不缀。"""
    count = int(count or 0)
    if not count:
        return label
    suffix = " " + unit if unit else ""
    return label + " (" + str(count) + suffix + ")"


def _styled(widget: QWidget) -> QWidget:
    """容器 QSS（底色/分隔线）生效的前提——纯 QWidget 不上屏 QSS 背景。

    仓库既有做法（``ui/workbench_preview.py``、``ui/run_pipeline_dialog.py``）：
    objectName 选择器写了 background／border 就必须开 WA_StyledBackground，
    否则规则静默失效。
    """
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    return widget


_THEME_COLOR_CACHE = {}


def _theme_color(key: str, alpha: int = 255) -> QColor:
    """主题色按 key 现查 + 本模块内缓存（导航 chip 自绘用）。

    ``ui/misc.py::get_theme_color`` 每次调用都要重读一遍主题 json，paint 里直接
    调会在悬浮重绘时反复落盘（同 ``ui/custom_widget/row_table.py`` 的说明），
    故按 (key, alpha) 缓存；全局换肤会重发 ``StyleChange``，据它失效。
    """
    cache_key = (key, alpha)
    cached = _THEME_COLOR_CACHE.get(cache_key)
    if cached is None:
        cached = get_theme_color(key=key, alpha=alpha)
        _THEME_COLOR_CACHE[cache_key] = cached
    return cached


# ── 固定两行任务导航 ─────────────────────────────────────────────
class WorkbenchTaskChip(QPushButton):
    """任务导航按钮：完整逻辑文本保留供无障碍与 tooltip 使用。"""

    def __init__(self, text: str, group_title: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("WorkbenchTaskButton")
        self.setCheckable(True)
        self.setMinimumWidth(0)
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._group_title = group_title
        self.label = text
        self.count_text = ""
        self.sync_tooltip()

    def set_full_text(self, text: str):
        self.setText(text)
        self.setAccessibleName(text)
        self.sync_tooltip()
        self.update()

    def sync_tooltip(self):
        self.setToolTip(self._group_title + " · " + self.text())

    def event(self, event):
        if event.type() == QEvent.Type.StyleChange:
            _THEME_COLOR_CACHE.clear()
        return super().event(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        selected = self.isChecked()
        if selected or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_theme_color(
                "@accentPrimary20Solid" if selected else "@hoverBackgroundColor"
            ))
            painter.drawRoundedRect(rect, 4, 4)
        color = QColor(_theme_color("@qwidgetForegroundColor"))
        painter.setPen(color)
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setBold(selected)
        painter.setFont(font)
        label = QFontMetrics(font).elidedText(
            self.label, Qt.TextElideMode.ElideRight, max(0, self.width() - 8)
        )
        painter.drawText(QRectF(4, 3 if self.count_text else 0, self.width()-8,
                               22 if self.count_text else 44),
                         Qt.AlignmentFlag.AlignCenter, label)
        if self.count_text:
            font.setBold(False)
            painter.setFont(font)
            color.setAlpha(200)
            painter.setPen(color)
            painter.drawText(QRectF(4, 24, self.width()-8, 17),
                             Qt.AlignmentFlag.AlignCenter, self.count_text)
        if self.hasFocus():
            painter.setPen(_theme_color("@accentPrimary"))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 4, 4)


class WorkbenchTaskNav(QWidget):
    """固定两行、七个直接入口；任务选择与计数不改变布局。"""

    task_selected = Signal(str)

    def __init__(self, groups, parent=None):
        super().__init__(parent)
        _styled(self).setObjectName("WorkbenchTaskNav")
        self._buttons = {}
        self._counts = {}
        self._count_units = {}
        self._groups = tuple(groups)
        rows = QVBoxLayout(self)
        rows.setContentsMargins(SPACE_2, SPACE_1, SPACE_2, SPACE_1)
        rows.setSpacing(SPACE_1)
        for title, task_ids in self._groups:
            row = QHBoxLayout()
            row.setSpacing(SPACE_1)
            for task_id in task_ids:
                chip = WorkbenchTaskChip(_TASK_LABELS.get(task_id, task_id), title, self)
                chip.clicked.connect(lambda _checked=False, tid=task_id: self._on_clicked(tid))
                row.addWidget(chip, 1)
                self._buttons[task_id] = chip
            rows.addLayout(row)
        self.setFixedHeight(100)

    def _on_clicked(self, task_id):
        if self._buttons[task_id].isChecked():
            self.select(task_id)
        else:
            self._buttons[task_id].setChecked(True)

    def select(self, task_id, *, emit=True):
        if task_id not in self._buttons:
            return
        for other_id, button in self._buttons.items():
            button.setChecked(other_id == task_id)
        if emit:
            self.task_selected.emit(task_id)

    def current(self):
        return next((key for key, button in self._buttons.items() if button.isChecked()), "")

    def set_count(self, task_id, count, unit=""):
        self._counts[task_id] = int(count or 0)
        self._count_units[task_id] = unit
        chip = self._buttons.get(task_id)
        if chip is not None:
            chip.label = _TASK_LABELS.get(task_id, task_id)
            chip.count_text = (str(int(count)) + (" " + unit if unit else "")) if count else ""
            chip.set_full_text(_with_count(chip.label, count, unit))


class WorkbenchStatusLabel(QLabel):
    """单行最近状态；完整内容在活动记录和 tooltip 中保留。"""

    def set_status(self, text):
        self._status = text
        self.setToolTip(text)
        self._fit_text()

    def _fit_text(self):
        text = getattr(self, "_status", "").splitlines()
        self.setText(self.fontMetrics().elidedText(
            text[0] if text else "", Qt.TextElideMode.ElideRight, max(0, self.width())
        ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()


class WorkbenchPages(QStackedWidget):
    """只按当前页计算滚动高度，避免隐藏的长队列撑高其他任务页。"""

    def minimumSizeHint(self):
        page = self.currentWidget()
        return QSize(0, page.minimumSizeHint().height() if page else 0)

    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint() if page else QSize(460, 400)

    def heightForWidth(self, width):
        page = self.currentWidget()
        if page and page.layout() and page.hasHeightForWidth():
            return page.layout().minimumHeightForWidth(width)
        return -1


class GlossaryAgentPanel(QWidget):
    """菜单工具共用的视图与批量事务容器；menu_mode 保留单任务界面。"""

    # 队列 → 画布跳转（D26：界面不做翻页控件，交给主窗口的页链路）
    jump_requested = Signal(str, int)
    # 撤回最近一次批量操作（D4／D35：整体一条撤回）
    rollback_requested = Signal(int)
    activity_logged = Signal(str, str)

    def __init__(self, proj, parent=None, *, menu_mode=False):
        super().__init__(parent)
        _styled(self).setObjectName("WorkbenchRoot")
        self._proj = proj
        self._owner = parent
        self._menu_mode = menu_mode
        self._batch_tasks = {}
        self._batch_views = {}
        # 任务 id → self.pages 下标（构建时登记，见 _page_index）
        self._page_indices = {}
        # 审批预览浮层（D44）：懒建，挂在主窗口中央区上（工作台之外）
        self._preview_panel = None
        # 取色模式是否已接线（画布取色 ↔ 调板页）；画布自行退出时在这里解除
        self._palette_wired = False
        # 首次切入某任务时才规划它（列表懒规划）；批量写回／回滚／换项目后
        # 全部重新标脏。
        self._dirty_tasks = set(CLEANUP_TASK_IDS)
        self._last_version_seq = None
        self._latest_activity = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # 未打开项目时空态页接管全部交互(page 0);内容页在 page 1。
        self._stack = QStackedWidget(self)
        layout.addWidget(self._stack, 1)

        empty_page = QWidget(self)
        _styled(empty_page).setObjectName("WorkbenchSurface")
        empty_lay = QVBoxLayout(empty_page)
        empty_lay.addStretch(1)
        empty_hint = QLabel(
            self.tr("Open a project to use the workbench."),
            empty_page,
        )
        empty_hint.setObjectName("WorkbenchEmptyHint")
        empty_hint.setWordWrap(True)
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lay.addWidget(empty_hint)
        empty_lay.addStretch(1)
        self._stack.addWidget(empty_page)

        content_page = QWidget(self)
        _styled(content_page).setObjectName("WorkbenchSurface")
        content_lay = QVBoxLayout(content_page)
        content_lay.setContentsMargins(0, 0, 0, 0)
        content_lay.setSpacing(SPACE_1)

        # ① 固定两行入口；标签与计数分行，任务切换不重排。
        self.nav = WorkbenchTaskNav(WORKBENCH_NAV_GROUPS, content_page)
        self.nav.task_selected.connect(self._on_task_selected)
        content_lay.addWidget(self.nav)
        self.nav.setVisible(not menu_mode)

        # ②③ 候选列表 + 执行（每个任务自己一整页）
        self.pages = WorkbenchPages(content_page)
        self.pages.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.pages.currentChanged.connect(lambda _: self.pages.updateGeometry())
        self._page_scroll = QScrollArea(content_page)
        self._page_scroll.setObjectName("WorkbenchPageScroll")
        self._page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._page_scroll.setWidgetResizable(True)
        self._page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._page_scroll.setWidget(self.pages)
        self.pages.currentChanged.connect(
            lambda _: self._page_scroll.verticalScrollBar().setValue(0)
        )
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        content_lay.addWidget(self._page_scroll, 1)
        self._build_batch_pages()
        self._build_palette_page()
        if menu_mode:
            palette_layout = self._palette_view.layout()
            palette_layout.setStretch(palette_layout.indexOf(self._palette_view._empty_label), 1)
            self._palette_view.findChild(QLabel, "WorkbenchPageTitle").setText(self.tr("Colors and speakers"))

        # 底部：批量撤回 + 活动日志落点
        content_lay.addWidget(self._build_bottom_row(content_page))

        self._stack.addWidget(content_page)
        self._stack.setCurrentIndex(1 if self.has_project() else 0)

        # 默认停在第一个任务（用户工作流顺序）；emit=False 不触发任务切换动作
        self._current_task = ""
        self.nav.select(WORKBENCH_ORDER[0], emit=False)
        self._current_task = WORKBENCH_ORDER[0]
        self._update_rollback_scope()

        self._connect_signals()

    # ── 页面构建 ────────────────────────────────────────────────

    def _build_batch_pages(self):
        op = self._batch_op()
        self._batch_tasks = build_batch_tasks(
            self._proj,
            op,
            inpainter_provider=self._inpainter_provider,
            on_changed=self._mark_project_changed,
        )
        for task_id in CLEANUP_TASK_IDS:
            task = self._batch_tasks[task_id]
            # pre_replan＝重扫前的前置对齐（修「刷新按钮读旧数据」）：本层
            # 拿不到主窗口，对齐口子由面板注入
            view = BatchTaskView(task, pre_replan=self._sync_before_plan)
            view.jump_requested.connect(self.jump_requested)
            view.notify_requested.connect(
                lambda text, kind="info", tid=task_id: self._toast(text, kind, tid)
            )
            view.status_requested.connect(
                lambda text, tid=task_id: self._append_log(text, tid)
            )
            view.batch_applied.connect(self._on_batch_applied)
            view.preview_requested.connect(self._on_preview_requested)
            view.preview_dismissed.connect(self._on_preview_dismissed)
            # 参数一变候选就变（框扩张的扩张量），导航上的计数不能停在旧值
            view.plan_changed.connect(self._refresh_nav_counts)
            view.plan_changed.connect(self._refresh_latest_status)
            self._batch_views[task_id] = view
            self.pages.addWidget(view)
            self._page_indices[task_id] = self.pages.count() - 1

    def _build_palette_page(self):
        """取色调板页（``ui/workbench_palette.py::FgPalettePage``）。

        工具页而非任务页：无 plan/apply、无计数（同翻译准备不计数）。
        数据属主是项目（``fg_palette``），本页自己读写；画布当前页的
        视觉层刷新经注入回调走主窗口。
        """
        from ui.workbench_palette import FgPalettePage

        self._palette_view = FgPalettePage(self._proj)
        self._palette_view.notify_requested.connect(
            lambda text, kind: self._toast(text, kind, FG_PALETTE)
        )
        # 取样开关 → 画布取色模式（真正的取样发生在画布上）；开关被拒绝时
        # 由 set_palette_sampling 回灌 set_sampling_state(False) + toast 原因。
        self._palette_view.sampling_toggled.connect(self.set_palette_sampling)
        self.pages.addWidget(self._palette_view)
        self._page_indices[FG_PALETTE] = self.pages.count() - 1

    def _update_rollback_scope(self):
        """「撤销上次批量」只在**批量任务**情境露出（批次 C 交接 §4.2 末段）。

        它撤的是 ``utils/batch_versions.py`` 里的**最近一版批量操作**，
        与术语／剧情草稿的应用（两条独立落盘路径）和单框卡片的写回都无关；
        待办队列更没有版本。故只在当前任务属于批量族且确有版本时露出并可用，
        切到别的任务即收起（版本号仍留着，切回来还能撤）。
        """
        usable = (
            self._last_version_seq is not None
            and self.current_task() in CLEANUP_TASK_IDS
        )
        self.rollback_btn.setVisible(usable)
        self.rollback_btn.setEnabled(usable)

    def _build_bottom_row(self, parent) -> QWidget:
        """当前任务最近状态 + 可展开近期活动；批量撤回仍保持原作用范围。"""
        holder = _styled(QWidget(parent))
        holder.setObjectName("WorkbenchStatusBar")
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(SPACE_3, SPACE_2, SPACE_3, SPACE_2)
        layout.setSpacing(SPACE_2)
        row = QHBoxLayout()
        self._activity_toggle = QPushButton(self.tr("Activity"), holder)
        self._activity_toggle.setObjectName("WorkbenchActivityToggle")
        self._activity_toggle.setCheckable(True)
        self._activity_toggle.setToolTip(self.tr("Show or hide recent activity (up to 200 lines)."))
        row.addWidget(self._activity_toggle)
        layout.addLayout(row)
        self._latest_status = WorkbenchStatusLabel(holder)
        self._latest_status.set_status(self.tr("No recent activity for this task."))
        self._latest_status.setObjectName("WorkbenchLatestStatus")
        self._latest_status.setTextFormat(Qt.TextFormat.PlainText)
        self._latest_status.setWordWrap(False)
        self._latest_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self._latest_status, 1)
        self._log_view = ConfigTextEdit(holder)
        self._log_view.setObjectName("WorkbenchLogView")
        self._log_view.setReadOnly(True)
        self._log_view.setFrameShape(QFrame.Shape.NoFrame)
        self._log_view.setFixedHeight(156)
        self._log_view.document().setMaximumBlockCount(200)
        self._log_view.hide()
        self._activity_toggle.toggled.connect(self._log_view.setVisible)
        layout.addWidget(self._log_view)
        self.rollback_btn = QPushButton(self.tr("Undo last batch"), holder)
        self.rollback_btn.setObjectName("WorkbenchRollbackButton")
        self.rollback_btn.setToolTip(
            self.tr(
                "Rolls the project back to the state before the last batch action (merge / delete / background fill). Only batch actions are covered — applying the translation drafts or a single-block card is not part of it. The version is consumed, so it can be undone once."
            )
        )
        # 显隐由 _update_rollback_scope 定（非批量任务页不露出：它撤不了那些操作）
        self.rollback_btn.setVisible(False)
        self.rollback_btn.setEnabled(False)
        row.addWidget(self.rollback_btn, 0, Qt.AlignmentFlag.AlignTop)
        return holder

    # ── 主窗口接线 ──────────────────────────────────────────────

    def _mainwindow(self):
        """主窗口（提供 D40 前置对齐、落盘、模块实例、批量回滚）。"""
        window = self._owner or self.window()
        if window is None or not hasattr(window, "_sync_block_data"):
            return None
        return window

    def _batch_op(self):
        """批量事务外壳：落盘 + 版本 + D40 前置对齐（设计 §8）。"""
        from ui.batch_ops import BatchOperation

        window = self._mainwindow()
        commit = getattr(window, "_sync_and_commit_project", None)
        sync = getattr(window, "_sync_block_data", None)
        return BatchOperation(self._proj, commit=commit, sync_block_data=sync)

    def _sync_before_plan(self):
        """重扫（``replan``）前的前置对齐：把画布/面板上未回写的编辑冲进
        ``proj.pages``，刷新按钮读到的才是当前数据（2026-09-23 实测「刷新
        无效」的根因：``plan`` 直读数据层，而手动增删框／键入只落在视觉层）。

        两道判据各管一类，都是现成口子：``text_change_unsaved`` 门控
        ``updateTextBlkList``（纯文字键入——对象身份不变，
        ``page_data_needs_sync`` 查不出）；``_sync_block_data`` 兜结构性增删
        （加框/删框改长度与对象身份）。只需对齐当前页：其余页在切页时已被
        ``conditional_save`` 冲刷。对齐失败不挡重扫（记日志后照常规划，
        与旧行为一致）。
        """
        window = self._mainwindow()
        if window is None:
            return
        canvas = getattr(window, "canvas", None)
        st_manager = getattr(window, "st_manager", None)
        if canvas is not None and st_manager is not None:
            try:
                if canvas.text_change_unsaved():
                    st_manager.updateTextBlkList()
            except Exception as error:
                logger.error(f"Pre-replan text flush failed: {error}")
        try:
            window._sync_block_data()
        except Exception as error:
            logger.error(f"Pre-replan block sync failed: {error}")

    def mark_content_changed(self, *_):
        """画布内容改动过（``canvas.content_modified`` 广播）：给**已规划出
        列表**的任务页亮「列表可能过时」。

        只亮灯不重扫（精简取向：不做数据变更信号的全量监听），出口仍是各页
        刷新钮——``replan`` 熄灯。未规划的页没有可过时的列表，不打扰；
        翻译准备页无候选列表概念，不参与。
        """
        for view in self._batch_views.values():
            view.mark_stale()

    def _on_preview_requested(self, pixmap, caption: str):
        """把审批图交给浮层显示（D44：预览已不在任务页里）。"""
        self._ensure_preview_panel().show_content(pixmap, caption)

    def _on_preview_dismissed(self):
        """收起审批浮层：行集重建或换任务后，旧图对应的行可能已不存在。"""
        if self._preview_panel is not None:
            self._preview_panel.close_panel()

    def _on_preview_closed(self):
        """用户关掉浮层（点画布／Esc）：转达给各任务视图"预览已收起"。

        视图不这么做的话，**只有一行候选时**关掉浮层后再点那行会没反应
        （选中行没变 → 不发 ``itemSelectionChanged`` → 浮层再也弹不出来）。
        """
        for view in self._batch_views.values():
            view.forget_preview()

    def _ensure_preview_panel(self):
        """预览浮层的宿主＝主窗口中央区（与画布浮层同款，能盖在画布上、
        跟着窗口走、不占工作台宽度）。拿不到中央区时退回主窗口本身。"""
        if self._preview_panel is None:
            from ui.workbench_preview import WorkbenchPreviewPanel

            window = self._mainwindow()
            host = (
                getattr(window, "centralStackWidget", None)
                or window
                or self.window()  # 兜底：拿不到主窗口时别让浮层变成独立窗口
            )
            self._preview_panel = WorkbenchPreviewPanel(host)
            # 用户关掉浮层（点画布／Esc）→ 任务视图要知道，否则"再点那一行"
            # 不会重新取图（表格的选中行没变，不发 itemSelectionChanged）
            self._preview_panel.closed.connect(self._on_preview_closed)
        return self._preview_panel

    def _inpainter_provider(self):
        window = self._mainwindow()
        manager = getattr(window, "module_manager", None)
        return getattr(manager, "inpainter", None)

    def _mark_project_changed(self):
        """标签表态等程序外修改：置未保存位（标签不进撤销栈，D28）。"""
        window = self._mainwindow()
        canvas = getattr(window, "canvas", None)
        if canvas is not None:
            try:
                canvas.setProjSaveState(True)
            except Exception as error:  # 画布未就绪时不该打断队列操作
                logger.error(f"Failed to mark project dirty: {error}")


    # ── 取色调板：画布取色模式接线（W1）─────────────────────────

    def _canvas(self):
        """主窗口画布（取样开关要接管它的左键）；未就绪返回 None。"""
        window = self._mainwindow()
        return getattr(window, "canvas", None)

    def set_palette_sampling(self, on: bool) -> bool:
        """调板页取样开关 → 画布取色模式；返回是否真的武装。

        开机（``on=True``）：画布拒绝时（没开工程／被整本对齐、路径重排、
        区域再检测占用）不改任何状态，回灌 False 并 toast 原因——开关不能
        停在一个假的「正在取样」上。关机：解除画布模式并收掉接线与常驻提示。
        """
        if not on:
            canvas = self._canvas()
            if canvas is not None:
                try:
                    canvas.leave_color_sample_mode()
                except Exception as error:
                    logger.error(f"Failed to leave color sample mode: {error}")
            self._release_palette_sampling()
            return True
        canvas = self._canvas()
        refused = False
        if canvas is None:
            refused = True
        elif not canvas.is_color_sample_mode():
            try:
                refused = not canvas.enter_color_sample_mode()
            except Exception as error:
                logger.error(f"Failed to enter color sample mode: {error}")
                refused = True
        if refused:
            self._palette_view.set_sampling_state(False)
            self._toast(self._palette_sampling_refused_text(canvas), "warning", FG_PALETTE)
            return False
        self._wire_palette_sampling(canvas)
        return True

    def _palette_sampling_refused_text(self, canvas) -> str:
        proj = getattr(canvas, "imgtrans_proj", None) if canvas is not None else None
        if not getattr(proj, "img_valid", False):
            return self.tr("Sampling needs the canvas: open a project first.")
        return self.tr(
            "Cannot start sampling: another canvas mode is active (whole-book align, path reorder or region redetect)."
        )

    def _wire_palette_sampling(self, canvas):
        """接上画布取色信号并亮常驻提示；重复调用不重复接线。

        常驻 activity 提示是刻意的（交接 §3.4／§6.8）：武装期间左键语义被
        换掉了，用户必须能一眼看到「现在在取色」，并且看到它是可关的。
        """
        from ui.custom_widget import notification

        if not self._palette_wired:
            self._palette_wired = True
            canvas.color_sampled.connect(self._palette_view.accept_canvas_sample)
            canvas.color_sample_mode_changed.connect(
                self._on_palette_sample_mode_changed
            )
        self._palette_view.set_sampling_state(True)
        notification.activity(
            "palette-sampling",
            True,
            self.tr("Sampling colors — click a text glyph on the canvas (Esc to stop)"),
            anchor="top-center",
        )

    def _release_palette_sampling(self):
        """收掉画布取色接线与常驻提示（可重复调用）。"""
        from ui.custom_widget import notification

        if self._palette_wired:
            self._palette_wired = False
            canvas = self._canvas()
            if canvas is not None:
                for signal, slot in (
                    (canvas.color_sampled, self._palette_view.accept_canvas_sample),
                    (
                        canvas.color_sample_mode_changed,
                        self._on_palette_sample_mode_changed,
                    ),
                ):
                    try:
                        signal.disconnect(slot)
                    except (TypeError, RuntimeError):
                        pass
        self._palette_view.set_sampling_state(False)
        notification.activity("palette-sampling", False)

    def _on_palette_sample_mode_changed(self, on: bool):
        """画布取色模式状态回流：同步开关；画布自行退出时收线（Esc/模式切换）。

        页面开关与面板武装态都跟着画布走——「开关显示 False 但面板还在
        拦截信号」这种半解除状态会让下一次开机静默失效。
        """
        self._palette_view.set_sampling_state(on)
        if not on:
            self._release_palette_sampling()

    def _toast(self, text: str, kind: str = "info", task_id: str = ""):
        """面板内通知：批量回执与失败提示（kind 见通知中心的 KIND_STYLES）。"""
        from ui.custom_widget import notification

        try:
            notification.toast(text, kind=kind, anchor="bottom-left")
        except Exception as error:
            logger.error(f"workbench toast failed: {error}")
        self._append_log(text, task_id)

    def _append_log(self, text: str, task_id: str = ""):
        """worker 日志与任务回执的落点（D19：砍 Chat 后日志不再无处可去）。

        展开后的记录**跨任务共用**，故按来源署名：批量任务与
        待办队列的行前缀自己的任务名（否则在翻译准备页读到「删除 2 个框」
        不知道是谁干的），术语／剧情的草稿与会话行归「翻译准备」名下，不再
        以无归属的裸行出现。页面级的 plan 摘要不写这里（它就在页面上）。
        """
        if not text:
            return
        self._latest_activity[task_id] = text
        label = _TASK_LABELS.get(task_id, task_id)
        scrollbar = self._log_view.verticalScrollBar()
        follow = scrollbar.value() >= scrollbar.maximum() - 2
        cursor = QTextCursor(self._log_view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self._log_view.document().isEmpty():
            cursor.insertBlock()
        prefix = (label + " · ") if label else ""
        cursor.insertText(prefix + text)
        if follow:
            scrollbar.setValue(scrollbar.maximum())
        self._refresh_latest_status()
        self.activity_logged.emit(text, task_id)

    def _refresh_latest_status(self):
        text = self._latest_activity.get(self.current_task(), "")
        text = text or self.tr("No recent activity for this task.")
        self._latest_status.set_status(text)

    # ── 任务导航 ────────────────────────────────────────────────

    def _page_index(self, task_id: str) -> int:
        """任务 → ``self.pages`` 下标（构建时登记，不靠"添加顺序"的算术）。"""
        return self._page_indices[task_id]

    def current_task(self) -> str:
        return self.nav.current()

    def _on_task_selected(self, task_id: str):
        if task_id == getattr(self, "_current_task", ""):
            return
        self._on_preview_dismissed()  # 换了任务，上一页的审批图不再对应当前列表
        self._current_task = task_id
        self.pages.setCurrentIndex(self._page_index(task_id))
        self._ensure_current_planned()
        self._refresh_nav_counts()
        self._refresh_latest_status()
        self._update_rollback_scope()

    def _ensure_current_planned(self):
        """当前任务若标脏（还没规划过／数据变过）就跑一次只读 ``plan``。"""
        current = self.current_task()
        if current not in self._dirty_tasks:
            return
        view = self._batch_views.get(current)
        if view is None:
            return
        self._dirty_tasks.discard(current)
        view.replan()

    def _refresh_nav_counts(self):
        """刷新导航钮上的计数：批量任务只报自己的数量与单位。"""
        for task_id in (() if self._menu_mode else WORKBENCH_ORDER):
            task = self._batch_tasks.get(task_id)
            if task is None:
                self.nav.set_count(task_id, 0)
                continue
            view = self._batch_views[task_id]
            try:
                count = task.pending(view.options())
            except Exception as error:
                logger.error(f"Nav count failed for {task_id}: {error}")
                continue
            self.nav.set_count(task_id, count, task.count_label())

    # ── 项目状态 ────────────────────────────────────────────────

    def has_project(self) -> bool:
        """未打开项目(directory 为空)时工作台不可用。"""
        return bool(getattr(self._proj, "directory", None))

    def refresh_project_state(self):
        """项目打开/切换后刷新:空态 ⇄ 内容页，批量任务重建。"""
        if self._preview_panel is not None:
            self._preview_panel.close_panel()  # 换项目：旧页的审批图已过期
        self._dirty_tasks = set(CLEANUP_TASK_IDS)
        self._last_version_seq = None
        self._latest_activity.clear()
        self._log_view.clear()
        self._refresh_latest_status()
        for task in self._batch_tasks.values():
            task.reset()
        for view in self._batch_views.values():
            view.forget_plan()  # 旧项目的列表与过时灯都不该带进新项目
        # 换项目/关工程：取色模式必须强制解除（新工程不该继承旧画布的武装态）
        self.set_palette_sampling(False)
        self._palette_view.refresh_state()  # 调板随项目走：色表重挂、开关归位
        if self.has_project():
            self._stack.setCurrentIndex(1)
            # 工具窗口保持当前工具，换项目不把用户切回默认页。
            task_id = self.current_task() if self._menu_mode else WORKBENCH_ORDER[0]
            self.nav.select(task_id, emit=False)
            self._current_task = task_id
            self.pages.setCurrentIndex(self._page_index(task_id))
            if self.isVisible():
                self._ensure_current_planned()
            self._refresh_nav_counts()
        else:
            self._stack.setCurrentIndex(0)
        self._update_rollback_scope()

    # ── 信号接线 ────────────────────────────────────────────────

    def _connect_signals(self):
        self.rollback_btn.clicked.connect(self._on_rollback)

    def showEvent(self, event):
        """工作台首次露出时补规划当前任务；未打开项目时保持空态页。"""
        super().showEvent(event)
        if self.has_project():
            self._ensure_current_planned()

    def hideEvent(self, event):
        if self._menu_mode:
            self._on_preview_dismissed()
            self.set_palette_sampling(False)
        super().hideEvent(event)

    def open_tool(self, task_id):
        """菜单选择一个工具；隐藏导航，保留任务的原有状态。"""
        if task_id not in self._page_indices:
            return
        self.nav.select(task_id)
        self._ensure_current_planned()

    def _on_rollback(self):
        if self._last_version_seq is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle(self.tr("Undo last batch"))
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(
            self.tr(
                "Roll the project back to the state before the last batch action?"
            )
        )
        box.setInformativeText(
            self.tr(
                "Any manual edits made after that batch action are discarded too. The version is consumed, so each batch can only be undone once."
            )
        )
        box.addButton(QMessageBox.StandardButton.Ok).setText(self.tr("Roll back"))
        box.addButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        self.rollback_requested.emit(int(self._last_version_seq))

    def _on_batch_applied(self, version):
        """一次批量写回后：记住版本号，并把其余任务的列表标脏（数据变了）。"""
        seq = getattr(version, "seq", None)
        self._last_version_seq = seq
        self._dirty_tasks = set(CLEANUP_TASK_IDS)
        self._dirty_tasks.discard(self.current_task())
        # 数据变了：其余已规划的任务页亮过时灯（当前页紧随 replan 熄灯）
        self.mark_content_changed()
        self._refresh_nav_counts()
        self._refresh_latest_status()
        self._update_rollback_scope()

    def clear_batch_version(self):
        """批量已被撤销（主窗口回滚后调用）：版本已消耗，按钮随之失效。

        数据是整体换入的，故所有队列列表都失效；当前任务立刻重跑一次，
        其余任务等切过去时再补（``_dirty_tasks``）。
        """
        self._last_version_seq = None
        self._dirty_tasks = set(CLEANUP_TASK_IDS)
        # 数据整体换入：先给所有已规划页亮过时灯，当前页紧随 replan 熄灯
        self.mark_content_changed()
        current = self.current_task()
        self._dirty_tasks.discard(current)
        view = self._batch_views.get(current)
        if view is not None:
            view.replan()
        self._refresh_nav_counts()
        self._refresh_latest_status()
        self._update_rollback_scope()

