# LG 模型栈接入与实测（LGLayout / LGTextMask / LGInpaint）

> 2027-01-01 接入 neavo（LinguaGacha）当日发布的三件 ONNX 权重并实测。
> 本文记录模型能力、接入契约、实测数字与一次 GPU 驱动崩溃（`0x116` TDR）
> 的排查结论；复算脚本见 `scripts/probes/lg_models_probe.py`。

## 1. 三个模型是什么

| 模型 | 任务 | 产物 / 规模 | 关键契约 |
|---|---|---|---|
| `LGLayout-20270101` | 整页版式：`bubble`（带实例 mask）、`block`（无框文本块）、`panel`（分镜） | YOLO26s-seg one2many，FP32 ONNX 39.68 MB | 动态 32-stride，RGB /255，长边 320..1024 等比缩放 + 右侧 `114` 补边；输出 `output0` 39 通道（4 框 + 3 类 + 32 mask 系数）、`output1` 32 原型；无阅读顺序、无行级框 |
| `LGTextMask-20270101` | 粗选区 → 像素级 `erase` / `core` / `stroke` 概率 + 块方向 | MobileNetV4-Conv-Medium，FP32 ONNX 29.52 MB | 输入 `[1,4,H,W]` = RGB/255 + **0/1** 选区 prompt；右/下补到 32 倍（RGB reflect / prompt zero）；`erase` 阈值 0.42；`core` 采样门 0.72/0.55/0.35（≥6 px），`stroke` 0.72/0.55、≥16 px、≥core 面积 8%、LAB ΔE≥24；`orient = [is_vertical, sin_theta, cos_theta]`，`atan2` 顺时针、±45° |
| `LGInpaint-20270101` | 脏蒙版容忍文字清除：欠遮/过遮/错位均容错 | 9-block FFC ResNet，FP32 ONNX 103.54 MB | 输入未挖空 RGB + 0/1 粗蒙版（64-stride）；输出严格在 mask 的 12px 方形 L∞ 包络内变化、包络外等于输入；**不要**先按 mask 把图清零 |

三个仓库均由 neavo 发布在 HuggingFace（`neavo/LGLayout-20270101` /
`neavo/LGTextMask-20270101` / `neavo/LGInpaint-20270101`），模型卡声明为
LinguaGacha 非商业业余项目，仓库未标明确许可证；个人自用无碍，若随发行包分发
权重需先确认授权。本仓库下载清单已把 `config.json` 与 `onnx/model.onnx` 的
SHA-256 钉死（见两个模块的 `download_file_list`）。

## 2. 接入结构

| 层 | 位置 | 职责 |
|---|---|---|
| ONNX 会话创建 | `utils/onnx_session.py::create_session` | 统一 CUDA DLL 搜索路径、`CUDAExecutionProvider`（`EXHAUSTIVE`）+ CPU 回退、线程/会话选项；仅 `device == "cuda"` 且 provider 可用时用 GPU |
| 纯推理封装 | `utils/lg_models.py::predict_layout` / `predict_text_mask` / `sample_text_colors` / `make_erase_mask` / `inpaint_lg` | 预处理/后处理与模型卡口径一致；不依赖 Qt/torch |
| 版式检测器 | `modules/textdetector/detector_lg.py::LGLayoutDetector`（注册名 `lg_layout`） | LGLayout 容器 → 行级检测器（`ysgyolo` / `ppocrv6_onnx` / `none`）→ 每块 LGTextMask 擦除掩膜/取色/区域方向 → `BubbleShape` |
| 修复器 | `modules/inpaint/inpaint_lg.py::LGInpaintInpainter`（注册名 `lg_inpaint`） | 接在 `InpainterBase` 逐块路径，简单块纯色覆盖判据不变；模型输入保持未挖空，12px 包络回贴 |
| 选型文案 | `ui/model_intros.py::INTRO_TEXTS` | 两个新引擎的说明卡；中文在 `translate/zh_CN.ts` |

两个模块都只有 `requires_packages = ["onnxruntime"]`（`lg_layout` 另声明
`ultralytics>=8.4.0` 给默认 `ysgyolo` 行检测器用），**不声明 `requires_gpu`**：
CPU 可跑通，GPU 只是更快。

### 2.1 关键实现选择（踩坑后定稿）

