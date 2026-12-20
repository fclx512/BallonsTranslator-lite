# Scripts 目录使用说明

本项目脚本按用途分为三类。所有路径相对于项目根目录。
更新脚本清单时记得同步本文件（`scripts/check_docs.py` 会自检：scripts/ 下
每个可执行脚本都必须在本文件登记）与 `manifest.json`（发版前跑
`scripts/generate_manifest.py` 重新生成）。

---

## 一、质量保障 / 自动化检查

**统一入口是 `verify.py`**，日常开发跑它即可；发版前加 `--full`（追加 ruff + pytest）。
步骤清单与 `--help` 一致，以上游巡检只提醒不阻断。pytest 与独立启动冒烟自动启用 `scripts/test_config_sandbox.py` 的配置隔离；
`scripts/verify.py::_check_config_unchanged` 还会核对整个真实 config 目录的文件内容和修改时间，发现变化则门禁失败。

| 脚本 | 用途 | 运行方式 |
|---|---|---|
| `scripts/verify.py` | **一键检查**：按固定步骤跑语法、i18n/文档/配置/控件/Qt 导入/快捷键/审计/展示台/上游/i18n/动画/qm/冒烟；成功每步只打一行（上游巡检漂移只告警不失败） | `python scripts/verify.py`（`--smoke` 强制冒烟，`--all` 全量语法，`--full` 发版门禁追加 ruff+pytest） |
| `scripts/test_config_sandbox.py` | 测试配置隔离：pytest 收集前与独立启动冒烟共用临时配置目录；Python audit hook 拒绝对真实 config 目录的写入、替换及删除，持续至进程退出 | 非独立入口；由 `tests/conftest.py` 与 `tests/test_startup_imports.py` 自动启用 |
| `scripts/check_syntax.py` | 语法检查（编译 + 混合缩进 + UTF-8 BOM） | `python scripts/check_syntax.py <文件...>` |
| `scripts/check_i18n_syntax.py` | 检查 `self.tr()` 首参是否 f-string / 运行时拼接、`QCoreApplication.translate()` 前两参是否字面量——这些写法提取不到，永远不会被翻译；模块参数 description 与饼菜单动态改名登记豁免 | `python scripts/check_i18n_syntax.py [--verbose]` |
| `scripts/check_widget_usage.py` | 阻止 `ui/` 新增原生 `QComboBox`/`QSpinBox`/`QLineEdit`/`QTextEdit`（圆角样式走类名选择器，原生类静默掉样式）；存量 11 处按文件计数登记，只许降不许升 | `python scripts/check_widget_usage.py [--verbose]` |
| `scripts/check_qt_imports.py` | 应用代码统一走 `qtpy`，阻止 `ui/`、`modules/`、`utils/`、`launch.py` 直接导入 PyQt/PySide（纯 AST；仅 `ui/framelesswindow/win32_utils.py` 的 PySide6 条件分支豁免） | `python scripts/check_qt_imports.py [--verbose]` |
| `scripts/check_shortcut_registry.py` | 快捷键登记契约（纯 AST）：`DEFAULT_SHORTCUTS` / `_ACTION_NAMES` / `_SHORTCUT_GROUPS` 一致、`_install_shortcuts()` 全量注册、`ui/` 无新增 `setShortcut()` 硬编码（存量按文件计数只许降） | `python scripts/check_shortcut_registry.py [--verbose]` |
| `scripts/check_docs.py` | 校验 `AGENTS.md` 与 `docs/` 活文档的路径/符号引用、行号引用、相对链接目标 + `docs/项目概述.md` 文档索引完整 + scripts/README 表格登记齐全 | `python scripts/check_docs.py` |
| `scripts/check_audit.py` | 审计登记表契约（deprecated 残留引用 / suspended 被 import） | `python scripts/check_audit.py` |
| `scripts/check_showcase.py` | 展示台覆盖校验：`ui/custom_widget` 每个导出必须在 `scripts/style_showcase.py` 展示或 `EXCLUDED` 登记（纯 AST，不导入 Qt） | `python scripts/check_showcase.py` |
| `scripts/check_upstream_drift.py` | **上游契约漂移巡检**（纯 AST，不 import 两侧代码）：比对 `TextBlock`/`FontFormat` 字段与默认值、效果类型注册表、工程写入键，只报「相对基线的新变化」；上游不存在时自动跳过 | `python scripts/check_upstream_drift.py`（`--update-baseline` 重算基线，`--print` 打印契约面）；上游路径用 `--upstream` 或环境变量 `BT_UPSTREAM_ROOT` |
| `scripts/check_cuda_env.py` | CUDA 索引存活 + 解释器环境**只读**体检（L3 真环境层，不安装任何东西）：索引是否仍可装（`cu124` 已 EOL 就是没查这个才漏掉的）、指定解释器的 torch/onnxruntime 状态与 onnxruntime 双发行名混合态 | `python scripts/check_cuda_env.py [--indexes\|--env] [--python <python.exe>] [--json]`；分层与判据见 `docs/技术实现/CUDA环境与索引_说明.md` |
| `scripts/install_cuda_bundle.py` | 检查配套 Windows Python 的 GPU 档位与 Torch/ONNX Runtime 运行状态；默认检查不改动，`--json` 仍只读；仅显式 `--install` 才联网更换 bundle 内组件 | `ballontrans_pylibs_win\python.exe scripts\install_cuda_bundle.py [--json\|--install]`；普通用户应下载档位匹配的完整包 |
| `scripts/check_bundle.py` | 离线核对发行目录的源码兼容契约、Python/profile、精确 distributions 与模型文件；可选写入该发行包的 `runtime-manifest.json`。静态成功不等于真实推理验收 | `ballontrans_pylibs_win\python.exe scripts\check_bundle.py --profile cpu\|cu126\|cu130\|cu132 [--include-vl] [--include-vl18] [--write-manifest --bundle-id ID]`；发行范围见 `runtime_compatibility.json` 与 `docs/基础速查/依赖库说明.md` |
| `scripts/i18n_check.py` | 审计 i18n（硬编码中文、缺失/多余的 .ts 条目），发版前 `--ci` | `python scripts/i18n_check.py` |
| `scripts/check_anim_rhythm.py` | **演示动画节奏校验器**：检查 `scripts/gen_help_anim.py::SCENES` 全部场景的**有效时间轴**——由 `scripts/anim_kit.py::resolve_timeline` 解析（本类手写 F_* 优先 → `RHYTHM` 档位算出 → 继承值，渲染侧 `scripts/anim_kit.py::apply_timeline` 同源，杜绝"校验读类属性、渲染读实例覆写"的假绿灯）；不变量：`EMPH_SEG` 合法（`None` = 跟随 MOVE 段）、`N_FRAMES >= 10` 且大于 `F_FADE`、`F_PRESS < F_CLICK <= F_MOVE_START <= F_MOVE_END < F_FADE`（点击可就地触发过渡故非严格）。`verify_timeline` / `verify_scene_timeline`（类属性，不建 Qt）与 `verify_plan`（`CursorPlan` 按下/航点/淡出帧序，覆盖无 F_* 常量的 README 大画幅场景）两条线 | `python scripts/check_anim_rhythm.py` |
| `scripts/check_anim_cursor.py` | **演示动画落点/层级/裁剪校验器**：构造 `scripts/gen_readme_anim.py::FormatTourScene` 与 `scripts/gen_readme_showcase.py::ShowcaseScene`，核对①航点 == 控件场景中心（`scripts/anim_kit.py::widget_scene_center`）/ 手绘色板格子·下拉行落点 == 布点对象（`scripts/anim_kit.py::PopupPalette` / `scripts/anim_kit.py::PopupDropdown`）/ 画布块 == `scripts/anim_kit.py::graphics_item_scene_rect` 中心（**先把布局推进到渲染期最终态再比**：`ensurePolished`+`processEvents`+`grab`，否则构造期读数自洽会把"漏激活布局"漏掉）；②覆盖层每帧置顶（`scripts/anim_kit.py::AnimScene`）；③光标不被手绘弹层裁剪/调暗（`verify_cursor_paint`）。需 QApplication，环境不可用时跳过不阻断；负向回归见 `tests/test_anim_checks.py` | `python scripts/check_anim_cursor.py` |
| `scripts/qm_compile.py` | 编译 `.ts` → `.qm`（Qt 二进制翻译文件） | `python scripts/qm_compile.py translate/zh_CN.ts translate/zh_CN.qm` |
| `scripts/ts_auto_fill.py` | 自动同步 `self.tr()` 调用与 `.ts` 文件，`--apply` 后自动重编 .qm | `python scripts/ts_auto_fill.py --apply` |
| `scripts/i18n_common.py` | i18n_check / ts_auto_fill 共用的提取逻辑与孤儿白名单（非入口，勿单独运行） | — |

