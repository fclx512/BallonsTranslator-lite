# Qwen-Image 2.1 Turbo 本地修复模型说明

本仓库把上游新增的本地图像修复模型 **Qwen Image 2.1 Turbo** 适配进 fork；注册名保持
`qwen-image-2-1-turbo`，用于按提示词擦除漫画文字、重绘遮罩区域或在画布上生成补绘内容。

## 模型来源与文件

模型由三组固定版本的公开权重/配置组成，全部落在
`data/models/qwen-image-2.1-turbo/`（该目录被 `.gitignore` 忽略，不随仓库跟踪）：

- 生成模型：`unsloth/Qwen-Image-2.1-Turbo-GGUF` 的 `Qwen-Image-2.1-Turbo` Q4_K_M GGUF。
- VAE：`Comfy-Org/Qwen-Image-2.1` 的 `qwen_image_2.1_vae_bf16.safetensors`。
- 文本/视觉编码器：`Qwen/Qwen3-VL-8B-Instruct-GGUF` 的
  `Qwen3VL-8B-Instruct-Q4_K_M.gguf` 与 `mmproj-Qwen3VL-8B-Instruct-F16.gguf`。
- 管线配置与 tokenizer/processor 配置：`Qwen/Qwen-Image-2.1-Turbo` 的
  `model_index.json`、`scheduler/`、`text_encoder/`、`transformer/`、`vae/`、
  `processor/` 下的 JSON/Jinja 配置。

声明位于 `modules/inpaint/inpaint_qwen_image.py::QwenImageTurboInpainter` 的 `download_file_list`：
使用 fork 下载执行器支持的 `files` / `save_files` 字段（不使用 `save_dir`），所有落盘路径
均在 `data/models/qwen-image-2.1-turbo/` 下，共 13 个文件。`model_package` 声明包名、
包目录与体积提示，供设置页「模型文件」展示/删除白名单和缺失检查共用；完整包约
11 GB（实测 13 个文件合计约 10.3 GiB），因此设置 `background_download_only = True`：加载期只检查文件，缺文件抛出
`modules.base.MissingModelFilesError` 并引导到设置页后台下载，不在主线程同步下载。

模型说明与元数据按 fork 约定声明在模块类上：

- `requires_packages`（同 `dependencies`）：`torch`、`torchvision`、`diffusers>=0.41.0`、
  `transformers>=5.17,<6`、`gguf>=0.18`、`safetensors`、`accelerate>=1.0`。
- `model_package = {"name": "Qwen-Image 2.1 Turbo", "dir": MODEL_DIR, "size_hint": "11 GB"}`。

## 依赖与懒加载

- `modules/inpaint/inpaint_qwen_image.py` 顶层只依赖已安装的 `numpy`、`cv2`、`PIL`
  与标准库；`diffusers`、`gguf`、`accelerate` 等推理包只在
  `QwenImageTurboInpainter._load_model` / `modules/inpaint/qwen_image_weights.py::load_pipeline`
  调用期导入。
- `modules/inpaint/qwen_image_weights.py` 顶层同样只依赖标准库与 `utils.logger`；Diffusers
  子类、GGUF 与 Transformers 导入都封装在 `load_pipeline`、`_load_encoder`、
  `enable_cuda_offload`、`remove_block_offload` 内部。缺少可选依赖时模块仍可注册、可展示
  参数页，真正加载时才抛出 `ImportError`。
- `modules/inpaint/qwen_placement.py` 保持纯标准库，用于跨请求固定显存策略。
- `utils/lazy_registry.py` / `utils/registry.py` 保留 `promptable_inpainter` 元数据，
  供画布矩形修复判断是否跳过纯色快捷填充。

## 推理与显存策略

- 生成模型和文本编码器为 NF4/GGUF 量化，VAE 为 bf16 分块解码；`generate_image` 会把
  过小/非 32 倍数边长的裁剪补边到 32px 网格，按短边比例设置输出分辨率后再裁回。
- **低显存模式**（默认开启）：在 CUDA 上把 pipeline 阶段（文本编码器、去噪器、VAE）
  逐个卸载到 CPU，仅把当前阶段搬到 GPU；`modules/inpaint/inpaint_qwen_image.py::_QwenRuntime`
  复用已加载权重并复用同一 CUDA 工作线程，避免反复分配 CPU tensor arena。
- **GPU blocks**（`gpu blocks`，默认 0）：0 表示跟随低显存模式；在 CUDA 上设置为 32 时
  只把输入编码器按块切分，更小的值还会把生成模型按块切分以进一步降低显存峰值。
  非 CUDA 设备忽略该值。
- **CPU**：`device` 可选 `cpu`；CPU 上不使用 offload，模型以 bf16 运行（上游行为），
  速度非常慢，仅用于没有 GPU 的验证。CUDA OOM 时基类 `InpainterBase.memory_safe_inpaint`
  会清缓存重试一次，再失败则临时切到 CPU 重试后恢复原设备。
- 显存迁移策略由 `modules/inpaint/qwen_placement.py::QwenPlacement.capture` / `activate`
  固定在一次请求的准备、重试与多个参考窗口之间。

## 参数

`QwenImageTurboInpainter.params`：

