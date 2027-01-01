# Agent 嵌字接口 · 设计与实现

> 面向外部 Agent 的 headless 嵌字工作流：读原工程、写独立工作目录、产出可人工审校的工程副本。
> 运行时契约单源：`tools/agent_typeset.py guide`（可用 `guide --topic <section>` 按需取一节）。本文件只保留设计取舍、边界与实测记录，不重复抄写完整操作协议；两者不一致时以 `guide` 为准。
>
> CLI 入口：`tools/agent_typeset.py`（Windows 启动器 `tools/agent_typeset.bat`）；
> MCP 薄封装：`tools/agent_mcp.py`（`tools/agent_mcp.bat`）；预处理：`ui_qml/agent_preprocess.py`；
> 核心实现：`ui_qml/agent_typeset.py`。

## 1. 目标与边界

- **原工程只读**：Agent 不修改来源工程，所有编辑落在工作目录的稀疏草稿 `draft.json`。
- **结果需人工审校**：`apply` 只写新目录，产出标准 Ballon 工程副本，附 `.ballon_ai_draft.json` 元数据与 `AI_REVIEW.md` 交接说明，由人通过普通打开文件夹/项目流程继续编辑。
- **三层检查**：确定性 QA（几何、对比度、断行风险）→ Agent 视觉审阅并填写 `review.json` → 人工审校。
- **机器检查作答，人作取舍**：不追求嵌字质量全自动达标；Agent 至少要走完检查流程、处理或明确挂起明显问题（缺译、超框二次折行、孤字/孤标点、过粗描边、待人工项）。
- **手动边界**：气泡轮廓、效果栈、逐段富文本、拟声词字体留给人工，不在 CLI 可编辑字段内；块内底图残留可用 `repair` 重修，块外残留仍留人工。

### 1.1 端到端交互流程（人 / 外部 Agent / 主界面 / CLI）

角色分工：
- **人**：发起任务（来源、目标语言、页面范围、术语/风格偏好），在 QML 主界面审校精修，对 `needs_human` 作最终裁决。
- **外部 Agent**：读 `guide`，在工作区内驱动 CLI 与现有管线，只写草稿与审校副本，不改来源工程。
- **QML 主界面**：唯一人工界面；审校副本按普通工程用 Open Folder / Open Project 打开，不设独立 AI 菜单、不接撤销栈。
- **CLI**（`tools/agent_typeset.py`）：字段契约、QA、review 闸门、proposal 与 apply 落盘。
- **接入形态**：只维护 CLI 与 MCP 两种入口；MCP 薄封装同一份 `guide` 与命令契约，不生成按 Agent 宿主分散的说明文档。入口启动器先检查仓库根目录 `ballontrans_pylibs_win/python.exe`（缺失或不完整时直接给出下载/解压完整环境包的提示；开发工作树允许回退到相邻 QML venv，仅用于开发测试，发行包必须自带完整根目录环境），再自动定位带 PySide6 的 QML Python 或根目录管线 Python；用户只需在宿主配置一次 MCP。所有路径参数建议传绝对路径（相对路径以启动工作目录为基准，不同宿主可能不同）。

阶段：
1. **任务确认**：确认来源目录/已有工程、工作区、项目名、目标语言、页面范围与术语/风格约束。`prepare` 在目标已存在或工作区落在来源内部时拒绝。来源为纯图片目录时 `prepare` 只建空块骨架（`blocks=0`）并写入工作目录文档模板；随后调用 `preprocess <project_dir> -w <work_dir>` 在根目录管线 Python 中无界面执行检测/OCR 与修复（默认 `recognize,inpaint`，可加 `--translate` 或指定模块，隔离配置写入工作目录），无需先让用户在 GUI 里跑管线；遇到空白页/封面无块时允许 0 块，不应当作失败。
2. **翻译准备与多页前置门槛**：详见 §1.2。触发门槛为「页数 ≥ 4 或总块数 ≥ 20」（用户明确要求时小任务也执行）。QML 主界面已退役翻译资料对话框与运行管线的术语/剧情选项；外部 Agent 在工作目录维护人类可编辑文档并向用户确认拿不准的点，用户确认后才允许进入正式翻译与嵌字。
3. **翻译**：以 `source_preview`/`source_regions` 核对原文后 `edit` 写 `translation`（自动归一标点与省略号）。应用内翻译引擎对齐上游并精简交互；`AgentTranslator`、术语/剧情工作台与每页摘要/全局梗概注入已随 2027-01-01 退役清理删除，整书翻译由外部 Agent 承担，应用内只保留批量补译与审校纠偏（`翻译本句`/`翻译本页`，见 `docs/技术实现/AI辅助功能_设计与实现.md`）。进入嵌字前先自检译文完整性、术语与断句，明显错译先修。
4. **嵌字循环**：`package` → 每页看原图预览、分区证据与小拟声词拼图 → `edit`/`fit` → `qa` → `inspect` → 局部疑点 `crop` → 填 `review.json`（逐页 reviewed、attention 认领、已修/接受/待人工）→ `review` → `propose` → `apply` 到新审校副本。改过框几何后刷新 `crop --regions`。
5. **人工审校**：`apply` 生成 `<name>_ai_review/`（标准工程 + `AI_REVIEW.md` + `.ballon_ai_draft.json`）。人直接打开，先读 `AI_REVIEW.md` 的变更摘要、findings、待人工项、QA 提醒与接手步骤，再按普通工程编辑保存；`.ballon_ai_draft.json` 仅作来源元数据。纠偏用 QML 的「翻译本句」「翻译本页」：自动读取当前页/相邻页上下文与工作目录的 `glossary.md`/`synopsis.md`/`brief.md`（经 marker 的 `work_dir` 定位），每块给 1–4 个候选译文及理由；「翻译本句」在右栏文本卡内联显示，「翻译本页」用画布内独立浮层列承载（不盖右栏），暂存候选显式应用后走统一撤销栈，关闭窗口视为丢弃暂存改动并先弹确认。
6. **回流**：人工保存后的审校副本可作为下一轮 `prepare` 的来源工程（保留已有块、当前页与修复层），使用新工作区与新项目名，不原地覆盖旧审校副本；工作目录在人工接受后可删除。

