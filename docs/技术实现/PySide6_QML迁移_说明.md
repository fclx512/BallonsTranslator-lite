# PySide6 + Qt Quick 迁移测试树

> 分支：`spike/pyside6-qml`（独立 git worktree `D:\ruanjian\BallonsTranslator-lite-qml`，基线 `work/progress-20261014`）。
> 当前口径（2026-12-24）：QML 是主要维护界面；legacy QtWidgets 界面冻结保留为 worker/参考实现与逐画面 parity 基准，不排期删除、不再新增外观或交互（旧界面基线另存本地分支 `backup/legacy-ui`）。
> 上游跟随：独立 clone `D:\ruanjian\BallonsTranslator`（dev，2026-12-24 为 v1.5.28）；模块/算法改动合入 legacy/shared，UI 语义在 QML 重写并过 parity / smoke / 兼容回归。
> 上游调研结论与约束见 `docs/技术实现/UI技术栈调研_项目概况.md`：**坚持原生桌面、禁用 Web/WebView 前端**。
> 本分支沿用 legacy `ui/`、`modules/`、`utils/`（含上游 v1.5.28 同步小项），`config/` 未改动；`translate/` 与 `scripts/i18n_*` 扩展以校验/收录 QML 文案。

## 1. 当前落地范围

### 1.1 设置窗口（10 页全部落地）

| 路径 | 职责 |
|------|------|
| `qml/SettingsWindow.qml` | 独立设置窗口：`NavItemModel` 导航 + 10 个页面；`SettingsWindow.visible` 关闭时同步主窗口 config 按钮状态 |
| `qml/pages/` | Interface / Project / Typesetting / App / Workbench / Models / Pipeline / LLM Profile / Shortcuts / Quick Menus |
| `qml/components/` | `AppButton` / `AppCheckBox` / `AppComboBox` / `AppNumberField` / `AppTextField` / `AppTextArea` / `HelpBadge` / `SectionCard` / `SettingRow` / `IconButton` / `ConfirmDialog` / `TextPromptDialog` / `FontExcludeDialog` / `NetworkSettingsDialog` / `LlmFieldRow` / `PipelineStagePane` 等 |
| `qml/Ballons/Theme/Theme.qml` | QML 唯一 design-token 单例，转发 `ThemeBridge` 全部颜色/间距/圆角/字号/控件高度及 4 个模块强调色（`accentDetect` 等） |
| `ui_qml/settings_*.py` | 各页 Controller（Project/Typesetting/App/Workbench/Models/Pipeline/LLM/Shortcuts/QuickMenus）包装真实 `pcfg`；`SettingsController` 保留界面/画布字段；`PipelineController` 的 flush/pushbtn 走纯 Python 快路径或 `ModuleActionBridge` 子进程，不依赖主程序 live 实例 |
| `ui_qml/module_action_bridge.py`、`ui_qml/qml_module_worker.py` | PySide6 `QProcess` 桥 + bundled Python worker：在独立子进程里实例化 legacy 模块并执行 `flush`/`updateParam`，QML 进程不导入 qtpy/PyQt6 |
| `ui_qml/nav_model.py::NavItemModel` | 设置导航的 `QAbstractListModel`（文案复用 `ConfigPanel` 翻译上下文） |
| `ui_qml/theme_bridge.py::ThemeBridge` | 读取 `config/themes.json`（`eva-light` / `eva-dark` 两套）与 `utils/design_tokens.py`，输出 `QColor`/尺寸属性 |

页面语义沿用 `ui/configpanel.py`：
- Project：启动/输出格式/质量/自动格式/中间格式/备份版本数/临时项目清理。
- Typesetting：默认字体格式、字体排除对话框、最大字号、文本格式开关、格式预设、快捷符号、竖排标点与纵中横等。
- App：更新检查（后台线程）、Photoshop 路径、工作台耗时确认、配置导入导出（可排除 API 密钥）、备注演示动画命令。
- Workbench：合并超大块阈值。
- Models：按需加载/运行后清缓存、释放内存、网络与镜像设置、模型文件列表/缺失/依赖/下载/删除/打开目录。
- Pipeline：四阶段模块选择与参数表单（bool/selector/path/line/editor/int_slider/check_group/pushbtn）、模型说明复用 `ui/model_intros.py`；模块下拉按 legacy `_build_dep_notes` 分组（skip → 分隔线 → normal/deps）并带逐项依赖 tooltip；Koharu 参数含独立 `extra mask dilation`（标签 `Mask dilation`，int_slider 0–100，默认 0，仅膨胀清理后的最终蒙版，旧 `mask dilate size` 保留且不联动）。
- LLM Profile：内置/自定义 profile 卡片、增删改名默认、模型列表、测试连接/拉取模型、连接与生成参数、提示词。
- Shortcuts：分组动作列表、快捷键录制/删除/清空/恢复默认、冲突提示。
- Quick Menus：菜单标签页、名称/触发键、样式/扇区/方向、槽位选择/点击加入与拖拽放置、预览卡片在槽位/面板间拖动重排与迁移（满槽/重复按 legacy guard 拒绝）、卡片拖回 palette 或右键移除、实时预览。

### 1.2 运行管线对话框（独立窗口）

| 路径 | 职责 |
|------|------|
| `qml/pipeline/RunPipelineDialog.qml` | 复刻 `PipelineRunDialog` 主形态：任务模式（识别原文/翻译文字/修复图像/生成结果图）、页面范围（当前页/全部/指定范围 + 进度轨）、阶段行与模块选择（按依赖分组分隔线 + 逐项 tooltip）、语言行、更多选项折叠、术语表浏览、底部摘要与开始/关闭按钮；开始前预检弹窗（缺模型文件/依赖警告 + 已有结果时清空确认） |
| `qml/pipeline/components/` | `PipelineComboBox`、`SegmentButton`、`FoldButton`、`GlyphIcon`、`NumberField`、`PageRangeBar`、`StageRow` |
| `ui_qml/run_pipeline_controller.py::RunPipelineController` | 读写 `pcfg.module` 对应字段，提交运行选项并启动 `PipelineBridge`；维护运行状态、进度/日志/取消/完成信号与开始前预检（缺模型/包警告、清空已有结果确认）；保留 legacy `startRequested`/`cancelRequested` 边界 |
| `ui_qml/pipeline_bridge.py::PipelineBridge` | PySide6 `QProcess` 桥：隔离配置/项目副本/环境变量，解析 worker JSONL 事件，取消协作停止 + 超时终止 |
| `ui_qml/qml_pipeline_worker.py` | 独立子进程 worker（bundled Python/PyQt6）：基于 legacy `PipelineRunner` + `BatchWriteback` + `render_page_image` 执行真实管线，stdout 发出 started/phase/page/log/done 事件 |
| `qml/shell/RunProgressOverlay.qml`、`qml/MainWindow.qml` | 管线运行期间的全窗口进度覆盖层（阶段/进度文本/百分比/取消按钮/停止中状态），屏蔽底栏与画布交互，结束/失败/取消后恢复 |
| `ui_qml/window_chrome.py` | Windows DWM 窗口阴影/边框辅助（`enable_window_shadow`），无原生窗口或非 Windows 时安全返回 |
| `ui_qml/run_pipeline_demo.py` | 独立 demo/smoke/screenshot（13 组，含 dry-run / QProcess 协议 / 预检状态机与界面 / 真实 worker `--real-smoke`） |