- `device`：`DEVICE_SELECTOR()`，默认跟随本机可用设备。
- `prompt`：修复提示词，默认 `DEFAULT_PROMPT`（去除对白、拟声、手写文字并保持气泡空白）；
  自定义提示词会关闭自动清理色彩拟合（`cleanup`），按生成式重绘结果合成。
- `wide color correction`：使用编辑区外更宽范围的参考画面做颜色拟合；默认关闭。
- `low vram mode`：默认开启，显存紧张时关闭可减少 CPU/GPU 搬运。
- `gpu blocks`：CUDA 分块卸载粒度，0=跟随低显存模式，范围 0–32。

`QwenImageTurboInpainter.updateParam` 校验 `gpu blocks` 必须为 0–32 的整数。

## 画布与管线接入

- 管线选择：设置页「管线 → 图像修复」或运行对话框选择 `qwen-image-2-1-turbo` 即可；
  `InpainterBase.inpaint` 把 `qwen_padding` 等关键字参数转发给 `_inpaint`，`inpaint_by_block=False`，
  整页修复按 `utils/imgproc_utils.py::QwenPadding` 配置的上下文窗口分组处理。
- 画布画笔 / 矩形修复：`ui/drawingpanel.py` 在选中 Qwen 时显示 `QwenPaddingPanel`，
  由 `utils/imgproc_utils.py::inpaint_crop` 把编辑蒙版扩成带上下文参考图的裁剪窗，再交给
  现有 `ModuleManager.canvas_inpaint` / `InpaintThread` 路径；修复结果回到 fork 原有
  `ui/drawing_commands.py::InpaintUndoCommand` 与跨页撤销栈，项目写入仍走 `save_inpainted`
  管线路径。
- 交互式单框/选区修复（`ModuleManager._blktrans_pipeline`）同样为 Qwen 保留编辑区之外的
  上下文参考画面，但只把编辑区写回 `region_inpaint_dict`，避免撤销记录携带上下文窗口。
- 画布矩形与 QML 交互式修复对本地修复器同样保留选区外 RGB 上下文，但结果在写回与 undo 前
  裁回用户选区（`ui/drawingpanel.py::_rect_context_request`、
  `ui_qml/qml_inpaint_worker.py::_run`）；选区提交一次即消费，完成时校验源图/选区新鲜度。
  Qwen 的 alpha 取样仍按工具原有 2.5× 窗口（矩形用 `QwenPadding(minimum=0)`）独立于 RGB
  padding，其他本地修复器的矩形 alpha 取样限制在选区内。
- 画布矩形修复对可提示修复器（`is_promptable_inpainter`）不执行「简单背景」纯色快捷填充，
  始终走模型，保留 fork 其他本地修复器的原有行为。
- 在线 `LLMInpaint` 的「AI 修图」裁剪工具保持原路径，不经过 Qwen 的裁剪/提示词逻辑。
- 设置页参数由 `ui/module_parse_widgets.py::ParamIntSlider` 渲染 `int_slider` 类型，
  `QwenPaddingPanel` 使用 fork 自定义数值控件（不使用原生 `QSpinBox` / `QDoubleSpinBox`）。

## 与上游适配差异与已知限制

- 未引入上游整套撤销/提示词覆盖 UI；保留 fork `InpainterBase.inpaint(..., only_simple=...)`、
  简单背景判定、RGBA alpha 语义和全局跨页撤销栈。
- 新增 `pcfg.drawpanel.qwen_padding`（`utils/config.py::DrawPanelConfig`）并支持配置加载时
  逐字段容错恢复（`utils/config.py::_load_qwen_padding`）；保存仍走 fork `save_config()`。
- 上游 `LLMRequestStopped` 在 fork 中不存在，Qwen 内部停止事件使用
  `modules/inpaint/inpaint_qwen_image.py::QwenInpaintStopped`。
- 2026-12-20 实测（Windows，RTX 5070 Ti Laptop 12 GB，`torch 2.13.0+cu132`、
  `diffusers 0.43.0`、`transformers 5.22.2`、`gguf 0.19.0`、`accelerate 1.16.0`；
  低显存模式开启、`gpu blocks=0`）：13 个文件共约 10.3 GiB；首次遮罩修复（含加载权重）
  29.1 s，同进程第二次修复 6.5 s，峰值 GPU 已分配 6.95 GB / 保留 7.10 GB，输出形状与
  掩膜外像素保持不变。
- 2026-12-25 QML worker 真机复测（RTX 5070 Ti，`torch 2.13.0+cu132`，每次独立子进程、
  含冷加载）：交互修复 worker `ui_qml/qml_inpaint_worker.py` 走 `inpaint_crop` 的
  rect 模式 **41.0s**（峰值显存 7774MB，选区 86×145）、brush 模式 **38.3s**
  （7393MB）；块级任务（`ui_qml/qml_pipeline_worker.py` 的 `task_mode="block"`
  mode 3）**38.6s**（7404MB，返回 1 个 patch）；管线 inpaint 任务 **40.2s**
  （7741MB，全页掩膜外像素精确不变）。均在低显存模式 + `gpu blocks=0` 下完成。
- 国内网络直连 `huggingface.co` 不可达时，后台下载会卡在连接阶段；需在 Settings →
  Network & Mirror Settings 将 `hf_endpoint` 设为 `https://hf-mirror.com`
  （`pcfg.mirror.hf_endpoint`，下载时由 `utils/mirror.py::maybe_mirror_url` 替换前缀）。
