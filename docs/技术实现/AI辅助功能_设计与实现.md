# AI 辅助功能 · 设计与实现

> **本文是 AI 辅助功能的唯一设计文档**：框级动作、低置信度标签、菜单工具与泛用工作台。
> 前身文档已删除并登记于 `scripts/audit_registry.json`，仍有效的内容收进本文。
> **翻译 agent 的退役记录另见** [翻译agent化_设计方案_存档](翻译agent化_设计方案_存档.md)。
>
> 状态（2027-01-01）：标签体系收敛为**只有一个程序标签 `ocr_low_conf`**；人工待办、
> 手写/拟声指示、误识别筛选器、两个待办队列与误识别批量删除、翻译准备（术语/剧情工作台）、
> `AgentTranslator` 与每页摘要/梗概注入**整体退役**；工作台只保留「合并相邻文本框」
> 「简单背景修复」两个批量任务 + 取色调板；整书翻译交外部 Agent（CLI/MCP + 工作目录文档），
> 应用内审校纠偏提供「翻译本句」「翻译本页」（§4.1）。
> 代码注释里的「设计 §X」即指本文节号。

---

## 1. 总纲

1. **不做通用 chat 对话。** 对话形态必然过度承诺：散文是合法出口 → 模型总能给出一段像样的回答 → 用户按「能说」的广度推断「能做」的广度 → 撞墙时落差极大。
   **能力边界必须由形态自证**（按钮本身就自证了边界），不能靠 prompt 里写自我限定。
2. **AI 只做定点单轮判断，筛选与信息组装由代码承担。** 正则、几何这类确定性判据一律程序算；AI 的每次调用都是「固定 prompt 骨架 + 精选上下文 + 单一出口」。
3. **读写分离。** AI 的写只有一个收口（翻译侧 `submit_translations`、工作台侧 patch 工具），且**只写草稿、零写盘**；落盘一律经人工确认。
4. **人审查优先。** 除明确可完全放心交由代码处理的事务，都应由用户确认；批量行为一律弹窗告知后果。
5. **细致调整永远留给人**（措辞语气、单框间距、存疑行取舍），AI 只标注、不代劳。

**已明确不做**（不再重新提议）：应用内通用对话／自由探索入口、把置信度分数喂给模型、块标签进右侧文本区。

## 2. 体系总览

```text
   图片/项目 ──外部 Agent（CLI / MCP）──▶ prepare/preprocess/typeset ──▶ 审校副本 ──人工审校──▶ 落盘
                                             │
                                             ▼
                          工作目录文档：brief.md / synopsis.md / glossary.md / questions.md / decisions.md

   OCR 分数 ──▶ 低置信度程序标签（ocr_low_conf）──▶ 画布徽标
   人看到可疑块 ──▶ 右键「校对原文」──▶ 单轮 AI 草稿 ──▶ 确认卡 ──▶ 写回（进全局撤销栈）
   人工审校译文 ──▶ 右键/右栏「翻译本句」「翻译本页」──▶ 1–4 个候选 ──▶ 选择应用 ──▶ 写入译文（进全局撤销栈）
```

三方分工：**程序做筛选（零 AI 消耗）→ AI 做判断（定点单轮/候选）→ 人做取舍（确认／驳回）**。

## 3. 低置信度标签

标签 = `utils/textblock.py::TextBlock` 的 `tags` 字段（dict），随项目 JSON 自动持久化。
当前只声明一个程序标签：

| id | 语义 | 来源 | 界面 |
|---|---|---|---|
| `ocr_low_conf` | 引擎分数低于阈值（条目可带 `score`）或确定性文本异常规则命中（条目带 `reasons`） | 程序 | 画布徽标（`pcfg.show_tag_badge` 可关） |