### 1.3 主窗口外壳 + 画布 POC

| 路径 | 职责 |
|------|------|
| `qml/MainWindow.qml` | 无边框主窗口：自定义标题栏（拖拽 `startSystemMove()`、8 向缩放、最小化/最大化/关闭、键盘可聚焦菜单、Edit/View/Tools/Help 菜单）、左栏、页列表/搜索面板、画布、右栏、底栏 |
| `qml/shell/` | `TitleBar`、`LeftBar`、`BottomBar`、`PageListPanel`、`SearchPanel`、`RightPanel`、`TypingPanel`、`TypingSectionOverlay`、`RepairPanel`、`TextPanelSkeleton`、`DrawingPanelSkeleton` 及 shell 专属组件/白色图标母版；`qml/shell/components/EditorContextMenu.qml` 复刻上游文本编辑右键菜单（`TextEditingContextMenu` 文案、快捷插入来自 `pcfg.quick_insert_characters`）；`RightPanel` 在绘制模式装 `RepairPanel`（统一修复：手/画笔/矩形/魔棒选区 + 模型与上下文参数 + 显式开始/清除 + 确认/等待状态，底部卡片为钢笔/形状与 Photoshop），其余模式装 `TypingPanel`（两张独立圆角卡片）与画布格内可 xy 拖动的分区浮窗列 |
| `qml/canvas/CanvasView.qml`、`qml/canvas/BlockOverlay.qml` | 图像显示/原图对照/透明度、缩放/平移/适配；文字块边框/手柄/序号徽标、单选/Ctrl 多选/框选、拖动/8 向缩放；双击文字块打开画布内联文本编辑层：透明原位覆盖、按块真实字体/颜色/旋转/对齐与点击位置落光标（不弹卡片、不改几何）、实时写回译文并同步右栏、内联撤销重做同步、编辑右键复用上游式文本编辑菜单（Undo/Redo/Cut/Copy/Paste/Delete/Quick Insert）、Esc/点外退出；编辑层用块逻辑像素 + zoom 缩放承载富文本 HTML 显示（`richDisplay` 注入块色、支持粗斜下划线/颜色等可往返 span，ruby 等标注回退纯文本显示但数据仍保留）；竖排块改为原地编辑：BlockOverlay 保留渲染纹理作为实时竖排显示，`blockEditCells` 提供 UTF-16 光标/选区单元映射，内联层绘制水平 2px 光标、选区高亮、点击/拖选/双击词选与多列上下左右方向键（保持同一列内 y 偏好），IME preedit 通过控制器瞬态 `_edit_preview_text` 预览参与真实竖排重排并按其对齐候选窗口，提交后清预览；缩放拖动只移动预览框并在停顿后重排纹理（防抖预览期不拉伸旧纹理、不改写可保存 JSON、不记历史），松手单次提交或取消恢复原几何；蒙版叠加预览与画笔/矩形/橡皮实时绘制；绘制提交后按统一修复策略派发：默认完全手动，仅低成本模型 `lama_large_512px`/`patchmatch` 可记住按模型开启自动修复，昂贵模型恒手动；昂贵模型或大选区（≥25% 页面）先弹确认；修复中显示阶段/耗时/取消横幅并锁定切页/工具/模型/模式/管线入口（切页提示先取消修复），取消或失败保留蒙版可重试；整书对齐模式独占画布左键：主题虚线基准线（10px 屏幕抓取容差）拖动/点空白落线、点块取对齐边、幽灵落点预览与页面切换刷新；选中气泡约束块时进入气泡形状直编：屏幕恒定尺寸的轮廓锚点/入出切线手柄与轮廓上方旋转把手（含角度标签），拖动锚点/切线实时预览形状与流式排版、双击曲线插入锚点、双击锚点切换平滑/角点、Shift 多选与约束移动、Alt 拉出切线、Delete 删除选中锚点（至少保留 3 个）、方向键微调、Esc 取消手势/清除选择、右键菜单（增删锚点/平滑/角点），旋转把手按块中心/指针角度旋转块与约束；释放提交一次统一 undo；paint/redetect/对齐/内联/Grid/蒙版/管线运行时隐藏并取消手势；右键打开画布上下文菜单（`contextMenuOrder` 合并顺序、对齐/分布子菜单、behavior 勾选、块级管线与基本编辑）；BlockOverlay 译文纹理按每块 `textPadding` 扩展图片并按 pad 负偏移绘制；grid 编辑叠加层绘制 `grid_mesh_polylines` 网格线并随拖拽/缩放刷新 |
| `ui_qml/main_window_controller.py::MainWindowController` | 工程 JSON 加载/原子写回（保留未知字段）、完整 `FontFormat`/效果栈/变换/气泡数据、`PageListModel`/`TextBlockModel`、页面/缩略图/译文/蒙版 Provider、跨页搜索、右栏文本/格式/效果/排版编辑、蒙版写盘与统一 undo/按页分组的历史与保存点标记、TXT 导入导出、模块注册表选项（按依赖分组带分隔线与逐项 tooltip）；Display Language 写 `pcfg.display_lang` 并按 `persist` 保存且提示重启生效；文本编辑模式切页/启动时预选首块使右栏编辑框立即可用；字体下拉复用 `utils.shared` 真实字体表（PySide6 枚举归并），按 `pcfg.excluded_fonts`/`pcfg.simplified_font_map` 过滤，设置页应用排除/精简后刷新，当前字体始终保留回显；无 QtWidgets 依赖；气泡锚点/切线/旋转交互状态（选择、拖动预览、插入/删除/平滑转换、方向键微调、Esc 取消、旋转角度预览）经统一 `_TextCommand` + geometry 提交并纳入 undo，快照覆盖 `bubble_shape`/`bubble_layout`/`bubble_group`/`angle` 与 `xyxy`；整书对齐轴/对齐边/应用范围经 `pcfg.point_align_*` 读写持久化，对齐与水平/垂直等距分布纳入统一 undo；画布右键菜单按 `pcfg.context_menu_order` 合并默认顺序并校验/去重；选中变换 `selectedTransformIndex` 与网格预览 `selectedGridMeshLines`/`gridMeshLinesForPoints` 供 AppearancePanel/CanvasView 使用；选中块级管线任务（translate/ocr/ocr_translate/ocr_translate_inpaint/inpaint）经 `PipelineBridge` `task_mode="block"` 派发，校验项目/页面/选区/底图/蒙版快照与请求 ID 后写回，文本与修复图层合并为一步 undo；译文纹理按 `block_effect_padding` 预留效果 halo padding，溢出估算改用 `measure_block_render_metrics` 布局度量 |
| `ui_qml/bubble_edit_geometry.py` | 气泡锚点/切线/旋转纯 Python 几何：三次曲线精确边界、de Casteljau 拆段、最近曲线参数搜索、节点移动/平滑-角点转换/删除、旋转补偿帧归一化与顶部旋转基点；不依赖 Qt，供控制器与单元测试复用 |
| `ui_qml/project_styles_qml.py`、`ui_qml/project_styles_mixin.py` | 项目级 `base_styles` 数据与变体/未分组发现、批量 flatten/变体/签名应用、提升为基样式、项目↔全局样式库复制、清理未使用样式与统一 undo 快照恢复 |
| `ui_qml/block_text_renderer.py::paint_block_text_image`、`ui_qml/typography_rules.py` | PySide6 自绘译文纹理：`FontFormat` 完整效果（填充/渐变/多描边/阴影/发光/空心/透明度/内置滤镜链 noise/grain/gaussian_blur/bloom/glitch/ink_brush 与 schema v1→v2 迁移/Texture/Image 降级/混合模式）、文本变换（projective/bend/sine/grid/glyph slant）、块气泡轮廓/填充/尾巴与 bubble_shape 横竖流形排版、rich_text HTML/ruby/着重号/装饰线/sub-sup/white-space、连字/旧体数字、竖排对齐/标点、紧凑标点间距、竖排半角括号与横排 `「」→｢｣` 替换、自适应缩放；`ui_qml/block_text_renderer.py::measure_block_layout` 与 `ui_qml/block_text_renderer.py::flow_profile_for_block` 提供不绘制纹理的同一流式布局测量与轮廓带缓存，供交互式自动排版使用；`ui_qml/block_text_renderer.py::block_text_cells` 复用同一拟合布局返回竖排编辑 cell（UTF-16 偏移 + 块内逻辑像素矩形），渲染前支持 `_edit_preview_text` 瞬态预览文本（IME 组合期不改模型/撤销）；`typography_rules` 统一读取 `pcfg` 排版全局开关；块效果 halo padding 由 `ui_qml/block_text_renderer.py::block_effect_padding` 计算，纹理 QImage 按 pad 扩展，溢出用 `ui_qml/block_text_renderer.py::measure_block_render_metrics` 布局度量，缺资源跳过该层并回退普通字形色；grid 网格连线与手柄经 `ui_qml/block_format_transform.py::compile_grid_overlay`/`grid_overlay_mesh`/`grid_overlay_display_points` 组合变换栈；自定义 `custom_modules/filter_*.py` 滤镜发现与参数 schema 迁移见 `ui_qml/block_format_effects.py` |
| `ui_qml/block_auto_layout.py` | QML 交互式自动排版拟合：`AutoLayoutFit` 在 `min(9px, 源字号上限)` 到源字号上限之间用真实渲染布局测量搜索最大字号，`limit_dialogue_sizes` 复刻 legacy 中位平衡、独立气泡 `room_around`/`grow_dialogue` 回弹与共享 `bubble_group` 分组规则；不导入 legacy qtpy 模块 |
| `qml/dialogs/`、`ui_qml/workbench_ops.py`、`ui_qml/workbench_extra.py`、`ui_qml/point_align_ops.py` | Tools/Help 真实弹窗：About、整理换行、整书对齐、路径重排、无文本图配对、合并文本块、简单背景修复、翻译材料、取色调板/说话人、字体样式管理（全局样式库 + 项目基样式/变体/未分组三区）；工作台弹窗带 `ActivityLogBar` 活动记录与 `RefreshIconButton` 刷新入口；整本对齐非模态打开即进入画布对齐模式，随轴/对齐边/目标/应用范围刷新基准线与幽灵预览，点块取边、换页重置、确定应用、取消/Esc/关窗退出并清理；轴/对齐边/应用范围持久化到 `pcfg.point_align_*`；样式表单字体家族为真实枚举下拉；纯算法/纯数据移植在 `ui_qml` 模块，不把 legacy Qt 模块拉进 QML 进程 |
| `ui_qml/block_task_regression.py` | 选中块级管线回归：fixture 项目经控制器 `_start_block_task`/worker 执行 mode 2/3、统一 undo/redo、并发编辑过期拒绝与 `PipelineBridge` payload 往返 |
| `ui_qml/global_styles_qml.py` | 全局样式库模板读写（`config/global_styles.json` 原子写盘），绝不自动应用到块；项目级样式由 `project_styles_qml` / `FontStyleManagerDialog` 显式复制与批量应用 |
| `qml/typing_prototype/TextListPanel.qml` | 正式右栏文本列表：原文/译文配对编辑、右键编辑器打开上游式文本编辑菜单、撤销/重做走项目历史；与 `qml/shell/TypingPanel.qml` 组合为当前主界面右栏 |
| `qml/shell/panels/` | 右栏 rail 面板：Symbol / Convert / Ruby / Emphasis / Appearance（Effects+Transforms）/ Bubble / History，经 `selectedRichText` / 逐块 rich_text API 写回并纳入统一 undo；软键盘开关自动联动 SymbolPanel |
| 搜索/视图开关 | `page_search`/`global_search` 打开并聚焦 SearchPanel（当前页/全书范围）；点击命中项切页并选中块，右栏切到文本面板后聚焦原文或译文编辑框并选中命中区间（按文本长度 clamp）；查找/替换格式条件改为锚定按钮的非模态浮层；批量替换写入 `ui_qml/batch_versions.py` 快照并在结果区与「全部替换」之间显示回滚条（已替换块/页计数 + 确认回滚），替换语义对齐 legacy Patch Fields / Apply Base Style；`overflowMode` 画布外遮罩与边界线；`clipTextOverflow` 按块尺寸裁剪或扩展纹理并在溢出块显示提示边框；Soft Keyboard 联动 SymbolPanel 自动开合 |
| 动态快捷键 / 快捷菜单 | `qml/MainWindow.qml` 的快捷键经 `MainWindowController.shortcutMap` 绑定 `pcfg.shortcuts`（支持多序列、清空禁用、恢复默认），`SettingsShortcuts.shortcutsEdited` 即时刷新；`qml/shell/PieMenuOverlay.qml` 消费 `pcfg.pie_menus`，支持 ring/list 布局、弹出淡入与从菜单中心轻微缩放、悬停卡片展开/收起、spring-loaded 长按提交、短按 PIN、悬停/点击执行、Esc/外部/再按触发键取消（动画受主题动画开关控制，`pcfg.animation_fps < 0` 跳过）；块级动作（合并、上/下/顶/底移动、复制粘贴、蒙版删除、角度复位、收缩、自动排版、对齐）已接入并纳入统一 undo；块级管线任务（翻译/OCR/OCR+翻译/OCR+翻译+修复/修复）经 `PipelineBridge` `task_mode="block"` 派发并纳入统一 undo，`normalize_breaks`/`reorder` 已接入；`align` 子菜单容器与 `behavior` 在饼菜单按 legacy 保持禁用（画布右键菜单另支持对齐/分布与 behavior 勾选），`act_ocr_fix`/`act_retranslate`（fork 不实现 AI 辅助）始终禁用 |
| `ui_qml/region_redetect_bridge.py`、`qml_region_redetect_worker.py`、`region_redetect_logic.py` | 区域再检测：CanvasView 拉框 → QProcess worker（bundled Python + legacy `RegionRedetect.plan` + OCR/检测器）→ 块替换/插入、mask 落盘、一步撤销与失败状态；纯几何/阅读顺序逻辑与 legacy 对齐 |
| `ui_qml/inpaint_bridge.py`、`ui_qml/qml_inpaint_worker.py` | 交互式修复：QML 修复面板（手/画笔/矩形/魔棒统一选区 + 模型选择）显式开始，或低成本模型按模型记忆自动派发 → QProcess worker（bundled Python + legacy `INPAINTERS`，Qwen 走 `inpaint_crop`，其余矩形走带上下文裁剪、画笔走 `enlarge_window`），worker 上报 `preparing`/`loading_model`/`inferring`/`writing_result` 阶段并支持取消；worker 推理可读选区外上下文但只回传用户选区裁剪结果，控制器按选区掩膜写回基图并写 `inpainted/<stem>.png`；自动路径蒙版与图像修复合并为一条可撤销命令，手动开始保留蒙版选区单独可撤销；昂贵模型恒需确认，低成本模型大选区也先确认；运行中锁定切页/工具/模型/模式/管线入口，取消或失败保留蒙版并报告；完成时校验项目/页面/图像/选区与请求 ID，过期结果丢弃；配置 `pcfg.drawpanel.repair_model`/`auto_inpaint_models` 记住云端修复模型与低成本自动偏好 |
| `ui_qml/tcy_html.py` | 纯 Python 富文本纵中横改写：保留已有标签/属性/ruby，移除旧 TCY span 并按允许字符重写 `text-combine-upright` span；横排自动清除旧 TCY；无线条命中时不写回 rich_text |
| `ui_qml/rich_text_edit.py` | 纯 Python 富文本编辑保真（不引入 qtpy）：`plain_text_from_html` 按 Qt/语义 HTML 提取可见文本并忽略 block 间排版换行；`update_rich_text_for_edit` 用公共前后缀把一次纯文本替换映射回原 HTML 树，只改动受影响文本节点并保留其余 span/ruby/emphasis/TCY/逐段效果声明，结构不确定或校验不符时返回空由调用方按旧行为清空；`inline_rich_display_html` 为 QML 富文本内联编辑剥离文档包装并注入块文字色，ruby 等标注回退纯文本显示 |
| Photoshop / 修复图层 | `edit_in_photoshop` 写 `inpainted/<stem>.png` 并启动 Photoshop；`refresh_from_photoshop` 校尺寸写回 inpainted 层并纳入 undo；项目加载识别 `inpainted/` 结果层并用于画布显示；RepairPanel `drawingHistoryRailButton` 打开统一历史面板 |
| `ui_qml/main_window_demo.py::create_main_window_context` | 独立 demo/smoke/screenshot；接入设置窗口、运行管线窗口、Tools/Help 弹窗、保存/导出/导入/Open Image、管线开始前落盘与完成后重载、设置宿主信号；左栏面板宽度 350ms 动画、历史页分组/保存点、软键盘点外收起与点击编辑器重开 |