人机检查点：
- **开始前**：只确认会改变结果且无法从上下文推断的事项（来源、目标语言、页面范围、输出位置/项目名、术语与风格）；用户已说明的不再追问。来源 `blocks=0` 时直接按规范运行 `preprocess`，无需停下询问用户。
- **多页门槛**：满足「页数 ≥ 4 或总块数 ≥ 20」时，必须先完成梗概/术语表/问题清单并向用户确认，未确认前不得进入正式翻译、批量嵌字或 `apply`。
- **过程中**：仅在确需人裁决处提问（专名/固定译名、原文不可辨或 OCR 误读、拟声词与效果字取舍、是否扩范围），一次合并提问；其余按规范自行处理或记 `needs_human`，不逐块打断。用户修改工作目录文档后，重新读取以文件为准。
- **交付时**：`apply` 只新建审校副本，可直接执行；交付汇报给出 `review_dir` 与 `work_dir` 路径、页/块与跳过统计、`needs_human` 清单、QA 警告、`AI_REVIEW.md` 位置及下一步，随后停止改文件等人工审校或下一轮指令。
- **人工入库**：所有 AI 产出先落草稿与审校副本；来源工程始终只读；人工在审校副本中保存是最终入库动作。

边界（CLI 不做的）：拆/并/删块与标签改写、气泡轮廓（`bubble_shape`/`bubble_group`）、效果栈、逐段富文本样式、拟声词字体由人工在 QML 主界面处理或记 `needs_human`；块内底图残留用 `repair` 重修（§2），块外残留仍记 `needs_human`；Agent 不得清空 `rich_text`/显式 `\n` 或覆盖样式字号（§4.1）。

### 1.2 AI 工作目录文档与多页前置门槛

`prepare` 会在工作目录写入下列文档模板（`brief.md` 的确认状态为「未确认」，`glossary.md` 带标准表头），Agent 填充后由人类直接编辑；不写项目 JSON 或 `pcfg`，不另存第二份机器格式术语真值：
- `glossary.md`：术语表，Markdown 表格，表头 `| 原文 | 译名 | 备注 |`，每行一个词条，备注可空；用户直接改文件后，Agent 在翻译、嵌字与 `apply` 前重新读取并以文件为准。
- `synopsis.md`：全书/分章梗概、角色关系、称呼与语气约定。
- `brief.md`：任务说明（来源、目标语言、页面范围、风格要求、已确认决定与确认状态）。
- `questions.md`：待用户确认的问题清单（编号、页块 ref、默认建议）；`decisions.md`：用户答复与确认记录。

多页前置门槛：
1. 满足「页数 ≥ 4 或总块数 ≥ 20」时，Agent 必须在正式翻译与嵌字前完成全书阅读，填充 `synopsis.md`、`glossary.md` 初稿与 `questions.md`（无固定术语写「无固定术语」，无问题写「无」）；
2. 在对话中向用户汇报主要角色/术语与拿不准的点（合并提问并附默认建议），用户可直接修改上述文档或口头回答；
3. Agent 把答复写入 `decisions.md`，并把 `brief.md` 改为 `确认状态：已确认`；未获得明确确认前不得进入正式翻译、批量嵌字或 `apply`；
4. `propose` 会校验门槛：文档缺失、仍是模板占位内容或没有确认记录时直接报错并给出缺项，不生成 `proposal.json`；`prepare` 返回的 `workflow_gate` 会在门槛适用时提示 `gate_note`；
5. 小任务（低于门槛）可跳过梗概，但不确定点仍按 §1.1 提问规则处理。

## 2. CLI 与工作循环

入口先检查仓库根目录 `ballontrans_pylibs_win/python.exe`，缺失或缺少依赖时返回下载/解压完整环境包的提示；CLI 在带 PySide6 的 QML 运行环境中执行，`preprocess` 子进程使用根目录管线环境（PyQt6 + 模型模块），其他命令与 QML 解耦。端到端角色与阶段见 §1.1。

- Windows 启动器：`tools/agent_typeset.bat`（CLI）、`tools/agent_mcp.bat`（MCP stdio）。
- MCP：工具名 `typeset_<command>`（`typeset_guide`、`typeset_prepare`、`typeset_preprocess`、`typeset_package`、`typeset_show`、`typeset_edit`、`typeset_fit`、`typeset_render`、`typeset_crop`、`typeset_qa`、`typeset_inspect`、`typeset_review`、`typeset_propose`、`typeset_apply`、`typeset_fields`、`typeset_monitor`）；每个工具透传同一 CLI 子命令与 JSON 契约，`typeset_edit` 的 `patch` 可直接传对象或文件路径；失败时透传 CLI 的 `{"ok": false, "error": "..."}` 对象（不再二次编码为字符串）；默认超时 10 分钟、`typeset_preprocess` 为 1 小时，暂无进度通知/取消。MCP 的 `crop` schema 同时给出 `items`/`regions` 二选一约束。

```text
python tools/agent_typeset.py guide [--topic typesetting_norms|workflow|inspection|...]
python tools/agent_typeset.py <command> ...   # 命令顺序与参数以 guide --topic loop/workflow 与 --help 为准
```

