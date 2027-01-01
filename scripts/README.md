# Scripts 目录使用说明

所有路径相对项目根目录。`scripts/` 顶层每个可执行脚本（`*.py/*.bat/*.sh`）都必须在
下方表格登记（`scripts/check_docs.py` 校验表格行；子目录 `scripts/probes/` 见其
`scripts/probes/README.md`）。更新脚本清单时同步本文件与 `manifest.json`
（发版前跑 `scripts/generate_manifest.py` 重新生成）。

**统一入口是 `scripts/verify.py`**：按固定步骤跑代码/文档门禁，成功每步一行，失败
打印摘要（完整 pytest 日志落 `tmp/verify_pytest.log`）；步骤清单以脚本 docstring 与
`--help` 为准。发版前加 `--full` 追加 ruff + pytest（未安装时自动跳过）。上游巡检只提醒不阻断。pytest 与独立启动冒烟自动启用
`scripts/test_config_sandbox.py` 的配置隔离；`scripts/verify.py::_check_config_unchanged`
还会核对真实 config 目录的内容与修改时间，变化即失败。各脚本的完整参数与行为以
源码 docstring / `--help` 为准，本表只留用途与不可从代码直接看出的约束。

## 一、质量保障 / 自动化检查

| 脚本 | 用途 |
|---|---|
| `scripts/verify.py` | 一键门禁入口：语法 → 上下文预算（AGENTS 行数/大小、新增源码文件上限）→ 死代码/重复长函数 → i18n 调用形状 → 文档 → 配置字段 → 原生控件 → Qt 导入 → 快捷键登记 → 审计 → 展示台 → 上游巡检 → i18n → 动画节奏 → 动画光标（按改动触发）→ qm（按改动触发）→ 冒烟（`--smoke` 或启动链改动）；`--all` 全量语法，`--full` 追加 ruff+pytest（安静模式，失败写完整日志） |
| `scripts/test_config_sandbox.py` | 测试配置隔离：pytest 收集前与启动冒烟共用临时配置目录，audit hook 拒绝真实 config 目录写入/替换/删除；非独立入口，由 `tests/conftest.py` 与 `tests/test_startup_imports.py` 启用 |
| `scripts/check_syntax.py` | 语法检查（编译 + 混合缩进 + UTF-8 BOM） |
| `scripts/check_i18n_syntax.py` | 检查 `self.tr()` 首参 f-string/运行时拼接/相邻字面量隐式拼接、`QCoreApplication.translate()` 前两参非字面量；跳过 suspended 文件，豁免登记在脚本 `ALLOWED_DYNAMIC` |
| `scripts/check_widget_usage.py` | 阻止 `ui/` 新增原生 `QComboBox`/`QSpinBox`/`QLineEdit`/`QTextEdit`；存量按文件计数只许降 |
| `scripts/check_qt_imports.py` | 应用代码统一走 `qtpy`，阻止直接导入 PyQt/PySide（唯一豁免：`ui/framelesswindow/win32_utils.py` 的 PySide6 条件分支） |
| `scripts/check_shortcut_registry.py` | 快捷键三表/`_install_shortcuts()` 注册一致；`ui/` 无新增 `setShortcut()`（存量按文件计数只许降） |
| `scripts/check_docs.py` | 校验 `AGENTS.md`、`docs/` 与 `scripts/README.md`/`scripts/probes/README.md` 的路径引用（支持点分形式）、符号引用、行号引用、相对链接、`docs/项目概述.md` 文档索引完整、scripts/README 表格登记齐全；跳过 `tmp/` 等运行时路径与 `经验教训.md` |
| `scripts/check_audit.py` | 审计登记表契约：deprecated 残留引用 / suspended 被主 UI import / dormant_symbols 未接线；未登记删除只告警不阻断 |
| `scripts/check_dead_code.py` | 活跃 Python 树（`ui_qml`/`tools`/`utils`/`modules`/`scripts`，不含冻结 legacy `ui/`）的同模块顶层重名定义与跨文件复制长函数（≥25 条 AST 语句）门禁 |
| `scripts/check_showcase.py` | `ui/custom_widget` 导出必须在 `scripts/style_showcase.py` 展示或 `EXCLUDED` 登记（纯 AST） |
| `scripts/check_upstream_drift.py` | 上游富文本/效果/工程写入契约漂移巡检（纯 AST，只报相对基线新变化；上游不存在自动跳过；`--update-baseline` 重算，`--print` 打印契约面） |
| `scripts/check_cuda_env.py` | CUDA 索引存活 + 指定解释器 torch/onnxruntime 只读体检（不安装） |
| `scripts/install_cuda_bundle.py` | 检查配套 Windows Python 的 GPU 档位与 Torch/ONNXRuntime 状态；默认只读，仅显式 `--install` 联网更换 bundle 组件 |
| `scripts/check_bundle.py` | 离线核对发行目录源码兼容契约、Python/profile、distributions 与模型文件；可选写 `runtime-manifest.json`。静态通过不代替真实推理验收 |
| `scripts/i18n_check.py` | i18n 审计（硬编码中文、缺失/多余 .ts 条目；含占位符与转义）；发版前 `--ci` |
| `scripts/check_anim_rhythm.py` | 演示动画有效时间轴不变量（与渲染同源 `scripts/anim_kit.py::resolve_timeline`）；含 README 场景 `CursorPlan` 帧序 |
| `scripts/check_anim_cursor.py` | README 场景落点==真实几何、覆盖层每帧置顶、光标不被手绘弹层裁剪/调暗；需 QApplication，不可用时跳过 |
| `scripts/qm_compile.py` | 编译 `.ts` → `.qm` |
| `scripts/ts_auto_fill.py` | 同步 `self.tr()` 调用与 `.ts`（含 `{}` 占位符条目）；`--apply` 后重编 `.qm` |
| `scripts/i18n_common.py` | i18n_check / ts_auto_fill 共用提取逻辑（含占位符与转义解码）与白名单（非入口） |

