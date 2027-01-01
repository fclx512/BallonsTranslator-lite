# scripts/probes — 真机探针（"测出来的"结论的可复算工具）

这里放的是**一次性排查用过、但结论需要长期复算**的探针脚本：内存归因与释放阶梯、
区域再检测的真机验收。它们不是日常入口，跑之前先读对应的实现文档。

## 前提（三个都容易踩）

1. **必须用便携解释器**：`./ballontrans_pylibs_win/python.exe`。系统 Python 与
   WorkBuddy 托管的那份都缺依赖（cv2／onnxruntime／torch），跑不起来。
2. **脚本里有本机路径常量**（`APP` = 仓库绝对路径、`SAMPLE`／`PROJ` = 样本项目目录）。
   换机器先把这些常量改掉——本目录刻意保持"当时实测的形态"，不做通用化改造，以免
   改坏了再用时对不上文档里的数字。
3. **有真机依赖**：GPU 相关探针要在有 CUDA 的机器上跑；验收类探针要 `data/models/`
   下的检测／识别模型 + 真实项目目录。多数脚本会往 `tmp/` 写输出（`tmp/` 不入库）。

样本目录约定为**只读**（`D:\汉化\施工区`）；需要写操作的实验一律在副本
（`D:\汉化\施工区副本`）上做。探针本身不写项目数据。

## 一、内存归因与释放（文档：`docs/技术实现/内存释放_设计与实现_存档.md`、`区域再检测_设计与实现_存档.md`）

| 脚本 | 做什么 | 关键数字 / 结论 |
|---|---|---|
| `mem_attribution.py` | 区域再检测一次下来，内存长在哪一步、卸得掉吗 | 元凶＝给这条路径新建的 ORT **CUDA 会话**：一次 `detect` +835MB，`unload_model` 只回收 50MB |
| `mem_ort_session_config.py` | ORT 会话配置对照（cudnn 搜索模式 × CPU arena × arena 策略 ＋ CPU 对照）；**每档必须在独立子进程里测** | 三个开关只把峰值 835 → 730，量级不变 ⇒ 事后清缓存救不回来 |
| `mem_device_speed.py` | CPU vs CUDA 的**耗时**对照（会话创建 + 单次小裁剪推理） | 单次推理 CPU 19~93ms vs CUDA 7~21ms，一次手势只差约 20ms；会话重建 0.17s |
| `mem_device_speed_v1.py` | 同上的初版（保留备查，**以 `mem_device_speed.py` 为准**） | — |
| `mem_after_cpu_default.py` | 改成"CPU 检测器 + 用完即卸"之后的复测（走生产路径） | 峰值 **+148MB**、卸完相对基线 +47MB、单次手势 0.21~0.32s |
| `release_ladder.py` | 释放阶梯：卸模型 → `empty_cache` → `cudaDeviceReset` → `EmptyWorkingSet` | 1503 → 1503 → 1503 → **1295** → **111**（reset 才是真还，EmptyWorkingSet 是"交回"）。**reset 那一步只作历史证据**：它的后果见下面 `release_cuda_context_aftermath.py`，能力已从代码里删除 |
| `release_module_attribution.py` | 那 ~690MB 是堆还是驱动/cuDNN DLL 的文件映射（决定进程内能不能救） | 模块工作集 350 → 407MB（`cublasLt64_13.dll` 单项 144MB） |
| `release_after_trim.py` | 交回工作集之后再跑一次 CUDA：还能不能用、多慢、会不会涨回来 | 回升到 420MB，首次 0.33s |
| `release_torch_after_reset.py` | **安全性质疑**：reset 前后 torch（caching allocator / cuBLAS）还能不能用 | 先 `empty_cache()` 再 reset 正常；**不先清就 reset → `CUBLAS_STATUS_INTERNAL_ERROR` + illegal access**（这条是硬约束） |
| `release_cuda_context_aftermath.py` | 两件事：①验收现在的「释放内存」（卸载 + 交回工作集）之后 torch 与 `paddleocr_vl_1_8` 是否照常；②复算**被删掉**的 `cudaDeviceReset` 那一步的后果（本地 ctypes 直调，不走应用代码） | ①工作集 832 → 4.5MB，torch 分配/matmul 照常、VL 加载 4.2s + 识别照常；②reset 之后 `torch.cuda.is_available()` **仍返回 True** 而第一次分配报 `CUDA error: invalid argument`，另一次实测直接段错误（exit `0xC0000005`）⇒ 只多还 70~166MB 却要重启应用、还可能崩进程，**该能力已从代码里删除**（用户 2026-09-20 拍板）。原委见 `docs/技术实现/内存释放_设计与实现_存档.md` §4；探针第 2 步可能打崩进程，故放最后 |

