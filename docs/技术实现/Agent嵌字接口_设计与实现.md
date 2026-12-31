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
python tools/agent_typeset.py package <proj> -w <work>  # 读取 package.json 中的原图预览、分区证据和小拟声词拼图
python tools/agent_typeset.py edit -w <work> patch.json
python tools/agent_typeset.py fit -w <work> [--consistent]
python tools/agent_typeset.py qa -w <work>
python tools/agent_typeset.py inspect -w <work> --crops none  # 页面总览 + attention 清单 + review.json 模板
python tools/agent_typeset.py crop -w <work> --regions [--pages 0,2]  # 按几何自动生成原图文本区域
python tools/agent_typeset.py crop -w <work> --items 0:2,0:3 --source-sheet  # 原图疑点合图
python tools/agent_typeset.py crop -w <work> --items 0:2  # 原尺寸三联裁剪
python tools/agent_typeset.py render -w <work>      # 可选：导出全分辨率成图及缩略拼图
python tools/agent_typeset.py review -w <work>      # 校验 review.json
python tools/agent_typeset.py propose -w <work> --note "..."
python tools/agent_typeset.py apply <proj> <work>/proposal.json --dest <review>
python tools/agent_typeset.py fields [names...]     # 按需查询可编辑字段契约
```

命令输出恒为单个 JSON 对象；失败时 stderr 输出 `{"ok": false, "error": ...}` 且退出码 1。`fields` 与 `guide` 不初始化 Qt。

`build_package` 会建立页哈希快照；来源工程在快照后被改动会直接拒绝后续命令，须重新 `package`。`package` 还会清理旧的 `qa.json`、`proposal.json`、`review.json` 与 `inspect/`。

`package.json` 的每页 `source_preview` 指向带块编号的原图预览，`preview` 为当前项目预览；原图预览、成图缩略拼图和 `inspect` 总览的长边均不超过 1080 像素，不放大小图。`small_effect_sheets` 列出小拟声词原图裁片拼图及对应 `refs`，每张最多 16 块，可跨页。候选限于标为 `onomatopoeia`、无气泡轮廓、未嵌字、与非拟声框的重叠面积小于自身面积 20% 的有效框，以页长边 1080 像素换算后，框长边至多 64 像素。只归并图像证据，保留所有块及原编号；未命中的框仍可通过 `crop` 查看原尺寸局部。`render/pages` 保留全分辨率成图。

`source_regions` 进一步按文本框分布自动生成阅读证据：每页排除 `onomatopoeia`，在页边界内取有效文本框，以短边 9% 为邻接距离、最多 8 块为一组，组框长边不超过 `max(1080, 短边 × 0.60)`；按该组外接框加至少短边 5.5% 上下文裁切原图，输出长边不超过 1080 像素的 PNG。每项记录 `path`、`page`、`page_index`、`refs`（本组目标框）、`visible_refs`（画面中可见的上下文框）与 `region`。`refs` 的并集覆盖页内全部有效文字框且不重复；越界无法裁切的框列在 `skipped_region_blocks`。改过框几何后用 `crop --regions` 刷新 `regions/`，它不改变 `package.json` 或工程块。分区仅依据几何与相邻关系，不识别气泡语义，也不自动拆合 OCR 文本；相邻对话同图供视觉核对串句与拆框。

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

`edit` 写入纯文本 `translation` 时复用项目的标点连字规则，将 `！？`、`！！` 等分别合并为 `⁉`、`‼`；连续省略号归一为一个 `…`。原文、显式断行和显式提供的 `rich_text` 保持原样。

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
  - `ref`：`页序号:块序号`（如 `0:2`）。
  - `category`：`ocr`、`translation`、`line_break`、`style`、`layout`、`cleanup`、`other`。
  - `severity`：`obvious`（明显错误）或 `minor`（改进点）。
  - `action`：`fixed`（已在草稿修掉）、`accepted`（有意保留）、`needs_human`（留待人工）。
  - `code`：可选，对应 attention code；用于认领自动标记。

闸门规则：`propose` 先调用 `validate_review`。所有页必须 `reviewed: true`；当前仍存在的每个 attention 必须被一条同 ref（且 code 相同或省略 code）的 `accepted`/`needs_human` finding 认领，否则即使 `action = fixed` 也会因“标记已修但问题仍在”被拒。已修掉的问题不需要再记录。

审阅要求（写入 `agent_guide` 与 docs）：

1. 每页完整原图预览只看一次，用于确认布局与块编号；核对原文、译文和 OCR 串句/合并/拆框时看 `source_regions`（及小拟声词拼图），同一块无需重复打开整页。只有分区图仍无法判定时，才用 `crop --items` 或全分辨率三联裁剪。逐项处理 attention，再逐页看排版总览。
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

### 4.1 人工工程排版约定（样例归纳）

对 `黑暗特雷森`（62 页 652 块）、`织姬嵌字`（24 页 127 块）、`马娘_爱就在这里`（94 页 616 块）三份人工成品工程统计（均来自旧的 `ppocrv6_onnx` 管线，工程中不含 `bubble_shape`/`bubble_layout`/`bubble_group`）：

- **样式字号成档位**：织姬 127 块只有 12 个不同字号，45/50/40/32/35 覆盖 113 块；黑暗 652 块只有 13 个字号，45/50/40 覆盖 590 块（寒蝉端黑宋 45 占 333/396，HarmonyOS 50 占 152/253）；马娘 616 块有 21 个字号，25/30/22/28/20 覆盖 511 块。字号应由项目样式默认字号加实测拟合决定，不应逐块用面积公式重新计算。
- **字号估算的误差**：`sqrt(原文包围框面积 / 原文非空白字符数)` 与人工字号的中位比约 0.95–1.03，但 p10–p90 约 0.72–1.30，绝对误差中位 3–5px；短句、拟声词和原文稀疏的块最容易高估（如人工 50 估成 89、人工 25 估成 53）。用项目样式默认字号作上限、在原文框内做渲染测量拟合，黑暗与马娘的绝对误差中位降到约 0.5px；织姬因缺少鸿蒙/攸望字体、回退字宽偏大而停留在约 4.6px。
- **框策略分项目**：织姬 127 块 `xyxy` 与 `_bounding_rect` 完全一致，靠缩字号适配紧框；黑暗与马娘以原文框中心为轴横向扩框（黑暗宽度中位为原文框 1.35 倍，马娘 1.22 倍，高度基本不变），竖排每列大约占 1.3–1.45 个字号宽。
- **换行来自语义**：竖排块对齐固定居中（`alignment=1`），`vertical_alignment` 全部省略并按 Top；`letter_spacing` 多为 1.1（织姬 1.15），`line_spacing` 多为 1.1–1.2（织姬块字段为 1.2）。显式 `\n` 覆盖黑暗 404/652、马娘 387/616、织姬 15/127 块；竖排行中位长度分别为 4、5、6.5 字。断点多数位于语义短语边界，约 23–28% 紧跟标点、助词或闭括号，片段长度接近均衡；显式断行表达的是语义列/行，不能当作冗余空白清掉。
- **`rich_text` 承载分段**：黑暗 652/652、马娘 616/616、织姬 6/127 块带 `rich_text`，其中 `<p>`/`<br>` 与 `translation` 的 `\n` 对应，同时携带行高与逐段样式；清空 `rich_text` 会同时丢失这些换行与行高信息。
- **气泡约束能力**：上游和本 fork 的 Koharu 检测器会为文本块写入 `bubble_shape`（归一化三次贝塞尔轮廓）、`bubble_layout` 与共享气泡 `bubble_group`；排版使用轮廓 frame 作为区域、`flow_profile_for_block` 提供逐带可用跨度。旧人工工程没有轮廓字段，统计上只能验证矩形框与字号/断行规律，不能反推气泡轮廓。
- **规范化后的 `fit` 契约**：`ui_qml/block_auto_layout.py::layout_constraint` 统一解析约束（有 `bubble_layout` 且有 `bubble_shape` 时为 `bubble`，否则为 `box`）；`fit` 更新 `alignment`、`vertical_alignment`、`xyxy`、`font_size`，保留 `translation`、`rich_text` 与显式断行。竖排写 `alignment=1`（跨列居中）与 `vertical_alignment=0`（每列起始向上对齐），横向块保留人工对齐。`ui_qml/block_text_renderer.py::_flow_anchor` 按上游语义放置：Top/Left 让所有列/行共用起始边，由最长列/行沿轮廓轴居中并夹在各自轮廓带内；Center 才会逐列垂直居中，不用于阅读排版。字号上限按约束取测量值：气泡轮廓优先 `_detected_font_size`（行框 em 估计），矩形/旧工程优先 `_source_font_size`，缺失时以当前样式字号为上限，只缩不放。`AutoLayoutFit` 优先保持译文显式断行的行/列数，逐级缩字号；仅到字号下限仍放不下时才允许自然多折一列。拟合在构造 `AutoLayoutFit` 前先写入将落盘的对齐字段，测量矩形取精确框与整数纹理尺寸的较小值；Agent 修改文字后须自行保留或重写语义断行，并由 `qa`/`inspect` 复核孤行与超框重排。
- **从头重跑对照（马娘_爱就在这里 12 页）**：旧工程无轮廓，用本仓 Koharu 管线从头检测（140 块，87 个带 `bubble_shape`）并匹配人工 104 块后按上述契约拟合。第一轮（气泡沿用 `_source_font_size`、强制全居中、竖排 Top）：字号绝对差均值/中位 5.69/4.60px，墨迹 IoU 0.454，竖排气泡平均上偏 24.1px，横排对齐错 10 处。第二轮（气泡改用 `_detected_font_size`、竖排气泡临时改 `vertical_alignment=1`）：字号差 2.72/1.40px（气泡块 1.75/1.00px，字号比中位 1.000），墨迹 IoU 0.628（气泡块 0.694），但对齐语义错误且 6 块拟合后溢出。第三轮（fit 先写对齐再测量，取精确框与整数纹理较小尺寸）：字号差 2.75/1.40px，墨迹 IoU 0.624，QA 0 硬失败。第四轮（修复 `_flow_anchor` 为上游起始边对齐+整组居中语义、恢复竖排 `vertical_alignment=0`、显式断行优先缩字号保列数）：字号差 2.82/1.50px（气泡块 1.80/1.50），墨迹 IoU 0.672（气泡块 0.758），裁剪 MAE 18.02，整页 MAE 4.894，多余列块 15→3，QA 0 硬失败、通过率 100%。
- **独立翻嵌验证（马娘 12 页）**：另起子代理在隔离工作区只读术语表、原图与本仓 CLI，不接触人工成品，独立完成 OCR 校对、130 块译文、断行与样式并运行 fit；按资料页/符号约定修订后 QA 0 硬失败、通过率 100%（当前 29 warnings）。对照人工 104 匹配块：字号差均值/中位 2.39/1.40px（气泡块 1.77/1.40），墨迹 IoU 0.644；人名术语统一、译文措辞与人工明显不同但语义自然。前情提要改为 5 行满宽排版、角色简介压缩为 3–5 行且 `line_spacing=1.1`；竖排引号以全角 `「」` 输入并由项目 `halfwidth_jp_corner_brackets` 开关压缩。残余差异为少量原著合并/漏检块、个别横排版对齐选择与未入块的页面装饰/拟声词，符合“自动初版 + 人工精修”定位。
- **资料页与符号约定**：横排说明文、前情提要、角色介绍按源文段落/换行结构排版并利用整块宽度，只在真实段落或句末断行，避免套用竖排 2–6 字的短列规则；行距约 1.1。引号统一输入全角日文角括号 `「」`（嵌套 `『』`），`“”`/`""`/半角 `｢｣` 在渲染入口统一规整为全角 `「」`；竖排由渲染器旋转/对齐，并在项目启用 `pcfg.halfwidth_jp_corner_brackets` 时压缩为半角样式（与人工手打全角再开半角功能一致；直接输入 `｢｣` 不参与竖排旋转，显示方向会错）。翻译提示同步要求遵循源文行结构、横排用满宽度与上述符号约定。
- **无气泡区域描边核验**：没有气泡轮廓的文字（标题、旁白、画面说明等）要逐块看背景是否影响可读性；背景复杂或明暗混合时只调 `stroke_width`（约字号的 0.08–0.18 为轻描边，干扰严重可到 0.30），保持项目默认“字体颜色反色自动跟随”的描边色特性，不手设颜色；干净纯色气泡/背景保持 0，并在交付报告中列出核验清单与取值。
- **织姬 8 页独立验证（无气泡背景）**：换项目在隔离工作区独立翻嵌 8 页（42 块，32 块有译文、10 块拟声/图形/误检跳过），QA 0 硬失败 / 19 warnings。该样本没有气泡轮廓，全部按无气泡背景处理：37 个无气泡块逐块核验（17 块按背景干扰设描边，取值 0.10–0.30；10 块干净背景保持 0；10 块跳过），竖排全角 `「」` 输入在开启 `halfwidth_jp_corner_brackets` 后方向与压缩正常，默认字体回退可读。底图清洗残留和少量拟声词保留原样，符合人工精修边界。
- **黑暗特雷森 9 页独立验证（正文页 + 拟声词跳过）**：隔离工作区只放 9 页正文较多的原图（005/015/020/021/031/035/044/059/061）和术语表，主代理跑 Koharu + paddleocr_v6_onnx 检测/OCR（199 块）与 patchmatch 修复，子代理独立翻译、排版、审阅并 apply：158 块有译文、41 块跳过（拟声词/效果字/空白或重复误检），QA 0 硬失败 / 92 warnings，review 95 条 findings（93 accepted、2 needs_human：061 底图残字），字体统一回退 Noto Sans SC。主代理先审阶段 1 译文再让其排版：纠正 044 6:2 原图「な なんて 力…！！」被 OCR 误读成片假名「カ」的错译，调整 021 3:30 竖排跨列语序、020 2:15 招式名音译、015 1:27「もうやめて」等，并润色 035/044/059/061 等处的翻译腔。044 6:13 与 6:14 原被 OCR 合并为一块，从窄顶 3 列对齐导致字号仅 25px 且气泡大片留白；改用同气泡重复块拆成上下两块后字号 48/42.5px 贴近原版。061 横排后记按原文段落结构用满宽度、行距 1.1，020 说明框横排用满整宽；无气泡背景块（白底/纯黑底/浅色底）逐块核验后全部保持 `stroke_width=0`。对照人工 162 块匹配 159 块：字号绝对差均值/中位 6.82/5.00px，中心距中位 10.6px，150 个竖排匹配块全部 `vertical_alignment=0`。残余差异主要来自本项目 `_detected_font_size` 先验偏低（人工/检测字号中位比 1.25，而马娘/织姬约 1.0），使独立 fit 字号系统性小于人工，另有 061 浅色画稿区 inpaint 残字与少量窄气泡 30px。拟声词跳过时管线 inpaint 会连同 `onomatopoeia` 块一起擦除原字，本验证在主代理验收阶段按原图像素回填了未译 SFX 区域（避开已译块矩形）。
- **仍存在的差距**：QML 绘制与测量共用 `ui_qml/block_text_renderer.py::_balanced_flow_breaks`/`_rank_flow_plans` 的均衡断行与断点代价（含显式段落强制断点、标点避让、轮廓带候选方案比较）。重跑对照剩余差异集中在无气泡框块（OCR 紧框、源墨迹上限与人工标题字号/框范围不一致）、资料页 OCR 块拆合与一对多匹配、少量气泡仍多折一列（如 065 n7、081 n7/n8）；字体替换导致的字形外观差异主导裁剪 MAE，气泡块评价以字号差、墨迹 IoU、中心距和列数为主。旧工程没有气泡轮廓时只能按矩形框拟合；Agent 重排若清空 `rich_text`/`\n`、覆盖样式字号，就会同时放大字号与断行两项误差，流程上应禁止这种写法。翻译侧提示已要求译文适配气泡长度、原文短时优先自然简洁表达；构图阶段仍由人工处理仍需精修的语义取舍。

## 5. 继续改进方向

- 在 `qa`/`inspect` 补充自然换行的孤字检测、样式离群检测（字号/描边/对齐跨块离群）、译文长度与气泡面积比等；优先保持高精度、低误报，避免让 review 认领变成噪声。
- 将同一份 `agent_guide` 契约输出给 HTTP/MCP 适配器；当前只做 CLI + JSON 文件，`tools/agent_typeset.py` 为唯一入口。
- 如需更接近人工嵌字的断句建议，可在 Agent 侧增加断句/重排的前置处理，或复用翻译侧结果；不在 CLI 内接外部模型。
- 拟声词字体匹配、底图修复残留质量不在本轮范围；由 Agent 在 `review.json` 标 `needs_human` 交给人工。
- 拟声词/图形字跳过与底图修复的配合：当前修复管线按检测块生成 mask，会连同被跳过的 `onomatopoeia` 块一起擦除原字；后续可让修复 mask 按最终保留文本块过滤，或在烧录前按原图像素回填跳过块区域（避开已译块矩形）。
- 字号先验校准：`_detected_font_size` 在马娘/织姬样本与人工字号中位比约 1.0，在黑暗特雷森 9 页样本升到 1.25（检测值偏小），沿用上限会让独立 fit 字号系统性偏小约 5px；跨项目使用前应按项目统计人工/检测字号比，必要时改用样式档位或校准系数。
- 如需从纯图片目录一步到位，下一步可提供 headless 的检测/OCR/修复入口（依赖与环境需和 QML 进程分开），或让 `prepare` 直接消费已有工程。
