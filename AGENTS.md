# AGENTS.md

> 唯一每轮自动注入的指令，只留「自动化抓不到、不写就会做错」的内容。
> 能由脚本/测试保证的规则不在本文件重复：动手前跑 `scripts/verify.py`，失败会指出哪条契约破了。
> 架构与文件地图按需读 `docs/项目概述.md`；设计与实测数字在 `docs/技术实现/`，不要搬进本文件。

## 项目

漫画/图片翻译工具，五阶段管线：检测 → OCR → 翻译 → 修复 → 渲染。主界面为 PySide6 + Qt Quick/QML（`qml/` + `ui_qml/`）；legacy PyQt6 模块与 QtWidgets 界面冻结保留为 worker/参考层（不排期删除），不再新增外观/交互。
减法导向 fork：不加未被要求的功能；交互路径越短越好；优先复用已有方案。
UI 风格紧凑克制、信息清楚；禁止 emoji 当图标/按钮/状态，用纯文本或统一 SVG；分组/密度/状态口径见 `docs/基础速查/打包控件功能使用说明.md`「统一视觉约定」。

## 环境与校验

- Python：`./ballontrans_pylibs_win/python.exe`
- 统一入口：`./ballontrans_pylibs_win/python.exe scripts/verify.py`
  （步骤与参数以脚本自身为准；发版门禁加 `--full`，手动分步命令见 `scripts/README.md`）
- 可执行门禁统一由 verify 拦截，不在此复述；本文件只保留脚本/测试抓不到的判断性约束。

## 判断性约束（自动化抓不到）

- 批量写回只走 `ui/batch_ops.py`；批量备份只走 `utils/batch_versions.py`。工作台界面不写几何、不碰 `proj.pages`、不绕开 batch_ops；验收判据是 `utils/block_actions.py::page_data_needs_sync` 为假。
- 区域再检测的落点判据是几何启发式，改动必须过本地回归台 `scripts/region_redetect_order.py`（无 CI，不会自动跑）。
- 带权重的成包模块必须声明 `download_file_list` 逐条 `save_files` 落盘路径与 `model_package` 包描述（文件型包不声明 `dir`；`save_dir` 字段不可用），见 `docs/技术实现/模型文件管理_设计方案_存档.md`。
- 改 `pcfg` 后显式 `save_config()`；只有 `closeEvent` 与 `ConfigPanel.hideEvent` 自动保存。
- 模块级翻译表在字面量定义处用 `QCoreApplication.translate("上下文", "...")`，不要 `self.tr(variable)` 间接查表。
- 删除文件前先在 `scripts/audit_registry.json` 登记 `deprecated`。
- 画布取色只走 `ui/canvas.py::enter_color_sample_mode`；不要再往侧栏塞自绘取样视图（`ui/workbench_preview.py::_PreviewCanvas` 只服务审批预览）。
- 全局样式库是纯模板存储，绝不自动应用到块（`utils/global_styles.py`）。
- QML 是唯一维护界面（`qml/` + `ui_qml/`）：上游 UI 语义在 QML 重写并过 `scripts/ui_parity.py`、`ui_qml/main_window_demo.py --smoke` 与 `ui_qml/compat_regression`；共享算法/模块改动合入 legacy/shared，不为 legacy QtWidgets 界面新增外观/交互；legacy UI 冻结保留作 worker/逐画面 parity 参考，不排期删除（旧界面基线另存本地分支 `backup/legacy-ui`）；做 QML 任务时默认只在 `qml/` 与 `ui_qml/` 内搜索定位，legacy 界面文件仅按需打开，大文件先按符号查行。`ui_qml/` 只导入 PySide6，不把 qtpy/PyQt6/QtWidgets 拉进 QML 进程；`utils/shared` 等由 QML 共用的模块按现有 PySide6 兼容路径使用。
- 工作台/预览/批量的产品口径见 `docs/技术实现/AI辅助功能_设计与实现.md`，不要凭直觉改默认行为。

## 文档

- 全部放 `docs/`，文件名中文化；设计与实测数字写进 docs。
- 引用文件用仓库相对路径，引用符号用 `路径::符号`；不写行号。`scripts/check_docs.py` 会校验路径、符号、行号、相对链接和脚本登记。
- 控件与设置页约定：`docs/基础速查/打包控件功能使用说明.md`；新增设置项路线：`docs/基础速查/新增设置项路线参考.md`；设置面板全貌：`docs/技术实现/设置面板概述.md`。
- i18n 细节：`docs/基础速查/i18n.md`；快捷键：`docs/基础速查/快捷键.md`；演示动画：`docs/基础速查/备注演示动画使用说明.md`。
- 上游兼容：`docs/技术实现/上游兼容策略_长期规范.md`、`docs/技术实现/反向移植_规范.md`。

## Git 与多代理

- 除非用户要求，否则不提交。用户说「完事/收工/收尾」＝按逻辑分批提交，**不推送**；明说「提交并推送」才推。
- 多代理交替时只暂存自己的文件（`git add <文件>`），不要 `git add -A` 把对方半成品卷进来；同一时间只让一个有写权。
- 提交信息中文直白，标题用 `fix(ui):` / `feat:` / `docs:` 前缀；不加 AI 署名；禁止 `--amend`；禁止 `push --tags`（tag 用 `git push origin vX.Y.Z`）。推送前可把同批次小提交用 `git reset --soft` 聚合成一个原子提交。
- 仓库内不留改动日志；改动记录由各代理侧私有记忆承担，踩坑细节与方案草稿也不要进仓库（本文件除外）。

## 测试观

只钉会动的契约（用户实测缺陷、静默失效的协议）；结构定型后不再变的东西不要断言。默认跑 verify；要加用例就在既有文件补一两行。