- **写入点**：引擎分数由 `utils/block_tags.py::apply_ocr_confidence_tag` 写入（`paddleocr_v6_onnx` 阈值 0.8；`paddleocr_vl_1_8_manga_ft` 取 llama-server token logprobs 的最小 token 概率，阈值 0.95）；OCR 完成后 `modules/ocr/base.py` 统一调用 `utils/ocr_quality.py::detect_ocr_text_anomalies` 与 `utils/block_tags.py::apply_ocr_text_anomaly_tag` 追加 `reasons`（行首孤立 `ー`、`ー・`、`・・・`、`…・` 混排），不改原文；不覆写旧项目里人工来源的同名条目。
- **人工编辑即知情**：原文被改写后清除该块全部程序标签（`utils/block_tags.py::prune_program_tags_after_source_edit`；写原文的框级动作直接调 `utils/block_tags.py::clear_program_tags`）。译文编辑不清。
- **没有人工打标入口、没有待办队列、没有 `reviewed` 表态**；重跑 OCR 即刷新分数与标签。
- 旧工程里的历史 id（人工待办、误识别、手写/拟声）**读取时忽略、原样保留不重写**——界面不显示，也不做批量迁移。`utils/block_tags.py::sorted_tag_ids` 只返回 `ocr_low_conf`。
- 引擎覆盖：`paddleocr_v6_onnx` 有行分数；`paddleocr_vl_1_8_manga_ft` 有 token logprob；官方 `paddleocr_vl_1_8` 与 `llm_ocr` 没有数值置信度，但仍会应用确定性文本异常规则。不同引擎分数口径不可直接比较。

## 4. 框级动作

结构比翻译 agent 更轻：**无工具、单轮、预组装上下文、固定出口**。

| 动作 | 出口 | 上下文 |
|---|---|---|
| `act_ocr_fix` 疑难 OCR（视觉 AI 看图猜内容） | 确认后写回**原文** | 块图裁剪 + 相邻块 + 页面/剧情上下文 |
| `act_retranslate` 单块重译 | 确认后写回**译文** | 相邻块 + 术语命中 + 上下文 |

- **两个动作对任何单选块都开放**，不需要先挂标签；入口只有画布右键菜单（`ui/context_menu_config.py`）。
- 注册表 `utils/block_actions.py::ACTION_REGISTRY`；执行器 `ui/block_action_runner.py`；确认卡 `ui/block_action_card.py`；写回撤销命令 `ui/textedit_commands.py::ApplyBlockTextCommand`（**进全局撤销栈**）。
- `BlockActionDef.consumes` 只声明应用后清哪条问题记录：原文校正清 `ocr_low_conf`；重译不清任何记录。
- 视觉动作依赖 `vision_support` 点亮的 LLM Profile，无可用时明确引导用户配置。

### 4.1 审校期翻译辅助：翻译本句 / 翻译本页（QML，已实现）

QML 主界面在审校纠偏阶段提供两个 LLM 功能项，取代旧画布右键 `translate`（批量翻译只保留运行管线入口）。`AgentTranslator`、术语/剧情工作台与每页摘要/全局梗概注入已退役；应用内翻译引擎对齐上游并精简交互（不再暴露单框翻译模式、历史注入、术语/剧情设置等 UI）。外部 Agent 准备的工作目录文档（`glossary.md`/`synopsis.md`/`brief.md`）是审校期上下文的来源，见 `docs/技术实现/Agent嵌字接口_设计与实现.md` §1.2。

- **入口**：画布右键菜单与右栏文本卡动作区（`qml/typing_prototype/TextListPanel.qml`）；「翻译本句」作用于当前单选块，无原文时禁用；「翻译本页」作用于当前页所有有原文的块。旧的 `translate` 菜单项不再存在，保存的旧菜单顺序在 `ui_qml/main_window_controller.py::_merge_context_menu_order` 中迁移为 `translate_sentence`/`translate_page`。
- **上下文**：已授权自动读取，无需逐次确认：当前块/整页源文与现有译文、相邻页摘要（`ui_qml/review_translate.py::summarize_neighbor_blocks`）、经 `.ballon_ai_draft.json` 的 `work_dir` 读取的 `glossary.md`（Markdown 表格 `| 原文 | 译名 | 备注 |`）/`synopsis.md`/`brief.md`，以及项目已配置的旧术语表（json/txt/tsv）。`ui_qml/review_translate_worker.py` 按批打包（默认每批 ≤8 块、≤5200 字符）并调用 `LLM_API_Translator` 的 profile/client 链路；无可用 Profile 时返回明确引导配置的错误。
- **候选契约**：每块 1–4 个候选译文，附界面语言简短理由（`reason_language_name` 由 `displayLang` 映射），不强制填满；结构化 JSON 返回后经 `ui_qml/review_translate.py::normalize_candidates` 去重、丢弃空项、限制上限；提示复用现有断行与全角角括号规范。
- **翻译本句**：右栏译文编辑区下方就地展开候选卡片（`objectName: sentenceTranslateCard`），保留当前译文对照，点选即应用并收起，支持重试与关闭；Esc 取消/关闭（`MainWindow.qml` 统一快捷键），不阻塞画布；切换选择或页面时关闭并取消未完成请求。
- **翻译本页**：画布内独立浮层列（`qml/shell/ReviewTranslateOverlay.qml`，复用 `ProtoCard` 卡片形状与层级，位于右栏遮罩层之下、不覆盖右栏，标题区可拖动并夹在画布范围内）；顶部固定页码、进度、取消、关闭；虚拟化 `ListView` 滚动，每块默认紧凑行、点击展开看完整原文/当前译文与候选，行与画布选中同步；worker 逐批发出 `batch` 事件逐行填充候选，失败行可单块重试；候选选择先暂存在浮层内，底部显式「应用」才写回；关闭窗口时若存在未应用改动先弹 `ConfirmDialog` 确认丢弃。
- **写回与撤销**：应用候选经 `MainWindowController::applySentenceCandidate` / `applyPageCandidates` 写入译文并走现有统一撤销栈（`_TextCommand`，单块/整页各为一步）；沿用 `_apply_rich_text_edit` 保留可映射的 `rich_text`，结构变化清空时在状态栏提示；不自动改字号/框；调用走根目录 Python 的 `ReviewTranslateBridge` 子进程（协议与 `InpaintBridge` 同形），校验项目/页/块快照，过期结果、切换页面/项目或取消产生的旧结果直接丢弃。