- **单会话 + 固定输入形状，禁止会话池**。ORT CUDA EP 在动态图切形状时会
  重新准备卷积内核（实测 ~280ms/次，同形状连续调用才命中缓存 6–25ms）。
  曾按形状分桶各开一个会话（见 §4 事故）把显存/驱动顶爆；现在：
  - `LGLayoutDetector` 持有 layout / textmask 各**一个**会话；
  - `predict_text_mask` 固定方形输入边长 `utils/lg_models.py::TEXTMASK_INPUT_SIZE`
    = 640：小裁块 reflect 补齐，大裁块等比缩小后推理、概率再放大回原尺寸；
    实测 GPU 稳态 19ms/块；样张 170 块中仅 6 块裁块 >512、最大 676，>640 时
    大块 erase IoU 均值 0.918（min 0.840）、取色 dE 中位 0；
  - `LGInpaintInpainter` 单会话按实际裁块动态形状推理，`max size`（默认
    2048）超限才缩小；探针实测整页流程峰值 GPU 显存 2.2–3.1 GB。
- **LGTextMask 输入 prompt 必须二值化为 0/1**，不是 0/255。0/255 会让模型
  `core_prob` 几乎恒 0、`erase` 也失效；`predict_text_mask` 内部统一
  `(prompt_mask > 0)`。
- **`fill_rgb` 取色校正**（`utils/lg_models.py::sample_text_colors`）：在
  「白描边彩字」上实测模型把白描边判成 `core`、彩色笔画 `stroke` 置信度低
  （仅 0.2–0.3，够不到 0.55 门），直接写 `core` 会把粉/黄/红字写成白色。
  因此：(a) 两色并立时有彩者为字色（复用 `utils/color_extract.py` 的
  `CHROMA_LOW` 口径），都无彩取更暗者；(b) core 近白无彩且常规 stroke
  未取到时，用 0.30/0.25/0.20 低阈值 stroke 概率兜底取色。
  块上只写 `fg_colors`（前景色）；`stroke_rgb` 仅作能力返回——项目管线结束
  时 `ui/mainwindow.py` 会用全局样式重写 `bg_colors`（描边色），检测阶段
  写描边没有落点。
- **方向符号**：`angle_deg` 是相对块主轴（竖排竖轴 / 横排横轴）的夹角。
  区域级块（`line detector = none` 或行检测失败）用 TextMask 方向补
  `vertical` 与倾角：横排 `set_lines_by_xywh(angle=-angle)`，竖排取 `+angle`
  （长轴由竖直转向右下）；行级块保留行框方向，避免多列近方形块上模型的
  4–10% 误判。行检测器 `none` 时块数/覆盖率与行级接近，但没有行框，适合
  气泡整块交给生成式 OCR 的场景。
- **LGLayout 容器输出**：bubble 掩膜经 `utils/lg_models.py::resolve_bubble_masks`
  按 `mask_prob * confidence`（≥0.5）切分连体气泡，再交给
  `utils/bubble_shape.py::trace_bubble` 生成可编辑 `BubbleShape` 并存
  `bubble_layout`；`panel` 只检出、暂不落块（避免给 TextBlock 加破坏上游兼容
  的字段）。

## 3. 实测结果（2027-01-01，RTX 5070 Ti Laptop 12GB，CUDA EP）

复算命令（默认 `--device cuda`，加 `--device cpu` 可验 CPU）：

```bash
./ballontrans_pylibs_win/python.exe scripts/probes/lg_models_probe.py --section all
```

### 3.1 冒烟与基础

- `--section smoke`：GPU 下 layout / textmask / inpaint 均实际使用
  `CUDAExecutionProvider`；CPU 下三个模型也全部跑通，且
  `modules/inpaint/inpaint_lg.py` / `modules/textdetector/detector_lg.py`
  的模块级 CPU 调用成功（`lg_layout` 在合成纯色页上 0 块、不报错）。
- 三套归档工程共 30 页取样（每工程 8 页）：参考块中心
  被 LGLayout bubble/block 容器覆盖 **163/170 = 95.9%**，layout 单次前向
  均值 **120ms**；未命中多为旧工程参考框漂移（抽查 083 页：参考框比实际
  文字窄 11–30px，蓝色容器实际盖住全部文字）。
