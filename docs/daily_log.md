# 每日开发日志

> 记录**仓库层面**的改动（功能增删、远端分支变动、规范调整）。**主要读者是 AI**（用户基本不看），按**可检索**写、不按可通读写。每次在对应日期末尾写入，每条之间用 `---` 分隔：

```markdown
### <一句话标题：改了哪 + 关键符号名/配置字段名/D 编号>   ← 标题里带检索键，供 grep
**摘要：** 问题 → 做法与理由（2~4 句，写决策不写实现细节）
**涉及文件：** `路径`、`路径`                            ← 最常用的检索键，必填
```

> 可选再补一行 `**验证：**`（真机实测／测量类证据，或值得钉住的回归）与一行 `**遗留：**`（有意留开、已知不做的事）。**细节不写在这里**：设计决策写进 `docs/技术实现/`、就地约束写进代码注释、实现过程写进 commit body（本仓库 commit 已相当详细）——同一件事不要在四处各写一遍。长度参考**一条 4~8 行**，动辄 30~60 行的长段落既是反面教材、也让 grep 到的人被迫整段读完。踩坑细节、方案草稿与跨代理交接留在各代理侧的私有记忆（见 `AGENTS.md` 的「多代理协作」一节），不进仓库。
>
> 仅保留最近 3 天的记录（超出窗口的日期节由 `scripts/trim_daily_log.py` 在提交时经 pre-commit 钩子自动清理，无需手工维护）；被裁掉的日期节仍完整留在提交历史里，用 `git log --grep <关键词>`／`git log --follow -p -- docs/daily_log.md`／`git show <rev>:docs/daily_log.md` 回查。

## 2026-12-01

### 标签体系收敛为 `ocr_low_conf`，退役人工标签/待办队列与左栏翻译准备

**摘要：** 只保留 OCR 低置信度程序标签（数据 + 可关徽标）；人工待办、手写/拟声指示、误识别筛选器、两个待办队列与误识别批量删除整体删除，工作台只剩合并与简单背景修复。左栏常驻翻译准备侧栏拆除，准备页移回 Tools 工具窗口；术语/剧情引擎与翻译器注入不动。
**涉及文件：** `utils/block_tags.py`、`utils/block_actions.py`、`ui/workbench_tasks.py`、`ui/glossary_agent_panel.py`、`ui/mainwindow.py`、`ui/mainwindowbars.py`、`ui/context_menu_config.py`、`ui/configpanel.py`、`docs/技术实现/AI辅助功能_设计与实现.md`
**验证：** `verify.py --full` 全绿；旧工程里的历史标签读取时忽略、原样保留。
**遗留：** 无（修订模式 `revise` 的管线分支已一并退役，见该条对应提交）。

---

## 2026-12-02

### lite-v1.1.0 发版：气泡全链路、PaddleOCR-VL 1.6 与标签体系收敛

**摘要：** 把 `lite-v1.0.0` 以来的约 60 个提交按主题收成 4 个提交（修复 / 1.6 / 气泡 / 标签收敛），版本号 `pyproject.toml` 升到 1.1.0，发版说明覆盖整个区间而不是只写工作分支增量。气泡链路＝Koharu 检测 + `BubbleShape` 轮廓排版 + 锚点编辑；1.6 退役 For-Manga 并自动迁移旧配置。
**涉及文件：** `pyproject.toml`、`docs/发版说明_lite-v1.1.0.md`、`manifest.json`
**验证：** `verify.py --full` 全绿；`manifest.json` 在发布提交后重新生成。

---

## 2026-12-04

### 智能体文档审计：AGENTS.md 41,479→4,607 B，规则移入 verify 默认门禁

**摘要：** 盘点 33 篇 docs 与根指令，把 i18n 调用形状、原生输入控件、配置字段、文档行号/链接移入自动检查，删掉复述代码与既有机制的 27 KB 文件表。18 次盲法消融（A 完整 / B 领域 / C 最简）自动化均 18/18，独立评判 Δ(A−C)=1.0 未达预注册的 2.0，故只保留最小根指令与判断性约束；完整文档的 T1 token 中位数约为最简条件的 2 倍。
**涉及文件：** `AGENTS.md`、`scripts/check_i18n_syntax.py`、`scripts/check_widget_usage.py`、`scripts/check_docs.py`、`scripts/verify.py`、`ui/mainwindow.py`、`ui/module_manager.py`、`docs/技术实现/智能体文档审计_报告_2026-12-04.md`
**验证：** `verify.py` 全绿；新检查抓出并修复 3 处提取不到的 tr 调用与 4 个失效相对链接。

---