命令输出恒为单个紧凑 JSON 对象（单行，压缩空白）；失败时 stderr 输出 `{"ok": false, "error": ...}` 且退出码 1（参数语法错误也由 CLI 转成同一 JSON 契约，退出码 1）；`qa` 顶层同样带 `ok: true`。`fields` 与 `guide` 不初始化 Qt（`fields` 为与其他命令对称也接受并忽略 `-w`）。`edit` 的 page key 必须是页文件名（`package.json` 的 `pages[].name`），不是页序号。为避免把整本工程灌回上下文，`show`/`qa`/`inspect`/`package`/`crop`/`review` 默认只返回前若干条列表项并带 `*_total`/`*_truncated` 与 `hint`；需要全量时加 `--full`，或读取 `qa.json`、`inspect/` 目录的 `manifest.json`、`package.json`。`edit` 默认只回显每个改动块的 `ref` 与 `applied` 字段值（最多 60 块，字符串截到 60 字），`fit` 默认只列字号/框发生变化的块（`font_size: [before, after]`、`lines`、变化后的 `xyxy`，最多 60 行）并把仅对齐变化的行计入 `alignment_only_rows`；`edit --full`/`fit --full` 返回完整块摘要/全部行。`show --brief` 以每块一行的紧凑形式（ref、原文、译文、方向、字号、框、attention code）列出全部块，不截断。`package` 另生成 `low_conf_sheets`（所有 `ocr_low_conf` 块的原图裁剪拼图，每张最多 16 块、label 为 `页序号:块序号`，默认 4 列，文件在 `<work>/preview/low_conf/sheet_NN.png`，包内与返回值列出 `refs`），供一次性核对低置信 OCR；确认是误检或重复碎片的块可用 `blocks --delete` 批量删除。`edit` 若把译文里的 `！？`/`……` 归一成 `⁉`/`…`，会在该块行上带 `normalized: {"translation": {"from": ..., "to": ...}}`（`--full` 同）。`crop --out` 在多个 ref 时按目录处理（每个裁剪一张 `<页序号>_<块序号>.png`）；`--source-sheet` 只产出单张拼图时 `--out` 可直接给 `.png` 文件路径，产出多张时会明确报错要求改传目录。

`preprocess` 在 `<work>/preprocess/config.json` 写入隔离配置（复制用户配置或生成默认配置，不修改 `config/config.json`），按阶段调用 `ui_qml/qml_pipeline_worker.py` 并汇总到 `<work>/preprocess.json`；支持 `--pages`、`--detector/--ocr/--inpainter/--translator`、`--source-lang/--target-lang`、`--cpu`、`--overwrite`、`--render`。`--stages` 默认 `recognize,inpaint`；`--translate` 要求配置了可用翻译器（未配置 `--translator` 时启动 worker 前明确报错；缺少可用 LLM Profile 时由 worker 返回明确错误）。阶段失败会写回报告并返回错误，已成功阶段的结果保留；选中页面确实无文字（封面/空白页）时允许 0 块并给出说明。

`blocks -w <work> --delete p:b,...` 删除误检/重复块；`blocks -w <work> --add <JSON>` 为漏检文字（气泡外手写体、被检测框裁掉的字）新建块（spec 字段：`page`（页文件名或页序号，也可用 `--page` 给默认值）、`xyxy`（必填，页面坐标内）、`source`、`translation`、`vertical`（缺省按高宽比）、`lines`（缺省为框矩形）、`label`、`font_size`、`alignment`、`bubble_layout`）。两者只改写 `prepare` 生成的工作区工程副本（`imgtrans_*.json`），随后重建 `package.json`、把草稿 override 按新块号重映射（被删块的 override 丢弃），并清空 `qa.json`/`review.json`/`proposal.json`/`inspect/`，所以改块后要重跑 `show`/`qa`/`inspect`/`review`。源工程目录不会被写入。`edit` 的 `lines` 字段可编辑文本行多边形（与 `xyxy` 一起改，行高提示和区域随之更新）。

`repair -w <work> --items p:b,... [--inpainter NAME] [--cpu]` 处理底图残留（页面蒙版漏掉的原文字迹）：`ui_qml/agent_typeset.py::repair_blocks` 用同一隔离配置机制生成 `task_mode: block`、`payload.mode: 3`（只修复）的 worker 任务，选中块取 **工程原始几何**（即原文字所在位置，而非 Agent 移动后的草稿框）；蒙版由画笔矩形工具同一套方法（`pcfg.drawpanel.rectool_method`：canny 泛洪 / 连通泛洪 / 既有蒙版）在该块窗口内生成；worker 以 `apply_inpaint_patches` 标志把补丁按蒙版合成到工作区工程的 `inpainted/<页>`（只取蒙版内像素，不覆盖窗口内其他已清理区域），并把同样的像素并入 `mask/<页>`，再标记该页 FIN_INPAINT。默认引擎 `lg_inpaint`，可指定 `lama_large_512px`、`patchmatch`、`qwen-image-2-1-turbo`；`qwen-image-2-1-turbo` 只在 CUDA 环境提供（CPU 模式或没有 CUDA 设备时 `preprocess`/`repair` 会在启动前拒绝，模型模块自身也拒绝非 CUDA 设备），且用跨进程排他锁串行化，不会与另一个重模型任务并行。通用修复先用低资源模型：`patchmatch` 系超低开销，适合干净纯色气泡；`lama_large_512px`/`lg_inpaint` 用于复杂背景；`qwen-image-2-1-turbo` 只留给难区（深色底反白字、线稿/网点/发丝上的手写体）。返回每页 `repaired`/`skipped` 与 `errors`；底图改变后应重新 `package` 刷新预览（草稿 override 保留）并用 `crop` 核对。这里的「工程副本」是 `prepare` 在工作区生成的工程目录（`<workspace>/<name>`，与原图目录分离），`repair` 只写它的 `inpainted/` 与 `mask/`，原始来源目录只读、不会被写入。