主窗口集成行为：左栏设置按钮打开/隐藏设置窗口，运行按钮刷新工程页后打开运行管线窗口；运行窗口开始前主窗口落盘当前工程，`finished/failed/cancelled` 回写主窗口状态并重载项目/页进度；左栏菜单执行另存为、导出/导入 TXT、Open Image；底栏模块选择器按 skip/依赖分组并显示逐项 tooltip；Display Language 菜单选择后写 `pcfg.display_lang` 并在持久化路径保存、状态栏提示重启生效；右栏文本/格式/效果/变换/气泡编辑、绘制面板与画布蒙版绘制均写入项目并可撤销；搜索面板跨页定位块并聚焦编辑框选中命中区间；整书对齐在对话框打开期间接管画布基准线与幽灵预览；设置宿主边界接入纵中横 Apply、重启、模型卸载；Tools/Help 菜单接真实 QML 弹窗。两窗口与主窗口共享同一 `ThemeBridge` 与 `pcfg`。

## 2. 迁移约束与已踩到的坑

- **单进程不混用 PyQt6/PySide6**：`ui_qml/` 只导入 PySide6（`QtCore/QtGui/QtQml/QtQuick/QtQuickControls2`），入口用 `QGuiApplication`，不导入 QtWidgets/qtpy；legacy 仍保持 PyQt6。
- **必须设 Basic 风格**：Windows 默认原生 Qt Quick Controls 风格拒绝自定义 `background`/`indicator`/`contentItem`；入口在首次加载前 `QQuickStyle.setStyle("Basic")`。
- **QML 单例导入要显式**：`Settings`、`NavModel`、`Settings*` 等是 `Ballons.Backend` 单例，每个用到它们的 QML 文件都要 `import Ballons.Backend 1.0`；管线为 `Ballons.Pipeline 1.0`，主窗口为 `Ballons.Shell 1.0`。
- **QML 属性名不要以 `on` 开头**：`Theme.onAccent` 绑定到无效值导致着色变黑；改 `inverseText`。
- **MultiEffect 需要纯白图标母版**：实测 Qt 6.11 `MultiEffect.colorizationColor` 与源图 RGB 相乘，旧 `icons/*.svg` 会被乘暗；QML 路径统一用各自 assets 目录的纯白 SVG + `MultiEffect(colorization: 1.0, colorizationColor: Theme.*)`，不再原地改写图标。
- **ShellMenu 必须显式计算宽度**：`Menu` 的 `contentItem` 是 ListView，静态 `ShellMenuItem` 的 `implicitWidth` 又依赖 `contentItem.implicitWidth`，结果菜单 `implicitWidth` 只剩左右 padding（8px），所有菜单项宽度为 0、视觉上菜单为空；`qml/shell/components/ShellMenu.qml` 现在从 `count/itemAt(i).implicitWidth` 计算 `implicitWidth`，子菜单与最近项目列表随 `count` 变化更新。
- **离屏软件渲染不画 MultiEffect**：`offscreen + software` 下勾选/箭头缺失；`smoke` 默认离屏只验布局/主题色/绑定，视觉验收用 `QT_QPA_PLATFORM=windows`。
- **自动化会话动画不自行推进**：裸 `QEventLoop` 下 QML `Behavior` 动画帧不会 tick；smoke 在截图/主题断言期间临时关闭动画并恢复（见 `ui_qml/smoke.py`、`main_window_demo.py`）。
- **hover 渐变不要从 `"transparent"` 起步**：QML 的 `transparent` 实际是透明黑；`ColorAnimation` 从透明黑插值到浅色 `bgHover` / `accentSelected` 会先经过深灰再变亮，表现为移入瞬间猛变深。静止态用 `Theme.withAlpha(目标色, 0)`（保留目标色 RGB、alpha=0），且不要叠加瞬时的 `opacity` 变化。
- **列表用 `QAbstractListModel`**：导航、页列表、文字块列表、选项模型等均用角色/增量更新，不把整 Python list 作为 model 属性。
- **单向数据流**：QML 只读 Property + 调用 `@Slot`；修改 `pcfg` 后 `save_config()`（`persist=False` 用于测试）；不使用 `setContextProperty` 散布对象，统一 `qmlRegisterSingletonInstance` 并在 context 持强引用。
- **qmllint 类型元数据**：`ui_qml/gen_qmltypes.py`、`pipeline_qmltypes.py`、`shell_qmltypes.py` 分别生成仅 lint 用的 `ui_qml/qmllint/Ballons/{Backend,Pipeline,Shell}/`；qmldir 需 `depends QtQuick`、Component 带 `prototype: "QObject"`。
- **delegate 访问外层 id**：加 `pragma ComponentBehavior: Bound` + `required property`，避免 qmllint unqualified 警告。
- **翻译复用与 QML 文案**：legacy 文案与 `ui_qml`/`qml` 的显式 `QCoreApplication.translate`/`qsTranslate` 字面量都由 `scripts/i18n_common.py::gather_tr_calls` 提取校验；新增 QML 文案需同步补入 `translate/zh_CN.ts` 并重编 `.qm`（`scripts/qm_compile.py`）。不要用 `"transparent"` 或运行时拼接字符串绕过检查。
- **工程 JSON 兼容契约**：双方互不交叉的嵌字字段可缺失；共通嵌字字段（块基础字段、`FontFormat`、效果栈、变换栈、气泡/气泡路径、样式/调色板及工程结构）必须按同一 legacy 数据语义往返；fork 独有字段与未知/上游独有字段在 QML 打开—编辑—保存链路中原样保留（未知 `fontformat`/块/工程键及 `synthetic_bold` 等未实现效果均不丢弃）。回归见 `ui_qml/compat_regression.py::main`：QML 控制器打开含上述字段的 fixture、修改字号保存后，由 bundled Python 的 `ProjImgTrans`/`TextBlock` 反向读取核对。
- **环境**：venv 放在测试树外，避免 `check_audit` 扫 `site-packages` 误报。
- **本机依赖链接**：测试树通过目录 junction 把 `ballontrans_pylibs_win` 指向主仓库同名目录，`data/models` 与 `data/libs` 中的模型/原生库以 junction/硬链接补齐；外部 venv 的 `_ballontrans_bundle.pth` 追加主仓库 `ballontrans_pylibs_win/Lib/site-packages`，让依赖检测、设备选项与真实运行时一致。链接均被 `.gitignore` 忽略，不入库；重建 worktree 后需重新建立。

