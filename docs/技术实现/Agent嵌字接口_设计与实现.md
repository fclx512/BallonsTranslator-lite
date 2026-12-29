# Agent 嵌字接口 · 设计与实现

> 面向外部 Agent 的 headless 嵌字工作流：读原工程、写独立工作目录、产出可人工审校的工程副本。
> CLI 入口：`tools/agent_typeset.py`；核心实现：`ui_qml/agent_typeset.py`。

## 1. 目标与边界

- **原工程只读**：Agent 不修改来源工程，所有编辑落在工作目录的稀疏草稿 `draft.json`。
- **结果需人工审校**：`apply` 只写新目录，产出标准 Ballon 工程副本，附 `.ballon_ai_draft.json` 元数据与 `AI_REVIEW.md` 交接说明，由人通过普通打开文件夹/项目流程继续编辑。
- **三层检查**：确定性 QA（几何、对比度、断行风险）→ Agent 视觉审阅并填写 `review.json` → 人工审校。
- **机器检查作答，人作取舍**：不追求嵌字质量全自动达标；Agent 至少要走完检查流程、处理或明确挂起明显问题（缺译、超框二次折行、孤字/孤标点、过粗描边、待人工项）。
- **手动边界**：气泡轮廓、效果栈、逐段富文本、拟声词字体、底图修复残留留给人工，不在 CLI 可编辑字段内。

## 2. CLI 与工作循环

运行环境需带 PySide6（QML 虚拟环境 Python）；脚本自身会引导仓库根目录。

```text
python tools/agent_typeset.py guide                 # 查询完整操作协议与 review 契约（JSON）
python tools/agent_typeset.py prepare <source_dir> -w <workspace> [--name NAME] [--copy-originals]
python tools/agent_typeset.py package <proj> -w <work>
python tools/agent_typeset.py inspect -w <work>     # 页面总览 + attention 裁剪 + review.json 模板
python tools/agent_typeset.py edit -w <work> patch.json
python tools/agent_typeset.py fit -w <work> [--consistent]
python tools/agent_typeset.py render -w <work>      # 可选：重渲染草稿页
python tools/agent_typeset.py crop -w <work> --items 0:2,0:3
python tools/agent_typeset.py inspect -w <work> [--crops flagged|all|none]
python tools/agent_typeset.py qa -w <work>
python tools/agent_typeset.py review -w <work>      # 校验 review.json
python tools/agent_typeset.py propose -w <work> --note "..."
python tools/agent_typeset.py apply <proj> <work>/proposal.json --dest <review>
python tools/agent_typeset.py fields [names...]     # 按需查询可编辑字段契约
```

命令输出恒为单个 JSON 对象；失败时 stderr 输出 `{"ok": false, "error": ...}` 且退出码 1。`fields` 与 `guide` 不初始化 Qt。

`build_package` 会建立页哈希快照；来源工程在快照后被改动会直接拒绝后续命令，须重新 `package`。`package` 还会清理旧的 `qa.json`、`proposal.json`、`review.json` 与 `inspect/`。

## 3. 检查流程与 review 闸门

### 3.1 确定性检查（qa / attention）

`run_qa` 在既有 overflow、out_of_bounds、overlap、font_size_cv、low_contrast、font_small_vs_source、tiny_font 之外，新增需 Agent 逐项处理的 attention 项（issue 带 `ack_required: true`）：

| code | 判据 | 落点 |
|---|---|---|
| `ocr_low_conf` | 管线 OCR 在块上留下 `ocr_low_conf` 标签，需放大原图核对源文 | 块级 |
| `missing_source` | 块没有任何源文，需看裁剪图确认漏检或删除 | 块级 |
| `missing_translation` | 有原文但没有译文与 rich_text | 块级 |
| `source_untranslated` | 译文去除空白后与原文相同（原文长度 > 1） | 块级 |
| `orphan_line` | 显式换行中某行仅 1 个字符，或仅 1–2 个标点/符号 | 块级 |
| `line_rewrap` | 显式换行的某一行自然长度超出块框（横排按宽、竖排按高），渲染器会二次折行 | 块级 |
| `heavy_stroke` | `stroke_width > 0.3`（字号倍数，非像素） | 块级 |

可编辑的 `source` 字段对应工程块 `text`（换行分隔行），写入时会清掉该块的 `ocr_low_conf` 程序标签；OCR 核对通过放大 `crop` / `inspect` 原图裁剪后修正 `source`，再校对翻译与断行。

`inspect_work` 生成：

- `inspect/overviews/<页序号>.jpg`：原图与当前渲染并排（限制最大高度 1400，用于看整体版式与风格）。
- `inspect/crops/<页序号>_<块序号>.png`：`原图 | 清理底图 | 当前成品` 三联裁剪；默认只覆盖有 attention 的块，`--crops all` 覆盖全部块（含空源文块，便于 OCR 目检）。
- `inspect` 目录下的 `manifest.json`：逐页块摘要、attention 清单与裁剪路径。
- `review.json` 模板（若同 base_hash 的 review 已存在则保留）。

### 3.2 Agent 审阅记录（review.json）

`review.json` 位于工作目录，结构由 `validate_review` 校验：

