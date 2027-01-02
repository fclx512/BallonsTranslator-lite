# LG 视觉模型接入与验证

> 2027-01-02。记录 neavo 的 LGLayout / LGTextMask / LGInpaint 三个 ONNX 模型在本 fork 的接入方式、参数、与既有 Koharu 管线的人工工程对照结果，以及它们在 Agent 嵌字流程中能替代的字段工作。
> 参考实现来自模型卡与 `neavo/LinguaGacha`（2027-01-02 提交系列）；本 fork 与本地上游克隆此前均无对应适配。

## 一、模型与运行条件

三个模型均为 Apache-2.0、动态 FP32 ONNX（opset 17）、纯 CPU ONNX Runtime 推理，不依赖 torch。

| 模型 | HuggingFace 仓库 / revision | 落盘文件 | 体积与输入输出 |
|------|------------------------------|----------|----------------|
| LGLayout-20270101-v2 | `neavo/LGLayout-20270101-v2` / `1990ef48b88b3ce8d1aa7e120637ef3bda54e5f6` | `data/models/lg_layout_20270101_v2/layout.onnx`、`layout_config.json` | 37.58 MB；输出 `bubble`（框 + 掩膜）、`block`（框）、`panel`（框）；长边 320–1024、stride 32、灰度 114 填充；框阈值 bubble/block 0.35、panel 0.45，NMS IoU 0.70 |
| LGTextMask-20270101-v2 | `neavo/LGTextMask-20270101-v2` / `b8b6d0eafe9abcb34803d2c89f21e28f3bc87c08` | `data/models/lg_layout_20270101_v2/text_mask.onnx`、`text_mask_config.json` | 29.44 MB；输入 RGB + 二值 prompt（4 通道），stride 32；输出 `erase` / `core` / `stroke` 概率图与 `[is_vertical, sin, cos]`；阈值 erase 0.42，core 0.72/0.55/0.35，stroke 0.72/0.55，描边门槛 ≥16 px、≥8% 字芯面积、LAB ΔE≥24；方向训练域 ±45° |
| LGInpaint-20270101-v2 | `neavo/LGInpaint-20270101-v2` / `07d31b04f5a0c4d6ee266f87cca33ad8974977a7` | `data/models/lg_inpaint_20270101_v2/model.onnx`、`config.json` | 103.59 MB；输入完整未遮挡 RGB `[0,1]` + 粗二值 mask，stride 64；输出 `inpainted`；12 px 方形 L∞ 包络外像素保持原样；FFC ResNet 27.1M 参数 |

文件名与 SHA-256 已写入各模块 `download_file_list`，可通过设置页模型管理下载；`data/models/` 不入 git。

## 二、接入实现

| 模块 / 符号 | 职责 |
|-------------|------|
| `utils/lg_onnx.py::create_session` | 统一创建 ORT CPU 会话（4 线程、关闭 intra-op spinning），三个模型共用 |
| `utils/lg_textmask.py::run_text_mask` | LGTextMask 预处理与推理；右/下反射填充、prompt 零填充，保持 RGB 通道顺序 |
| `utils/lg_textmask.py::analyze_region` | 按 prompt 外扩窗口推理，返回 erase 掩膜、颜色/描边指标、方向与倾角；erase 限制在 prompt 包络内 |
| `utils/lg_textmask.py::sample_style` | 按核心/描边概率取色：主色分箱（`_dominant_color`），极暗/极亮低彩度吸附纯黑/纯白（`_snap_text_rgb`）；描边面积比按主档 0.55 计数，高置信档仅用于减少混色；描边宽度由距离变换估计。白描边彩字上模型常把白描边判成 core、彩色笔画落在低置信 stroke（<0.55），core 亮无彩且无常规描边时用 0.30/0.25/0.20 低阈值兜底取彩色填充，避免把前景色写成白色 |
| `utils/lg_textmask.py::estimate_source_font_size` | 沿换行轴投影切主行带，取 P75 墨高 ×1.15 估原文字号（保留标点/空区返回空、短文本形兜底） |
| `utils/lg_textmask.py::orientation_decision` | 复用 LinguaGacha 的方向与倾角门控（短文本/低像素不自动旋转、死区 8°、上限 50°） |
| `modules/textdetector/detector_lg_layout.py::LGLayoutDetector` | 注册名 `lg_layout`；继承 `KoharuDetector` 的块构建与行检测框架；新增 layout 推理、框解码/NMS、气泡内缩/去重、无框块去重与组合框过滤、分镜阅读顺序、逐块 `LGTextMask` 后处理；写回 `fg_colors`、`stroke_width`、`bg_colors`、`stroke_color_custom`、`_source_font_size` 与气泡/竖排方向 |
| `modules/inpaint/inpaint_lg.py::LGInpaint` | 注册名 `lg_inpaint`；按块裁剪执行，超大块缩放到 768×768/长边 1280 预算；非原生尺寸先做残差环融合；只合成 12 px 方形包络内的像素 |

接入参数与集成点：