## 3. 启动与验证命令

```bash
cd D:/ruanjian/BallonsTranslator-lite-qml
QML_PY=../BallonsTranslator-lite-qml-env/Scripts/python.exe

# Windows 双击启动（推荐）
#   launch_qml.bat          -> 主窗口（左栏按钮再打开设置 / 运行管线）
#   launch_qml_settings.bat -> 独立设置窗口
# 等价命令行：
$QML_PY -m ui_qml --window main --lang zh_CN
$QML_PY -m ui_qml --window settings --lang zh_CN
$QML_PY -m ui_qml --window run-pipeline --lang zh_CN

# 静态检查 / 交互回归
$QML_PY -m ui_qml.lint_qml
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.smoke --out-dir tmp/settings_agent
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.settings_qtest
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.main_window_demo --lang zh_CN --smoke
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.block_task_regression
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.run_pipeline_demo --lang zh_CN --smoke
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.integration_smoke --out-dir tmp/review_integration
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.compat_regression

# 逐画面复刻对照台（同一 fixture 上分别抓 legacy/QML 画面、清单与差异报告）
# 默认 29 个场景：主窗 8 态（main.text_edit / main.no_selection / main.multi_select
#   / main.paint / main.paint.{inpaint,rect,ai} / main.search）
#   + 设置窗 10 页（settings.interface/project/typesetting/models/pipeline/llm_profile/app/workbench/shortcuts/quick_menus）
#   + run_pipeline.main + 10 个弹窗（dialogs.about/normalize_breaks/whole_book_align/path_reorder/pair_no_text/workbench_merge/workbench_simple_inpaint/color_palette/translation_prep/font_style_manager）
#   --scenes menus.all 可额外覆盖菜单
QT_QPA_PLATFORM=windows ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py
QT_QPA_PLATFORM=windows ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py --scenes main.search,settings.interface,run_pipeline.main,dialogs.about
QT_QPA_PLATFORM=windows ./ballontrans_pylibs_win/python.exe scripts/ui_parity.py --scenes settings.project,settings.models,dialogs.workbench_merge --out tmp/ui_parity_g
./ballontrans_pylibs_win/python.exe scripts/ui_parity.py --list
```