## Part II · 菜单工具

### 5. 容器与菜单入口

容器＝`ui/glossary_agent_panel.py::GlossaryAgentPanel`，桌面端以 `menu_mode=True` 放在持久的非模态工具窗口中，由 `ui/mainwindow.py::open_workbench_tool` 打开单个工具。

`ui/glossary_agent_panel.py::WORKBENCH_ORDER`（导航顺序，仅兼容保留；菜单模式隐藏导航）：

1. 合并相邻文本框
2. 简单背景修复
3. 取色调板（翻译准备/术语剧情会话已于 2027-01-01 随 AgentTranslator 退役删除）

菜单归属（`ui/mainwindowbars.py::TitleBar`）：合并与简单修复在「工具 → 批量处理」，取色是「取色与角色」。

**队列刷新＝惰性查询**：面板持「标脏任务集」，切到某任务时才跑它的只读 `plan`；批量写回与回滚后重新标脏。过时提示只在已规划过的页上亮灯，出口是各页刷新钮（`ui/workbench_batch_view.py::BatchTaskView`）。

**空态与原因可见**：`plan` 除 `rows/summary/options_hint` 外可返回 `detail`，由批量视图显示为独立说明行；各引擎的 `skipped` 原因码经 `ui/workbench_tasks.py::_format_skipped` 聚合成「跳过：N 页 · 原因」。

**入口与跳转**：`ui/mainwindow.py::on_workbench_jump` 走含脏页惰性重渲的页链路并隐藏工具窗口。主窗口持有容器 owner；审批预览以原比例显示在画布浮层。

**空态限制**：判据 `ui/glossary_agent_panel.py::has_project`（`proj.directory` 非空）；面板根是 QStackedWidget，page 0 空态、page 1 内容页。

### 6. 术语表与剧情供给（已退役）

原工作台翻译准备（术语表/剧情草稿、`GlossaryAgentWorker` 会话、每页摘要与全局梗概）已随
`AgentTranslator` 于 2027-01-01 退役删除。术语表、梗概、角色关系与任务说明改由外部 Agent 在
AI 工作目录维护人类可编辑的 `glossary.md`/`synopsis.md`/`brief.md`，应用内审校期的
「翻译本句/翻译本页」经审校副本的 `.ballon_ai_draft.json` 读取它们；详见
`docs/技术实现/Agent嵌字接口_设计与实现.md` §1.2。项目 JSON 中的 `llm_compact_memory`
字段按上游兼容原样保留读写，但不再生成或注入。

### 7. 线程与回调纪律

- 批量任务视图与调板样本都经主线程信号/槽交互；跨页回调按 `(pagename, block_idx)` 寻址，
  不得持有块对象引用——跨页期间用户可能切页，块对象会重建。
- 旧 `GlossaryAgentWorker`（术语/剧情会话）已随翻译准备退役删除；面板容器不再持有跨线程草稿。

### 8. UI 结构与 i18n