- `lg_layout`：`requires_packages = ["onnxruntime", "onnxocr"]`，`background_download_only = True`，`model_package.dir = data/models/lg_layout_20270101_v2`；`download_file_list` 同时包含默认行检测器 PP-OCRv6 det 模型。
- `lg_layout` 主要参数：`device`（默认 cpu）、`label`（bubble/block 默认开）、`line detector`（`ppocrv6_onnx` 默认、`ysgyolo` 可选、`none` 可关）、`line confidence/IoU/merge/size`、`bubble padding 8`、`mask dilate size 0`、`extra mask dilation 0`、`extract colors`（默认开）、`panel reading order`（默认开）、`font size multiplier`。
- `lg_inpaint`：`requires_packages = ["onnxruntime"]`，`background_download_only = True`，`model_package.dir = data/models/lg_inpaint_20270101_v2`。
- 启动兜底：`launch.py::_ensure_module_fallback` 在无 torch 但有 onnxruntime 时保留 `lg_layout`（默认行检测器为 ONNX）；`lg_inpaint` 在无 torch 但有 onnxruntime 时保留。
- QML 低开销修复白名单：`ui_qml/main_window_controller.py::_LOW_COST_REPAIR_MODELS` 已纳入 `lg_inpaint`。
- UI 说明卡：`ui/model_intros.py::INTRO_TEXTS` 的 `textdetector:lg_layout` 与 `inpainter:lg_inpaint` 已补中英文；`translate/zh_CN.ts` / `.qm` 同步重编。
- 回归测试：`tests/test_lg_models.py` 覆盖注册/下载清单/说明卡、颜色与描边采样规则、字号投影、合成模型推理、布局解码/NMS/去重与 12 px 修复包络。

## 三、验证方法

- 环境：纯 CPU 环境（AMD Radeon 780M，无 CUDA），CPU ONNX Runtime；管线由 `ui_qml/qml_pipeline_worker.py` 无头执行 `recognize` 与 `inpaint`，翻译关闭、`render_after_pipeline=false`。
- 样本与人工基准：
  - 主样本「马娘_爱就在这里」的 12 页子集（与既有独立翻嵌验证相同的 12 页；人工工程该 12 页共 140 原始块、130 非空块、10 个带描边块）。
  - 冒烟样本「黑暗特雷森」的 `003.jpg`–`008.jpg` 6 页（人工非空块 68 个、无描边）。
- 对照组：
  - 基线：既有 `马娘_12页` 独立验证工程，检测 `koharu`（行检测 `ysgyolo`）、修复 `patchmatch`、OCR `paddleocr_v6_onnx`。
  - LG 主方案：检测 `lg_layout`（默认行检测 `ppocrv6_onnx`）、修复 `lg_inpaint`；另测行检测 `ysgyolo` 变体仅作耗时/字段对照。
- 指标口径：人工非空块＝含非空 `text` 或 `stroke_width>0`；覆盖命中＝块交集 ≥ 对方块面积 50%；一对一块按交集/包含评分贪心匹配后统计方向、颜色、描边、字号；`_source_font_size` 误差以人工 `fontformat.font_size` 为参照计算相对误差；修复耗时为管线任务 `elapsed`，掩膜面积为 `mask/*.png` 非零像素数。

## 四、实测结果

### 4.1 马娘 12 页：检测、字段与清洗

| 指标 | 基线 Koharu + ysgyolo + PatchMatch | LG（ppocrv6 行检测 + LGInpaint） | 人工基准 |
|------|------------------------------------|-----------------------------------|----------|
| 检测块数 | 140 | 127 | 130 非空（140 原始） |
| 人工非空块覆盖 | 83.1%（108/130） | 90.8%（118/130） | — |
| 管线块被人工覆盖 | 75.7%（106/140） | 87.4%（111/127） | — |
| 多余管线块 | 34 | 16 | — |
| 一对一块数 | 114 | 115 | — |
| 竖排/方向一致 | 97.4%（111/114） | 98.3%（113/115） | — |
| 前景色深/浅一致 | 114/114 | 115/115（白字 2/2） | — |
| 前景色平均 RGB 距离 | 8.5 | 7.6 | — |
| 描边匹配 TP / FP / FN | 0 / 0 / 6 | 6 / 0 / 2 | 一对一对中 8 个；全部 10 个 |
| 描边颜色一致 | — | 6/6 | — |
| 描边宽度平均绝对差 | — | 0.087（人工多为 0.2 风格值） | — |
| `_source_font_size` 相对误差均值 | 30.4% | 13.7% | — |
| `_source_font_size` 20% 内 | 54/114 | 94/115 | — |
| `_source_font_size` 误差 >50% | 12 | 1 | — |

说明：

