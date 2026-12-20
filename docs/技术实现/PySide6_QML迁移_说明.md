# PySide6 + Qt Quick 迁移测试树（Phase 1）

> 分支：`spike/pyside6-qml`（独立 git worktree `D:\ruanjian\BallonsTranslator-lite-qml`，基线 `work/progress-20261014`）。
> 目标：在不破坏现有 PyQt6 主程序、不触碰 `modules/` 的前提下，验证 PySide6 + Qt Quick / QML 能否承接设置窗口等独立界面，并为后续迁移画布、主窗口外壳建立样本。
> 上游调研结论与约束见 `docs/技术实现/UI技术栈调研_项目概况.md`：**坚持原生桌面、禁用 Web/WebView 前端**。

## 1. 当前已落地

| 路径 | 职责 |
|------|------|
| `qml/Ballons/Theme/Theme.qml` | QML 唯一 design-token 单例；全部颜色、间距、圆角、字号、控件高度由它转发 |
| `qml/components/` | `AppButton`、`AppCheckBox`、`AppComboBox`、`HelpBadge`、`SectionCard`、`SettingRow`、`PlaceholderPage` |
| `qml/pages/InterfacePage.qml` | 设置 → 界面页：外观（主题/深色/动画）+ 画布复选项，已接真实配置 |
| `qml/SettingsWindow.qml` | 独立设置窗口骨架：左侧 `NavItemModel` 导航 + 右侧页面区 |
| `qml/assets/icons/` | QML 图标母版（**纯白** SVG，供 `MultiEffect` 着色） |
| `ui_qml/theme_bridge.py::ThemeBridge` | 读取 `config/themes.json`（4 套内置主题）与 `utils/design_tokens.py`，向 QML 暴露 `QColor`/尺寸属性 |
| `ui_qml/settings_controller.py::SettingsController` | 包装真实 `utils.config.pcfg` 的 QML 边界：只读属性 + `@Slot` 写回 + `save_config()` |
| `ui_qml/nav_model.py::NavItemModel` | 设置导航的 `QAbstractListModel`（标题复用现有 `ConfigPanel` 翻译上下文） |
| `ui_qml/app.py::create_qml_app` | 纯 `QGuiApplication` + `QQmlApplicationEngine` 入口；注册 3 个 Python 单例 |
| `ui_qml/smoke.py::main` | 离屏/窗口渲染冒烟：4 套主题切换、控制器↔QML 绑定、占位页、零 QML 警告 |
| `ui_qml/gen_qmltypes.py::generate` | 生成仅用于 `pyside6-qmllint` 的类型元数据（`ui_qml/qmllint/`） |
| `ui_qml/lint_qml.py::main` | qmllint 入口，当前 10 个 QML 文件 0 error / 0 warning |

当前只把「界面」页做完整；其余导航页显示占位页。`SettingsController` 已接主题族、深色模式、动画帧率、画布适配、序号徽标、标签徽标、溢出裁剪、拖动时显示装饰 8 项真实 `pcfg` 字段。

## 2. 迁移约束与已踩到的坑