- **面板底色**：内容页与任务页（objectName `WorkbenchSurface`）涂 `@emptyContentBackgroundColor`；规则在 `config/stylesheet.css`「泛用工作台」段。
- **底部状态条**：`ui/glossary_agent_panel.py::WorkbenchStatusLabel` 显示当前任务最近状态；「活动记录」展开近期记录（纯文本插入，最多 200 块）。项目切换清空。
- **审批预览浮层**（D44，`ui/workbench_preview.py::WorkbenchPreviewPanel`）：in-window child of `MainWindow.centralStackWidget`，拖标题条移动、四边四角拉伸。尺寸随图自适应（上限 620×520），用户调过尺寸后不再自动改。**临时浮层，不设关闭钮**：点画布或 Esc 即关；换任务/重规划也关。**默认 100% 原比例**，滚轮以光标为锚点缩放、左键拖拽平移、双击适应窗口。
- **容器底色必须先开 `WA_StyledBackground`**：纯 `QWidget` 不上屏 QSS 的 background/border，`ui/glossary_agent_panel.py` 的 `_styled` 统一打开；漏了规则静默失效。
- **表格样式**：「Item views: tables」段是 Windows 10/11 原生 style 绘制分歧的修复，不要移除。
- 所有颜色走主题占位符（`ui/misc.py::build_stylesheet_from_dict` 替换），禁止硬编码。
- **i18n**：实例方法内的 `self.tr()` 正常走扫描；模块级翻译表在字面量定义处用 `QCoreApplication.translate` 显式标注上下文。

### 9. 泛用工作台：两个批量任务

**批量任务是同一形状**：只读 `plan` ＋ 整批 `apply`（+ 需要时出审批材料）。界面只做三件事——调 `plan` 填列表/算数字 → 收勾选 → 把标识传回 `apply`。**界面不写几何、不碰 `proj.pages`、不绕开 `ui/batch_ops.py`**；引擎不塞 UI 逻辑。

| 任务 | 引擎 | 界面数据侧 | 出口 |
|---|---|---|---|
| 合并相邻文本框 | `ui/batch_merge.py::BatchMerge` | `ui/workbench_tasks.py::MergeTask` | 合并建议（组级、列表级审批） |
| 简单背景修复 | `ui/batch_inpaint.py::BatchSimpleInpaint` | `ui/workbench_tasks.py::SimpleInpaintTask` | 简单块纯色覆盖 |

数据侧收在 `ui/workbench_tasks.py::BatchTask`（Qt-free），界面是共用视图 `ui/workbench_batch_view.py::BatchTaskView`（勾选列 + 参数控件 + 执行行）；审批图经 `preview_requested` 交给浮层。

- **简单背景修复**：只覆盖「简单背景」的框，**复杂块完全不动**（不加载修复模型）；判据**一律算原图**（防手动修过的复杂块在 `inpainted` 图上被误判）；只写 `inpainted/` 层、跑完重载当前页。
- **合并相邻框**：几何聚类 → 组级方向判定 → 列表级审批。
  **方向判定三级**：主判＝组内 `src_is_vertical` 多数；交叉验证＝块顺序一致性（不一致只在审批行标「顺序存疑」，**不改判定、不自动剔除**）；兜底＝组内无有效值时用块顺序，整页判不出才用全文投票。审批界面提供**「反转该组方向」**。
  写回细则：`text` **逐行展开**为默认（可选按块分段）、样式来源＝**索引最小的成员**、`tags` 只保留低置信度程序标签（分数取成员最差）、误聚组**默认不勾选 + 警示标**。
  审批截图＝成员**并集虚拟框** + 外扩（短边 50%、遇邻框即停），**必须 100% 原始比例**。

**`apply()` 的报告字段与错误码**：`started`（假＝没执行）／`version`（撤回用它的 `seq`）／`writeback`（`verified` 为假即 §10 判据没过）／各自的计数；`error` 取值 `cancelled`／`stale`（标识对不上，应重新 `plan`）／`no-groups`／`commit before snapshot failed`、`batch version not written`（落盘失败，须提示且**不要重试写数据**）。

### 10. 批量写回契约与撤销

**三条契约**（`ui/batch_ops.py::BatchOperation`）：

