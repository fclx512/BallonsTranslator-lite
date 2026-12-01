# AI 辅助功能 · 设计与实现

> **本文是 AI 辅助功能的唯一设计文档**：框级动作、低置信度标签、菜单工具与泛用工作台。
> 前身文档已删除并登记于 `scripts/audit_registry.json`，仍有效的内容收进本文。
> **翻译 agent 的架构基线另见** [翻译agent化_设计方案](翻译agent化_设计方案.md)。
>
> 状态（2026-12-01）：标签体系收敛为**只有一个程序标签 `ocr_low_conf`**；人工待办、
> 手写/拟声指示、误识别筛选器、两个待办队列与误识别批量删除**整体退役**；
> 工作台只保留「合并相邻文本框」「简单背景修复」两个批量任务 + 取色调板 + 翻译准备；
> 左侧常驻翻译准备侧栏已拆除，翻译准备改由 Tools 工具窗口打开。
> 代码注释里的「设计 §X」即指本文节号。

---

## 1. 总纲

1. **不做通用 chat 对话。** 对话形态必然过度承诺：散文是合法出口 → 模型总能给出一段像样的回答 → 用户按「能说」的广度推断「能做」的广度 → 撞墙时落差极大。
   **能力边界必须由形态自证**（按钮本身就自证了边界），不能靠 prompt 里写自我限定。
2. **AI 只做定点单轮判断，筛选与信息组装由代码承担。** 正则、几何这类确定性判据一律程序算；AI 的每次调用都是「固定 prompt 骨架 + 精选上下文 + 单一出口」。
3. **读写分离。** AI 的写只有一个收口（翻译侧 `submit_translations`、工作台侧 patch 工具），且**只写草稿、零写盘**；落盘一律经人工确认。
4. **人审查优先。** 除明确可完全放心交由代码处理的事务，都应由用户确认；批量行为一律弹窗告知后果。
5. **细致调整永远留给人**（措辞语气、单框间距、存疑行取舍），AI 只标注、不代劳。

**已明确不做**（不再重新提议）：外部宿主与 MCP、通用对话／自由探索入口、把置信度分数喂给模型、块标签进右侧文本区。

## 2. 体系总览

```text
   项目原文 ──只读工具──▶ 工作台会话 agent ──两个 patch 工具──▶ 草稿表 ──人审＋Apply──▶ 落盘
   （术语／剧情两个任务）                      （只写草稿，零写盘）        │
                                                                          ▼
                                                     术语表 JSON ＋ 项目内每页摘要/全局梗概
                                                                          │
                                                       翻译 agent 按页消费：术语命中 + 梗概 + 前页历史

   OCR 分数 ──▶ 低置信度程序标签（ocr_low_conf）──▶ 画布徽标
   人看到可疑块 ──▶ 右键「校对原文／重译」──▶ 单轮 AI 草稿 ──▶ 确认卡 ──▶ 写回（进全局撤销栈）
```

三方分工：**程序做筛选（零 AI 消耗）→ AI 做判断（定点单轮）→ 人做取舍（确认／驳回）**。

## 3. 低置信度标签

标签 = `utils/textblock.py::TextBlock` 的 `tags` 字段（dict），随项目 JSON 自动持久化。
当前只声明一个程序标签：

| id | 语义 | 来源 | 界面 |
|---|---|---|---|
| `ocr_low_conf` | OCR 报的分数低于阈值（条目内带 `score`） | 程序 | 画布徽标（`pcfg.show_tag_badge` 可关） |

- **唯一写入点** `utils/block_tags.py::apply_ocr_confidence_tag`：分数取该块各行的**最差**值，由 `modules/ocr/ocr_onnx.py` 在 OCR 后写入；不覆写旧项目里人工来源的同名条目。
- **人工编辑即知情**：原文被改写后清除该块全部程序标签（`utils/block_tags.py::prune_program_tags_after_source_edit`；写原文的框级动作直接调 `utils/block_tags.py::clear_program_tags`）。译文编辑不清。
- **没有人工打标入口、没有待办队列、没有 `reviewed` 表态**；重跑 OCR 即刷新分数与标签。
- 旧工程里的历史 id（人工待办、误识别、手写/拟声）**读取时忽略、原样保留不重写**——界面不显示，也不做批量迁移。`utils/block_tags.py::sorted_tag_ids` 只返回 `ocr_low_conf`。
- 低置信度只在报分数的 OCR 引擎下出现（如 `paddleocr_v6_onnx`）；PaddleOCR-VL 生成式 OCR 没有可信分数，不会产生该标签。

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

## Part II · 菜单工具

### 5. 容器与菜单入口

容器＝`ui/glossary_agent_panel.py::GlossaryAgentPanel`，桌面端以 `menu_mode=True` 放在持久的非模态工具窗口中，由 `ui/mainwindow.py::open_workbench_tool` 打开单个工具。