`build_package` 会建立页哈希快照；来源工程在快照后被改动会直接拒绝后续命令，须重新 `package`。`package` 还会清理旧的 `qa.json`、`proposal.json`、`review.json` 与 `inspect/`，并生成 `<work>/source_ocr.md`（本次打包页面的块号、方向、框 `xyxy`、原文、当前译文、attention 与 `source_outline_hint(advisory)`/`base_residue(advisory)` 提示）供 Agent 校对与翻译；返回值同时提供 `translated_blocks`（有译文/富文本的块数，兼容旧字段 `text_blocks`）、`source_outline_hints` 与 `base_residue_blocks`。

`package.json` 的每页 `source_preview` 指向带块编号的原图预览，`preview` 为当前项目预览；原图预览、成图缩略拼图和 `inspect` 总览的长边均不超过 1080 像素，不放大小图。`small_effect_sheets` 列出小拟声词原图裁片拼图及对应 `refs`，每张最多 16 块，可跨页。候选限于标为 `onomatopoeia`、无气泡轮廓、未嵌字、与非拟声框的重叠面积小于自身面积 20% 的有效框，以页长边 1080 像素换算后，框长边至多 64 像素。只归并图像证据，保留所有块及原编号；未命中的框仍可通过 `crop` 查看原尺寸局部。`render/pages` 保留全分辨率成图。

`source_regions` 进一步按文本框分布自动生成阅读证据：每页排除 `onomatopoeia`，在页边界内取有效文本框，以短边 9% 为邻接距离、最多 8 块为一组，组框长边不超过 `max(1080, 短边 × 0.60)`；按该组外接框加至少短边 5.5% 上下文裁切原图，输出长边不超过 1080 像素的 PNG。每项记录 `path`、`page`、`page_index`、`refs`（本组目标框）、`visible_refs`（画面中可见的上下文框）与 `region`。`refs` 的并集覆盖页内全部有效文字框且不重复；越界无法裁切的框列在 `skipped_region_blocks`。改过框几何后用 `crop --regions` 刷新 `regions/`，它不改变 `package.json` 或工程块。分区仅依据几何与相邻关系，不识别气泡语义，也不自动拆合 OCR 文本；相邻对话同图供视觉核对串句与拆框。

## 3. 检查流程与 review 闸门

### 3.1 确定性检查（qa / attention）

`run_qa` 在既有 overflow、out_of_bounds、overlap、font_size_cv、low_contrast、font_small_vs_source、tiny_font 之外，新增需 Agent 逐项处理的 attention 项（issue 带 `ack_required: true`）。`low_contrast` 的底图亮度在**译文实际落笔的字形像素下方**采样（`ui_qml/agent_typeset.py::_backdrop_levels`，取 p10/p25/p50/p75/p90，以 p25 判定；无字形像素时退回墨迹包围盒），不再用整个块矩形——气泡边框与椭圆外的画面曾让白底黑字被误判成黑底黑字；`stroke_width > 0` 时把实际描边色计入可读性。对比度 < 1.3（实际不可见）记为硬失败，1.3–2.0 为警告，深底黑字附带把 `frgb` 调亮的 `hint`。`overlap` 按渲染墨迹包围盒判交（同一气泡被拆成多块时矩形重叠但文字不碰，不再告警）；`font_small_vs_source` 在块字号已等于工程样式字号时不再告警。

| code | 判据 | 落点 |
|---|---|---|
| `ocr_low_conf` | 引擎分数低于阈值（带 `score`），或确定性文本异常规则命中（带 `reasons`：行首 `ー` / `ー・` / `・・・` / `…・` / 全尺寸假名代替拗音小假名如 `じや`），需放大原图核对源文。导入/旧工程的块没经过 OCR 时的规则 pass，`package` 会对其原文再跑一遍规则（`origin: text_rule`） | 块级 |
| `missing_source` | 块没有任何源文，需看裁剪图确认漏检或删除 | 块级 |
| `missing_translation` | 有原文但没有译文与 rich_text | 块级 |
| `source_untranslated` | 译文去除空白后与原文相同（原文长度 > 1） | 块级 |
| `orphan_line` | 显式换行中某行仅 1 个字符，或仅 1–2 个标点/符号 | 块级 |
| `line_rewrap` | 显式换行的某一行自然长度超出块框（横排按宽、竖排按高），渲染器会二次折行 | 块级 |
| `heavy_stroke` | `stroke_width > 0.3`（字号倍数，非像素） | 块级 |
| `abnormal_font_size` | 工程给该块的字号小得不可信（< 8px，如误填 1.0），需显式 `font_size` 后再 `fit`；`fit` 对这类块改用本页常见字号作上限 | 块级 |
| `orientation_mismatch` | 块带高瘦气泡轮廓（高 ≥ 1.4 × 宽）却仍是横排样式，且原文/译文含 ≥ 4 个 CJK 字符；源文多半是竖排（Koharu 偶尔把竖排气泡标成 `src_is_vertical=false`），先 `vertical=true` 再 `fit`，确认是有意横排的记 `accepted` | 块级 |

可编辑的 `source` 字段对应工程块 `text`（换行分隔行），写入时会清掉该块的 `ocr_low_conf` 程序标签；OCR 核对通过放大 `crop` / `inspect` 原图裁剪后修正 `source`，再校对翻译与断行。

`edit` 写入纯文本 `translation` 时复用项目的标点连字规则，将 `！？`、`！！` 等分别合并为 `⁉`、`‼`；连续省略号归一为一个 `…`。原文、显式断行和显式提供的 `rich_text` 保持原样。发生归一的块会在回执里带 `normalized`（原值与归一后值）提示。

`qa` 还会给出非闸门的 `source_outline_hint` 警告：复用 `utils/color_extract.py::extract_outline_hint` 的确定性双色分离，提示源图疑似有高对比描边；同一提示也写入 `package.json` 块字段、`source_ocr.md`（`source_outline_hint(advisory)`）与 `inspect/` 目录的 `manifest.json`。它不自动改 `stroke_width`，也不要求 `review.json` 认领。

