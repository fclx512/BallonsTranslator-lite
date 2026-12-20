# PySide6 + Qt Quick 迁移测试树

> 分支：`spike/pyside6-qml`（独立 git worktree `D:\ruanjian\BallonsTranslator-lite-qml`，基线 `work/progress-20261014`）。
> 目标：在**不影响现有 PyQt6 主程序交互**的前提下，用 PySide6 + Qt Quick / QML 复刻界面与交互，供验收后再讨论体验改进。
> 上游调研结论与约束见 `docs/技术实现/UI技术栈调研_项目概况.md`：**坚持原生桌面、禁用 Web/WebView 前端**。
> 本分支未改动 legacy `ui/`、`modules/`、`utils/`（除新增 token 常量）、`translate/`、`config/`。

## 1. 当前落地范围

### 1.1 设置窗口（10 页全部落地）

| 路径 | 职责 |
|------|------|
| `qml/SettingsWindow.qml` | 独立设置窗口：`NavItemModel` 导航 + 10 个页面；`SettingsWindow.visible` 关闭时同步主窗口 config 按钮状态 |
| `qml/pages/` | Interface / Project / Typesetting / App / Workbench / Models / Pipeline / LLM Profile / Shortcuts / Quick Menus |
| `qml/components/` | `AppButton` / `AppCheckBox` / `AppComboBox` / `AppNumberField` / `AppTextField` / `AppTextArea` / `HelpBadge` / `SectionCard` / `SettingRow` / `IconButton` / `ConfirmDialog` / `TextPromptDialog` / `FontExcludeDialog` / `NetworkSettingsDialog` / `LlmFieldRow` / `PipelineStagePane` 等 |
| `qml/Ballons/Theme/Theme.qml` | QML 唯一 design-token 单例，转发 `ThemeBridge` 全部颜色/间距/圆角/字号/控件高度及 4 个模块强调色（`accentDetect` 等） |
| `ui_qml/settings_*.py` | 各页 Controller（Project/Typesetting/App/Workbench/Models/Pipeline/LLM/Shortcuts/QuickMenus）包装真实 `pcfg`；`SettingsController` 保留界面/画布字段 |
| `ui_qml/nav_model.py::NavItemModel` | 设置导航的 `QAbstractListModel`（文案复用 `ConfigPanel` 翻译上下文） |
| `ui_qml/theme_bridge.py::ThemeBridge` | 读取 `config/themes.json`（4 套主题）与 `utils/design_tokens.py`，输出 `QColor`/尺寸属性 |

页面语义沿用 `ui/configpanel.py`：
- Project：启动/输出格式/质量/自动格式/中间格式/备份版本数/临时项目清理。
- Typesetting：默认字体格式、字体排除对话框、最大字号、文本格式开关、格式预设、快捷符号、竖排标点与纵中横等。
- App：更新检查（后台线程）、Photoshop 路径、工作台耗时确认、配置导入导出（可排除 API 密钥）、备注演示动画命令。
- Workbench：合并超大块阈值。
- Models：按需加载/运行后清缓存、释放内存、网络与镜像设置、模型文件列表/缺失/依赖/下载/删除/打开目录。
- Pipeline：四阶段模块选择与参数表单（bool/selector/path/line/editor/int_slider/check_group/pushbtn）、模型说明复用 `ui/model_intros.py`。
- LLM Profile：内置/自定义 profile 卡片、增删改名默认、模型列表、测试连接/拉取模型、连接与生成参数、提示词。
- Shortcuts：分组动作列表、快捷键录制/删除/清空/恢复默认、冲突提示。
- Quick Menus：菜单标签页、名称/触发键、样式/扇区/方向、槽位选择与命令加入、实时预览。

### 1.2 运行管线对话框（独立窗口）

| 路径 | 职责 |
|------|------|
| `qml/pipeline/RunPipelineDialog.qml` | 复刻 `PipelineRunDialog` 主形态：任务模式（识别原文/翻译文字/修复图像/生成结果图）、页面范围（当前页/全部/指定范围 + 进度轨）、阶段行与模块选择、语言行、更多选项折叠、术语表浏览、底部摘要与开始/关闭按钮 |
| `qml/pipeline/components/` | `PipelineComboBox`、`SegmentButton`、`FoldButton`、`GlyphIcon`、`NumberField`、`PageRangeBar`、`StageRow` |
| `ui_qml/run_pipeline_controller.py::RunPipelineController` | 读写 `pcfg.module` 对应字段（模块选择、探测选项、翻译上下文/术语表/语言、渲染后处理、阶段启用位），开始/取消只到宿主边界信号 |
| `ui_qml/run_pipeline_demo.py` | 独立 demo/smoke/screenshot（QTest 8 组交互） |

### 1.3 主窗口外壳 + 画布 POC