对照台口径（隔离 / 归一化 / 跳过）：
- **配置隔离**：两侧都先装 `scripts/test_config_sandbox.py::install_config_sandbox`（QML 侧在导入 `utils.config` / `main_window_demo` 前），配合 `persist=False`，不读写真实 `config/`、`D:\汉化` 或用户数据；模型文件列表两侧统一注入 `ui_qml/parity_fixture.py::fake_model_packages`，避免本机权重/依赖差异导致 Models 页漂移。
- **设置页**：legacy 按 `ui/configpanel.py::ConfigPanel` 导航 section key 切页（`ConfigNavRail.section_items`），QML 按 `qml/SettingsWindow.qml` 的 `currentPage` key 切页，均重置滚动到页面顶部；视口沿用 `1000x700`。
- **弹窗**：QML 走 `MainWindowController.triggerAction` 打开各 Tools/Help 弹窗；legacy 直接实例化对应对话框/工作台工具容器或打开字体样式管理器。已知跳过项：legacy `dialogs.path_reorder`（无独立弹窗，只是画布重排模式 + 完成时 QMessageBox）、legacy `dialogs.pair_no_text`（菜单启动外部 `tools/无字图配对工具.py` 子进程）；QML 侧仍抓图并在报告列出跳过原因与已抓一侧摘要。单场景抓图异常会写 `<scene>.skip.json` 并继续，不会让整批失败。
- **报告归一化**：标签比较会去 HTML 标签/解码实体、按 `<br>`/块标签拆行，并把 `Label: value` 拆成标签与值（例如 About 的 legacy 单条富文本 QLabel 与 QML 拆分标签按同一信息比较）；`<scene>_diff.json` 保留结构化明细。