### verify.py 两级用法

- 默认（无参数）：开发时频繁跑的快循环 —— 语法/文档/审计/i18n/动画节奏/qm/冒烟，
  不含 pytest（测试需要重依赖、开销大）。
- `--full`：合入或发版前的全量门禁 —— 追加 ruff 风格检查和 `tests/` 的
  pytest（两者未安装时自动跳过并提示）。

---

## 二、开发辅助

| 脚本 | 用途 | 运行方式 |
|---|---|---|
| `scripts/style_showcase.py` | 控件样式展示台（人工目视）：Tab1 原生 vs 封装对照（识别哪些类必须用 `ui/custom_widget` 封装），Tab2 按面板分区的全部控件（封装类 + 应用层复合控件），每行带样式来源徽章（类名/objectName/自绘/内联/全局兜底/无规则）+ `路径::符号` 一键复制，支持搜索、目录跳转、样式来源筛选、亮暗主题切换、状态矩阵（正常/禁用/悬停/聚焦）。系统 Python 启动时自动切便携解释器重跑；`--selftest` 无界面自检全部工厂 | `python scripts/style_showcase.py` |
| `scripts/style_showcase.bat` | 展示台一键启动（双击即可，可透传参数如 `--selftest`）；优先用便携解释器，退回 `py`/`python`，非零退出码才 pause | 双击 或 `scripts\style_showcase.bat` |
| `scripts/pie_menu_test.py` | 饼菜单/快捷菜单离线功能测试（状态机/命中判定/命令注册，独立进程沙箱配置）；功能已上线，后续加功能卡片等小修小补可复用 | `python scripts/pie_menu_test.py` |
| `scripts/region_redetect_order.py` | **区域再检测的落点回归台**：把真工程每页的**每个已有框自己**当作拉框区域重跑检测，核对新块是否**连续**落回被替换块原来的下标（依赖"该页顺序已正确"这一功能前提；合成单测锁不到"这片漫画该怎么读"）。两段式——`--detect` 真跑检测并写缓存 `tmp/region_redetect_plans.json`（分钟级，顺带跑端到端核对），不带 `--detect` 则读缓存**离线**判（秒级，只走落点逻辑，不建 ONNX 会话）；`--candidates` 打印候选判据对比表（含被否掉的"逐块各自算"与"折线投影"），改判据前先用它确认新方案真的赢过现役。判据口径与实测数字见 `docs/技术实现/区域再检测_设计与实现_存档.md` §5 | `python scripts/region_redetect_order.py [--project DIR] [--pages A,B] [--detect] [--candidates]` |
| `scripts/mw_repro.py` | **MainWindow 在线演练台**：拉起真实主窗口（必须窗口模式，offscreen 起不来 FramelessWindow）做模拟复现与交互驱动——真实绘制路径/原生模态框/GC 时机类问题的排查工具。`--scenario group-undo` 跑组化撤销全链路（自动点确认弹窗，延迟须 ≥200ms），`--scenario stroke-switch` 跑竖排描边快速切页+relayout 抑制窗口竞态（2026-09-25 切图闪退回归），`--scenario fmt-sync` 跑数据层与渲染态的对齐分叉探针（HTML 段落对齐／数据侧直写两方向 + set_fontformat 治愈验证 + 空diff门演示，样式同步排查回归用），`--project` 只读打开真实工程，`--no-show`/`--no-panel`/`--watchdog` 控制形态；**默认装弹窗守卫 `scripts/mw_repro.py::_install_dialog_guard`**——模态框内容打印到 stdout 后立即返回肯定值，无人值守跑到底（QMessageBox 静态方法内部走 C++ exec，类级 patch 拦不住，须连静态方法一起替换；QFileDialog/QInputDialog 等原生静态弹窗按「取消」作答），`--interactive-dialogs` 关守卫还原真实弹窗；faulthandler 常开。起源=确认弹窗 GC 悬空 AV 闪退排查（经验教训 §3.3） | `python scripts/mw_repro.py [--scenario group-undo\|stroke-switch\|fmt-sync\|none] [--project DIR] [--pages 2 --blocks 8]` |
| `scripts/workbench_recalc.py` | **泛用工作台的参数复算台（只读）**：C1 判据命中率／C2 分组口径与阈值敏感度／C4 队列口径／已驳回链路自检（D28／D30／D33c）／D39 程序筛选器端到端（真机跑一次 OCR）——这些参数是"测出来的"，改判据或调默认值前后各跑一次做对比。六个子命令 `merge`（`--sweep` 加阈值扫描）/`c1`/`queue`/`review`/`hook`/`list`，脚本末尾自证样本顶层文件 mtime 未变。实测数字与调参方向见 `docs/技术实现/AI辅助功能_设计与实现.md` 的「长期需要实测调整的参数」节 | `python scripts/workbench_recalc.py merge --project DIR [--sweep]` |

