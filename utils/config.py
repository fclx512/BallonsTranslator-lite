import copy
import json
import os
import os.path as osp
import string
import traceback
from dataclasses import field, fields, is_dataclass
from datetime import datetime
from typing import Dict, List

from . import shared
from .fontformat import FontFormat, PunctuationPosition
from .imgproc_utils import QwenPadding
from .io_utils import json_dump_nested_obj, np, serialize_np
from .logger import logger as LOGGER
from .structures import Config, nested_dataclass


class RunStatus:
    FIN_DET = 1
    FIN_OCR = 2
    FIN_INPAINT = 4
    FIN_TRANSLATE = 8
    FIN_ALL = 15


class LLMGlossaryMode:
    """Canonical glossary selection modes stored in module config.

    >>> LLMGlossaryMode.Matching
    'matching'
    """

    Matching = 'matching'
    All = 'all'
    Valid = (Matching, All)


class SingleBlkTranslateMode:
    """单框翻译策略(设计方案 §9):plain = 单条直译,context = 轻量 agent 注入本页块。

    >>> SingleBlkTranslateMode.Plain
    'plain'
    """

    Plain = 'plain'
    Context = 'context'
    Valid = (Plain, Context)


@nested_dataclass
class ModuleConfig(Config):
    # 默认检测器取 ysgyolo：它刻意忽略难以识别的拟声词、只认清晰的气泡文本，
    # 正是本项目的主流工作流（下游的区域再检测另有自己的检测器设置项）。
    # 它需要 ultralytics，缺依赖或缺模型文件时 launch.py 会按既有兜底降级。
    textdetector: str = "ysgyolo"
    ocr: str = "paddleocr_v6_onnx"
    inpainter: str = "lama_large_512px"
    translator: str = "None"
    enable_detect: bool = True
    keep_exist_textlines: bool = False
    enable_ocr: bool = True
    enable_translate: bool = True
    enable_inpaint: bool = True
    textdetector_params: Dict = field(default_factory=lambda: dict())
    ocr_params: Dict = field(default_factory=lambda: dict())
    translator_params: Dict = field(default_factory=lambda: dict())
    inpainter_params: Dict = field(default_factory=lambda: dict())
    translate_source: str = "日本語"
    translate_target: str = "简体中文"
    # 是否注入前页历史(设计方案 §12:阶段 4 由 page/history 枚举简化为开关,默认开)
    llm_translate_context: bool = True
    llm_prior_context_token_budget: int = 4096
    llm_glossary_path: str = ''
    llm_glossary_mode: str = LLMGlossaryMode.Matching
    single_blk_translate_mode: str = SingleBlkTranslateMode.Plain
    # 剧情注入开关(工作台阶段 3):全局梗概进 agent system 稳定前缀,
    # 强制注入项可驱逐可选历史页;仅影响翻译注入,不影响工作台本身
    llm_story_context: bool = True
    # agent 翻译每轮状态写 utils/debug_log.py(阶段 5 F 类;原 beta 的
    # context_translation_debug_log 已合并进此开关)
    agent_translation_debug_log: bool = False
    # 「跳过简单情况」默认关闭：它只是省一次修复模型的提速，半透明气泡
    # 仍有被整只涂平的风险（#1364）。在运行对话框显式勾选后才启用。
    check_need_inpaint: bool = False
    load_model_on_demand: bool = True
    empty_runcache: bool = False
    render_after_pipeline: bool = True
    model_profiles: str = ""
    # 全局激活的 LLM profile 名（模型管理页「使用」按钮写）。各模块的选择器
    # 默认跟随它；显式选了别的可用项则以模块选择器为准（见
    # utils/profile_manager.py::resolve_profile）。
    default_profile: str = ""
    finish_code: int = 15

    def get_params(self, module_key: str, for_saving=False) -> dict:
        d = self[module_key + "_params"]
        if not for_saving:
            return d
        sd = {}
        for module_key, module_params in d.items():
            if module_params is None:
                continue
            saving_module_params = {}
            sd[module_key] = saving_module_params
            for pk, pv in module_params.items():
                if pk in {"description"}:
                    continue
                if pk.startswith("__"):
                    continue
                if isinstance(pv, dict):
                    # 正常路径是已合并的 {type, value} 模板；配置刚加载、尚未
                    # 经 merge_config_module_params 时，嵌套值参数本身就是裸值
                    # （如 label 的 dict），按原样保存即可。
                    pv = pv.get("value", pv)
                saving_module_params[pk] = pv
        return sd

    def get_saving_params(self, to_dict=True):
        params = copy.copy(self)
        params.ocr_params = self.get_params("ocr", for_saving=True)
        params.inpainter_params = self.get_params("inpainter", for_saving=True)
        params.textdetector_params = self.get_params("textdetector", for_saving=True)
        params.translator_params = self.get_params("translator", for_saving=True)
        if to_dict:
            return params.__dict__
        return params

    def stage_enabled(self, idx: int):
        if idx == 0:
            return self.enable_detect
        elif idx == 1:
            return self.enable_ocr
        elif idx == 2:
            return self.enable_translate
        elif idx == 3:
            return self.enable_inpaint
        else:
            raise Exception(f"not supported stage idx: {idx}")

    def all_stages_disabled(self):
        return (
            self.enable_detect
            or self.enable_ocr
            or self.enable_translate
            or self.enable_inpaint
        ) is False

    def __post_init__(self):
        if not isinstance(self.llm_translate_context, bool):
            self.llm_translate_context = True
        if not isinstance(self.llm_story_context, bool):
            self.llm_story_context = True
        if not isinstance(self.agent_translation_debug_log, bool):
            self.agent_translation_debug_log = False
        if not isinstance(self.llm_glossary_path, str):
            self.llm_glossary_path = ''
        if not isinstance(self.default_profile, str):
            self.default_profile = ''
        if self.llm_glossary_mode not in LLMGlossaryMode.Valid:
            self.llm_glossary_mode = LLMGlossaryMode.Matching
        if self.single_blk_translate_mode not in SingleBlkTranslateMode.Valid:
            self.single_blk_translate_mode = SingleBlkTranslateMode.Plain
        if (
            not isinstance(self.llm_prior_context_token_budget, int)
            or isinstance(self.llm_prior_context_token_budget, bool)
            or self.llm_prior_context_token_budget <= 0
        ):
            self.llm_prior_context_token_budget = 4096
        self.update_finish_code()

    def update_finish_code(self):
        self.finish_code = (
            self.enable_detect * RunStatus.FIN_DET
            + self.enable_ocr * RunStatus.FIN_OCR
            + self.enable_translate * RunStatus.FIN_TRANSLATE
            + self.enable_inpaint * RunStatus.FIN_INPAINT
        )