对应实现：`utils/memory_release.py`（两步编排：卸模型 → 交回工作集）+ 设置页
Models → Management 的「释放内存」按钮；`pcfg.region_redetect_device` 默认 `cpu`
就是上面第一条的产物。

## 二、区域再检测真机验收（文档：`docs/技术实现/区域再检测_设计与实现_存档.md` §6）

| 脚本 | 做什么 | 期望值 |
|---|---|---|
| `region_redetect_accept.py` | 在工作副本上跑 `RegionRedetect.plan()`（只读），核对三处拉框的检出 | 063.jpg (350,265)-(690,435) → **5~6 块且全部倾斜**；047.jpeg (560,1200)-(900,1325) → **3 块**；047.jpeg (140,340)-(440,445) → **2 块** |
| `region_redetect_replace_probe.py` | 同一裁剪里 ysgyolo 检出多少、待替换的既有块是什么 | 同区域 ysgyolo **0 块**（复现"ysgyolo 全漏、ppocrv6 补上"的前提）；替换打的是重复/大框，不误伤正常块 |

落点判据的回归台不在本目录，它是常驻入口：`scripts/region_redetect_order.py`。

## 二点五、框扩张 → 译文居中实测（2026-09-19，探针已于 2026-09-26 删除）

批量框扩张已退役，该探针随之删除（登记见 `scripts/audit_registry.json`）。
保留结论备查：扩张后文本**确实按新框重排**（能多排字/换行）；「是否居中」
取决于块自身 `fontformat.alignment`（居中＝新框内重排居中，左＝锚定左上）
——对齐是块属性，不是扩张动作能决定的。该工程 37 块默认全是左对齐。

## 三、泛用工作台的参数复算

不在本目录——已通用化为常驻入口 `scripts/workbench_recalc.py`
（`merge`／`c1`／`queue`／`review`／`hook`／`list`，只读、带 `--project`）。
那份是长期要反复跑的（阈值与默认值靠实战调整），所以做成了带命令行参数的正式脚本，
而不是这里的一次性探针。

## 四、PaddleOCR-VL 接入验收（2026-09-20；2026-12-06 起探针改测 1.8）

For-Manga（`paddleocr_vl_manga`）已于 2026-11-22 退役，验收探针 `ocr_vl_manga_accept.py`
改为跑现存的 PaddleOCR-VL-1.8（`modules/ocr/ocr_vl18.py::PaddleOCRVL18`，
模型目录 `data/models/paddleocr_vl_1_8`）。下表数字是 For-Manga 时代的历史实测，
量级可参考，1.8 换权重后须重测。

性能数字与参数坑见 `modules/ocr/ocr_vl_manga.py`（现为共享基类）模块 docstring；模型文件侧流程见
`docs/技术实现/模型文件管理_测试流程.md` 第 8 节（**只读、不联网**，模型已在本地）。