| `scripts/workbench_render.py` | **工作台布局的目视验收台**：合成一个带内容的工程，把 `ui/glossary_agent_panel.py::GlossaryAgentPanel` 的每个任务页（含未开项目的空态页）渲染成 PNG（默认 2 倍率），并在 stdout 回显固定两行任务导航（任务文字／当前项／计数）——不看图也能核对结构。**必须走默认 windows 平台插件**：offscreen 下 `QFontDatabase.families()` 为空，文字全是豆腐块（且设 `setFont` 救不回来）；同时按 `launch.py` 装字体＋语言＋主题，否则截图是白底裸控件 | `python scripts/workbench_render.py [--out DIR] [--scale N]` |

| `scripts/settings_render.py` | **设置面板的目视验收台**：把 `ui/configpanel.py::ConfigPanel` 的 10 个页面渲染成 PNG（暗/亮两套主题各一目录，`--theme` 选），stdout 回显导航结构（分组卡／项 chip／页数）。改设置页样式或版式前后各看一眼；改卡片配色/间距时它比描述文字管用。`--diag` 切**诊断配色**（页面凹面/Widget 面/裸 QWidget/描边 = 品红/绿/橙/白），用来查"底是谁画的、谁盖了谁"——默认主题里这几层常常同色，肉眼看不出来（判读见 `docs/基础速查/经验教训.md` §3.6）。同样**必须走默认 windows 平台插件 + 装字体/翻译/主题**；进程内把 `save_config` 短路（截图工具不该动用户配置，且本进程没有 ModuleManager，真落盘会在 `get_saving_params` 里 KeyError） | `python scripts/settings_render.py [--out DIR] [--scale N] [--theme dark\|light\|both] [--diag]` |
| `scripts/anim_kit.py` | **演示动画共享机制库（无版式假设）**：确定性时间轴原语（`move_progress`/`guide_alpha`/`caption_alpha`）、节奏档位 `RhythmProfile` + 有效时间轴解析 `resolve_timeline`/`apply_timeline`（渲染与校验同源）、光标编排 `CursorPlan`（航点/按下涟漪/淡出，落点支持 callable；`move_after_press` 收共享点击/移动时序）、场景基类 `AnimScene`（画布尺寸/时长场景自声明，置顶覆盖层每帧重顶、置顶内容 save/restore 隔离 clip·opacity）与 README 骨架 `CameraScene`（DPR 量化镜头裁切）、手绘弹层对象 `PopupPalette`/`PopupDropdown`（绘制与落点同体）、与 `ui/text_engine` 引擎对齐的绘制小件、渲染/编码管线（无损动画 WebP）。弹层与 README 两个流程共用 | 非运行脚本（被 `scripts/gen_help_anim.py` 等导入） |
| `scripts/gen_help_anim.py` | **备注问号弹层的演示动画生成器**：按帧号确定性步进画演示场景（windows 平台渲染；**写仓库默认目录自动钉定 DPR 1.25**，入库产物跨工作机逐字节一致，本机覆盖层/显式输出走本机真实 DPR，`--dpr` 可覆盖），Pillow 编码**无损动画 WebP**（QMovie 可直接播放）到 `config/help_anims/`。7 个场景：`punctuation_position` 走下拉选择叙事（直接组装 `anim_kit` 组件），其余 6 个走 `CheckboxDemoScene` 预设（复选框单点叙事，时间轴由 `RHYTHM` 档位算出）——**叙事不匹配的功能别硬套预设**，参照 `PunctuationScene` 自行组装；新增场景在 `SCENES`（`SceneMetadata`，`scene_class` 指向场景类）注册即可，`--dump-frames` 导出逐帧 PNG 供目视/像素回归（用法见 `docs/基础速查/备注演示动画使用说明.md`） | `python scripts/gen_help_anim.py --scene punctuation_position [--all] [--out-dir DIR] [--dump-frames DIR]` |
| `scripts/gen_readme_anim.py` | **README 大画幅演示动画生成器（首个场景）**：`format_tour` = 主页面右侧格式面板基础排版巡礼（选中块→颜色/字体→对齐/斜体→竖排→行距拖拽，一镜到底）。与弹层流程共用 `scripts/anim_kit.py` 但独立注册表；**镜头跟随光标**（`CameraScene.camera_rect` 每帧声明视口、`anim_kit.iter_frames` 裁切，流式编码控内存）；**画布文本块走真机引擎**（`TextBlkItem` + `QGraphicsScene`，与产品同渲染路径）；**光标落点全部由控件/弹层几何推导**（`anim_kit.activate_layout_tree` / `widget_scene_center` / `graphics_item_scene_rect` / `PopupPalette` / `PopupDropdown`，绘制与落点同体）；DPR 默认钉 2.0；须从仓库根目录运行（`SizeControlLabel` 的 SVG 图标按相对路径加载） | `python scripts/gen_readme_anim.py --scene format_tour [--lossy] [--dump-frames DIR] [--dpr N]` |
| `scripts/gen_readme_showcase.py` | **README 首页展示动画生成器**：`showcase` = 精简版样式编辑演示（约 13s，开场标题→选色→换字体→一键竖排→收尾），与 `scripts/gen_readme_anim.py` 同款大画幅约束（`CameraScene` 镜头跟随光标 + 真机引擎画布块），光标落点同样全部由控件/弹层几何推导（`PopupPalette` / `PopupDropdown` 绘制与落点同体）；DPR 默认钉 2.0 | `python scripts/gen_readme_showcase.py [--out-dir DIR] [--fps N] [--lossy] [--dump-frames DIR] [--dpr N]` |