@nested_dataclass
class DrawPanelConfig(Config):
    pentool_color: list = field(default_factory=lambda: [0, 0, 0])
    pentool_width: float = 30.0
    pentool_shape: int = 0
    inpainter_width: float = 30.0
    inpainter_shape: int = 0
    magicwand_tolerance: int = 32
    magicwand_range: int = 0
    magicwand_fill_mode: int = 0
    inpaint_crop_ratio: str = ""
    inpaint_crop_mode: bool = False
    current_tool: int = 0
    ai_mask_mode: int = 0
    rectool_auto: bool = False
    rectool_method: int = 0
    recttool_dilate_ksize: int = 0
    shape_fill_shape: str = "rectangle"
    shape_fill_color: str = "#ffffff"
    shape_fill_alpha: int = 255
    shape_border_enabled: bool = False
    shape_border_width: int = 5
    shape_border_color: str = "#000000"
    photoshop_path: str = ""
    qwen_padding: QwenPadding = field(default_factory=QwenPadding)
    # Unified repair panel: "" follows pcfg.module.inpainter; "LLMInpaint"
    # selects the cloud LLM repairer without overriding the pipeline inpainter.
    repair_model: str = ""
    # Low-footprint models (LaMa / PatchMatch) that remember auto-repair.
    auto_inpaint_models: list = field(default_factory=list)


@nested_dataclass
class MirrorConfig(Config):
    """Mirror/registry settings for domestic users.

    Empty strings = use default (official) sources.
    """

    pip_index_url: str = ""
    pip_extra_index_url: str = ""
    hf_endpoint: str = ""
    github_mirror: str = ""


# ── Pie menu defaults & legacy migration ────────────────────
# The pre-2026-08-11 single-menu layout (still present in old config.json
# files as ``pie_sectors``); used only to decide the migration path.
_LEGACY_PIE_SECTORS = [
    ["ocr_translate"],                              # 0 top
    ["ocr"],                                        # 1 upper-right
    ["copy"],                                       # 2 right
    ["paste"],                                      # 3 lower-right
    ["delete"],                                     # 4 bottom
    ["merge"],                                      # 5 lower-left
    ["align_left", "align_right", "align_hcenter"], # 6 left (stacked)
    ["translate"],                                  # 7 upper-left
]

# Default menu template: one trigger key per menu, sector count sized to the
# content (4/6/8) so no ring sector is left as a dead zone.  Undo/redo, page
# navigation and zoom were dropped from the defaults (2026-08-14): they have
# universal shortcuts (Ctrl+Z/Y, PgUp/PgDn, wheel) and only waste menu slots.
# Each menu keeps two *independent* layouts — ``slots`` (ring) and ``panels``
# (list): switching the style only shows one, they never convert into each
# other (decision 2026-08-16).
DEFAULT_PIE_MENUS = [
    {
        "id": "edit",
        "name": "Editing",
        "trigger": "Tab",
        "sectors": 8,
        "layout": "ring",
        "slots": [
            ["copy", "copy_src"],
            ["paste", "paste_src"],
            ["delete"],
            ["clip_overflow", "seq_badge", "overflow_mode"],
            [],
            ["drag_decorations", "snap_alignment"],
            [],
            []
        ],
        "direction": "right",
        "panels": [
            ["copy", "copy_src"],
            ["paste", "paste_src"],
            ["delete"],
            ["drag_decorations"],
            ["snap_alignment", "seq_badge", "clip_overflow"]
        ]
    },
    {
        "id": "align",
        "name": "Alignment",
        "trigger": "X",
        "sectors": 8,
        "layout": "list",
        "slots": [
            ["align_top"],
            ["align_vcenter", "align_hcenter"],
            ["align_right"],
            [],
            ["align_bottom"],
            ["reset_angle", "squeeze"],
            ["align_left"],
            ["merge"]
        ],
        "direction": "right",
        "panels": [
            ["align_top", "align_bottom"],
            ["align_hcenter", "align_vcenter"],
            ["align_left", "align_right"],
            ["reset_angle", "squeeze", "merge"],
            []
        ]
    },
    {
        "id": "pipeline",
        "name": "Pipeline",
        "trigger": "C",
        "sectors": 4,
        "layout": "ring",
        "slots": [
            [],
            [],
            [],
            ["ocr_translate_inpaint", "ocr_translate", "ocr"]
        ],
        "direction": "right",
        "panels": [
            [],
            [],
            [],
            [],
            []
        ]
    }
]