| 脚本 | 做什么 | 关键数字 / 结论 |
|---|---|---|
| `ocr_vl_tokenizer.py` | 核对 tokenizer 的两条加载路径：「吃仓库自带 tokenizer.json」（`add_prefix_space=None`）与「装 sentencepiece 走 slow→fast 转换」（作者训练时的实际路径） | 两者 **token id 逐条一致**（17/17 样本、词表 101314 全同、chat 模板 token 相同）⇒ 用 A 路即可，**不必引入 sentencepiece**。缺这个 None 参数时缺 sentencepiece 就直接抛 `Cannot instantiate this tokenizer from a slow version`（＝用户遇到的「OCR 失败」）。权重更新后重跑 |
| `ocr_vl_manga_accept.py` | 用施工区副本里块数最多的一页跑逐块识别（与项目内既有 ppocrv6 文本并排 + 相似度）、再试一次整页一次喂，输出耗时与峰值显存；报告写 `tmp/vl_e2e_report.md` | **历史（For-Manga）**：加载 3.8s；加载后 allocated 1.80GB；**峰值 allocated 2.51GB / reserved 3.22GB**（估的「3GB 上下」无误）；单块中位 **192ms**（首块 0.9s 预热）⇒ 约 6s/页，比原文「慢两个数量级」的估算乐观。整页一次喂**不可用**：同页 27 块只出 11 行且无坐标 ⇒ 检测必须自己出 |
| `ocr_vl18_manga_compare.py` | 同一批施工区文字框分别喂官方 `paddleocr_vl_1_8`（PyTorch/transformers）与 `paddleocr_vl_1_8_manga_ft`（llama.cpp GGUF），逐块输出文本、耗时、逐字/NFKC 一致率，并顺带采样 `OCR2:` 副文本；只读、不联网，报告写 `tmp/vl18_manga_ft_compare.md` | **2026-12-20 实测**（施工区前 3 大页 31 块；官方跑 CPU torch、GGUF 跑 Vulkan）：逐字一致 21/31（67.7%），NFKC/去空白后 **27/31（87.1%）**；10 个差异中 6 个只是全角 `？`/`！`→半角，4 个实质差异（1 个空白拟声词块 `ドラブ`/`ガララ`、1 个首字 `ララ…`/`うう…`、2 个长音线 `物ってー`/`物って`、`ーーどうか`/`ーどうか`）；`OCR2:` 仅 1/31 非空（`クリスマス` 假名）。加载 4.74s vs 3.36s；单块中位 1184ms（CPU）vs 56ms（Vulkan）；**2026-12-25 GPU 对照**（官方 CUDA `torch 2.13.0+cu132` vs GGUF Vulkan）：加载 31.33s vs 8.09s、单块中位 155ms（首块 1113ms）vs 47ms（首块 6985ms），逐字 21/31、NFKC 27/31、`OCR2:` 1/31 不变 |

第二条的样本目录常量 `PROJ_DIR` 指向 `D:\汉化\施工区副本`（换机器要改）。
报告是 UTF-8，**别让脚本输出走 PowerShell 管道**——控制台是 GBK，非 ASCII 会乱码。

## 五、检测方向判定核验（2026-09-28）

| 脚本 | 做什么 | 期望值 |
|---|---|---|
| `direction_matrix.py` | `mit_merge_textlines` 方向判定合成矩阵（无需模型）：单行/多行/混合/斜 8° 共 10 组 + `sort_pnts` 直测 4 组；钉住单行修复与多行组既有投票口径（两行平票判竖、三行一票即竖） | 全部 ✅；改投票逻辑前后各跑一次做对比 |
| `direction_probe.py` | 对命令行给出的图片跑**指定检测器**（`--detector`，默认取 config 当前值）真实检测，逐块打印外接框宽高与 `src_is_vertical`；修 `mit_merge_textlines` 单行块恒判竖排的 bug 后核验用（修前横排单行块也全判竖排）。ysgyolo 与 ppocrv6_onnx 都已核验 | 宽扁框（w>h）→ `False`，高瘦框 → `True` |

## 六、上游 ↔ fork 字体/样式数据交叉往返（2026-10-01）

上游克隆路径常量 `BT_UPSTREAM_ROOT` 默认 `D:\ruanjian\BallonsTranslator`（工作树含未提交
FontRegistry/效果栈新架构，本探针测的就是「上游将来的形态」）。单进程同时挂两套包
（fork=`utils.*`、上游=`ballontranslator.*`），跑法：

```bash
./ballontrans_pylibs_win/python.exe scripts/probes/probe_upstream_style_compat.py all
```