当前验证基线（2026-12-24）：
- `qmllint`：78 个 QML 文件，0 error / 0 warning。
- 设置 smoke / `settings_qtest`：全部设置页交互、Models 本地 HTTP 下载/解压/删除、依赖安装/失败徽章刷新、Quick Menus 拖拽放置/卡片重排/拖回删除、模块下拉分组分隔线与依赖 tooltip、Pipeline flush/pushbtn worker、LLM 本地连接/拉取、App/Typesetting 等 UI 交互全绿；中文文案由 `zh_CN.qm` 覆盖。
- 运行管线 smoke：13 组通过（dry-run、QProcess 协议、状态机、预检清空/缺模型确认、失败/取消/隔离；`--real-smoke` 已用 bundled worker 跑通隔离 demo 项目副本）。
- 主窗口 smoke：182 项通过（含气泡锚点/切线/旋转把手直编与 undo、统一修复面板选区/模型切换与上下文参数显隐、默认手动与低成本自动按模型记忆、昂贵模型与大选区确认、阶段/耗时/取消反馈、运行中锁页与工具/模型/模式、取消/失败保留蒙版、字体下拉真实枚举/排除联动/当前字体回显、动态快捷键改键/清空/恢复与事件触发、饼菜单 ring/list 弹出/点击/长按/PIN/冲突/取消与弹出动画门控/最终态、排版配置文本缓存失效、搜索回滚条与格式浮层、各设置页与工作台弹窗结构、完整格式效果变换气泡、滤镜与混合（含 Ink Brush 参数编辑与工程保存/重载往返）、grid 控制点/网格连线/选中变换切换、整书对齐设置持久化、画布右键菜单顺序/behavior 切换/弹出、排版/竖排标点、多选/TCY、绘制/区域再检测/交互式修复 worker、Photoshop、统一 undo、Display Language 持久化与重启提示、底栏模块项分组 tooltip 等），并覆盖真实键鼠输入与内联编辑；`no QML warnings`。
- 块级管线回归：`ui_qml.block_task_regression` 6/6（mode 2 OCR+翻译+修复、mode 3 仅修复、文本与修复层统一 undo/redo、并发编辑后过期结果拒绝、`PipelineBridge` block payload 往返）。
- 跨语言兼容回归：`ui_qml.compat_regression` 14/14（共享/fork 独有/未知字段往返，legacy bundled Python 反向读取 QML 保存工程）。
- 逐画面 parity 对照台：29 个默认场景全部 `legacy_only=0`（主窗 8 态、设置窗 10 页、运行管线、10 个工具弹窗；`dialogs.path_reorder`/`pair_no_text` 为 legacy 无独立弹窗的已知跳过项）；差异仅剩 QML 侧额外展示但合理的标签/窗口标题。
- 富文本自检：`tmp/block_render_check/out/` 与 `tmp/rich_effects_check/`；`tmp/typography_probe/qml_validate.py` 覆盖紧凑标点/竖排横排半角括号与 legacy 实测对照。
- 跨窗口集成 smoke：17 项检查通过（主窗口 → 设置窗口/运行管线窗口/进度覆盖层/键盘菜单/窗口阴影，无 QML 警告）。
- 测试树内 `scripts/verify.py` 全部通过；legacy 目录仅含上游同步与本地回归所需改动。
- 真机模型验收（2026-12-25，RTX 5070 Ti Laptop CUDA `torch 2.13.0+cu132`，样本 `004.jpeg`）：QML 管线 worker 真实 OCR 全流程通过（`ysgyolo` 检测 + `paddleocr_vl_1_8_manga_ft` 10.5s / `paddleocr_vl_1_8` 16.5s，各写回 9 块并出结果图）；真实修复通过（交互 worker：`lama_large_512px` 5.0s、`qwen-image-2-1-turbo` rect 41.0s / brush 38.3s；块级任务 mode 3：`lama_large_512px` 3.9s、`qwen-image-2-1-turbo` 38.6s；管线 inpaint：3.8s / 40.2s，掩膜外像素精确不变）。顺带修复：`ui_qml/qml_pipeline_worker.py` 隔离未初始化 `shared.load_cache()` 导致 LaMa Large 加载报 `TypeError: NoneType not iterable`；相对 `project_json` 现按 `project_dir` 解析，不再写到 cwd。块级任务单块 mask/修复异常不中断其余块，worker 通过 summary `errors` 汇总，主窗口完成时在状态栏提示失败块与原因。

## 4. 已知缺口（验收后按优先级继续）