### verify.py 用法

默认（无参数）是开发快循环（不含 pytest）；`--all` 做全量语法扫描；`--smoke` 强制
启动冒烟；`--full` 为合入/发版门禁（追加 ruff 与 `tests/` pytest，未安装时跳过并提示）。

## 二、开发辅助

| 脚本 | 用途与不可省略的约束 |
|---|---|
| `scripts/style_showcase.py` | 控件样式展示台（人工目视，Tab1 原生 vs 封装、Tab2 按面板分区，含样式来源徽章/搜索/主题/状态矩阵）；`--selftest` 无界面自检；系统 Python 启动会自动切便携解释器 |
| `scripts/style_showcase.bat` | 展示台一键启动（可透传参数如 `--selftest`）；非零退出码才 pause |
| `scripts/pie_menu_test.py` | 饼菜单/快捷菜单离线功能测试（独立进程沙箱配置） |
| `scripts/ui_parity.py` | 逐画面复刻对照台：对同一 fixture 工程分别跑原架构（自带 Python/PyQt6）与 QML（外部 venv/PySide6）抓图与可见控件清单，输出并排对比图、`report.md`（标签/快捷键差异、尺寸与控件数量摘要、跳过场景原因）与 `<scene>_diff.json`；默认 23 个场景＝主窗 8 态 + 设置窗 9 页（`settings.interface/project/typesetting/models/pipeline/llm_profile/app/workbench/shortcuts`）+ `run_pipeline.main` + Tools/Help 5 个弹窗（`dialogs.about/path_reorder/workbench_merge/workbench_simple_inpaint/font_style_manager`），`--scenes menus.all` 可额外覆盖菜单；标签比较会归一化富文本（去 HTML 标签/实体、按 `<br>`/块标签拆行、`Label: value` 拆成标签+值）；单侧或双侧跳过写 `<scene>.skip.json` 并在报告汇总，单场景抓图异常不会中断整批；需先配好 `BallonsTranslator-lite-qml-env`，可用 `--scenes` 只跑指定画面 |
| `scripts/legacy_parity_capture.py` | 对照台原架构抓图端（由 `ui_parity.py` 以自带解释器调用；驱动真实 `ui/mainwindow.py::MainWindow`，配置走临时沙箱、模型文件列表注入 `ui_qml/parity_fixture.py::fake_model_packages` 稳定结果，单场景输出 PNG+JSON 清单；设置各页按导航 section key 切换并滚到顶，管线/工作台工具/字体样式弹窗在沙箱内打开；legacy 无对应独立窗口的 `dialogs.path_reorder`（画布重排模式+QMessageBox）登记跳过；不建议单独运行） |
| `scripts/region_redetect_order.py` | 区域再检测落点回归台（无 CI，改判据必跑）：`--detect` 真跑检测写缓存 `tmp/region_redetect_plans.json`（分钟级），默认读缓存离线判；`--candidates` 对比候选判据。口径与实测见 `docs/技术实现/区域再检测_设计与实现_存档.md` §5 |
| `scripts/mw_repro.py` | MainWindow 在线演练台（必须窗口模式，offscreen 起不来 FramelessWindow）：`--scenario group-undo\|stroke-switch\|fmt-sync\|none`；默认安装弹窗守卫无人值守跑到底，`--interactive-dialogs` 还原真实弹窗；faulthandler 常开 |
| `scripts/workbench_recalc.py` | 泛用工作台只读参数复算台：`merge`（`--sweep` 阈值扫描）/`c1`/`queue`/`review`/`hook`/`list`；改判据前后对比用；实测口径见 `docs/技术实现/AI辅助功能_设计与实现.md` |
| `scripts/workbench_render.py` | 工作台布局目视验收台：渲染任务页 PNG并回显导航结构。**必须默认 windows 平台插件**（offscreen 字体全豆腐块），并按 `launch.py` 装字体/语言/主题 |
| `scripts/settings_render.py` | 设置面板目视验收台：渲染 10 页 PNG（暗/亮），`--diag` 诊断配色查遮挡关系。**必须 windows 平台插件 + 装字体/翻译/主题**；进程内短路 `save_config` |
| `scripts/anim_kit.py` | 演示动画共享机制库（无版式假设）；非运行脚本，供动画生成器导入 |
| `scripts/gen_help_anim.py` | 备注问号弹层演示动画生成器：7 个场景，`SCENES` 注册；默认输出目录自动钉定 DPR 1.25、无损动画 WebP；场景叙事不匹配预设时参照 `PunctuationScene` 自行组装。用法见 `docs/基础速查/备注演示动画使用说明.md` |
| `scripts/gen_readme_anim.py` | README 大画幅演示动画生成器（`format_tour`）：`CameraScene` 镜头跟随 + 真机引擎画布块 + 几何推导光标落点；DPR 默认 2.0；须从仓库根目录运行 |
| `scripts/gen_readme_showcase.py` | README 首页展示动画生成器（`showcase`，约 13s）：同款大画幅约束，DPR 默认 2.0 |
| `scripts/stylemgr_render.py` | 样式管理器目视验收台（暗/亮三场景）：**必须 windows 平台插件、翻译器早于 `ui.*` 导入、切主题同步切 `pcfg.darkmode`**；短路 `save_config`/`save_global_styles` |