| 路径 | 职责 |
|------|------|
| `qml/MainWindow.qml` | 无边框主窗口：自定义标题栏（拖拽 `startSystemMove()`、8 向缩放、最小化/最大化/关闭、Edit/View/Tools/Help 菜单）、左栏、页列表/搜索面板、画布、右栏、底栏 |
| `qml/shell/` | `TitleBar`、`LeftBar`、`BottomBar`、`PageListPanel`、`SearchPanel`、`RightPanel`、`TextPanelSkeleton`、`DrawingPanelSkeleton` 及 shell 专属组件/白色图标母版 |
| `qml/canvas/CanvasView.qml`、`qml/canvas/BlockOverlay.qml` | 图像显示/原图对照/透明度、Ctrl+滚轮缩放、普通滚轮平移/中键拖拽、适配窗口；文字块边框/手柄/序号徽标、单选/Ctrl 多选/框选、拖动/8 向缩放松手单次提交 |
| `ui_qml/main_window_controller.py::MainWindowController` | 纯 Python 工程 JSON 解析、`PageListModel`/`TextBlockModel`、`ProjectImageProvider`/`ThumbnailProvider`/`BlockTextProvider`、无 QtWidgets 依赖 |
| `ui_qml/main_window_demo.py::create_main_window_context` | 独立 demo/smoke/screenshot；已接入设置窗口与运行管线窗口的无缝打开（左栏设置/运行按钮） |

主窗口集成行为：左栏设置按钮 `toggleConfigPanel()` → 打开/隐藏 `SettingsWindow.qml`；左栏运行按钮 → 刷新当前工程页列表后打开 `RunPipelineDialog.qml`；运行窗口 `Cancel` 隐藏自身。两窗口与主窗口共享同一 `ThemeBridge` 与 `pcfg`。

## 2. 迁移约束与已踩到的坑

- **单进程不混用 PyQt6/PySide6**：`ui_qml/` 只导入 PySide6（`QtCore/QtGui/QtQml/QtQuick/QtQuickControls2`），入口用 `QGuiApplication`，不导入 QtWidgets/qtpy；legacy 仍保持 PyQt6。
- **必须设 Basic 风格**：Windows 默认原生 Qt Quick Controls 风格拒绝自定义 `background`/`indicator`/`contentItem`；入口在首次加载前 `QQuickStyle.setStyle("Basic")`。
- **QML 单例导入要显式**：`Settings`、`NavModel`、`Settings*` 等是 `Ballons.Backend` 单例，每个用到它们的 QML 文件都要 `import Ballons.Backend 1.0`；管线为 `Ballons.Pipeline 1.0`，主窗口为 `Ballons.Shell 1.0`。
- **QML 属性名不要以 `on` 开头**：`Theme.onAccent` 绑定到无效值导致着色变黑；改 `inverseText`。
- **MultiEffect 需要纯白图标母版**：实测 Qt 6.11 `MultiEffect.colorizationColor` 与源图 RGB 相乘，旧 `icons/*.svg` 会被乘暗；QML 路径统一用各自 assets 目录的纯白 SVG + `MultiEffect(colorization: 1.0, colorizationColor: Theme.*)`，不再原地改写图标。
- **离屏软件渲染不画 MultiEffect**：`offscreen + software` 下勾选/箭头缺失；`smoke` 默认离屏只验布局/主题色/绑定，视觉验收用 `QT_QPA_PLATFORM=windows`。
- **自动化会话动画不自行推进**：裸 `QEventLoop` 下 QML `Behavior` 动画帧不会 tick；smoke 在截图/主题断言期间临时关闭动画并恢复（见 `ui_qml/smoke.py`、`main_window_demo.py`）。
- **列表用 `QAbstractListModel`**：导航、页列表、文字块列表、选项模型等均用角色/增量更新，不把整 Python list 作为 model 属性。
- **单向数据流**：QML 只读 Property + 调用 `@Slot`；修改 `pcfg` 后 `save_config()`（`persist=False` 用于测试）；不使用 `setContextProperty` 散布对象，统一 `qmlRegisterSingletonInstance` 并在 context 持强引用。
- **qmllint 类型元数据**：`ui_qml/gen_qmltypes.py`、`pipeline_qmltypes.py`、`shell_qmltypes.py` 分别生成仅 lint 用的 `ui_qml/qmllint/Ballons/{Backend,Pipeline,Shell}/`；qmldir 需 `depends QtQuick`、Component 带 `prototype: "QObject"`。
- **delegate 访问外层 id**：加 `pragma ComponentBehavior: Bound` + `required property`，避免 qmllint unqualified 警告。
- **翻译复用**：现有文案通过 `qsTranslate("ConfigPanel"/"TitleBar"/"PipelineRunDialog"/"RunPipelineDialog"..., 原 source)` 复用 `translate/zh_CN.qm`；未改动 `.ts` 文件；未收录的新中文文案需后续统一补 QML 上下文。
- **环境**：venv 放在测试树外，避免 `check_audit` 扫 `site-packages` 误报。