| `scripts/stylemgr_render.py` | **样式管理器（`ui/fontstyle_manager.py`）的目视验收台**：合成一个工程（2 个带变体的大样式 + 未分组 + 3 条与项目同字体同方向的库模板，用来检验「库 / 项目样式」的辨识度），把面板渲染成 PNG（暗/亮两套，三个场景：刚打开／选中库条目／选中项目大样式），stdout 回显三区带结构与展开态。左树是自绘委托（区带行、色板、库条目「模板」标签），改配色或版式只能看图判断。同款三坑：必须默认 windows 平台插件、翻译器早于 `ui.*` 导入、**切主题要连 `pcfg.darkmode` 一起切**（委托取强调色走 `pcfg`，只换样式表会让两套主题的强调色对不上，出图上像产品 bug）；另外短路了 `save_config`/`save_global_styles`，不碰用户配置与真实样式库 | `python scripts/stylemgr_render.py [--out DIR] [--scale N] [--theme dark\|light\|both]` |

渲染同步回归已迁至 `tests/test_render_sync.py`（pytest/直接运行均可）。

**真机探针**在 `scripts/probes/`（内存归因与释放阶梯、区域再检测真机验收）——那是"测出来的"结论的可复算工具，有真机／模型依赖，前提与每个脚本的期望数字见 `scripts/probes/README.md`。本目录的登记检查只覆盖顶层，子目录自带说明。

