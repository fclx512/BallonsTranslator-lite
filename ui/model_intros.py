"""各管线引擎的使用说明（静态 UI 文案）。

键 = ``阶段:注册模块名``：模块名在阶段内唯一，但 ``none`` 跨阶段重名
（检测器与修复器各有一个），必须带阶段前缀。设置页「管线」各标签随引擎下拉
自动切换本表文案。

文案在字面量定义处用 ``QCoreApplication.translate`` 显式标注上下文
（``"ModelIntros"``，见 AGENTS.md「i18n 翻译」）；英文为源串，中文在
``translate/zh_CN.ts``。新增引擎时在此补一行即可。
"""

from qtpy.QtCore import QCoreApplication

INTRO_TEXTS = {
    # ── 文字检测 ──────────────────────────────────────────────
    "textdetector:ysgyolo": QCoreApplication.translate(
        "ModelIntros",
        "YSG-Yolo detector (default)\nIdentifies manga balloon text cleanly and separates body text from sound effects; the output mask is rectangle-level.\nRequires ultralytics + torch; a GPU is recommended.",
    ),
    "textdetector:ysg_ctd": QCoreApplication.translate(
        "ModelIntros",
        "YSG-Yolo + ComicTextDetector hybrid\nYSG proposes boxes and CTD refines the glyph mask inside them. The mask hugs the strokes, suits outlined text on busy backgrounds, and feeds the glyph-mask font-size estimation;\nrequires both model sets, so VRAM use and runtime are higher than ysgyolo.",
    ),
    "textdetector:ppocrv6_onnx": QCoreApplication.translate(
        "ModelIntros",
        "Runs on CPU and is relatively fast; the default model for region re-detection.\nTends to produce one box per line and is less robust than ysgyolo, so misdetections are more likely.",
    ),
    "textdetector:koharu": QCoreApplication.translate(
        "ModelIntros",
        "Koharu Layout HighRes segmentation detector\nFinds dialogue, sound effects and speech bubbles in one pass. Each bubble is then passed to the selected rectangular detector (ysgyolo by default) to recover line boxes for the existing OCR pipeline, and the traced bubble outline is stored as a text-flow constraint.\nTrained on Japanese manga; about 178 MB of model files; a GPU is recommended.",
    ),
    "textdetector:lg_layout": QCoreApplication.translate(
        "ModelIntros",
        "LG Layout + TextMask ONNX detector\nFinds speech bubbles (with outline masks), unframed text blocks and panels in one pass, then runs the selected line detector inside each region for line boxes. LGTextMask refines the erase mask (shadows, glow and ruby included), extracts font colors and estimates block orientation.\nPure ONNX stack, about 72 MB of weights; CPU-capable, a GPU is recommended.",
    ),
    "textdetector:none": QCoreApplication.translate(
        "ModelIntros",
        "Skips text detection entirely.",
    ),
    # ── OCR ──────────────────────────────────────────────────
    "ocr:paddleocr_v6_onnx": QCoreApplication.translate(
        "ModelIntros",
        "PP-OCRv6 ONNX recognition\nRuns on CPU and is fast, suitable for conventional black-and-white manga dialogue.",
    ),
    "ocr:paddleocr_vl_1_8": QCoreApplication.translate(
        "ModelIntros",
        "PaddleOCR-VL-1.8 multilingual recognition, one detected text block at a time.\nGPU recommended; about 1.9 GB of model files. Use a matching complete package for offline recognition.\nTo compare results, open Run and select Recognize source text, disable Detect text and enable Recognize text. Switch OCR engines between runs. Save a project copy first because OCR replaces source text.\nModel files: Settings > Models > Model files. Keep the output limit at 256 for dialogue; raise it if dense text is cut off. This engine exposes no numeric confidence score; deterministic source-text anomaly hints still apply to its output.",
    ),
    "ocr:paddleocr_vl_1_8_manga_ft": QCoreApplication.translate(
        "ModelIntros",
        "PaddleOCR-VL-1.8 manga-ft (GGUF) recognition, one detected text block at a time.\nManga-fine-tuned checkpoint run by a bundled llama.cpp Vulkan server; about 1.4 GB of model files; GPU required.\nTo compare results, open Run and select Recognize source text, disable Detect text and enable Recognize text. Switch OCR engines between runs. Save a project copy first because OCR replaces source text.\nModel files: Settings > Models > Model files. Output normalization may turn full-width punctuation into ASCII. Token logprobs from the local server flag low-confidence blocks for review.",
    ),
    "ocr:llm_ocr": QCoreApplication.translate(
        "ModelIntros",
        "Recognizes text with a multimodal model from your LLM profile. Suits stylized lettering and handwriting that regular OCR misses; requires a vision-capable API, with speed and cost set by the provider.",
    ),
    "ocr:none_ocr": QCoreApplication.translate(
        "ModelIntros",
        "Skips OCR. Use it when source text already exists (e.g. an imported project) or only later stages need to run.",
    ),
    # ── 图像修复 ──────────────────────────────────────────────
    "inpainter:patchmatch": QCoreApplication.translate(
        "ModelIntros",
        "PatchMatch (classical inpainting): no model, no VRAM, and the fastest option; suits flat or simple backgrounds, weaker on complex textures. If the native library is missing it downloads in the background on first use.",
    ),
    "inpainter:lama_large_512px": QCoreApplication.translate(
        "ModelIntros",
        "LaMa Large 512px neural inpainting: better results; needs torch and VRAM, suits complex backgrounds and screentone.",
    ),
    "inpainter:lg_inpaint": QCoreApplication.translate(
        "ModelIntros",
        "LGInpaint dirty-mask tolerant text removal (ONNX Runtime)\nCleans residual strokes, shadows and glow just outside a coarse mask while keeping line art covered by the mask; tolerates imperfect masks from automatic detection.\nAbout 104 MB of weights; no torch needed, CPU-capable, a GPU is recommended.",
    ),
    "inpainter:none": QCoreApplication.translate(
        "ModelIntros",
        "Skips inpainting: original lettering stays in place and translated text is drawn over it.",
    ),
    "inpainter:LLMInpaint": QCoreApplication.translate(
        "ModelIntros",
        "Online LLM inpainting: uses an image-capable LLM profile to clean masked regions. Runs only when triggered manually, never in the automatic pipeline; speed and cost depend on the provider.",
    ),
    "inpainter:qwen-image-2-1-turbo": QCoreApplication.translate(
        "ModelIntros",
        "Qwen-Image 2.1 Turbo local inpainting: prompted erasing and redrawing of masked regions with a bundled GGUF pipeline; about 11 GB of model files; needs torch/diffusers and a GPU.\nRuns only when triggered manually, never in the automatic pipeline.",
    ),
    # ── 翻译 ─────────────────────────────────────────────────
    "translator:LLM_API_Translator": QCoreApplication.translate(
        "ModelIntros",
        "Single-turn translation straight through the LLM API: fast and cheap. Whole-book translation now runs through the external Agent CLI; in-app translation focuses on review corrections (translate sentence/page).",
    ),
    "translator:None": QCoreApplication.translate(
        "ModelIntros",
        "Skips translation: existing translations stay unchanged.",
    ),
}


def intro_for(stage: str, module_name: str) -> str:
    """当前引擎的说明文本；未收录的模块返回空串（设置页显示空说明）。"""
    return INTRO_TEXTS.get(f"{stage}:{module_name}", "")