- **单进程不混用 PyQt6/PySide6**：`ui_qml/` 新代码只从 `PySide6` 导入（`QtCore`/`QtGui`/`QtQml`/`QtQuick`/`QtQuickControls2`），入口用 `QGuiApplication`，不导入 `QtWidgets`/`qtpy`。旧主程序仍保持 PyQt6，测试树独立 venv 只装 PySide6。
- **必须设 Basic 风格**：Windows 默认原生 Qt Quick Controls 风格拒绝自定义 `background`/`indicator`/`contentItem`（会刷 `does not support customization of this control` 警告）；`ui_qml/app.py::create_qml_app` 在首次加载前设置 `QQuickStyle.setStyle("Basic")`。
- **QML 导入不能省**：`Settings`、`NavModel`、`ThemeBridge` 是 `Ballons.Backend` 单例，每个用到它们的 QML 文件都要显式 `import Ballons.Backend 1.0`，否则运行时 `ReferenceError`。
- **QML 属性名不要以 `on` 开头**：`Theme.onAccent` 在 QML 侧绑定得到无效值，导致 MultiEffect 着色色变成黑色；改为 `inverseText`（对应主题变量 `@inverseTextColor`）。
- **MultiEffect 图标着色需要纯白母版**：实测 Qt 6.11 的 `MultiEffect.colorizationColor` 与源图像 RGB 相乘，直接加载旧 `icons/*.svg`（已经是 `#1f1f1f` / `#8a8a8a`）会得到过暗的颜色。QML 侧改用 `qml/assets/icons/` 的纯白 SVG + `MultiEffect(colorization: 1.0, colorizationColor: Theme.*)`，不再原地改写图标文件。后续正式迁移需统一提供白色母版或图标 Provider。
- **离屏软件渲染不会画 MultiEffect**：`QT_QPA_PLATFORM=offscreen` + `QT_QUICK_BACKEND=software` 下勾选/箭头会缺失；`ui_qml/smoke.py` 的默认离屏模式只验布局、主题色与绑定，视觉验收用 `QT_QPA_PLATFORM=windows` 跑真实 RHI 后端（125% 缩放下截图正常）。
- **列表用 `QAbstractListModel` 增量模型**：导航由 `NavItemModel` 提供 `key`/`title`/`kind` 角色，不用整列表属性；后续文字块/设置项列表沿用。
- **单向数据流**：QML 只读 `Settings.*` 属性并在用户动作里调用 `Settings.set*()`；不使用 `setContextProperty` 散布全局对象，统一 `qmlRegisterSingletonInstance` 且在 `QmlAppContext` 中持有强引用。
- **翻译复用现有上下文**：界面页字符串通过 `qsTranslate("ConfigPanel", "...")` / `qsTranslate("TitleBar", "Dark Mode")` 复用 `translate/zh_CN.qm` 里已有译文；占位页文案暂未入 `.ts`（落页时再按需补 QML 上下文）。
- **delegate 访问外层 id**：`SettingsWindow.qml` 与 `AppComboBox.qml` 加 `pragma ComponentBehavior: Bound`；导航 delegate 使用 `required property`，避免 qmllint 的 unqualified 警告。
- **qmllint 识别 Python 单例**：`ui_qml/gen_qmltypes.py` 通过 Qt metaobject 生成 `ui_qml/qmllint/Ballons/Backend/backend.qmltypes`，qmldir 需 `depends QtQuick` 且 Component 带 `prototype: "QObject"`，否则 `QColor` 属性会报 unresolved-type。

## 3. 环境与验证命令

独立 venv 放在测试树外（不污染主仓库 `ballontrans_pylibs_win`，也避免 `check_audit` 扫到第三方包）：

```bash
cd D:/ruanjian/BallonsTranslator-lite-qml
# 重新创建环境时：
#   <python3.12> -m venv D:/ruanjian/BallonsTranslator-lite-qml-env
#   D:/ruanjian/BallonsTranslator-lite-qml-env/Scripts/python.exe -m pip install \n#       "PySide6==6.11.3" numpy pillow opencv-python-headless requests natsort
QML_PY=../BallonsTranslator-lite-qml-env/Scripts/python.exe
$QML_PY -m ui_qml --lang zh_CN
$QML_PY -m ui_qml.gen_qmltypes
$QML_PY -m ui_qml.lint_qml
QT_QPA_PLATFORM=windows $QML_PY -m ui_qml.smoke --out-dir tmp/qml_spike_hw
$QML_PY -m ui_qml.smoke --out-dir tmp/qml_spike
```

- `python -m ui_qml` 支持 `--lang zh_CN|English`、`--theme antheia|eva`、`--dark`、`--no-persist`；默认持久化仍走 `utils.config.save_config`。
- 已在真实 Windows 平台做过的交互验证：`QTest.mouseClick` 勾选深色模式 → `SettingsController`/`pcfg`/`ThemeBridge` 全链路切换；主题下拉展开 → 选中 EVA → 主题族与界面同步变化，QML 警告为 0。

## 4. 下一步（待用户确认后推进）

1. **设置窗口剩余页**：按 `ui/configpanel.py` 逐页拆 Controller（先把页面状态/配置读写抽到纯 Python，再让 QML 绑定），保持 `pcfg` 单一数据源；优先 Models / Pipeline / Shortcuts / App 这些独立状态少的页。
2. **画布与富文本**：保留 `ui/text_engine/` 排版/渲染实现。QML 画布用选框/句柄/参考线的原生 GPU 节点；单个文字块最终渲染经 `QQuickPaintedItem` 或 `QQuickImageProvider`/`QSGSimpleTextureNode` 贴图；拖拽/缩放/旋转过程坐标留在 QML，松手才提交 Python 撤销栈；大图 `Image` 设 `asynchronous`/`mipmap`/`cache: false`。
3. **主窗口外壳**：无边框窗口用 `Qt.FramelessWindowHint | Qt.Window` + `Window.startSystemMove()` / `startSystemResize()` 获得 Windows Snap；先独立窗口、再替换侧栏/面板，避免长期混用 `QQuickWidget`。
4. **图标与主题管线**：统一白色母版图标 + `MultiEffect` 着色；主题切换只改 `ThemeBridge` 状态，QML 绑定自动刷新并保留 `ColorAnimation`。
5. **`modules/` 保持零 Qt 依赖**：UI 状态全部经 Python Controller 进出，保障与上游算法/格式同步。