`base_residue`（同样非闸门，`package` 块字段 + `source_ocr.md` 备注 + `qa` 警告，字段 `unchanged_lettering_ratio`/`lettering_pixels`/`leftover_pixels`）由 `ui_qml/agent_typeset.py::_attach_base_residue` 在原图与清理底图同一块框内比较：取框内暗/亮两色中带 9×9 邻域反差（另一色在窗口内）的像素，剔除填充块与线稿连通域（占框面积 > 8% 或细长比 ≥ 16 的轮廓/边框/速度线，`ui_qml/agent_typeset.py::_non_line_art`），文字色取原图与底图之间变化比例更大的一色，再算该色像素中未变化（灰度差 < 20）的比例。整块残留（比例 ≥ 0.55 且像素 ≥ 60）或局部残留（比例 ≥ 0.35 且残余像素 ≥ 400，如三列只擦掉两列）都会标出。判定只作提醒：手工工程常用线稿穿过框内，少数块会因底图残留线稿或擦除晕影误报，需 `crop` 核对后 `repair` 或记 `needs_human`。以 2027-01-01 三套工程实测标定：人工工程 A 段 89 块中 7 块标出（4 块全残、3 块局部残），Koharu 工程 142 块中 LG 底图 6 块、Qwen 底图 7 块（含 Qwen 未擦掉的省略号点），Koharu+LG 的 107 块无残留设计下为 0，ysgyolo+LG 的 196 块为 1（块边缘跨面板的局部残字）。

`inspect_work` 生成：

- `inspect/overviews/<页序号>.jpg`：原图与当前渲染并排，整张图长边不超过 1080 像素，用于看整体版式与风格。
- `inspect/crops/<页序号>_<块序号>.png`：`原图 | 清理底图 | 当前成品` 三联裁剪。默认不批量裁剪；`--crops flagged` 仅生成有 attention 的块，`--crops all` 生成全部块。
- `inspect` 目录下的 `manifest.json`：逐页块摘要、attention 清单与裁剪路径。
- `review.json` 模板（若同 base_hash 的 review 已存在则保留）。

### 3.2 Agent 审阅记录（review.json）

`review.json` 位于工作目录，结构由 `validate_review` 校验：

- `type`: `"typeset_review"`；`base_hash` 与 package 一致。
- `pages`: 覆盖 package 内全部页，逐页 `reviewed: true`；可写 `notes`。
- `findings`: 数组，每项 `{ref, category, severity, issue, action, code?}`：
  - `ref`：`页序号:块序号`（如 `0:2`）；整页级问题（未建块的手写字、整格漏检等）用 `页序号:*`。
  - `category`：`ocr`、`translation`、`line_break`、`style`、`layout`、`cleanup`、`other`。
  - `severity`：`obvious`（明显错误）或 `minor`（改进点）。
  - `action`：`fixed`（已在草稿修掉）、`accepted`（有意保留）、`needs_human`（留待人工）。
  - `code`：可选，对应 attention code；用于认领自动标记。

闸门规则：`propose` 先调用 `validate_review`。所有页必须 `reviewed: true`；当前仍存在的每个 attention 必须被一条同 ref（且 code 相同或省略 code）的 `accepted`/`needs_human` finding 认领，否则即使 `action = fixed` 也会因“标记已修但问题仍在”被拒（错误信息会一次性列出全部未认领的 `ref code`，并提示已核对无误的（如 OCR 规则命中）应写 `accepted`）。已修掉的问题不需要再记录。

审阅要求（写入 `agent_guide` 与 docs）：

1. 先读 `source_ocr.md` 的完整原文/译文表；OCR 低置信标签覆盖不完整（不少误读没有 `ocr_low_conf`），不能只靠标签判断。每页完整原图预览只看一次，用于确认布局与块编号；核对原文、译文和 OCR 串句/合并/拆框时看 `source_regions`（及小拟声词拼图），同一块无需重复打开整页；`small_effect_sheets` 为空说明检测器未标记拟声词，仍需看原图/裁剪。只有分区图仍无法判定时，才用 `crop --items` 或全分辨率三联裁剪。逐项处理 attention，再逐页看排版总览。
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
- 纯图片来源：`prepare` 先生成带页图与空块列表的工程骨架，再运行 `preprocess`（headless 检测/OCR/修复，可选初译）产出带块工程；任一步失败时报告阶段、页与原因，不修改来源目录。

### 4.1 人工工程排版约定（样例归纳）

对 `黑暗特雷森`（62 页 652 块）、`织姬嵌字`（24 页 127 块）、`马娘_爱就在这里`（94 页 616 块）三份人工成品工程统计（均来自旧的 `ppocrv6_onnx` 管线，工程中不含 `bubble_shape`/`bubble_layout`/`bubble_group`）：