---

## 三、构建 / 部署 / 更新

| 脚本 | 平台 | 用途 |
|---|---|---|
| `scripts/check_update.py` | 跨平台 | 启动时检查更新：git 增量 / manifest delta / zip 三种模式（`launch.bat`/`launch.py` 调用） |
| `scripts/generate_manifest.py` | 跨平台 | 生成 `manifest.json`（全文件 SHA256 清单，供 delta 更新用）。**发版前必须重新生成并随版本提交** |
| `scripts/build_win_minimal.ps1` | Windows | 构建维护者用的轻量引导包 + 原生库 Release 资产：源码 + 嵌入式 Python，不预装核心依赖、模型后端或权重；普通启动不联网补装。它不是网盘完整环境包的构建器。成分、排除项与发行门禁见下方「轻量包构建」小节 | `powershell -ExecutionPolicy Bypass -File scripts\build_win_minimal.ps1`（`-StaticCheck` 只做离线校验，`-AllowDirtyWorkTree` 调试构建，`-KeepBuildDir` 留中间目录） |
| `scripts/download_models.sh` | Linux/macOS | 编译 PyPatchMatch（`modules/inpaint/patch_match.py` 仍依赖）。**其中的模型下载段是上游遗留、已与当前模型集合脱节**——权重请在应用内「设置 → Models → 模型文件」获取（见 `docs/技术实现/模型文件管理_设计方案_存档.md`） |
| `scripts/local_gitpull.bat` | Windows | 使用便携环境执行 `git pull` |