def migrate_legacy_pie(legacy: List[List[str]]) -> List[dict]:
    """Migrate a legacy ``pie_sectors`` value to the ``pie_menus`` model.

    An untouched default becomes the three-menu template; a customized
    layout is kept as the first ("edit") menu with the two other default
    menus appended (the user can delete them).  The legacy layout is
    always 8 sectors — keep its own sector count, not the new template's.
    """
    if legacy == _LEGACY_PIE_SECTORS:
        return copy.deepcopy(DEFAULT_PIE_MENUS)
    # The legacy model had no list layout — seed one from the ring's right
    # half (sectors 0..n//2 incl. the poles) so the first style switch is
    # coherent.  The two layouts stay independent afterwards.
    # ``normalize_pie_menu`` re-validates the panel shape/caps on load.
    panels = [list(s) for s in legacy[: len(legacy) // 2 + 1]]
    panels += [[] for _ in range(5 - len(panels))]
    menus = [dict(DEFAULT_PIE_MENUS[0], sectors=len(legacy),
                  slots=copy.deepcopy(legacy), panels=panels)]
    menus += [copy.deepcopy(m) for m in DEFAULT_PIE_MENUS[1:]]
    return menus


@nested_dataclass
class AutoTateChuYokoConfig(Config):
    """Automatic tate-chu-yoko detection settings (upstream v1.5.12 parity).

    Consumed by the pipeline's background tate-chu-yoko pass; its UI is
    added in a later node.
    """

    enabled: bool = False
    max_length: int = 4
    include_numbers: bool = True
    include_letters: bool = False
    additional_chars: str = ""

    def allowed_characters(self) -> frozenset[str]:
        """Return the configured character categories as one lookup set."""
        characters = set(self.additional_chars)
        if self.include_numbers:
            characters.update(string.digits)
        if self.include_letters:
            characters.update(string.ascii_letters)
        return frozenset(characters)

    def __post_init__(self) -> None:
        for setting in fields(self):
            value = getattr(self, setting.name)
            valid = type(value) is setting.type
            if setting.name == "max_length":
                valid = valid and 1 <= value <= 99
            if not valid:
                LOGGER.warning(
                    f"Discard invalid auto_tate_chu_yoko.{setting.name} config."
                )
                setattr(self, setting.name, setting.default)


# ysg_ctd 配置段在参数继承修复之前可能留着模板里的失效默认路径；这个值
# 从未在盘上存在过，保留它会让检测器静默回退到 OBB 权重。
LEGACY_YSG_CTD_MODEL_PATHS = {
    "data/models/ysgyolo_1.2_OS1.0.pt",
    "ysgyolo_1.2_OS1.0.pt",
}


def migrate_legacy_ysg_ctd_params(textdet_params: dict):
    """Adopt the configured ysgyolo checkpoint in a stale ysg_ctd section.

    Example:
        >>> params = {
        ...     'ysgyolo': {'model path': 'ysgyolo_yolo26_2.0.pt'},
        ...     'ysg_ctd': {'model path': 'data/models/ysgyolo_1.2_OS1.0.pt'},
        ... }
        >>> migrate_legacy_ysg_ctd_params(params)
        >>> params['ysg_ctd']['model path']
        'ysgyolo_yolo26_2.0.pt'
    """

    if not isinstance(textdet_params, dict):
        return
    ysg_ctd = textdet_params.get("ysg_ctd")
    ysgyolo = textdet_params.get("ysgyolo")
    if not isinstance(ysg_ctd, dict) or not isinstance(ysgyolo, dict):
        return
    model_path = ysg_ctd.get("model path")
    ysg_model_path = ysgyolo.get("model path")
    if (
        isinstance(model_path, str)
        and model_path in LEGACY_YSG_CTD_MODEL_PATHS
        and isinstance(ysg_model_path, str)
        and ysg_model_path
        and ysg_model_path != model_path
    ):
        LOGGER.info(
            "Migrated ysg_ctd model path from legacy default %r to the configured "
            "ysgyolo checkpoint %r.",
            model_path,
            ysg_model_path,
        )
        ysg_ctd["model path"] = ysg_model_path


@nested_dataclass
class ProgramConfig(Config):
    module: ModuleConfig = field(default_factory=lambda: ModuleConfig())
    drawpanel: DrawPanelConfig = field(default_factory=lambda: DrawPanelConfig())
    mirror: MirrorConfig = field(default_factory=lambda: MirrorConfig())
    global_fontformat: FontFormat = field(default_factory=lambda: FontFormat())
    recent_proj_list: List = field(default_factory=lambda: list())
    show_page_list: bool = False
    imgtrans_paintmode: bool = False
    imgtrans_textedit: bool = True
    imgtrans_textblock: bool = True
    mask_transparency: float = 0.0
    original_transparency: float = 0.0
    original_transparency_preset: int = 20
    open_recent_on_startup: bool = True
    check_update_on_startup: bool = False

    let_fntsize_flag: int = 0
    let_fntstroke_flag: int = 0
    # 字体颜色：0=由程序决定（检测器自动取色，回落块自身颜色），
    # 1=使用全局设置（管线结束后用全局样式的前景色覆盖所有块）。
    # 描边色（srgb）不受本开关影响，仍随全局样式下发。
    let_fntcolor_flag: int = 0
    let_alignment_flag: int = 0
    let_writing_mode_flag: int = 0
    let_family_flag: int = 0
    punctuation_position: int = PunctuationPosition.Simplified
    halfwidth_jp_corner_brackets: bool = False
    halfwidth_jp_corner_brackets_horizontal: bool = False
    auto_tate_chu_yoko: AutoTateChuYokoConfig = field(
        default_factory=AutoTateChuYokoConfig
    )
    compact_vertical_punctuation_spacing: bool = True
    quick_insert_characters: str = "『』「」♥♡★☆※♩♬"
    let_uppercase_flag: bool = True
    auto_squeeze_after_run: bool = True
    # 管线跑完后把 Koharu/气泡块按气泡轮廓重新拟合（字号+折行）；关闭只保留
    # 检测阶段给出的框，不自动改排版。非气泡块仍走 auto_squeeze_after_run。
    let_autolayout_flag: bool = True
    # 自动排版时文字与气泡轮廓之间的留白比例（按字墨高度的比例，下限 4px）。
    # 0 = 只留 4px；1 = 整字高。手动气泡约束排版也读取这个值。
    bubble_margin_ratio: float = 0.75
    # 开启自动字号时，把同页（或手选批次）里偏大的对白压到成功拟合字号的上中位数；
    # 同一共享气泡内字号相近的成员取统一字号。默认关闭，保持逐块拟合。
    consistent_dialogue_size: bool = False
    # 描边色自动跟随文字反色（黑字白边/白字黑边）全局开关；关闭后未手动指定的
    # 块描边色按存档 srgb 渲染，不再随字体颜色联动。
    stroke_auto_follow: bool = True
    text_styles_path: str = osp.join(shared.DEFAULT_TEXTSTYLE_DIR, "default.json")

    # 撤销步数上限（Blender 式 Max Steps）：0=无限；文本/绘制两栈同时生效。
    # 截断发生在后续 push 时（丢最旧），保存点被截掉则保持「未保存」直到
    # 下次保存（Qt cleanIndex 落 -1 哨兵，实测无假「已保存」）。
    undo_steps_limit: int = 0

    # 批量操作落盘备份的版本数（规划 D35）：等同于「可连续撤销的批量操作
    # 步数」。每个批量操作执行前写一版（项目 JSON + 受影响矩形的像素前图），
    # 超出即删最旧；默认 1、上限 5（utils/batch_versions.py 内再夹一次）。
    batch_backup_versions: int = 1

    # 区域再检测（人工拉框 → 只在框内跑检测 + OCR）使用的检测器。默认
    # ppocrv6_onnx：它的 DB 四边形在小裁剪里等效放大 1.5 倍，正是补 ysgyolo
    # 漏检（成片漏检横排文本）的强项。该项**不需要频繁修改**——换检测器会在
    # 首次触发时重建 ONNX 会话（数秒）。
    region_redetect_detector: str = "ppocrv6_onnx"

    # 区域再检测的检测器跑在哪个设备（"cpu" / "cuda"）。**默认 cpu**：实测
    # （tmp/_mem_probe2.py、tmp/_mem_probe3b.py）同一个小裁剪，ONNX Runtime 的
    # CUDA 会话一次就吃掉主机工作集 +835MB 且 `unload_model` 只回收 50MB（cudnn
    # workspace/arena 已经长在进程里），而 CPU 会话只 +89~134MB 且卸载可回收；
    # 单次推理 CPU 19~93ms vs CUDA 7~21ms，一次手势只差约 20ms。除非 CPU 实在太慢，
    # 不要改成 cuda。
    region_redetect_device: str = "cpu"

    # 整本对齐（原「高级对齐」）对话框的记忆项：方向 / 各轴对齐边 / 范围口径，
    # 下次打开按此恢复（目标坐标是页面相关值，不记忆）。
    point_align_axis: str = "y"  # "x" | "y"
    point_align_edge_y: str = "top"  # top | center | bottom
    point_align_edge_x: str = "left"  # left | center | right
    point_align_all_pages: bool = True

    fsearch_case: bool = False
    fsearch_whole_word: bool = False
    fsearch_regex: bool = False
    fsearch_range: int = 0
    gsearch_case: bool = False
    gsearch_whole_word: bool = False
    gsearch_regex: bool = False
    gsearch_range: int = 0

    darkmode: bool = False
    light_theme: str = "eva-light"
    dark_theme: str = "eva-dark"
    show_source_text: bool = True
    show_trans_text: bool = True
    display_lang: str = field(
        default_factory=lambda: shared.DEFAULT_DISPLAY_LANG
    )  # to always apply shared.DEFAULT_DISPLAY_LANG
    imgsave_quality: int = 100
    imgsave_ext: str = ".png"
    imgsave_auto_format: bool = False
    intermediate_imgsave_ext: str = ".png"
    excluded_fonts: List[str] = field(default_factory=lambda: list())
    # 「一键精简」映射 {被隐藏家族名: 规范名}（utils/font_scan.py::
    # compute_simplify_map 产物），与手动 excluded_fonts 分开管理
    simplified_font_map: Dict[str, str] = field(
        default_factory=lambda: dict()
    )
    max_font_size: int = 200
    shortcuts: Dict[str, List[str]] = field(default_factory=lambda: dict())
    font_size_presets: List[float] = field(
        default_factory=lambda: [
            6,
            8,
            10,
            12,
            14,
            18,
            24,
            30,
            36,
            48,
            60,
            72,
            96,
            120,
        ]
    )
    line_spacing_presets: List[float] = field(
        default_factory=lambda: [1.0, 1.1, 1.2, 1.5, 2.0]
    )
    letter_spacing_presets: List[float] = field(
        default_factory=lambda: [0.0, 0.5, 1.0, 1.5, 2.0]
    )
    opacity_presets: List[float] = field(
        default_factory=lambda: [1.0, 0.8, 0.6, 0.4, 0.2]
    )
    animation_fps: int = 0  # 0=auto, 30=30fps, 60=60fps, -1=disabled

    # ── Temp project (drag-imported single/multi images) ─────
    temp_project_dir: str = ""  # empty = use default TEMP_PROJECTS_DIR
    auto_clean_temp_projects: bool = False  # delete temp dirs on close

    # ── Performance settings ─────────────────────────────────
    open_image_fit_window: bool = False
    fit_window_on_page_switch: bool = False
    show_text_style_preset: bool = True
    expand_tstyle_panel: bool = True
    show_text_effect_panel: bool = True
    # 铺右栏后默认收起成标题条（右栏不滚动，展开才占高，避免撑爆）。
    expand_teffect_panel: bool = False
    text_advanced_format_panel: bool = True
    expand_tadvanced_panel: bool = True
    text_transform_panel: bool = True
    expand_ttransform_panel: bool = True
    # 注解停靠面板（PS 式图标栏入口，Ruby/连字/旧式数字）：记忆开合
    annotation_dock_open: bool = False
    # 图标栏停靠面板开合记忆：着重号 / 文本变换 / 撤销历史
    emphasis_dock_open: bool = False
    transform_dock_open: bool = False
    history_dock_open: bool = False
    # 块气泡背景浮层（左缘窄栏入口，BlockBubblePanel）开合记忆
    bubble_dock_open: bool = False
    # 软键盘（左缘窄栏入口）功能开关与触发范围（默认仅原文框）
    symbol_keyboard_enabled: bool = False
    symbol_keyboard_source_only: bool = True
    # 符号连字转换（左缘窄栏开关，无浮层）：右栏编辑器自动把 ！！→‼、
    # ！？→⁉ 一类序列换成连字符号（utils/symbol_convert.py），替换处短暂高亮
    symbol_convert_enabled: bool = False
    # 修复区历史浮层（左缘窄栏入口，DrawingPanel）开合记忆
    inpaint_history_dock_open: bool = False
    show_seq_badge: bool = True
    show_tag_badge: bool = True  # 画布低置信度标签徽标（只有 ocr_low_conf 会显示）
    snap_alignment: bool = True  # 画布文字块拖拽吸附对齐（饼菜单开关，记忆上次状态）
    overflow_mode: bool = False  # 过界模式 — 画布边界视觉指示 + 文字块跨边界裁剪
    clip_text_overflow: bool = True  # 翻译填充时裁剪溢出文字并显示黄色提示框，拖拽调整后解除
    show_decorations_during_drag: bool = False  # 拖拽调整时保留描边/阴影（代价是帧率下降）
    # 术语/剧情工作台：耗时/耗费操作（翻译准备等）执行前弹确认窗说明步骤与
    # API 花销；默认开启，弹窗内「不再提示」或设置面板「应用 → Workbench」
    # 可关闭/恢复（两处会互相同步）
    workbench_confirm_costly: bool = True
    # 泛用工作台 · 批量合并的「误聚」阈值（规划 D33d）：组包围盒任一边超过
    # 页面对应边的这个比例即判误聚（默认不勾选 + 警示标，不静默剔除）。
    # 0.85 是实测定稿——样本 435 组里只命中 2 组（都是跨栏大组），且阈值不敏感
    # （0.5~0.9 之间组数变化 ≤4 组）。本项即 D33d 要求的「设置内参数接口」。
    workbench_merge_oversize_ratio: float = 0.85
    # 上游/旧版项目打开时的差异提示弹窗（ui/mainwindow.py
    #::_maybe_seed_upstream_styles）：勾选「不再提示」后置 True，仅静音
    # 差异说明部分；样式导入询问不受它控制。
    upstream_diff_notice_dismissed: bool = False

    # ── Right-click context menu customization ─────────────
    context_menu_order: List[str] = field(default_factory=lambda: [
        "copy", "paste", "delete", "delete_mask", "delete_recover",
        "copy_src", "paste_src",
        "---",
        "reset_angle", "squeeze", "normalize_breaks",
        "---",
        "reorder",
        "---",
        "align",
        "merge",
        "behavior",
        "---",
        "translate", "ocr", "ocr_translate", "ocr_translate_inpaint", "inpaint",
        ])

    # ── Pie menus (canvas ring menus) ─────────────────────────
    # Each menu: {id, name, trigger, sectors, layout, slots}
    #   id      — stable identifier
    #   name    — display name (defaults are tr keys; user renames are free text)
    #   trigger — QKeySequence string; "" = not reachable by key
    #   sectors — 4 / 6 / 8
    #   layout  — "ring" (extension point for future layouts)
    #   slots   — `sectors` lists, each up to SECTOR_MAX_CARDS command ids
    # Command ids reuse COMMAND_REGISTRY (ui/context_menu_config.py).
    pie_menus: List[dict] = field(
        default_factory=lambda: copy.deepcopy(DEFAULT_PIE_MENUS)
    )

    def __post_init__(self) -> None:
        if not isinstance(self.consistent_dialogue_size, bool):
            LOGGER.warning(
                "Discard invalid consistent_dialogue_size config: %r.",
                self.consistent_dialogue_size,
            )
            self.consistent_dialogue_size = False
        if not self._valid_bubble_margin():
            LOGGER.warning(
                "Discard invalid bubble_margin_ratio config: %r.",
                self.bubble_margin_ratio,
            )
            self.bubble_margin_ratio = ProgramConfig.bubble_margin_ratio

    def _valid_bubble_margin(self) -> bool:
        ratio = self.bubble_margin_ratio
        return type(ratio) in (int, float) and 0 <= ratio <= 1

    @staticmethod
    def load(cfg_path: str):

        with open(cfg_path, "r", encoding="utf8") as f:
            config_dict = json.loads(f.read())
        if not isinstance(config_dict, dict):
            raise ValueError("Program configuration must be a JSON object")

        # for backward compatibility
        if "dl" in config_dict:
            dl = config_dict.pop("dl")
            if "module" not in config_dict and isinstance(dl, dict):
                if "textdetector_setup_params" in dl:
                    textdetector_params = dl.pop("textdetector_setup_params")
                    dl["textdetector_params"] = textdetector_params
                if "inpainter_setup_params" in dl:
                    inpainter_params = dl.pop("inpainter_setup_params")
                    dl["inpainter_params"] = inpainter_params
                if "ocr_setup_params" in dl:
                    ocr_params = dl.pop("ocr_setup_params")
                    dl["ocr_params"] = ocr_params
                if "translator_setup_params" in dl:
                    translator_params = dl.pop("translator_setup_params")
                    dl["translator_params"] = translator_params
                config_dict["module"] = dl

        if "module" in config_dict:
            module_cfg = config_dict["module"]
            if not isinstance(module_cfg, dict):
                module_cfg = {}
                config_dict["module"] = module_cfg
            for stage in ("textdetector", "ocr", "translator", "inpainter"):
                if stage in module_cfg and not isinstance(module_cfg[stage], str):
                    LOGGER.warning(f"Discard invalid module selection: {stage}")
                    module_cfg.pop(stage)
                key = f"{stage}_params"
                params = module_cfg.get(key, {})
                if not isinstance(params, dict):
                    LOGGER.warning(f"Discard invalid module parameters: {key}")
                    params = {}
                module_cfg[key] = {
                    name: values for name, values in params.items()
                    if isinstance(values, dict)
                }
            trans_params = module_cfg["translator_params"]
            repl_pairs = {"chatgpt": "ChatGPT"}
            for k, i in repl_pairs.items():
                if k in trans_params:
                    trans_params[i] = trans_params.pop(k)
            if module_cfg.get("translator") in repl_pairs:
                module_cfg["translator"] = repl_pairs[module_cfg["translator"]]
            # Migrate removed translators
            if module_cfg.get("translator") in ("ChatGPT", "Gemini"):
                module_cfg["translator"] = "LLM_API_Translator"
            for removed in ("ChatGPT", "Gemini"):
                trans_params.pop(removed, None)
            # Migrate removed modules (模型精简 2026-09-19)
            removed_modules = {
                "textdetector": {"ctd": "ysgyolo"},
                "ocr": {"mit48px_ctc": "paddleocr_v6_onnx"},
                "translator": {"Sakura": "LLM_API_Translator"},
                "inpainter": {"aot": "lama_large_512px"},
            }
            for stage, mapping in removed_modules.items():
                old = module_cfg.get(stage)
                if old in mapping:
                    module_cfg[stage] = mapping[old]
                stage_params = module_cfg.get(f"{stage}_params")
                if isinstance(stage_params, dict):
                    for removed in mapping:
                        stage_params.pop(removed, None)
            migrate_legacy_ysg_ctd_params(module_cfg.get("textdetector_params"))
            if config_dict.get("region_redetect_detector") == "ctd":
                config_dict["region_redetect_detector"] = "ppocrv6_onnx"

        # Backward compat: single-menu pie_sectors -> pie_menus
        if "pie_menus" not in config_dict and "pie_sectors" in config_dict:
            config_dict["pie_menus"] = migrate_legacy_pie(
                config_dict.pop("pie_sectors")
            )
        elif "pie_sectors" in config_dict:
            config_dict.pop("pie_sectors")

        # Mirror upstream v1.5.12 guard: a malformed persisted value would
        # otherwise crash consumers that iterate the characters.
        if not isinstance(config_dict.get("quick_insert_characters", ""), str):
            LOGGER.warning(
                "Discard invalid quick_insert_characters config: expected a string."
            )
            config_dict.pop("quick_insert_characters")

        if "display_lang" in config_dict and not isinstance(config_dict["display_lang"], str):
            LOGGER.warning("Discard invalid display_lang config: expected a string.")
            config_dict.pop("display_lang")
        for setting in fields(ProgramConfig):
            if (is_dataclass(setting.type) and setting.name in config_dict
                    and not isinstance(config_dict[setting.name], dict)):
                LOGGER.warning(f"Discard invalid {setting.name} config: expected an object.")
                config_dict.pop(setting.name)

        # Qwen 的上下文边距是冻结值对象：先逐项校验，坏字段只回落该字段，
        # 不能因为一个手改坏的配置让整个 config.json 被判损坏。
        if isinstance(config_dict.get("drawpanel"), dict):
            drawpanel_cfg = config_dict["drawpanel"]
            if "qwen_padding" in drawpanel_cfg:
                drawpanel_cfg["qwen_padding"] = _load_qwen_padding(
                    drawpanel_cfg["qwen_padding"]
                )

        # Tolerate stale persisted keys: a field removed from ProgramConfig
        # (e.g. ``effects_dock_open`` after the effect panel moved into the
        # right column) would otherwise crash ``ProgramConfig(**config_dict)``
        # with a TypeError.  Drop anything the current dataclass no longer
        # declares.
        known = {f.name for f in fields(ProgramConfig)}
        config_dict = {k: v for k, v in config_dict.items() if k in known}

        return ProgramConfig(**config_dict)


pcfg = ProgramConfig()
text_styles: List[FontFormat] = []
active_format: FontFormat = None


def _load_qwen_padding(raw: object) -> QwenPadding:
    """逐项容错恢复 drawpanel.qwen_padding，非法字段回落到默认值。"""
    if not isinstance(raw, dict):
        LOGGER.warning("Discard invalid drawpanel.qwen_padding config.")
        return QwenPadding()
    for key in raw.keys() - {"ratio", "minimum", "maximum"}:
        LOGGER.warning("Discard unknown drawpanel.qwen_padding.%s config.", key)
    ratio = raw.get("ratio", QwenPadding.ratio)
    if type(ratio) not in (int, float) or not 1 <= ratio <= QwenPadding.MAX_RATIO:
        LOGGER.warning("Discard invalid drawpanel.qwen_padding.ratio %r.", ratio)
        ratio = QwenPadding.ratio
    bounds = {}
    for key in ("minimum", "maximum"):
        if key in raw:
            value = raw[key]
            if type(value) is int and 0 <= value <= QwenPadding.MAX_PIXELS:
                bounds[key] = value
            else:
                LOGGER.warning(
                    "Discard invalid drawpanel.qwen_padding.%s %r.", key, value
                )
    minimum = bounds.get("minimum", QwenPadding.minimum)
    maximum = bounds.get("maximum", QwenPadding.maximum)
    if minimum > maximum:
        LOGGER.warning(
            "Conflicting Qwen padding limits %s and %s.", minimum, maximum
        )
        if "maximum" in bounds:
            minimum = min(QwenPadding.minimum, maximum)
        else:
            maximum = minimum
    return QwenPadding(round(ratio, 1), minimum, maximum)


def load_textstyle_from(p: str, raise_exception=False):

    if not osp.exists(p):
        LOGGER.warning(f"Text style {p} does not exist.")
        return

    try:
        with open(p, "r", encoding="utf8") as f:
            style_list = json.loads(f.read())
            styles_loaded = []
            for style in style_list:
                try:
                    styles_loaded.append(FontFormat(**style))
                except Exception:
                    LOGGER.warning(f"Skip invalid text style: {style}")
    except Exception as e:
        LOGGER.error(f"Failed to load text style from {p}: {e}")
        if raise_exception:
            raise e
        return

    global text_styles, pcfg
    if len(text_styles) > 0:
        text_styles.clear()
    text_styles.extend(styles_loaded)
    pcfg.text_styles_path = p


def sanitize_shortcuts(shortcuts: dict) -> dict:
    """Return a cleaned copy of the user shortcut map.

    Hand-edited or legacy ``config.json`` values can be malformed: a value
    that is not a list, non-string keys, or duplicated sequences would crash
    the shortcut editor (``QLabel(non-str)``) or be silently dropped.  Keep
    only known-string sequences, drop everything else, and collapse
    intra-list duplicates while preserving order.  A ``None`` value is
    treated as "no override" and removed so the default keys apply.
    """
    if not isinstance(shortcuts, dict):
        return {}
    cleaned = {}
    for action_id, keys in shortcuts.items():
        if not isinstance(action_id, str):
            LOGGER.warning(f"sanitize_shortcuts: dropping non-str action id {action_id!r}")
            continue
        if keys is None:
            continue
        if not isinstance(keys, list):
            keys = [keys]
            LOGGER.warning(
                f"sanitize_shortcuts: {action_id} value is not a list, wrapped: {keys!r}"
            )
        kept = []
        for k in keys:
            if not isinstance(k, str) or not k:
                LOGGER.warning(
                    f"sanitize_shortcuts: dropping invalid shortcut for {action_id}: {k!r}"
                )
                continue
            if k not in kept:
                kept.append(k)
        cleaned[action_id] = kept
    return cleaned


def _try_load_program_config(path: str):
    """Load ``path`` into a ``ProgramConfig``; ``None`` when unreadable/invalid."""
    try:
        return ProgramConfig.load(path)
    except Exception as e:
        LOGGER.warning(f"Could not read config file {path}: {e}")
        return None


def _quarantine_corrupt_config(path: str) -> str:
    """Move an unusable config aside as ``<path>.corrupt-<timestamp>``.

    Keeping the broken file lets the user inspect or hand-repair it; returns
    the backup path, or ``""`` when the file could not be moved.
    """
    backup = f"{path}.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    try:
        os.replace(path, backup)
    except OSError as e:
        LOGGER.error(f"Could not back up corrupt config {path}: {e}")
        return ""
    return backup


def _recover_config_from_tmp(tmp_path: str, cfg_path: str):
    """Return a config salvaged from a leftover ``.tmp`` and adopt it, else None.

    ``save_config`` writes ``config.json.tmp`` then atomically replaces the
    real file, so a valid ``.tmp`` is a complete, newer config left behind by
    an interrupted save — recovering it beats silently resetting the user.
    """
    if not osp.exists(tmp_path):
        return None
    config = _try_load_program_config(tmp_path)
    if config is None:
        return None
    try:
        os.replace(tmp_path, cfg_path)
        LOGGER.warning(f"Recovered config from interrupted save: {tmp_path}")
    except OSError as e:
        LOGGER.warning(f"Using recovered config from {tmp_path} without adopting it: {e}")
    return config


def load_config(config_path: str = shared.CONFIG_PATH):
    if config_path != shared.CONFIG_PATH:
        shared.CONFIG_PATH = config_path
        LOGGER.info(f"Using specified config file at {shared.CONFIG_PATH}")

    cfg_path = shared.CONFIG_PATH
    tmp_path = cfg_path + ".tmp"

    config = None
    if osp.exists(cfg_path):
        config = _try_load_program_config(cfg_path)
        if config is None:
            backup = _quarantine_corrupt_config(cfg_path)
            if backup:
                LOGGER.error(
                    f"Config file {cfg_path} was invalid and is kept as {backup}"
                )
            config = _recover_config_from_tmp(tmp_path, cfg_path)
            if config is None:
                LOGGER.warning("Falling back to the default config.")
                config = ProgramConfig()
    else:
        config = _recover_config_from_tmp(tmp_path, cfg_path)
        if config is None:
            LOGGER.info(
                f"{cfg_path} does not exist, new config file will be created."
            )
            config = ProgramConfig()

    global pcfg
    pcfg.merge(config)

    # Sanitize persisted shortcut data before use: malformed values would
    # crash the shortcut editor or be silently ignored at runtime.
    pcfg.shortcuts = sanitize_shortcuts(pcfg.shortcuts)

    # Reset gradient fields — gradient is a per-text-block visual effect,
    # not a global default. Don't persist across restarts.
    # See also FontFormatPanel.on_active_textstyle_label_changed in text_panel.py.
    gf = pcfg.global_fontformat
    gf.gradient_enabled = False
    gf.gradient_start_color = [0, 0, 0]
    gf.gradient_end_color = [255, 255, 255]
    gf.gradient_angle = 0.0
    gf.gradient_size = 1.0

    # Backward compat: migrate old theme_name to light_theme/dark_theme
    if hasattr(pcfg, "theme_name") and pcfg.theme_name:
        old = pcfg.theme_name
        if "dark" in old.lower():
            pcfg.dark_theme = old
        else:
            pcfg.light_theme = old
    # Antheia palette retired: saved configs fall back to the EVA pair.
    if not str(pcfg.light_theme).startswith("eva"):
        pcfg.light_theme = "eva-light"
    if not str(pcfg.dark_theme).startswith("eva"):
        pcfg.dark_theme = "eva-dark"

    # Text styles are optional startup data: a read-only config directory must
    # degrade to "no persisted styles" (empty list), not abort startup.  This
    # is also the one explicit write point that creates the default style file.
    try:
        p = pcfg.text_styles_path
        if not osp.exists(p):
            dp = osp.join(shared.DEFAULT_TEXTSTYLE_DIR, "default.json")
            if p != dp and osp.exists(dp):
                p = dp
                LOGGER.warning(f"Text style {p} does not exist, use the default from {dp}.")
            else:
                os.makedirs(osp.dirname(dp), exist_ok=True)
                with open(dp, "w", encoding="utf8") as f:
                    f.write(json.dumps([], ensure_ascii=False))
                LOGGER.info(f"New text style file created at {dp}.")
                p = dp
        load_textstyle_from(p)
    except Exception as e:
        LOGGER.error(
            f"Text styles unavailable ({e}); continuing without persisted styles. "
            f"Check write permission on {shared.DEFAULT_TEXTSTYLE_DIR}."
        )

    # Migrate profiles from old translator storage to new shared location
    from .profile_manager import migrate_old_profiles

    migrate_old_profiles()


# ── Auto-downgraded module selections must not be persisted ──────────
# launch.py 在缺依赖/缺模型时把选中的模块自动降级成 ``none``，好让应用能起来。
# 那次降级只对本次运行有效：写盘会把用户（或默认）的选择永久抹掉，而它自己的
# 提示语还写着「Install PyTorch to enable local models, then restart」—— 配置
# 若已被改成 none，重启后那句话就落空了（2026-09-20 修）。这里登记降级，落盘
# 时换回原值；用户若在界面上另选了别的模块，则以用户为准。
_AUTO_DOWNGRADES: Dict[tuple, tuple] = {}


def record_auto_downgrade(obj, field: str, downgraded_value, original_value) -> None:
    """Register an in-memory-only module downgrade.

    Call immediately after overwriting ``obj.<field>`` with
    ``downgraded_value``, passing the value it held before.  ``save_config``
    then writes ``original_value`` instead, so a degraded launch does not
    rewrite the persisted selection.
    """
    _AUTO_DOWNGRADES.setdefault(
        (id(obj), field), (obj, field, downgraded_value, original_value)
    )


def select_module(module_type: str, name: str) -> None:
    """Persist an explicit user choice, including a previously auto-selected none."""
    if module_type not in {"textdetector", "ocr", "translator", "inpainter"}:
        raise ValueError(module_type)
    setattr(pcfg.module, module_type, name)
    _AUTO_DOWNGRADES.pop((id(pcfg.module), module_type), None)
    save_config()


def _suspend_auto_downgrades() -> List[tuple]:
    """Swap registered downgrades back to their original values for a dump.

    Only fields still holding the downgraded value are swapped — a value the
    user or another code path changed since is left alone.  Returns the swaps
    so :func:`_resume_auto_downgrades` can restore them.
    """
    applied = []
    for (_, field_name), (obj, _, downgraded, original) in _AUTO_DOWNGRADES.items():
        if getattr(obj, field_name, None) == downgraded:
            setattr(obj, field_name, original)
            applied.append((obj, field_name, downgraded))
    return applied


def _resume_auto_downgrades(applied: List[tuple]) -> None:
    for obj, field_name, downgraded in applied:
        setattr(obj, field_name, downgraded)


def json_dump_program_config(obj, **kwargs):
    def _default(obj):
        if isinstance(obj, (np.ndarray, np.ScalarType)):
            return serialize_np(obj)
        elif isinstance(obj, ModuleConfig):
            return obj.get_saving_params()
        if hasattr(obj, "to_serializable_dict"):
            return obj.to_serializable_dict()
        return obj.__dict__

    return json.dumps(obj, default=lambda o: _default(o), ensure_ascii=False, **kwargs)


def save_config():
    global pcfg
    applied = _suspend_auto_downgrades()
    try:
        # Explicit write point: the config directory may not exist yet when a
        # custom --config_path points outside the repo (utils/shared.py no
        # longer creates directories at import time).
        cfg_dir = osp.dirname(shared.CONFIG_PATH)
        if cfg_dir:
            os.makedirs(cfg_dir, exist_ok=True)
        tmp_save_tgt = shared.CONFIG_PATH + ".tmp"
        with open(tmp_save_tgt, "w", encoding="utf8") as f:
            f.write(json_dump_program_config(pcfg))
    except Exception as e:
        LOGGER.error(f"Failed save config to {tmp_save_tgt}: {e}")
        LOGGER.error(traceback.format_exc())
        return False
    finally:
        _resume_auto_downgrades(applied)

    os.replace(tmp_save_tgt, shared.CONFIG_PATH)
    LOGGER.info("Config saved")
    return True


def save_text_styles(raise_exception=False):
    global pcfg, text_styles
    try:
        style_dir = osp.dirname(pcfg.text_styles_path)
        if not osp.exists(style_dir):
            os.makedirs(style_dir)
        tmp_save_tgt = pcfg.text_styles_path + ".tmp"
        with open(tmp_save_tgt, "w", encoding="utf8") as f:
            f.write(json_dump_nested_obj(text_styles))

    except Exception as e:
        LOGGER.error(f"Failed save text style to {tmp_save_tgt}: {e}")
        LOGGER.error(traceback.format_exc())
        if raise_exception:
            raise e
        return False

    os.replace(tmp_save_tgt, pcfg.text_styles_path)
    LOGGER.info("Text style saved")
    return True


# ── Config Import / Export ──────────────────────────────────────────

CONFIG_EXPORT_VERSION = 1

# Keys whose values are always stripped during export when exclude_api_keys=True
EXPORT_SENSITIVE_KEYS = {"api_key", "multiple_keys", "proxy"}


def _compare_export_schema(data, ref_obj, prefix=""):
    """Recursively compare exported dict keys against a Config schema.

    Returns:
        dict with keys:
        - unknown_keys: keys in export not in current schema (future-version features)
        - missing_keys:  keys in schema not in export (will keep current values)
    """
    result = {"unknown_keys": [], "missing_keys": []}
    ref_annotations = getattr(ref_obj, "__annotations__", {})
    ref_keys = set(ref_annotations.keys())
    data_keys = set(data.keys()) if isinstance(data, dict) else set()

    for key in sorted(data_keys - ref_keys):
        if not key.startswith("_"):
            path = f"{prefix}.{key}" if prefix else key
            result["unknown_keys"].append(path)

    for key in sorted(ref_keys - data_keys):
        path = f"{prefix}.{key}" if prefix else key
        result["missing_keys"].append(path)

    # Recurse into known nested Config fields
    for key in ref_keys & data_keys:
        child_val = getattr(ref_obj, key, None)
        child_data = data.get(key)
        if isinstance(child_val, Config) and isinstance(child_data, dict):
            child_result = _compare_export_schema(
                child_data, child_val, f"{prefix}.{key}" if prefix else key
            )
            result["unknown_keys"].extend(child_result["unknown_keys"])
            result["missing_keys"].extend(child_result["missing_keys"])

    return result


def _get_app_version():
    """Return the current application version string.

    Single source is ``pyproject.toml`` via ``utils/version.py::APP_VERSION``
    (it also covers ``importlib.metadata`` and a final fallback).  The old
    implementation asked ``importlib.metadata`` for the wrong distribution
    name and then a non-existent ``launch.__version__``, so exports were
    stamped with a hardcoded, stale version.
    """
    try:
        from .version import APP_VERSION

        if APP_VERSION:
            return APP_VERSION
    except Exception:
        pass
    try:
        from importlib.metadata import version

        return version("BallonsTranslator-lite")
    except Exception:
        pass
    return "unknown"


def _redact_export_credentials(value, path, excluded):
    """Scrub serialized module settings, including JSON-encoded profile stores."""
    if isinstance(value, list):
        for entry in value:
            _redact_export_credentials(entry, path + "[]", excluded)
    elif isinstance(value, dict):
        for key, entry in value.items():
            field_path = f"{path}.{key}"
            if key in EXPORT_SENSITIVE_KEYS:
                value[key] = ""
                excluded.add(field_path)
            elif key in {"model_profiles", "_profiles_storage"} and entry != "":
                try:
                    profiles = json.loads(entry)
                except (ValueError, TypeError):
                    raise ValueError(f"Cannot redact invalid profile storage at {field_path}") from None
                if not isinstance(profiles, list) or not all(isinstance(p, dict) for p in profiles):
                    raise ValueError(f"Cannot redact invalid profile list at {field_path}")
                _redact_export_credentials(profiles, field_path, excluded)
                value[key] = json.dumps(profiles, ensure_ascii=False)
            else:
                _redact_export_credentials(entry, field_path, excluded)


def export_config(path, exclude_api_keys=True, exclude_recent_projects=False):
    """Export pcfg to a JSON file with optional filtering.

    Args:
        path: Target file path (should end in .json).
        exclude_api_keys: Strip credentials from profiles and module parameters.
        exclude_recent_projects: Omit recent project list.

    Returns:
        True on success, False on failure.
    """
    global pcfg
    try:
        data = json.loads(json_dump_program_config(pcfg))

        # Stash metadata before filtering
        export_meta = {
            "version": CONFIG_EXPORT_VERSION,
            "app_version": _get_app_version(),
            "exported_at": datetime.now().isoformat(),
            "excluded": [],
        }

        # Filter sensitive data
        if exclude_api_keys:
            excluded_keys = set()
            _redact_export_credentials(data["module"], "module", excluded_keys)
            export_meta["excluded"].extend(sorted(excluded_keys))

        if exclude_recent_projects:
            data.pop("recent_proj_list", None)
            export_meta["excluded"].append("recent_proj_list")

        data["_export_meta"] = export_meta

        # Atomic write
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        os.replace(tmp, path)
        LOGGER.info("Config exported to %s", path)
        return True

    except Exception as e:
        LOGGER.error("Failed to export config to %s: %s", path, e)
        LOGGER.error(traceback.format_exc())
        return False


def import_config(path):
    """Import config from a JSON file and merge into pcfg.

    Returns:
        dict with keys:
        - success: bool
        - unknown_keys: list of keys in export not in current schema
        - missing_keys: list of keys in current schema not in export
        - export_meta: the _export_meta block (or empty dict)
    """
    global pcfg
    result = {
        "success": False,
        "unknown_keys": [],
        "missing_keys": [],
        "export_meta": {},
    }

    try:
        with open(path, "r", encoding="utf8") as f:
            data = json.load(f)
    except Exception as e:
        LOGGER.error("Failed to read config file %s: %s", path, e)
        return result

    # Extract metadata
    export_meta = data.pop("_export_meta", {})
    result["export_meta"] = export_meta

    # Compare schemas for compatibility hints
    schema_result = _compare_export_schema(data, pcfg)
    result["unknown_keys"] = schema_result["unknown_keys"]
    result["missing_keys"] = schema_result["missing_keys"]

    previous = pcfg.copy()
    try:
        pcfg.merge(ProgramConfig(**data))
        if not save_config():
            raise OSError("Could not save imported configuration")
    except Exception as e:
        pcfg.merge(previous)
        LOGGER.error("Failed to import config from %s: %s", path, e)
        LOGGER.error(traceback.format_exc())
        return result

    result["success"] = True
    LOGGER.info(
        "Config imported from %s (unknown: %d, missing: %d)",
        path,
        len(result["unknown_keys"]),
        len(result["missing_keys"]),
    )
    return result