- **样式字号成档位**：织姬 127 块只有 12 个不同字号，45/50/40/32/35 覆盖 113 块；黑暗 652 块只有 13 个字号，45/50/40 覆盖 590 块（寒蝉端黑宋 45 占 333/396，HarmonyOS 50 占 152/253）；马娘 616 块有 21 个字号，25/30/22/28/20 覆盖 511 块。字号应由项目样式默认字号加实测拟合决定，不应逐块用面积公式重新计算。
- **字号估算的误差**：`sqrt(原文包围框面积 / 原文非空白字符数)` 与人工字号的中位比约 0.95–1.03，但 p10–p90 约 0.72–1.30，绝对误差中位 3–5px；短句、拟声词和原文稀疏的块最容易高估（如人工 50 估成 89、人工 25 估成 53）。用项目样式默认字号作上限、在原文框内做渲染测量拟合，黑暗与马娘的绝对误差中位降到约 0.5px；织姬因缺少鸿蒙/攸望字体、回退字宽偏大而停留在约 4.6px。
- **框策略分项目（细化统计、原文步进与断点模型见 `docs/技术实现/人工嵌字排版规律分析_织姬与黑暗特雷森.md`）**：黑暗特雷森 595/652 块 `xyxy` 与 OCR 行框并集完全一致（余 57 块仅 ±1–6px），`xyxy` 宽度约为紧致 `_bounding_rect` 的 1.35 倍是检测留白而非人工扩框；人工不改框，靠字号与列数往框里排，渲染高度约占框高 90%、宽度约 70%，仅 29/641 块略出框。织姬人工阶段（`- 副本` 配 JPG）逐块收框到译文列：`box_w ≈ 列数×1.15×字号`、`box_h ≈ 最长列字数×字号×1.11`，源 2→1 列时宽度中位 −71px，译文比原文长时高度中位 +31px，中心保持原文中心；其最终 JSON/PNG 再去换行并收紧 89 块框后多块框高不足、PNG 出现溢出/糊字与白描边变黑，说明收框必须留 ≥5–10% 余量并重渲染检查。马娘以原文框中心横向扩框约 1.22 倍。
- **换行来自语义**：竖排块对齐固定居中（`alignment=1`），`vertical_alignment` 全部省略并按 Top；`letter_spacing` 多为 1.1（织姬 1.15），`line_spacing` 多为 1.1–1.2（织姬块字段为 1.2）。显式 `\n` 覆盖黑暗 398/641 竖排块（整本 404/652）、马娘 387/616、织姬人工阶段 81/123 竖排块（final 15/127）；竖排行中位长度分别为 4、5、6.5 字。输出列数按容量重算：`ceil(译文字符数 / floor(box_h/(字号×1.015)))` 在黑暗 398 块命中 83%，源列数只做视觉参考（同列数 182、减列 202、加列 14）；短句（中位 4 字）通常不写 `\n`。断点多数位于语义短语边界，约 29% 紧跟标点或助词，下一行约 24% 以连词/副词/代词开头；行首无标点、逗号/句号后不断行、省略号可收尾、名字与「的+名词」不拆；显式断行表达的是语义列/行，不能当作冗余空白清掉。
- **`rich_text` 承载分段**：黑暗 652/652、马娘 616/616、织姬 6/127 块带 `rich_text`，其中 `<p>`/`<br>` 与 `translation` 的 `\n` 对应，同时携带行高与逐段样式；清空 `rich_text` 会同时丢失这些换行与行高信息。
- **气泡约束能力**：上游和本 fork 的 Koharu 检测器会为文本块写入 `bubble_shape`（归一化三次贝塞尔轮廓）、`bubble_layout` 与共享气泡 `bubble_group`；排版使用轮廓 frame 作为区域、`flow_profile_for_block` 提供逐带可用跨度。旧人工工程没有轮廓字段，统计上只能验证矩形框与字号/断行规律，不能反推气泡轮廓。
- **规范化后的 `fit` 契约**：`ui_qml/block_auto_layout.py::layout_constraint` 统一解析约束（有 `bubble_layout` 且有 `bubble_shape` 时为 `bubble`，否则为 `box`）；`fit` 更新 `alignment`、`vertical_alignment`、`xyxy`、`font_size`，保留 `translation`、`rich_text` 与显式断行。竖排写 `alignment=1`（跨列居中）与 `vertical_alignment=0`（每列起始向上对齐），横向块保留人工对齐。`ui_qml/block_text_renderer.py::_flow_anchor` 按上游语义放置：Top/Left 让所有列/行共用起始边，由最长列/行沿轮廓轴居中并夹在各自轮廓带内；Center 才会逐列垂直居中，不用于阅读排版。字号上限按约束取测量值：气泡轮廓优先 `_detected_font_size`（行框 em 估计），矩形/旧工程优先 `_source_font_size`，缺失时以工程 authored 字号为上限。每次 `fit` 都从 authored 字号重新测量：显式 `edit` 写入的 `font_size` 视为 authored，上一次 `fit` 写入的字号不算（记录在 `<work>/fit_state.json`），因此译文缩短后再 `fit` 会把字号放大回去，不必手工重置；工程字号不可信（< 8px）时改用本页常见字号。竖排译文没有显式 `\n` 时按单列处理：单列放得下且字号不低于上限的 70% 就保持单列（结果行 `single_column: true`），否则允许自然分列；每行的 `lines` 给出最终列数，`before` 是本次调用前的草稿状态。`AutoLayoutFit` 优先保持译文显式断行的行/列数，逐级缩字号；仅到字号下限仍放不下时才允许自然多折一列。拟合在构造 `AutoLayoutFit` 前先写入将落盘的对齐字段，测量矩形取精确框与整数纹理尺寸的较小值；Agent 修改文字后须自行保留或重写语义断行，并由 `qa`/`inspect` 复核孤行与超框重排。
- **从头重跑对照（马娘_爱就在这里 12 页）**：旧工程无轮廓，用本仓 Koharu 管线从头检测（140 块，87 个带 `bubble_shape`）并匹配人工 104 块后按上述契约拟合。第一轮（气泡沿用 `_source_font_size`、强制全居中、竖排 Top）：字号绝对差均值/中位 5.69/4.60px，墨迹 IoU 0.454，竖排气泡平均上偏 24.1px，横排对齐错 10 处。第二轮（气泡改用 `_detected_font_size`、竖排气泡临时改 `vertical_alignment=1`）：字号差 2.72/1.40px（气泡块 1.75/1.00px，字号比中位 1.000），墨迹 IoU 0.628（气泡块 0.694），但对齐语义错误且 6 块拟合后溢出。第三轮（fit 先写对齐再测量，取精确框与整数纹理较小尺寸）：字号差 2.75/1.40px，墨迹 IoU 0.624，QA 0 硬失败。第四轮（修复 `_flow_anchor` 为上游起始边对齐+整组居中语义、恢复竖排 `vertical_alignment=0`、显式断行优先缩字号保列数）：字号差 2.82/1.50px（气泡块 1.80/1.50），墨迹 IoU 0.672（气泡块 0.758），裁剪 MAE 18.02，整页 MAE 4.894，多余列块 15→3，QA 0 硬失败、通过率 100%。
- **独立翻嵌验证（马娘 12 页）**：另起子代理在隔离工作区只读术语表、原图与本仓 CLI，不接触人工成品，独立完成 OCR 校对、130 块译文、断行与样式并运行 fit；按资料页/符号约定修订后 QA 0 硬失败、通过率 100%（当前 29 warnings）。对照人工 104 匹配块：字号差均值/中位 2.39/1.40px（气泡块 1.77/1.40），墨迹 IoU 0.644；人名术语统一、译文措辞与人工明显不同但语义自然。前情提要改为 5 行满宽排版、角色简介压缩为 3–5 行且 `line_spacing=1.1`；竖排引号以全角 `「」` 输入并由项目 `halfwidth_jp_corner_brackets` 开关压缩。残余差异为少量原著合并/漏检块、个别横排版对齐选择与未入块的页面装饰/拟声词，符合“自动初版 + 人工精修”定位。
- **资料页与符号约定**：横排说明文、前情提要、角色介绍按源文段落/换行结构排版并利用整块宽度，只在真实段落或句末断行，避免套用竖排 2–6 字的短列规则；行距约 1.1。引号统一输入全角日文角括号 `「」`（嵌套 `『』`），`“”`/`""`/半角 `｢｣` 在渲染入口统一规整为全角 `「」`；竖排由渲染器旋转/对齐，并在项目启用 `pcfg.halfwidth_jp_corner_brackets` 时压缩为半角样式（与人工手打全角再开半角功能一致；直接输入 `｢｣` 不参与竖排旋转，显示方向会错）。翻译提示同步要求遵循源文行结构、横排用满宽度与上述符号约定。
- **无气泡区域描边核验**：没有气泡轮廓的文字（标题、旁白、画面说明等）要逐块看背景是否影响可读性；背景复杂或明暗混合时只调 `stroke_width`（约字号的 0.08–0.18 为轻描边，干扰严重可到 0.30），保持项目默认“字体颜色反色自动跟随”的描边色特性，不手设颜色；干净纯色气泡/背景保持 0，并在交付报告中列出核验清单与取值。
- **织姬 8 页独立验证（无气泡背景）**：换项目在隔离工作区独立翻嵌 8 页（42 块，32 块有译文、10 块拟声/图形/误检跳过），QA 0 硬失败 / 19 warnings。该样本没有气泡轮廓，全部按无气泡背景处理：37 个无气泡块逐块核验（17 块按背景干扰设描边，取值 0.10–0.30；10 块干净背景保持 0；10 块跳过），竖排全角 `「」` 输入在开启 `halfwidth_jp_corner_brackets` 后方向与压缩正常，默认字体回退可读。底图清洗残留和少量拟声词保留原样，符合人工精修边界。
- **黑暗特雷森 9 页独立验证（正文页 + 拟声词跳过）**：隔离工作区只放 9 页正文较多的原图（005/015/020/021/031/035/044/059/061）和术语表，主代理跑 Koharu + paddleocr_v6_onnx 检测/OCR（199 块）与 patchmatch 修复，子代理独立翻译、排版、审阅并 apply：158 块有译文、41 块跳过（拟声词/效果字/空白或重复误检），QA 0 硬失败 / 92 warnings，review 95 条 findings（93 accepted、2 needs_human：061 底图残字），字体统一回退 Noto Sans SC。主代理先审阶段 1 译文再让其排版：纠正 044 6:2 原图「な なんて 力…！！」被 OCR 误读成片假名「カ」的错译，调整 021 3:30 竖排跨列语序、020 2:15 招式名音译、015 1:27「もうやめて」等，并润色 035/044/059/061 等处的翻译腔。044 6:13 与 6:14 原被 OCR 合并为一块，从窄顶 3 列对齐导致字号仅 25px 且气泡大片留白；改用同气泡重复块拆成上下两块后字号 48/42.5px 贴近原版。061 横排后记按原文段落结构用满宽度、行距 1.1，020 说明框横排用满整宽；无气泡背景块（白底/纯黑底/浅色底）逐块核验后全部保持 `stroke_width=0`。对照人工 162 块匹配 159 块：字号绝对差均值/中位 6.82/5.00px，中心距中位 10.6px，150 个竖排匹配块全部 `vertical_alignment=0`。残余差异主要来自本项目 `_detected_font_size` 先验偏低（人工/检测字号中位比 1.25，而马娘/织姬约 1.0），使独立 fit 字号系统性小于人工，另有 061 浅色画稿区 inpaint 残字与少量窄气泡 30px。拟声词跳过时管线 inpaint 会连同 `onomatopoeia` 块一起擦除原字，本验证在主代理验收阶段按原图像素回填了未译 SFX 区域（避开已译块矩形）。
- **仍存在的差距**：QML 绘制与测量共用 `ui_qml/block_text_renderer.py::_balanced_flow_breaks`/`_rank_flow_plans` 的均衡断行与断点代价（含显式段落强制断点、标点避让、轮廓带候选方案比较）。重跑对照剩余差异集中在无气泡框块（OCR 紧框、源墨迹上限与人工标题字号/框范围不一致）、资料页 OCR 块拆合与一对多匹配、少量气泡仍多折一列（如 065 n7、081 n7/n8）；字体替换导致的字形外观差异主导裁剪 MAE，气泡块评价以字号差、墨迹 IoU、中心距和列数为主。旧工程没有气泡轮廓时只能按矩形框拟合；Agent 重排若清空 `rich_text`/`\n`、覆盖样式字号，就会同时放大字号与断行两项误差，流程上应禁止这种写法。翻译侧提示已要求译文适配气泡长度、原文短时优先自然简洁表达；构图阶段仍由人工处理仍需精修的语义取舍。