`ui/glossary_agent_panel.py::WORKBENCH_ORDER`（导航顺序，仅兼容保留；菜单模式隐藏导航）：

1. 合并相邻文本框
2. 简单背景修复
3. 取色调板
4. 翻译准备（术语 ＋ 剧情）

菜单归属（`ui/mainwindowbars.py::TitleBar`）：合并与简单修复在「工具 → 批量处理」，翻译准备是「翻译资料」，取色是「取色与角色」。翻译准备不再有左侧常驻侧栏，也不再在侧栏宽度上做动画。

**两类工具机制不同**：

| 工具 | 性质 | 数据侧 | 出口 |
|---|---|---|---|
| 合并 / 简单背景修复 | 只读 `plan` ＋ 整批 `apply` ＋ 版本快照 | `ui/workbench_tasks.py::build_batch_tasks` 建出的 `MergeTask`／`SimpleInpaintTask` | 勾选 → D27 告知窗 → 执行（可整批撤回） |
| 翻译准备 | 一个入口，两块**独立草稿**与显式应用 | `ui/glossary_agent_panel.py::GlossaryAgentWorker` | 同一「应用草稿…」同时提交两份草稿（不进批量撤销池） |

**队列刷新＝惰性查询**：面板持「标脏任务集」，切到某任务时才跑它的只读 `plan`；批量写回与回滚后重新标脏。过时提示只在已规划过的页上亮灯，出口是各页刷新钮（`ui/workbench_batch_view.py::BatchTaskView`）。

**空态与原因可见**：`plan` 除 `rows/summary/options_hint` 外可返回 `detail`，由批量视图显示为独立说明行；各引擎的 `skipped` 原因码经 `ui/workbench_tasks.py::_format_skipped` 聚合成「跳过：N 页 · 原因」。

**入口与跳转**：`ui/mainwindow.py::on_workbench_jump` 走含脏页惰性重渲的页链路并隐藏工具窗口。主窗口持有容器 owner；审批预览以原比例显示在画布浮层。

**空态限制**：判据 `ui/glossary_agent_panel.py::has_project`（`proj.directory` 非空）；面板根是 QStackedWidget，page 0 空态、page 1 内容页。

### 6. 术语表与剧情供给链

术语表是**项目级一致性资产**：提取器供给、人工编辑裁决、agent 翻译消费。**agent 不直接写术语表文件**。

```text
词频预填充（零 AI）／agent 会话整合候选 ──▶ 草稿表（带来源标记，只落内存）
                                                │ 人工编辑／裁决冲突行
                                                ▼
                                    「Apply draft…」唯一落盘出口
                                       ├── 术语 json（ModuleConfig.llm_glossary_path）
                                       └── 剧情：项目内存（随项目保存）
```

- **草稿保护**：`modules/context_agent/draft.py` 的 patch 规则——用户手编行（origin=user）与基底行（origin=existing）**受保护**，AI 提议冲突时返回 conflict 行；**不要把「AI 直接覆盖用户行」当优化点**。
- 两个使用时机：翻译前（通读 src 产候选）；翻译后（基于实际 src/trans 整合）。沉淀回流用频次统计产候选，人工确认才入库。
- 翻译准备：`ui/glossary_agent_panel.py` 的 `_on_prepare` = 词频 prefill（零 AI）+ AI 指令（补术语 + 补缺失摘要 + 更新梗概）。属耗时/耗费操作，执行前经确认弹窗；「不再询问」写 `workbench_confirm_costly`，恢复入口在设置面板「Workbench」。
- 剧情数据：每页摘要存 `proj._image_info[页名]["llm_visual_summary"]`，全局梗概存项目 `llm_compact_memory`（键常量在 `modules/context_agent/story.py`）；翻译时是否注入由 `ModuleConfig.llm_story_context` 控制。
- 已知缺口：全书视野。现有多轮只读工具读完全书需 ≥19 次调用，结构性做不到；修法是启动前预取全书原文注入会话（待办，见 §9）。

### 7. 线程模型（契约，改动前必读）

`ui/glossary_agent_panel.py::GlossaryAgentWorker` 是 QObject，`moveToThread` 到自有 QThread。**只能经信号／槽执行（跨线程 QueuedConnection）**——直接方法调用会在主线程同步执行，长任务冻结 UI。