渲染同步回归在 `tests/test_render_sync.py`。真机探针在 `scripts/probes/`，前提与期望数字见
`scripts/probes/README.md`。

## 三、构建 / 部署 / 更新

| 脚本 | 平台 | 用途 |
|---|---|---|
| `scripts/check_update.py` | 跨平台 | 启动时检查更新：git 增量 / manifest delta / zip 三种模式（`launch.bat`/`launch.py` 调用） |
| `scripts/generate_manifest.py` | 跨平台 | 生成 `manifest.json`（全文件 SHA256，delta 更新用）；发版前必须重新生成并随版本提交 |
| `scripts/build_win_minimal.ps1` | Windows | 轻量引导包 + 原生库 Release 资产构建器（源码 + 嵌入式 Python，不预装依赖/模型；不是网盘完整环境包构建器）。源码必须保留 **UTF-8 BOM**（PowerShell 5.1 读无 BOM UTF-8 会按 ANSI 解码报错） |
| `scripts/download_models.sh` | Linux/macOS | 编译 PyPatchMatch（`modules/inpaint/patch_match.py` 依赖）；其中模型下载段是上游遗留、已脱节，权重走应用内「设置 → Models → 模型文件」 |
| `scripts/local_gitpull.bat` | Windows | 使用便携环境执行 `git pull` |

### 轻量包与发行门禁

- 轻量包只含 `git ls-files` 源码（不裁 `docs/tests/scripts`，与 updater/manifest 范围一致）、
  嵌入式 Python、pip + 钉定 `uv.exe`（禁止 `latest`）；不预装核心依赖，普通启动只检查提示，
  仅用户显式同意才 `launch.bat --repair-deps`。
- 同批 Release 资产：`release_assets\patchmatch_inpaint.dll` + `release_assets\opencv_world455.dll`
  （不进 ZIP；运行时按 latest release 直链下载，SHA256 钉死）。不随包分发 torch/onnx 等后端、
  模型权重、`config/config.json`、`logs/`、原生 DLL。
- 默认发行门禁：工作区干净；`manifest.json` 与 `pyproject.toml` 版本一致、文件集合与
  `git ls-files` 完全对应且哈希一致，不一致直接失败（`-AllowDirtyWorkTree` 仅供调试，
  产物不得发行；`-StaticCheck` 只做离线校验）。完整环境按 `runtime_compatibility.json`
  选 profile 后跑 `scripts/check_bundle.py`，确认后才写 `runtime-manifest.json`。
- 发版顺序：提交 → `scripts/generate_manifest.py` → 打 tag（`lite-vX.Y.Z`）→ 构建脚本 →
  上传 ZIP + `release_assets\` 两个 DLL。完整参数以脚本 `--help` / 源码为准。

## i18n 翻译工作流

见 `docs/基础速查/i18n.md`（工具链行为与陷阱）与 `scripts/README.md` 上表的
`ts_auto_fill.py` / `qm_compile.py` / `i18n_check.py`；合入前跑 `scripts/verify.py --full`。

## 注意事项

- `*.bat` 仅限 Windows；`*.sh` 仅限 Linux/macOS。`config/config.json` 已 gitignore，请勿提交。
- 运行检查脚本前工作目录设为项目根目录；pytest 只跳过用例明确声明的可选环境，收集/运行报错会让全量门禁失败。
- `manifest.json` 是 `generate_manifest.py` 产物，不要手工改。