### 轻量包构建（`scripts/build_win_minimal.ps1`）

**包里有什么（约 30 MB 的维护者引导小包，与上游 `Ballonstranslator_win_minium.zip` 同量级）：**
`git ls-files` 跟踪的全部源码（**刻意不裁剪 `docs/tests/scripts`**，与 updater/manifest 的
受管文件范围保持一致，否则增量更新会把砍掉的开发文件重新拉回来）、嵌入式 Python
（`-PythonVersion`，默认 3.12.4）、pip 与钉定版 `uv.exe`（`-UvVersion`，默认 0.12.19，
**禁止 `latest`**）。**依赖不预装**：普通启动只检查核心依赖并提示缺失，不会自动联网安装；
只有用户明确同意在线修复时才运行 `launch.bat --repair-deps`。装完依赖的本机环境不是本脚本
发行产物，不能把它与经验证的网盘完整环境混称。

**同批产出的 Release 资产：** `release_assets\patchmatch_inpaint.dll` +
`release_assets\opencv_world455.dll`（合计约 53 MB，**不进 ZIP**——否则 30 MB 的小包
体积失控）。上传到同一 release 后，运行时按 `releases/latest/download/<文件名>` 直链、
选中 patchmatch 模块时后台下载（`modules/inpaint/inpaint_patchmatch.py::download_file_list`，
sha256 钉死资产内容）。