1. **真实模型/外部应用依赖**：区域再检测、Photoshop 启动、OCR/管线模型加载目前用 fake/注入缝/隔离 demo 测试（OCR/修复真实模型已于 2026-12-25 用 bundled Python + 本机模型验收，见验证基线）；真实重量级模型推理依赖 bundled Python 与模型文件；Photoshop 不存在时按设置路径/注册表提示，不自动安装。
2. **设置/运行态边界**：Models 依赖安装已走 `utils.package_installer.install` seam 并补本地 fake installer 验证；真实外网下载/回收站删除/真实回收站与 bundled py7zr 缺失提示仍只做本地/临时目录验证；live 模型卸载由宿主回调确认。运行进度覆盖层已接入 `RunProgressOverlay`。
3. **工程/画布**：项目级 `base_styles` 编辑/变体/未分组/批量应用/清理/持久化与撤销已接入；`not_found_pages`/`image_info` 随工程 JSON 保留，管线完成码已传入运行对话框与主窗口刷新；`result/` 由 worker 写出（legacy 同样只在保存/管线时渲染结果图，没有结果图对照视图，不属于移植缺口）；绘制覆盖画笔/矩形/橡皮/清空并持久化 `mask/`，画笔/矩形/橡皮/清空与交互式修复已接入 worker（统一修复面板默认完全手动，仅 `lama_large_512px`/`patchmatch` 按模型记住自动修复偏好；昂贵模型恒手动、与大选区（≥25%）一样先确认；手动 Start 使用当前蒙版包围盒或矩形工具已暂存选区，自动路径提交一次即消费；运行中锁定切页/工具/模型/模式/管线并按阶段显示耗时与取消，取消/失败保留蒙版；矩形局部修复推理使用带上下文裁剪且页角独立扩边，alpha 取样保持在工具原有窗口/选区内，worker 只回传选区裁剪结果，控制器按选区掩膜写回并只把选区纳入 undo；完成时校验项目/页面/图像/选区与请求 ID，过期结果拒绝；真实 LaMa 已验证，LaMa Large 跳过 MPE 位置编码且已真机验证，Qwen 2.1 Turbo 走 `inpaint_crop` 已真机复测（交互 rect/brush、块级 mode 3、管线 inpaint））；overflow 为视觉遮罩/边界线近似（QML 画布可自由平移，无 legacy 30% 场景限制），clipTextOverflow 用 `ui_qml/block_text_renderer.py::measure_block_render_metrics` 布局度量估算并只扩展纹理尺寸；原图对照用 `inpainted` 底图+透明度近似。
4. **富文本/效果边界**：已实现 FilterEffect 内置滤镜链（noise/grain/gaussian_blur/bloom/glitch/ink_brush，支持 Ink Brush schema v1→v2 迁移；Ink Brush 算法由 `utils/ink_brush.py::apply` 与 legacy registry 共用）、自定义 `custom_modules/filter_*.py` 滤镜发现（AST `FILTER_META` 校验、惰性加载与失败跳过、参数 schema 迁移与 `reload_custom_filters`）、TexturePaint/ImageEffect/UnknownEffect 缺资源时跳过该层并回退普通字形色（不再生成程序纹理/图像替代）、混合模式（含自定义 4 种）、块效果 halo padding（`ui_qml/block_text_renderer.py::block_effect_padding` 计算、纹理 QImage 按 pad 扩展并在 BlockOverlay 负偏移绘制，效果滤镜输入含透明 padding）、bubble_shape 横竖流形排版、画布气泡锚点/入出切线直接编辑（拖动/插入/删除/平滑切换/微调/右键菜单）与旋转把手（统一 undo、保存重载保留形状与角度）、grid 控制点读写/拖拽/撤销与网格连线（`compile_grid_overlay` 按 legacy `grid_control_geometry`/`capture_scene_to_grid_output_mapper` 语义组合前后 stage，手柄与网格连线映射到最终视觉坐标，拖拽经逆映射归一化 delta；CanvasView `gridMeshCanvas`）、变换选中切换（AppearancePanel 高亮 `selectedTransformIndex` 并调用 `selectTransform`）、垂直对齐/OpenType 连字与旧体数字/竖排标点、流式布局轮廓缺失时回退 `_flow_bounds`；Ink Brush 与 legacy 共用 `utils/ink_brush.py` 且同为 `expands_alpha=False`（只侵蚀 alpha、不扩边、不预留 effect padding）；气泡旋转把手按 legacy `_find_stem` 语义在顶部中线与轮廓侧边候选中选择，裁剪到视口并按占用手柄/轮廓避让，旋转中冻结抓取基点（Ctrl+点击旋转把手或缩放手柄切换块选择已对齐）；grid 网格连线与手柄已组合变换栈其余 stage。近似项：竖排流式列沿用简化 band 扫描；连字回退基于显式序列与 Qt font feature，非完整 HarfBuzz。
5. **Tate-chu-yoko Apply**：TCY 图标已按选区/整块写 `text-combine-upright` rich_text 并可撤销；`applyAutoTateChuYoko` 已通过 `ui_qml/tcy_html.py` 保留并重写已有 rich_text 的 TCY span（不跨元素/ruby），横排只清除旧 TCY，无命中时不写回。
6. **编辑富文本与竖排内联**：内联/右栏/软键盘纯文本编辑通过 `ui_qml/rich_text_edit.py` 保留未改动范围的 rich_text span（撤销快照同时含 rich_text；打回会话原文恢复原 HTML；删除块边界换行的结构变化安全回退清空）；内联编辑层在块逻辑像素+zoom 缩放上显示 QML RichText（可往返 span），ruby/着重号/TCY 等 QML 无法解析的标注不进入显示但编辑后仍由保存层保留；竖排块用渲染纹理原地显示、由 `blockEditCells` 定位光标/选区/点击/多列方向键，IME preedit 走瞬态 `_edit_preview_text` 重排预览；已知近似：竖排 IME 候选窗仅按竖排光标对齐、preedit 预览期间富文本逐段效果按纯文本预览，QML 解析不了的富文本属性（逐段描边/阴影/着重号/ruby）编辑时不显示但仍保留数据。
6. **交互近似**：Quick Menus 设置页支持拖拽放置、槽位/面板内拖动重排迁移、拖回 palette 删除并保留点击加入；主窗口运行时 `PieMenuOverlay` 支持 ring/list 弹出与执行/取消，复制/粘贴/复制粘贴原文/蒙版删除/角度复位/收缩/自动排版/对齐/合并已接入并纳入统一 undo；`align`（legacy 仅子菜单容器）与 `behavior`（legacy 无 `run_fn`）在饼菜单按 legacy 保持禁用，`act_ocr_fix`/`act_retranslate`（fork 不实现 AI 辅助）始终禁用；translate/ocr/ocr_translate/ocr_translate_inpaint/inpaint、normalize_breaks 与 reorder 已接入饼菜单执行；画布右键菜单支持 align/分布子菜单（含 dist_h/dist_v）、behavior 切换 `pcfg.snap_alignment`，菜单顺序按 `pcfg.context_menu_order` 合并去重；饼菜单弹出淡入与从菜单中心轻微缩放、ring 卡片悬停展开/收起动画已对齐 legacy（`pcfg.animation_fps < 0` 跳过），贴窗口边缘时以钳制代替独立置顶窗口；`MainWindow` 动态快捷键覆盖 34 个动作（含 `merge_blks` 与 `move_up/down/top/bottom`）；交互式自动排版已改为使用自绘渲染器同一流式布局测量（含 `bubble_shape` 轮廓、源字号上限、统一对白字号中位平衡与共享 `bubble_group` 分组、`let_fntsize_flag` 语义），字号/对齐/几何一次 undo；轮廓留白由 `flow_inset` 读取 `pcfg.bubble_margin_ratio`（`TypographyRules`，设置变更清纹理/度量缓存），行/列 extent 由 `block_flow_extent` 取自字形墨迹并计入 ruby/着重号增量；轮廓带按 legacy 算法取凹形扫描线的最宽连续段；共享 `bubble_group` 源字号缺失时经 `_detected_font_size` 回退、仍缺按 0 处理；字号搜索为 0.1px 精度二分；收缩改用自绘渲染器 `measure_block_layout` 度量并计入 effect padding；LLM 模型列表编辑用等价对话框；主窗口左面板宽度动画（350ms `Easing.InOutExpo`）已对齐；DWM 阴影与标题栏菜单键盘焦点已接入；HistoryPanel 已按页分组并标记保存点；软键盘已支持焦点转移与点击外部收起，点击编辑器可重开；区域再检测的 mask 按 legacy 语义不进撤销。
7. **其他**：`RunPipelineDialog` 基类独立 `Pipeline`/`Render Only` 标签页在主入口被隐藏（主入口用任务下拉的 `Render result images`）；`Run without update textstyle` 隐藏项未暴露；翻译材料的 AI 草稿/说话人建议按当前范围决定保持禁用（不联网/AI），手动编辑/读写保留；Font Style Manager 已覆盖全局模板库与项目级样式/变体/批量应用。