| 脚本 | 做什么 | 关键结论（2026-10-01 实测） |
|---|---|---|
| `probe_upstream_style_compat.py` | 双向各构造一个带全部新特性的块（含 synthetic_bold 效果、bend 变换、`_style_name`、字重 700），序列化 → 对方加载 → 再序列化，逐字段裁决 | **方向 A（上游项目→fork）数据层无损**：synthetic_bold 以 `UnknownEffect` 原样透传回吐，工程级 `loaded_without_base_styles` 正确触发；**方向 B（fork 项目→上游）三处差异**：①块无 `text_layout_version` 键（上游 2026-08-29 v1.5.13 才引入）→ 上游按版本 0 升级、**竖排 alignment 被强制改写为 Right(2)**；②块级 `tags` 被上游静默丢弃（deprecated_attributes 都没收）；③fork-only FontFormat 字段（`strikeout`/`punctuation_alignment`/`shadow_include_stroke`/`stroke_color_custom`）上游警告忽略。工程级互开：双方都容忍对方多出的顶层键，pages 均正常加载 |

## 七、家族名空格变体归一验收（2026-10-01）

上游项目转 lite 画布回退宋体的根因：Qt 对家族名按名精确匹配，本机有 8 个
Qt 注册名自带尾随空格的字体（攸望系列，字体文件元数据如此），项目数据里
差一个空格的名字就整体失配。修复在 `ui/text_engine/font_family.py`（空白
折叠索引）+ `ui/text_engine/annotations.py::load_rich_text_html`（setHtml
后逐片段归一）。**必须真机 windows 平台**（offscreen 无字体库），跑法：

```bash
./ballontrans_pylibs_win/python.exe scripts/probes/probe_font_family_spacing.py
```

| 脚本 | 做什么 | 期望值（2026-10-01 实测） |
|---|---|---|
| `probe_font_family_spacing.py` | 四判据：①全字体库身份解析（每个注册名必须原样返回）；②全部空白/大小写变体必须映射到真实注册名；③剥空格名经 `qfont_with_family` 用 `QFontInfo` 解析回正确字体（与修前直接喂 QFont 的回退行为对照）；④富文本 HTML 路径 `load_rich_text_html` 后片段归一 | 368/368 身份通过；8 个带空格注册名（攸望系列）的剥空格名修前回退 Tahoma、修后全部解析回原字体；判据 ④ 片段归一到带空格注册名。改 `font_family.py` / 文档归一逻辑后必须重跑 |

## 八、上游/旧版工程打开全链路验收（2026-10-01）

缘起：用户实测「打开上游工程 → 弹出兼容提示 → 卡死闪退，终端无报错」。真因是
兼容提示窗把无父 `QCheckBox` 临时对象交给 `QMessageBox.setCheckBox`，PyQt6 语句
结束即回收 C++ 对象、box 内部指针悬空（修法与护网见
`ui/mainwindow.py::_maybe_seed_upstream_styles` 与 `tests/test_upstream_notice_dialog.py`）。
本探针把「真实主窗口打开上游工程」整条链路（弹窗 → 点击 → 播种 → 快速样式条同步）
打点跑通，**必须窗口模式**（FramelessWindow 在 offscreen 起不来）。

```bash
./ballontrans_pylibs_win/python.exe scripts/probes/probe_open_upstream_project.py "D:\\汉化\\施工区"
```

| 脚本 | 做什么 | 期望值（2026-10-01 实测） |
|---|---|---|
| `probe_open_upstream_project.py` | 打开指定工程目录，`QMessageBox.exec` 打点（文案/按钮/复选框存活/子对象数）、延迟自动点击可接受按钮、`faulthandler` 看门狗兜卡死；开完打印 `base_styles` 与快速样式条内容。`PROBE_OPEN_AT_STARTUP=1` 走构造期开项目（弹窗出现在 `window.show()` 之前），`PROBE_TICK_CHECKBOX=1` 顺带验证「不再提示」（会写用户 `config.json`，测完记得复位） | 无命名样式的工程：`Icon.Information` 提示窗（OK 由 showEvent 补上、复选框活子对象 1 个）→ 点 OK → `openDir` 正常返回，两条打开路径（UI openDir / 构造期）均干净退出；有命名样式的工程：`Icon.Question` 导入询问（Yes/No，无复选框）→ 点 Yes → 按「预设名 × 身份键」播种大样式、快速样式条同名去重并入、退出零异常 |


## 九、字体自动取色抽查（2026-10-03）

缘起：检测器不产颜色，文字颜色与图片无关。新增掩膜取色（概率图/经典二值化
两条路），判定逻辑见 `docs/技术实现/字体自动取色_设计与实现.md`。本探针把每块
**裁剪成小图**（只含 OCR 文本区）拼成一页给人工目视，避免整页画面进入审查。