- 基线 12 页的 6 个匹配描边块全部未检出；LG 自动补出 057 页 4 个白描边、065 页 1 个白描边、092 页标题黑描边（共 6 个，颜色与人工一致）；ppocrv6 行检测变体无描边误报，ysgyolo 变体多 1 个 047 页白底白描边误报。
- 剩余 4 个人工描边块：014 页手写 SFX 整块漏检；047 页小拟声词与 092 页“孤独に抱え続けてきた葛藤”大字在原图无可见描边，属于人工为可读性追加的风格描边；092 页 `オュニヴァース` 与主标题被 LG 并为一块，计入覆盖块但未形成独立描边配对。
- 漏检集中在拟声词/小字（007 页 `ハア`、014 页 `てれつ`、047 页 `カーン`/`スフィーう`、076 页 `うク…` 等）与人工拆块差异（045 页资料卡）；这些仍由 Agent 目检补齐。
- 人工工程 001 页唯一块的 `xyxy` 与原图文字位置偏差约 150 px，基线与 LG 均按几何覆盖计为未命中；不影响其余字段统计。

耗时与掩膜：

| 项目 | 基线 / 对照 | LG 主方案 | 变化 |
|------|-------------|-----------|------|
| `recognize` 总耗时（12 页） | —（对照：LG + ysgyolo 122.06 s） | 34.78 s | — |
| 其中 detect | LG + ysgyolo 102.17 s（8.51 s/页） | 15.58 s（1.30 s/页） | 行检测切换约 6.6× 加速 |
| 其中 OCR | 16.55 s（LG + ysgyolo） | 18.42 s | — |
| `inpaint` 总耗时（12 页） | 40.86 s（PatchMatch） | 46.55 s（LGInpaint） | +13.9% |
| 清理掩膜非零像素 | 1,593,407 | 610,323 | -61.7% |

修复质量抽查（007/057/092 原图-基线-LG 三联图）：对话气泡与说明文字基本清除；057 这类密集说明文字页两种修复均残留少量笔画；以人工文本块内“与块背景中位亮度相差 >60 的原文字像素在修复后仍保持高对比”的代理指标统计，LG 11.6% 对 PatchMatch 15.5%（该口径包含块内插画像素，仅作抽样参考）。LG 掩膜更贴近字芯，12 页多数页保留了文字以外线条；LGInpaint 的 12 px 包络约束由 `tests/test_lg_models.py` 与实现共同固定。

### 4.2 黑暗特雷森 6 页冒烟

| 指标 | 结果 |
|------|------|
| 检测块数 / 人工非空 | 69 / 68 |
| 人工框覆盖 / 管线覆盖 | 100.0%（68/68）/ 94.2%（65/69） |
| 方向一致 | 100%（67/67） |
| 前景色 RGB 距离 / 深色一致 | 0.0 / 67/67（纯黑吸附生效） |
| 描边 TP / FP / FN | 0 / 0 / 0（人工该 6 页无描边，无误报） |
| `_source_font_size` 相对误差均值 / 20% 内 / >50% | 12.9% / 63/67 / 0 |
| `recognize` 总耗时（detect / OCR） | 20.64 s（13.02 s / 7.09 s） |
| `inpaint` 总耗时 / 清理掩膜像素 | 41.48 s / 811,934 |

### 4.3 对 Agent 嵌字工作量的影响

上一轮同 12 页独立翻嵌的 Agent 补丁（139 块）修改了 translation 130、font_family 130、font_weight 130、frgb 39、alignment 109、font_size 80、line_spacing 129、letter_spacing 128、xyxy 102、stroke_width 5、srgb 5、vertical 2、bubble_layout 1。LG 接入后，管线直接承担了其中靠视觉提取/测量的字段：

- 字体大小先验：`_source_font_size` 误差 >50% 的块 12 → 1，20% 内 54 → 94，框块可少一轮按原图估字号；气泡块仍优先 `_detected_font_size`，由项目拟合流程处理。
- 颜色与描边：核心色完成主色分箱与黑白吸附，深/浅一致 115/115，白字 2/2；可见描边 6 个自动写回 `stroke_width`/`srgb` 且颜色全对，Agent 只需处理剩余风格描边与背景适配。
- 方向与块几何：方向一致 98.3%（黑暗样本 100%），多余块从 34 降到 16，人工非空覆盖提高 7.7 个百分点，减少 Agent 补漏与去重。
- 验证了 Agent 读取链路：对最终 LG 工程执行 `tools/agent_typeset.py prepare` 与 `tools/agent_typeset.py package` 均成功（127 块，77 个 source region），后续 Agent 仍负责译文、字体家族/字重、对齐/断行、气泡排版与最终审阅这些 LG 不提供的部分。

复现命令（模型文件就位后）：

```bash
./ballontrans_pylibs_win/python.exe -m pytest tests/test_lg_models.py -q
./ballontrans_pylibs_win/python.exe scripts/verify.py
```

配置侧把 `module.textdetector` 设为 `lg_layout`、`module.inpainter` 设为 `lg_inpaint`，并按需调整 `textdetector_params.lg_layout` 的 `line detector`（默认 `ppocrv6_onnx`）、`label` 与 `extract colors`；其余字段沿用现有管线配置。