## 3. 启动与验证命令

```bash
cd D:/ruanjian/BallonsTranslator-lite-qml
QML_PY=../BallonsTranslator-lite-qml-env/Scripts/python.exe

# 统一入口（--window 默认 settings）
$QML_PY -m ui_qml --window settings --lang zh_CN
$QML_PY -m ui_qml --window main --lang zh_CN
$QML_PY -m ui_qml --window run-pipeline --lang zh_CN

# 静态检查 / 交互回归
$QML_PY -m ui_qml.lint_qml
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.smoke --out-dir tmp/settings_agent
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.settings_qtest
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.main_window_demo --lang zh_CN --smoke
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.run_pipeline_demo --lang zh_CN --smoke
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.integration_smoke --out-dir tmp/review_integration
```

当前验证基线（2026-12-20）：
- `qmllint`：54 个 QML 文件，0 error / 0 warning。
- 设置 smoke：四主题 + 10 页 light/dark 渲染 + 控制器↔QML 绑定，无 QML 警告；截图 `tmp/settings_agent/`。
- `settings_qtest`：6 组 UI→pcfg→UI 真实交互通过。
- 运行管线 smoke：8 组交互通过（任务模式、阶段/模块、页面范围、更多选项、开始/关闭边界），截图 `tmp/runpipeline_agent/`。
- 主窗口 smoke：33 项检查通过（切页、缩放/平移、块选中/移动/缩放松手提交、面板切换、滑块），截图 `tmp/mainshell_agent/`。
- 跨窗口集成 smoke：6 项检查通过（主窗口 → 设置窗口/运行管线窗口，无 QML 警告），截图 `tmp/review_integration/`。
- 测试树内 `scripts/verify.py` 全部通过（临时桥接捆绑 Python 后运行，桥接已移除）；legacy 目录与主仓库工作区保持干净。

## 4. 已知缺口（验收后按优先级继续）

1. **设置页需要主程序上下文的行为**：Pipeline `pushbtn`/`flush_btn`（运行中模块实例）、Models 依赖安装/卸载 live 模型、App 开发者提交更新、Typesetting 纵中横 Apply 需项目画布；当前保留控件并显示明确状态，没有伪装执行。
2. **Models 下载/删除**：已接入 `QThread` + `requests` 与 zip 解压路径，未做真实联网下载/回收站删除端到端测试；venv 未装 `py7zr`。
3. **运行管线执行边界**：点击开始只提交 `pcfg` 并发出 `startRequested`，没有启动真实检测/OCR/翻译/修复管线；需接主程序后台任务链。
4. **主窗口工程/画布**：工程 JSON 解析为精简 `BlockRecord`，未支持 `not_found_pages`/`image_info` 完成码/`mask/`/`result/`/`base_styles`；保存/导出/导入 TXT/Open Image 菜单等为占位动作；模块选择为占位列表；右栏文本/格式/绘图面板为骨架（占位格式控件、真实块列表与选中联动已通）。
5. **富文本渲染**：画布译文为 `BlockTextProvider` 生成的横/竖排占位纹理，不含 `rich_text`、ruby、着重号、描边/阴影/渐变、气泡轮廓排版与行距/字距；后续接 legacy `ui/text_engine/` 纹理或 `QQuickPaintedItem`。
6. **撤销栈**：主窗口 `commitBlockMove`/`resizeBlock` 是几何提交点并发出 `geometryCommitted("move"/"resize")`，尚未接 undo/redo 栈；当前仅置“未保存”标题状态。
7. **交互近似**：Quick Menus 用“先选槽位再点命令”代替 legacy 拖拽放置；快捷键录制为 QML 键盘捕获；LLM 模型列表编辑用等价对话框；主窗口左面板无 legacy 350ms 宽度动画、无 DWM 阴影/原生窗口菜单拦截；原图对照用 `inpainted` 底图+透明度近似。
8. **其他**：`RunPipelineDialog` 基类独立 `Pipeline`/`Render Only` 标签页在主入口被隐藏（主入口用任务下拉的 `Render result images`）；`Run without update textstyle` 隐藏项未暴露；多窗口主题/语言动态切换联调后再扩展。

## 5. 下一步建议

先按本测试树验收（推荐启动 `python -m ui_qml --window main --lang zh_CN`，从主窗口点设置/运行，或分别用 `--window settings` / `--window run-pipeline` 单独看）。验收后再讨论体验改进；若要继续迁移，优先接真实 `ui/text_engine/` 渲染与撤销栈，再补设置页需要主程序上下文的行为。