- `LGLayoutDetector`（默认行检测器 `ysgyolo`）5 页实跑：

| 页面 | blocks | bubble shapes | 提取到颜色 | mask px | 耗时 |
|---|---:|---:|---:|---:|---:|
| 003.jpg（首启含模型初始化/编译） | 7 | 5 | 7 | 62882 | 3.35s |
| 024.jpg | 11 | 10 | 11 | 162262 | 1.43s |
| 织姬 087 | 10 | 2 | 2 | 183327 | 0.85s |
| 010.jpeg | 9 | 6 | 6 | 40545 | 0.78s |
| 047.jpeg | 17 | 7 | 7 | 68386 | 1.20s |

其中 087 只有 2 个气泡形状是因为该页多为 `block`（无框文本）而非 bubble；
颜色数少于块数等价于纯色/未取到核心色，保持默认前景色。

### 3.2 LGTextMask（取色 / 方向 / 擦除掩膜）

黑白样张 24 页 **170 块**（对照现有 `utils/color_extract.py::extract_block_colors`
+ PPOCRv6 概率图）：

- 取色一致（ΔE<20）：**166/166 = 100%**，中位 ΔE **1.2**；
- 方向一致（vs 工程参考 `src_is_vertical`）：**153/170 = 90.0%**（误差主要
  在近方形多列块，故只用于区域级块兜底）；
- `stroke_rgb` 检出 12 块（黑白页描边场景本就少）；
- 擦除掩膜面积 / 几何 prompt 面积中位 **0.380**：约 62% 的框内空白不再被
  当作擦除区（换成像素级文字+阴影/发光掩膜，后续修复可少损伤气泡底/网点）；
- 单块耗时（GPU）中位 **19.2ms**，p90 20.5ms；固定 640 输入，基线质量见 §2.1。

彩色页（另 5 页样张，34 块）：`fill_rgb` 与现有提取器一致
（ΔE<25）**30/30 = 100%**，中位 ΔE **0.0**。此测试直接暴露了「白描边彩字
`core`/`stroke` 互换」问题，`fill_rgb` 校正规则即由此而来。

### 3.3 LGInpaint vs LaMa Large（同一批 6 页、同一逐块 1.7x 裁剪流程）

时间均为单页逐块总耗时（s），OCR 残留列为同一 PPOCRv6 检测器在修复图上、
落在原 mask 内的文本块数/页（仅粗指标，噪声大，不作单一判据）：

| 模式 | 模型 | B&W 修复区色偏 p99.9 max | over-ring 平均差 | 边缘区差 | 秒/页 |
|---|---|---:|---:|---:|---:|
| exact | LG | **8** | — | — | **0.62** |
| exact | LaMa | 10 | — | — | 1.01 |
| over（mask 膨胀 8px） | LG | **16** | **1.26** | **4.14** | **0.58** |
| over | LaMa | 20 | 4.68 | 13.33 | 1.17 |
| shift（mask 右移/下移 6px） | LG | **7** | — | — | **0.57** |
| shift | LaMa | 10 | — | — | 1.01 |

欠遮测试用「只覆盖字形填充的 core 掩膜」模拟漏描边（`exact & ~core` 环带内
原始深色像素残留比例，越低越能清掉蒙版外的残留笔画）：

| 页面 | LGInpaint | LaMa |
|---|---|---|
| 003.jpg | **0/2808 = 0.000** | 2808/2808 = 1.000 |
| 024.jpg | **0/8471 = 0.000** | 8471/8471 = 1.000 |
| 织姬 087 | **3019/11207 = 0.269** | 11207/11207 = 1.000 |

结论：LaMa 的 `mask_original` 硬拷贝回贴只能改 mask 内像素，欠遮一定留影；
LGInpaint 在 12px 包络内自查并清掉蒙版外残留，同时 over-mask 下对线稿/边缘的
破坏（over-ring 差、边缘差）只有 LaMa 的约 1/4–1/3，灰度漫画彩色杂斑也更低；
速度约 1.5–2× 快且不需要 torch。exact 模式下两者都能把文字清掉，OCR 计数
（LG 3.50 vs LaMa 3.00 块/页）不足以宣称 LG 更优；**替代收益集中在 dirty mask
场景**，建议按项目风格选型而非直接替换默认值。