## 5. 下一步建议

功能主体已恢复；当前按“优先对齐上游已有能力”收口，AI 草稿/说话人建议等额外能力暂不实现。后续按验收反馈做最终视觉/交互统一，并补齐剩余高级蒙版联调。代码层保持控制器/桥接/渲染器解耦，文档只保留地图与契约。

## 6. 排字原型右栏改版：状态与待办（2026-12-27）

> 本段只作交接记录，不随代码提交入库，由人工单独转交；接续开发先读本段。

### 6.1 当前落地

- 入口与验证：`ui_qml.typing_prototype_demo`（`--dark`、`--lang zh_CN|en`、`--width`、`--height`，默认 1280x768）；`ui_qml.typing_prototype_qtest` 中英各 223 项；正式冒烟 163 项；`scripts/verify.py` 通过。
- 右栏（`qml/typing_prototype/TypingWorkspace.qml`）：透明容器加两张独立圆角卡片（`qml/typing_prototype/ProtoCard.qml`，`Theme.radiusLg`、`bgCard`、1px 边框、双层投影），卡片之间 8px，卡片内部不画线。字体样式卡片置顶常驻：首行样式预设区，其下 `FixedControls` 三行格式控件与 `SectionStrip` 六格分区图标加历史；本页文本框卡片占余下高度（`TextListPanel.qml`）。
- 全局字体格式常驻（`qml/typing_prototype/StylePresetView.qml`）：芯片含色点（有描边时带描边色环）与字体族预览；激活态强调色底加边框；悬停显示删除且不改变宽度；双击改名；单击 180ms 激活并应用、再点取消；末尾 `+` 新建；数字键 1–9、0 照旧；芯片右键菜单（应用、从活动样式更新、删除），区域右键菜单沿用重置默认格式与清空加确认；最多显示三行（80px），超出内部滚动。控制器 `ui_qml/main_window_controller.py` 新增 `stylePresets` 的 `fontFamily`、`strokeColor`、`strokeWidth` 字段与 `updateStylePreset` 槽（纯新增）。
- 分区浮窗列（`TypingWorkspace.qml`、`SectionContent.qml`）：各分区一张独立圆角小浮窗，默认贴右栏左缘，可自动换到画布左缘；列顶对齐 `formatGroup` 顶端；可多开，按打开顺序自上而下堆叠；不可手动拖动；24px 标题行（分区图标、分区名、关闭按钮）；打开滑入淡入、关闭淡出后其余补位；Esc 关最近一个；再点图标格或关闭按钮关闭；点画布、编辑、翻页不关闭；总高超出时按比例压缩（每张下限 160px，自然高度低于 160px 的保持自然高度）内部滚动，仍超出则整列可滚动；软键盘与自动符号转换走同一机制。
- 分区内容：注音连字 `AdvancedSection.qml`、着重号 `EmphasisSection.qml`、文字效果 `EffectsSection.qml` 与 `EffectCard.qml`（工具行三开关加不过滤的完整堆栈卡片，`include_stroke` 写块级属性）、文本变换 `TransformSection.qml`、气泡 `BubbleSection.qml`、历史 `HistorySection.qml`；示意图参数控件 `ShadowOffsetPad.qml`、`BubbleRegionPad.qml`、`TailAngleDial.qml`、`GradientBand.qml`；交互编辑快照接口 `beginInteractiveEdit`、`commitInteractiveEdit`、`cancelInteractiveEdit`（拖动期间不产生中间撤销，松开合并一步，Esc 从快照还原）。
- 原文框与译文框（`TextListPanel.qml`）：各自常驻 1px 描边，间距 4px；原文框中性灰描边、`Theme.textPrimary` 80% 透明度文字；译文框 `Theme.accent` 60% 透明度描边、`Theme.textPrimary` 文字；获得焦点时描边为实色 accent、底色为 `bgCard`。
- 画布自动让位（`CanvasStage.qml`）：`columnWidth`、`columnHeight`、`columnTop`、`columnSide` 几何接口；`focusSelected` 触发于选中变化、浮窗列几何或开关变化（防抖 240ms）、窗口尺寸变化与适配请求；安全区为视口扣除浮窗列实际矩形与 `Theme.space3` 边距；右侧优先、左侧其次、两侧均不可行时按 0.9 逐档缩小缩放（下限 `fitZoom` 的 0.4 倍）；`clampPan` 越界上限为 `overflowMarginRatio` 0.3（对齐 legacy `ui/canvas.py::OVERFLOW_MARGIN_RATIO`）；手动拖动与滚轮缩放后收敛且抑制自动调整直到下一次触发；关闭浮窗或后续评估在当前缩放可行时恢复上次自动缩放记录，手动缩放则丢弃记录。
- 共享模块修复：`ui_qml/block_format_effects.py::effect_to_dict` 的 ShadowEffect 补 `angle`，避免被绘制负载的 0 覆盖；`scripts/audit_registry.json` 已登记删除的旧原型容器文件。

### 6.2 待办（按优先级）

1. 正式主界面右栏仍是旧版 `qml/shell/TextPanelSkeleton.qml`：用户确认原型后把原型右栏替换进正式右栏。
2. 修复模式仍是临时遮膜预览（`CanvasStage.mode` 为 `inpaint` 时自绘掩膜），未接正式修复管线。
3. 页面搜索与全局搜索未做。
4. 自动让位规则待用户试用确认：1280x768 下 480 宽浮窗（文字效果、文本变换）遮挡时，页面中上部宽块会缩到 39% 放到浮窗下方，348 宽浮窗约缩一档到 60%；可选调整是放宽 0.3 越界上限、窄窗口限制浮窗宽度上限为 348、或保持遮挡不缩放。「浮窗列换到画布左侧」与「手动平移受越界范围收敛」是否符合预期也待确认。
5. 原型已知未做：样式预设拖动排序（上游独有）、文本样式导入导出（旧界面有、QML 控制器无接口）、芯片单独的悬停应用按钮、「从活动样式更新」未剥离项目栅格效果（直接合并活动格式）。
6. 左侧页面列表卡片仍是旧样式（有边框无投影），与右栏两张卡片不一致；900 宽窗口下浮窗会盖住整个画布并压到左侧页面列表。
7. 改版确认完善后再合入 `main`；当前工作在 `spike/pyside6-qml` 分支。