## 5. 临时运行质量监测

为用真实数据改进外部 Agent 工作流，CLI/MCP 每次与工作目录相关的调用都会自动把一条精简事件追加到 `<work>/monitor/events.jsonl`，并重算 `<work>/run_quality.json` 与 `<work>/run_quality.md`。事件包含命令、成功/失败与错误、耗时、CLI/MCP 传输标记、工具返回字节数、相关选项，以及从返回值提取的确定性指标：包页数/块数/译文块数、预处理阶段耗时与失败、edit/fit/render 次数、QA 硬失败/警告数与 issue 分布、attention 数、审校 findings、proposal/apply 状态、过期检查（编辑后未重跑 QA/审校/提案）和未完成阶段。

`monitor -w <work>` 重新汇总并返回报告（也是 MCP `typeset_monitor`）。运行时 Agent 收尾时可带 `--summary "..."`（或 `--summary-file`）与 `--rating good|mixed|poor` 写入 `<work>/monitor/agent_summary.json` 并合并进报告。自动结论 `verdict` 取 `clean` / `attention` / `needs_fix` / `incomplete`，只作改进参考，不是流程闸门，也不改动工程。实现见 `ui_qml/agent_monitor.py`；环境变量 `BT_AGENT_MONITOR=0` 可关闭自动采集。该监测为临时能力。