**包里刻意没有：** `torch`／`torchvision`／`transformers`／`diffusers`／`ultralytics`／
`onnxruntime`／`onnxocr`（模型后端）与 `numba`／`llvmlite`（加速），也不含任何模型权重、
`config/config.json`（含 API 密钥）、`logs/`、原生 DLL——脚本对这几类都有硬校验。
模型后端与权重不随轻量包分发；完整包用户应事先取得已配好的匹配环境，模型文件页可按需
下载缺失权重（`ui/model_downloads.py`）。两个原生 DLL 缺任一源文件就直接失败，不产出
"资产发不出去"的包。网盘完整包是普通用户的推荐安装方式与离线使用路径。

完整环境发行时，按 `runtime_compatibility.json` 选择 profile，再对待发布目录运行
`ballontrans_pylibs_win\python.exe scripts\check_bundle.py --profile <cpu|cu126|cu130|cu132>`。
确认待发布环境与模型文件后，才用 `--write-manifest --bundle-id <唯一发行标识>` 写入
该包的 `runtime-manifest.json`。不要从当前开发环境生成或宣传发行快照；静态清单也不替代
真实启动、模块加载和推理验收。

**发行门禁（默认开启）：** 工作区必须干净；`manifest.json` 与 `pyproject.toml` 版本必须
一致、manifest 的文件集合与 `git ls-files` 完全对应、逐个文件哈希一致——不一致直接失败，
不是提醒。日常调试用 `-AllowDirtyWorkTree` 跳过前两组检查（该产物不得发行）。
`-StaticCheck` 只跑离线校验（源一致性 / 版本钉定 / 原生资产）并打印计划成分，不下载、
不产出，适合在没网或本机缺 DLL 时核对逻辑。

发版顺序：提交 → `scripts/generate_manifest.py` → 打 tag（`lite-vX.Y.Z`，与上游
`v1.x.x` 区分）→ 本脚本 → 上传 ZIP + `release_assets\` 两个 DLL 资产。
三个下载都能指向本地归档或内网镜像（`-PythonEmbedUrl`／`-UvUrl`／`-GetPipUrl`），
原生资产可用 `-PatchMatchDll`／`-OpencvWorldDll` 指到别处的副本；
`-PythonZipSha256`／`-UvZipSha256` 可钉定归档哈希。

> 脚本源码是 **UTF-8 with BOM**（与 `launch.bat`、`install_cuda.bat` 同一惯例）：
> 里面是中文提示语，Windows PowerShell 5.1 读不带 BOM 的 UTF-8 会按 ANSI 解码并报
> 字符串未终止。改这个脚本请保留 BOM。

---

## i18n 翻译工作流

```
# 1. 在代码中用 self.tr("English text") 包裹新字符串
# 2. 需要时自动填充缺失条目 + 清理冗余条目（写回后自动重编 .qm）
python scripts/ts_auto_fill.py --apply

# 3. 验证完整性
python scripts/i18n_check.py --ci
python scripts/verify.py --full       # 发版全量门禁（含 ruff + pytest）
```

---

## 注意事项

- **所有 `*.bat` 脚本仅限 Windows。** 请在命令提示符或 PowerShell 中运行，不要双击（部分脚本含暂停逻辑）。
- **所有 `*.sh` 脚本仅限 Linux/macOS。** 需要 `chmod +x`。
- **`config/config.json` 已 gitignore**（含 API 密钥），请勿提交。
- **运行检查脚本前**，请确保工作目录是项目根目录：
  ```bash
  cd BallonsTranslator-lite
  python scripts/verify.py
  ```
- **pytest 只跳过用例明确声明的可选环境**。收集或运行报错会使全量门禁失败。
- **`manifest.json` 是 `generate_manifest.py` 的产物**，不要手工改；发版流程里记得重新生成。