1. **同序**：新块的 `text`／`rich_text`／`lines` 必须同序一致；
2. **`rich_text` 必须重建**（渲染实际消费它，留旧值会导致渲染与数据不一致）；
3. **形态澄清**：`utils/textblock.py::TextBlock` 的 `get_text()` 是空串拼接，故逐行展开/按块分段的差异体现在列表结构与编辑框，不在渲染。

**五步顺序（不可交错）**：① 前置对齐（主窗口的数据一致性修复）→ ② 只改 `proj.pages` → ③ 页代数 → ④ 当前页重建视觉层 → ⑤ **此后禁止**再调 `ui/scenetext_manager.py::SceneTextManager` 的 `updateTextBlkList`。
**可验证判据**：完成后 `utils/block_actions.py::page_data_needs_sync` 必须为假。

**不标脏**：批量修复照搬管线路径——不调 `utils/proj_imgtrans.py::ProjImgTrans` 的 `mark_page_needs_rerender`，也不更新 `result/`。

**撤销**：单框小操作留内存（`QUndoStack`）；**批量操作一律落盘、整体一条撤回**（`utils/batch_versions.py::BatchVersionStore`，仓库唯一的批量备份口）：

- 执行前写入一版（项目数据 + 受影响矩形像素前图）到项目目录内，撤销＝取最新版覆盖并消耗；
- 版本数取 `ProgramConfig.batch_backup_versions`（默认 1、上限 5），跨会话随项目保留；
- 查找替换与两个批量任务共用同一套——**不要再新增第二套快照/回滚机制**；
- 像素路径必须拼精确路径（`utils/batch_versions.py` 的 `_exact_inpainted_path`），共用版本池一律用版本号校验，宁可拒绝也不撤错。

**所有批量行为须弹窗告知**（`ui/workbench_batch_view.py::BatchTaskView` 统一弹，正文由各任务的 `confirm_html` 提供）。

## Part III · 调参与待办

### 11. 长期需要实测调整的参数

这些参数都是测出来的，换样本、换检测器、换框粒度都会漂。**改判据或默认值前后各跑一次复算台**：

```bash
./ballontrans_pylibs_win/python.exe scripts/workbench_recalc.py <merge|c1|list> --project <项目目录> [--sweep]
```

| 参数 | 现值/落点 | 依据与调参方向 |
|---|---|---|
| 简单背景判据命中率 | `modules/inpaint/base.py::classify_simple` | 判据要求裁剪区内有闭合气泡轮廓盖住全部遮罩像素，命中率与框粒度绑定：逐行框 **8.3%**，**合并后升到 51.3%** ⇒ **先合并、后修简单背景**。D45 已补「块局部遮罩 + 裁剪区外补 3px」，只改判得出/判不出、不动阈值。 |
| 合并分组判据三条 | `ui/batch_merge.py::MergeConfig`（判据只有 `_pair_axis` 一处） | 投影重叠 ≥ 0.6、另一轴尺寸比 ≥ 0.6、同轴间隙 ≤ 自身交叉尺寸。样本 94 页/1565 框：默认 380 组；调参顺序先 `max_gap_ratio`，再 `size_ratio_min`（唯一有实质影响），最后 `overlap_min`。 |
| 误聚阈值 | 设置项 `workbench_merge_oversize_ratio`，默认 **0.85** | 组包围盒任一边超页面对应边 85% 即误聚（默认不勾选 + 警示）。实测仅命中 1 组，阈值不敏感。 |
| 审批截图外扩量 | `ui/workbench_tasks.py::PREVIEW_EXPAND_RATIO`＝短边 **0.5** | 组到邻框间隙中位 300+ px、p10 约 80~93 px ⇒ 取短边 50%，硬上限「碰到邻框即停」。 |
| 备份版本数 | 设置项 `batch_backup_versions`，默认 1、上限 5 | 即「可连续撤销的批量操作步数」；像素版只存前图，约 43 MB/版。 |
| 低置信度阈值 | `modules/ocr/ocr_onnx.py::OCR_CONF_TAG_THRESHOLD` 0.8；`modules/ocr/ocr_vl18_manga_ft.py::GGUF_OCR_CONF_TAG_THRESHOLD` 0.95；异常规则 `utils/ocr_quality.py` | 分数只落 `score`、原因落 `reasons`、不喂 AI；不同模型分数分布不可横向比较。 |
| 菜单工具窗口 | 初始 680×650，可调整 | 容器与活动记录保留，关闭不销毁草稿；审批预览仍在画布中以 100% 打开。 |
| 审批截图比例 | **硬约束、不是参数** | 必须 100% 原始比例；打开与换图都回到 100%，不自动缩到适应窗口。 |
| 单块 Alt 缩放 | `ui/texteditshapecontrol.py::TextBlkShapeControl` | 手动版**不套**「碰到邻框即停」；reshape 走几何控制器，不能直接改 `xyxy`。 |