```bash
./ballontrans_pylibs_win/python.exe scripts/probes/probe_color_extract.py <图片或目录> --pages 0:19
./ballontrans_pylibs_win/python.exe scripts/probes/probe_color_extract.py <目录> --no-prob
# 带人工调板（模拟项目调板吸附，吸附后 fg 精确等于调板色）
./ballontrans_pylibs_win/python.exe scripts/probes/probe_color_extract.py <目录> --page 12 --palette "#1b19d6,#ffffff,#000000"
```

| 脚本 | 做什么 | 期望值（2026-10-03 实测） |
|---|---|---|
| `probe_color_extract.py` | 跑 ppocrv6 检测 + 逐块取色，打印 `fg/bg/conf/cov` 表并把每块裁剪图（竖排旋转 90°）拼成 `<页名>.png` 落 `out/color_extract/`；`--no-prob` 走经典二值化兜底；`--palette` 模拟项目人工调板吸附。**读图用仓库 `imread`（RGB），与项目管线同口径**——早先用 `cv2.imread`（BGR）掩盖了提取器与管线的通道口径差，探针全对、应用里颜色整体反转（教训记录在设计文档「通道口径」节） | 样张 176 页 / 1220 块：无失败、无低于闸门（0.45）的块；黑字白边取黑、彩字取彩、跨页同角色色值稳定；两条掩膜路径结果一致；带 `--palette "#1b19d6,…"` 时蓝字块 fg 精确等于 `#1b19d6` |

## 十、幽灵字体探针（2026-10-07）

缘起：用户反馈字体下拉有「幽灵字体」——有选项、无任何样式、应用后仍是默认字体。
真因是 `QFontDatabase.families()` 能枚举、DirectWrite 却加载不了的家族（GDI 老光栅
字体、方括号铸字厂名），选中后 Qt 静默替换成默认字体。生产闸门在
`utils/shared.py::_drop_unloadable_families`（`init_font_list` 时过滤，判据＝
QFontInfo 解析结果不落回自身或同归并组，另有 >20% 失配的环境不可信保险丝）。

| 脚本 | 做什么 | 期望值（2026-10-07 实测） |
|---|---|---|
| `font_ghost_probe.py` | 用生产判据复算本机幽灵字体并列明细（解析到哪、有无 styles、是否在 `LEGACY_FONTS`） | 221 个显示家族中幽灵 1 个：`'Courier'` 解析到 `'Courier New'`（有 GDI styles 但渲染是替代字体）；本地化双名零误判。报「某字体是幽灵」时先跑这个核对 |

## 十一、LG 模型栈实测（2027-01-01）

neavo（LinguaGacha）当日发布的三件 ONNX 权重接入实测，设计与结论见
`docs/技术实现/LG模型栈_接入与实测.md`。**不要为提速多开 ORT CUDA 会话**：
曾因按形状分桶会话池把 12GB 机器顶到 GPU 驱动 `0x116` TDR 重启；修复后每模型
单会话、TextMask 固定 640 方形输入，探针峰值 GPU 显存 2.2–3.1GB。

```bash
./ballontrans_pylibs_win/python.exe scripts/probes/lg_models_probe.py --section all
./ballontrans_pylibs_win/python.exe scripts/probes/lg_models_probe.py --section smoke --device cpu
```

| 脚本 | 做什么 | 期望值（2027-01-01 实测） |
|---|---|---|
| `lg_models_probe.py` | `smoke` GPU/CPU 冒烟 + 模块 CPU 跑通；`layout` LGLayout 容器覆盖率与 `LGLayoutDetector` 全链路；`textmask` 黑白归档取色/方向/擦除掩膜 + 彩色页取色对照；`inpaint` LGInpaint vs LaMa 在 exact/over/shift/under 下的时间、色偏、过遮线稿保留与欠遮残留 | 布局覆盖 163/170=95.9%；TextMask 黑白取色 166/166 一致、彩色页 30/30 一致、单块 19ms；LGInpaint 过遮 ring 差 1.26/4.68、欠遮残留 0.000/0.000/0.269 vs LaMa 全 1.000、0.57–0.62s/页 vs LaMa 1.0s/页 |