- `type`: `"typeset_review"`；`base_hash` 与 package 一致。
- `pages`: 覆盖 package 内全部页，逐页 `reviewed: true`；可写 `notes`。
- `findings`: 数组，每项 `{ref, category, severity, issue, action, code?}`：
  - `ref`：`页序号:块序号`（如 `0:2`）。
  - `category`：`ocr`、`translation`、`line_break`、`style`、`layout`、`cleanup`、`other`。
  - `severity`：`obvious`（明显错误）或 `minor`（改进点）。
  - `action`：`fixed`（已在草稿修掉）、`accepted`（有意保留）、`needs_human`（留待人工）。
  - `code`：可选，对应 attention code；用于认领自动标记。

闸门规则：`propose` 先调用 `validate_review`。所有页必须 `reviewed: true`；当前仍存在的每个 attention 必须被一条同 ref（且 code 相同或省略 code）的 `accepted`/`needs_human` finding 认领，否则即使 `action = fixed` 也会因“标记已修但问题仍在”被拒。已修掉的问题不需要再记录。

审阅要求（写入 `agent_guide` 与 docs）：

1. 逐页看 overview；对每个 attention 看裁剪图，必要时用 `crop` 放大任一可疑块；OCR 阶段用放大原图逐块核对 `source`，修正 `ocr_low_conf`/`missing_source` 与漏检块。
2. 检查译文完整性、翻译断句与孤字/孤标点、超框；检查字号一致性、描边粗细、对比度、对齐与竖排方向；检查重叠、底图残留。
3. 对明显错误先修正参数，再在 `review.json` 记录结果；无法满意处理或超出 CLI 能力边界的记 `needs_human`。

### 3.3 检查能力边界

- `line_rewrap`/`orphan_line` 只检查 `translation` 的显式 `\n` 且块没有 `rich_text` 的情况；自然换行留下的孤字、审美、语气、气泡轮廓贴合仍需看 overview/crops。
- 样式主观问题（字体气质、描边是否合适）不做自动判定，由 Agent 目检并记录。

## 4. 工作目录与人工接手

`prepare` 按统一规范一次建好任务目录（原图目录或已有工程均可作为来源）：

```text
<workspace>/
  <name>/              # Ballon 工程：原图 + imgtrans_<name>.json（已有工程的 inpainted/mask 一并带入）
  <name>_ai_work/      # package、draft、inspect、render、crops、qa、review、proposal
  <name>_ai_review/    # 预留给 apply 的标准工程副本（由 apply 创建，打开此目录）
```

- 原图放置：`<name>/` 顶层保存原图，符合 Ballon 工程约定；`prepare` 优先用同卷硬链接搬运，跨卷或 `--copy-originals` 时退回复制。`apply` 生成审校副本时对顶层原图同样优先硬链接，`inpainted/`、`mask/` 与工程 JSON 正常复制，避免审校时误改来源工程。结果 JSON 返回 `originals_linked`、`originals_copied`。
- 来源目录只读，工作区不得建在来源目录内部；`prepare` 若发现来源是已有 Ballon 工程（`imgtrans_*.json`），会保留已有块、当前页与修复层，只把 `directory` 改写为新工程目录并清理旧 AI 交接文件。
- 工作目录内容可追溯检查过程；人工验收后可删除，不影响审校副本。
- 审校副本是标准 Ballon 工程：顶层原图 + `imgtrans_<name>_ai_review.json`，并附：
  - `AI_REVIEW.md`：来源工程、变更摘要表、Agent findings（待人工/已接受/已修复）、逐页备注、QA 提醒与接手步骤；
  - `.ballon_ai_draft.json`：仅作来源/工作目录元数据（`project_json`、`requires_human_review`、`source_project`、`base_hash`、`work_dir`、`review_report`、`note`），不参与打开流程。
- 人工接手：直接用 Ballon 的 **Open Folder ...**（或 **Open Project ...**）选中审校副本目录，按普通工程编辑保存；不设独立 AI 菜单，不接撤销栈，不做逐块审阅面板。
- `apply` 校验页哈希与字段 before；来源工程已变化时拒绝并提示重新 `package`，避免覆盖人工改动。
- 限制：`prepare` 从纯图片目录只能生成带页图与空块列表的工程骨架；检测/OCR 后才有可排版的文本块，需先由现有管线/已有工程产出块数据。

## 5. 继续改进方向

- 在 `qa`/`inspect` 补充自然换行的孤字检测、样式离群检测（字号/描边/对齐跨块离群）、译文长度与气泡面积比等；优先保持高精度、低误报，避免让 review 认领变成噪声。
- 将同一份 `agent_guide` 契约输出给 HTTP/MCP 适配器；当前只做 CLI + JSON 文件，`tools/agent_typeset.py` 为唯一入口。
- 如需更接近人工嵌字的断句建议，可在 Agent 侧增加断句/重排的前置处理，或复用翻译侧结果；不在 CLI 内接外部模型。
- 拟声词字体匹配、底图修复残留质量不在本轮范围；由 Agent 在 `review.json` 标 `needs_human` 交给人工。
- 如需从纯图片目录一步到位，下一步可提供 headless 的检测/OCR/修复入口（依赖与环境需和 QML 进程分开），或让 `prepare` 直接消费已有工程。