- 面板 → worker 的入口全部是 `*_requested` 系列信号；**唯一例外**是 `request_stop`（只写取消标志）。
- worker → UI 是单向信号刷新；UI 永不直接读 worker 状态（busy 判据是布尔字段，GIL 下安全）。
- **批量/跨页回调按 `(pagename, block_idx)` 寻址，不得持有块对象引用**——跨页期间用户可能切页，块对象会重建。
- worker 懒创建（面板 showEvent 且已打开项目）；项目切换时先 shutdown 再按需重建。
- 翻译 agent 跑在管线线程，与本面板无关，不要耦合。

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
| 低置信度阈值 | OCR 模块参数（`ocr_onnx` 的置信度阈值） | 分数只落 `score` 字段、不喂 AI；不同模型分数分布不可横向比较。 |
| 菜单工具窗口 | 初始 680×650，可调整 | 容器与活动记录保留，关闭不销毁草稿；审批预览仍在画布中以 100% 打开。 |
| 审批截图比例 | **硬约束、不是参数** | 必须 100% 原始比例；打开与换图都回到 100%，不自动缩到适应窗口。 |
| 单块 Alt 缩放 | `ui/texteditshapecontrol.py::TextBlkShapeControl` | 手动版**不套**「碰到邻框即停」；reshape 走几何控制器，不能直接改 `xyxy`。 |

**样本与复算前提**：真机复算用 `D:\汉化\施工区\` 的 94 页样本（只读；可写副本在 `施工区副本\`，测写只在副本做）。跨版本比对先看每块的 `det_model`。

### 12. 未落地与待办

| # | 事项 | 状态 |
|---|---|---|
| 1 | 全书视野：术语/剧情任务改为启动前预取全书原文注入会话 + 页名归一化 | 待办（用户 2026-09-18 拍板）。规模可行：全书原文实测 8756 字。 |
| 2 | 置信度分档阈值与设置入口 | 未做（§3）。需按模型实机分数分布定。 |
| 3 | 单块 Alt 拖拽手感 | 只能人验。 |
| 4 | 设置页「工作台」页唯一的数值项（误聚阈值）是否即时生效 | 只能实机验。 |
| 5 | 术语/剧情侧薄弱点 | 表格全量重建（上千行可能卡顿）；流式降级只覆盖报错含 stream 的端点；`llm_glossary_path` 为空时 Apply 走文件对话框，取消会连剧情草稿一起不应用。 |
| 6 | ~~修的两段式翻译~~ | 设计冻结，见 `docs/技术实现/翻译agent化_设计方案.md` §15；不要当已落地能力引用。 |
| 7 | 误识别/人工待办退役后的旧数据 | 旧工程里的历史标签原样保留、界面不显示；如需彻底清理须另做一次性迁移（当前不做）。 |

### 13. 易错点与纪律

1. **`updateTextBlkList` 是 UI→数据方向**，会用面板旧值覆盖数据、并把 `blk.text` 折叠成单元素 ⇒ 批量写回后**禁止再调它**（§10 第 ⑤ 步）。
2. **数据一致性检查只比长度与对象身份、不比内容** ⇒ 换新块对象后若不同步重建视觉层，后续任何框级动作都会用旧视觉层整页覆盖新数据。
3. **`set_tag` 是覆盖写**、`remove_tag` 是整条删除 ⇒ 给标签加持久状态必须先保证条目存在。当前唯一程序写入点是 `utils/block_tags.py::apply_ocr_confidence_tag`。
4. **worker 只能经信号/槽调用**；唯一例外是 `request_stop`。
5. **`utils/io_utils.py::imread` 走 PIL 返回 RGB（不是 BGR）**，文件不存在返回 `None` ⇒ 批量截图须自检并兜底。
6. **`TextBlock.vertical` ≠ `src_is_vertical`**：前者是渲染方向（用户可改）、后者是检测产物（原文方向）⇒ 判「竖排」一律取后者。
7. **不要在批量路径里原地改块对象**：合并换新对象、其它批量改写副本——原对象要留给版本快照，否则撤销失效。
8. **不要给引擎塞 UI 逻辑**、**不要给合并判据加「自动剔除组」**（存疑只标注）。
9. **不要为某个任务另写审批面板**（共用三段式）；**不要绕开 `ui/batch_ops.py`** 自己写回。
10. **改动工作台批量任务时，验收判据是 `utils/block_actions.py::page_data_needs_sync` 为假**。
11. **i18n 两条硬规则**：`scripts/i18n_common.py` 的提取器跳过含 `{` 的字符串、不剥注释 ⇒ 占位符一律用 `%1`／`%2` + `.replace`，字面量后面必须紧跟 `)`。

### 14. 关联文档

- [翻译agent化_设计方案](翻译agent化_设计方案.md)：翻译 agent 架构基线（护栏/回退链/工具面/编排注入），本体系的下游消费者。
- [设置面板概述](设置面板概述.md)：管线选项与「工作台」页（`workbench_temp`）的接线现状。
- [区域再检测_设计与实现_存档](区域再检测_设计与实现_存档.md)：同期的另一条「画布内局部 AI 处理」链路（不是工作台任务）。
- [气泡自动排版_规划](气泡自动排版_规划.md)：气泡轮廓内流式排版与锚点编辑。