**样本与复算前提**：真机复算用 `D:\汉化\施工区\` 的 94 页样本（只读；可写副本在 `施工区副本\`，测写只在副本做）。跨版本比对先看每块的 `det_model`。

### 12. 未落地与待办

| # | 事项 | 状态 |
|---|---|---|
| 1 | ~~全书视野：术语/剧情任务改为启动前预取全书原文注入会话 + 页名归一化~~ | 已随翻译准备/AgentTranslator 退役删除；整书阅读与工作目录文档由外部 Agent 承担。 |
| 2 | 置信度分档阈值与设置入口 | 阈值已按样张校准（ONNX 0.8 / GGUF min token prob 0.95）并接入确定性文本异常规则；设置入口未做。 |
| 3 | 单块 Alt 拖拽手感 | 只能人验。 |
| 4 | 设置页「工作台」页唯一的数值项（误聚阈值）是否即时生效 | 只能实机验。 |
| 5 | ~~术语/剧情侧薄弱点~~ | 翻译准备已退役删除；审校翻译改读工作目录 `glossary.md`（见 §4.1）。 |
| 6 | ~~修的两段式翻译~~ | 随 AgentTranslator 退役删除，见 `docs/技术实现/翻译agent化_设计方案_存档.md`。 |
| 7 | 误识别/人工待办退役后的旧数据 | 旧工程里的历史标签原样保留、界面不显示；如需彻底清理须另做一次性迁移（当前不做）。 |

### 13. 易错点与纪律

1. **`updateTextBlkList` 是 UI→数据方向**，会用面板旧值覆盖数据、并把 `blk.text` 折叠成单元素 ⇒ 批量写回后**禁止再调它**（§10 第 ⑤ 步）。
2. **数据一致性检查只比长度与对象身份、不比内容** ⇒ 换新块对象后若不同步重建视觉层，后续任何框级动作都会用旧视觉层整页覆盖新数据。
3. **`set_tag` 是覆盖写**、`remove_tag` 是整条删除 ⇒ 给标签加持久状态必须先保证条目存在。程序写入点是 `utils/block_tags.py::apply_ocr_confidence_tag`（引擎分数）与 `utils/block_tags.py::apply_ocr_text_anomaly_tag`（确定性文本原因）。
4. **worker 只能经信号/槽调用**；唯一例外是 `request_stop`。
5. **`utils/io_utils.py::imread` 走 PIL 返回 RGB（不是 BGR）**，文件不存在返回 `None` ⇒ 批量截图须自检并兜底。
6. **`TextBlock.vertical` ≠ `src_is_vertical`**：前者是渲染方向（用户可改）、后者是检测产物（原文方向）⇒ 判「竖排」一律取后者。
7. **不要在批量路径里原地改块对象**：合并换新对象、其它批量改写副本——原对象要留给版本快照，否则撤销失效。
8. **不要给引擎塞 UI 逻辑**、**不要给合并判据加「自动剔除组」**（存疑只标注）。
9. **不要为某个任务另写审批面板**（共用三段式）；**不要绕开 `ui/batch_ops.py`** 自己写回。
10. **改动工作台批量任务时，验收判据是 `utils/block_actions.py::page_data_needs_sync` 为假**。
11. **i18n 两条硬规则**：`scripts/i18n_common.py` 的提取器跳过含 `{` 的字符串、不剥注释 ⇒ 占位符一律用 `%1`／`%2` + `.replace`，字面量后面必须紧跟 `)`。

### 14. 关联文档

- [翻译agent化_设计方案_存档](翻译agent化_设计方案_存档.md)：翻译 agent/术语剧情工作台退役记录（2027-01-01）。
- [设置面板概述](设置面板概述.md)：管线选项与「工作台」页（`workbench_temp`）的接线现状。
- [区域再检测_设计与实现_存档](区域再检测_设计与实现_存档.md)：同期的另一条「画布内局部 AI 处理」链路（不是工作台任务）。
- [气泡自动排版_规划](气泡自动排版_规划.md)：气泡轮廓内流式排版与锚点编辑。