**2027-01-01 后续拍板**：用户决定先把 `lg_inpaint` 定为默认修复引擎（`utils/config.py` `ModuleConfig.inpainter` 默认值、`ui_qml/agent_typeset.py::_REPAIR_DEFAULT_INPAINTER`），经长期实测再判断是否保持；`patchmatch` / `lama_large_512px` 仍是低开销备选，`qwen-image-2-1-turbo` 仅在 CUDA 环境提供并跨进程串行。

## 4. 事故记录：GPU 驱动 TDR（`0x116`）与显存排查

2027-01-01 跑探针期间机器卡死并重启。系统日志：

- `Microsoft-Windows-WER-SystemErrorReporting`：BugCheck **`0x00000116`**
  （`VIDEO_TDR_FAILURE`，参数 `0xffffc70fa8013050, ...c0000001, 0x3`），
  留下系统 minidump；
- `Kernel-Power 41` / `EventLog 6008` 记录异常断电重启；不是 CUDA OOM
  异常（那会是 Python 可捕获报错，不会蓝屏/重启）。

触发上下文正是当时探针为提速引入的「按形状分桶的 ORT 会话池」：一个进程里
同时存在 layout 池（2 会话）+ textmask 池（5 会话）+ 原始探针 layout 会话 +
PPOCRv6 会话 + torch/YSGYolo，每开一个 ORT CUDA 会话都另占显存与驱动上下文；
叠加每个新形状的 cuDNN `EXHAUSTIVE` 搜索，最终触发显示驱动超时且无法恢复。
按 `nvidia-smi` 实测（修复前）：4 个 textmask 会话已到 ~1.1GB，继续加会话
线性上涨。

**修复**：删除全部会话池（`utils/onnx_session.py` 不再有池类），每模型单会话；
TextMask 用固定 640 方形输入避免动态换形状重编译；探针一次只跑一个 section
并在段末释放会话。修复后带 `nvidia-smi` 轮询复测（中止阈值 7000MB）：layout
峰值 **1830MB**、textmask **2172MB**、inpaint（含 LaMa + PPOCRv6）**3063MB**，
GPU 温度 44–49°C，全部通过。后续新增 ONNX 模块时：**不要为了性能在一个进程里
多开 ORT CUDA 会话**；需要动态形状就接受单会话的稳态/首形状成本，或用固定
输入尺寸。

## 5. 使用建议

- 想同时得到气泡轮廓 `BubbleShape`、像素级擦除蒙版 + 阴影/发光覆盖、取色与
  方向：文本检测选 `lg_layout`，行检测器按需选 `ysgyolo`（默认，行框质量好）
  或 `ppocrv6_onnx`（纯 ONNX）；修复选 `lg_inpaint` 可配合其更紧的掩膜；
- 仍想保留现有 `ysgyolo` / `ysg_ctd` 检测器：继续用原检测器 + `lg_inpaint`
  修复（LGInpaint 的脏蒙版容错对旧几何框蒙版同样有效）；
- `lg_layout` 的 `refine mask with text mask` / `extract colors` 默认开；
  关掉后者可省一次每块 TextMask 取色但仍保留掩膜；两者都关则只跑 LGLayout
  容器 + 行检测器，不做 TextMask 后处理；
- CPU 可用但慢：TextMask 固定 640 在 CPU 上单块约 0.1–0.2s、LGInpaint 单块
  数百毫秒（实测 `--section smoke` CPU 可跑通）；大批量仍建议 GPU。

## 6. 已知缺口 / 待办

- LGLayout 不输出阅读顺序、无行级框；`panel` 结果暂未接入文字块/阅读顺序；
- LGTextMask 在近方形多列块方向误判（约 10%）、小块/极端字体方向不稳，
  只作区域级兜底；`stroke_rgb` 尚未接入项目描边色（受全局样式覆盖策略限制）；
- LGInpaint 对 over-mask 下的极小高对比 UI 元素在模型卡标注仍有轻微外环漂移；
- 三模型均无明确许可证文本，对外分发前确认授权；
- 深度替代评估还需在带真实「最终成品对照」的彩色复杂页上跑一轮（当前以样张
  工程参考框 + 现有提取器/LaMa 为基线）。