## 6. 继续改进方向

- 在 `qa`/`inspect` 补充自然换行的孤字检测、样式离群检测（字号/描边/对齐跨块离群）、译文长度与气泡面积比等；优先保持高精度、低误报，避免让 review 认领变成噪声。
- 如需更接近人工嵌字的断句建议，可在 Agent 侧增加断句/重排的前置处理，或复用翻译侧结果；不在 CLI 内接外部模型。
- 拟声词字体匹配、底图修复残留质量不在本轮范围；块内残留由 Agent 用 `repair` 重修并 `crop` 核对，修不干净或块外残留在 `review.json` 标 `needs_human` 交给人工。
- 拟声词/图形字跳过与底图修复的配合：当前修复管线按检测块生成 mask，会连同被跳过的 `onomatopoeia` 块一起擦除原字；后续可让修复 mask 按最终保留文本块过滤，或在烧录前按原图像素回填跳过块区域（避开已译块矩形）。
- 字号先验校准：`_detected_font_size` 在马娘/织姬样本与人工字号中位比约 1.0，在黑暗特雷森 9 页样本升到 1.25（检测值偏小），沿用上限会让独立 fit 字号系统性偏小约 5px；跨项目使用前应按项目统计人工/检测字号比，必要时改用样式档位或校准系数。
- 翻译准备与术语/剧情供给：工作目录文档（`glossary.md`/`synopsis.md`/`brief.md`/`questions.md`/`decisions.md`）由外部 Agent 维护；`prepare` 写入模板，`propose` 强制校验多页前置门槛（文档非占位且确认记录已写入 `brief.md`/`decisions.md`），未通过时拒绝生成 proposal；QML 审校翻译通过 `.ballon_ai_draft.json` 的 `work_dir` 读取术语表/梗概/任务说明。
- `preprocess` 目前依赖根目录管线环境的已有模型与配置；模型/依赖缺失时返回 worker 错误信息，不自动下载模型。

## 7. 上下文预算基线（临时监测配套）

- 自动门禁：`scripts/verify.py` 检查 `AGENTS.md` 行数/字节数、新增源码文件行数，以及 `scripts/check_dead_code.py`（活跃树的同模块顶层重名与跨文件复制长函数）；`--full` 的 pytest 以安静模式运行并把失败日志写到 `tmp/verify_pytest.log`。
- 裁剪回归：`tests/test_agent_monitor.py` 钉住 `show`/`qa` 默认摘要上限、`--full` 行为与 returning-byte/transport 记录；`tests/test_agent_typeset.py` 钉住工作目录与 QA/review 契约；`ui_qml.main_window_demo --smoke` 与 `ui_qml.integration_smoke` 钉住 QML 界面。
- 2027-01-01 实测基线：94 页 616 块工程的 `show` 输出由 1,366,688 字节降到 33,103 字节（默认摘要，`--full` 保留全量）；`guide` 紧凑输出约 18.1KB，`guide --topic typesetting_norms` 约 4.4KB；`tests/test_agent_monitor.py` 与 QML Agent/审阅相关测试 89 passed；主窗口 smoke 176 checks passed。
- 2027-01-01 外部 Agent 实测（织姬 19 页 225 块，三个 Agent 分段并行，每段 18–19 分钟、27–37 次调用、0 失败）：按反馈把 `edit`/`fit` 改为默认摘要后，单次 `edit` 由 61–81KB 降到约 0.4KB（2 块补丁）至数 KB（89 块），单页 `fit` 由约 30KB 降到 0.6KB；QA `low_contrast` 改字形采样后，同一工作目录的 7 条白底气泡误报降为 1 条真警告 + 2 条真·不可见（硬失败），`overlap`/`font_small_vs_source` 共 7 条误报清零；fit 字号回涨与异常字号回退让 Agent 不再需要「edit 重置字号再 fit」的循环。同批 Koharu 蒙版评审（234 区域）发现 10 处文字被蒙版盖住却没有任何引擎处理：按块修复只处理各块窗口内的蒙版，分割检测器产生的「无块蒙版」被原样跳过——`modules/inpaint/base.py::InpainterBase._inpaint_residual_mask` 在按块修复后按连通域补修（9px 膨胀归组、小于 12px 视为噪声），由 `tests/test_inpaint_mask_scope.py` 钉住。
- 清理后复跑顺序：`scripts/verify.py` → 上述 QML 环境 pytest 子集 → `ui_qml.main_window_demo --lang zh_CN --smoke` 与 `ui_qml.integration_smoke`，并用真实工作目录的 `run_quality.json`/`monitor --summary` 对比 response bytes、调用次数与失败数。
