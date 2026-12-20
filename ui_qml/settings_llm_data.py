"""Pure-Python profile data layer for the PySide6/QML test tree.

``utils/profile_manager.py`` imports qtpy/QtWidgets/httpx at module import
time, which the QML test venv does not contain.  This module mirrors its data
model (``pcfg.module.model_profiles`` JSON string, name-keyed dicts, same
sample defaults and resolution rules) on top of the PySide6-safe dependencies.
"""

from __future__ import annotations

import json
from typing import Dict, List, Optional
from urllib.parse import urlparse, urlunparse

from utils.config import pcfg, save_config

DEFAULT_OCR_PROMPT = (
    "Perform OCR on the provided manga image snippet. The language is **{language}**.\n"
    "Recognize all text, including handwritten sound effects (SFX).\n"
    "**CRITICAL INSTRUCTION:** If you see jumbled characters, it is likely vertical text "
    "that was read horizontally. First, mentally reconstruct the correct vertical text.\n"
    "**OUTPUT FORMATTING:** All recognized text from the image must be consolidated "
    "into a **single, continuous horizontal line**. Do not use newlines.\n"
    "Your final output must be ONLY the recognized text. No explanations."
)
DEFAULT_OCR_SYSTEM_PROMPT = (
    "You are a specialized OCR engine for manga and comics. "
    "Your primary function is to accurately extract and consolidate all recognized text "
    "from an image into a **single, continuous horizontal line**. "
    "You must return only the raw, recognized text. "
    "You do not interpret, translate, or explain the content. "
    "You are designed to intelligently handle common OCR errors, such as "
    "reconstructing jumbled characters that result from misreading vertical text."
)
DEFAULT_INPAINT_PROMPT = (
    "Clean up this comic or manga image for further scanlation. Remove all visible text "
    "elements, including speech bubble lettering, captions, sound effects, signs, labels "
    "and text-like watermarks. When text is removed, reconstruct the artwork that was "
    "hidden behind it by sampling the surrounding pixels and extending them into the gap "
    "so it looks as if nothing was ever there: continue the screentone, hatching, "
    "gradients, shading, panel borders and structural lines (speed lines, scan lines, "
    "cross-hatching) with consistent spacing, angle, density, colour and brightness. Do "
    "not leave a flat solid colour, a blank white gap, or a coloured smear where the text "
    "was. Keep all other non-text artwork intact: characters, faces, line art, "
    "backgrounds, speech bubbles, panel borders, lighting, colours, texture and "
    "composition. Do not translate, redraw with new text, add captions, or explain the "
    "edit. Return only the cleaned image."
)

PLACEHOLDER_API_KEYS = frozenset({"dummy-key"})


def _profile_template(name: str, builtin: bool, vision: bool, host: str, key: str, model: str = "") -> dict:
    return {
        "name": name,
        "builtin": builtin,
        "vision_support": vision,
        "api_host": host,
        "api_key": key,
        "model": model,
        "model_options": [],
        "temperature": 0.1,
        "top_p": 1.0,
        "max_tokens": "",
        "proxy": "",
        "requests_per_minute": 20,
        "delay": 0.3,
        "reasoning_effort": "",
        "return_json_schema": False,
        "system_prompt": "",
        "ocr_prompt": DEFAULT_OCR_PROMPT,
        "ocr_system_prompt": DEFAULT_OCR_SYSTEM_PROMPT,
        "ocr_detail_level": "auto",
        "ocr_max_response_tokens": 4096,
        "image_support": False,
        "image_base_url": "",
        "image_model": "",
        "image_model_options": [],
        "image_prompt": DEFAULT_INPAINT_PROMPT,
    }


SAMPLE_PROFILES = [
    _profile_template("OpenAI", False, True, "https://api.openai.com/v1", "", "gpt-4o"),
    _profile_template("OpenRouter", False, True, "https://openrouter.ai/api/v1", ""),
    _profile_template("DeepSeek", True, False, "https://api.deepseek.com/v1", ""),
    _profile_template("LM Studio", True, True, "http://localhost:1234/v1", "dummy-key"),
    _profile_template("Ollama", True, True, "http://localhost:11434/v1", "dummy-key"),
]

PROFILE_FIELDS = list(SAMPLE_PROFILES[0].keys())

_MODEL_OPTION_FIELDS = (
    ("model_options", "model"),
    ("image_model_options", "image_model"),
)


def get_profiles_raw() -> str:
    return pcfg.module.model_profiles or ""


def set_profiles_raw(raw: str) -> None:
    pcfg.module.model_profiles = raw


def normalize_model_options(profile: Dict) -> Dict:
    for options_key, value_key in _MODEL_OPTION_FIELDS:
        raw = profile.get(options_key)
        options: List[str] = []
        if isinstance(raw, list):
            for option in raw:
                text = str(option or "").strip()
                if text and text not in options:
                    options.append(text)
        current = str(profile.get(value_key, "") or "").strip()
        if current and current not in options:
            options.append(current)
        profile[options_key] = options
    return profile


def remember_model_option(profile: Dict, key: str, name: str) -> None:
    text = str(name or "").strip()
    if not text:
        return
    options_key = {
        value_key: options_key for options_key, value_key in _MODEL_OPTION_FIELDS
    }.get(key)
    if options_key is None:
        return
    options = profile.get(options_key)
    if not isinstance(options, list):
        options = []
    if text not in options:
        options.append(text)
    profile[options_key] = options


def _merge_builtin_defaults(profiles: List[Dict]) -> None:
    default_map = {p["name"]: p for p in SAMPLE_PROFILES if p.get("builtin")}
    existing_names = {p.get("name") for p in profiles}
    for name, defaults in default_map.items():
        if name not in existing_names:
            profiles.append(dict(defaults))
    for profile in profiles:
        if profile.get("builtin") and profile["name"] in default_map:
            defaults = default_map[profile["name"]]
            for key, val in defaults.items():
                if key not in profile:
                    profile[key] = val


def _save_profiles(profiles: List[Dict]) -> None:
    set_profiles_raw(json.dumps(profiles, ensure_ascii=False))


def load_profiles() -> List[Dict]:
    raw = get_profiles_raw()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                _merge_builtin_defaults(data)
                return [
                    normalize_model_options(dict(p))
                    for p in data
                    if isinstance(p, dict)
                ]
        except (json.JSONDecodeError, TypeError):
            pass
    profiles = [normalize_model_options(dict(p)) for p in SAMPLE_PROFILES]
    _save_profiles(profiles)
    return profiles


def save_all_profiles(profiles: List[Dict], persist: bool = True) -> None:
    _save_profiles(profiles)
    if persist:
        save_config()


def get_profile_names() -> List[str]:
    return [p.get("name", "") for p in load_profiles() if p.get("name")]


def find_profile(name: str) -> Optional[Dict]:
    for profile in load_profiles():
        if profile.get("name") == name:
            return profile
    return None


def get_vision_profile_names() -> List[str]:
    return [
        p.get("name", "")
        for p in load_profiles()
        if p.get("vision_support", False) and p.get("name")
    ]


def get_image_profile_names() -> List[str]:
    return [
        p.get("name", "")
        for p in load_profiles()
        if p.get("image_support", False) and p.get("name")
    ]


def _is_local_host(host: str) -> bool:
    return "localhost" in host or "127.0.0.1" in host


def profile_is_usable(profile: Optional[Dict], model_key: str = "model") -> bool:
    if not isinstance(profile, dict):
        return False
    host = str(profile.get("api_host") or "").strip()
    if not host:
        return False
    if not str(profile.get(model_key) or "").strip():
        return False
    key = str(profile.get("api_key") or "").strip()
    if key and key not in PLACEHOLDER_API_KEYS:
        return True
    return _is_local_host(host)


def get_default_profile_name() -> str:
    profiles = load_profiles()
    explicit = str(pcfg.module.default_profile or "").strip()
    if explicit:
        target = next((p for p in profiles if p.get("name") == explicit), None)
        if profile_is_usable(target):
            return explicit
    for profile in profiles:
        if profile_is_usable(profile):
            return str(profile.get("name", ""))
    return ""


def set_default_profile(name: str) -> None:
    pcfg.module.default_profile = str(name or "")
    save_config()


_PROFILE_REF_SLOTS = (
    ("translator_params", "LLM_API_Translator", "active_profile"),
    ("translator_params", "LLM_Agent_Translator", "active_profile"),
    ("ocr_params", "llm_ocr", "profile"),
    ("inpainter_params", "LLMInpaint", "profile"),
)


def rename_profile(profiles: List[Dict], old_name: str, new_name: str, persist: bool = True) -> bool:
    new = str(new_name or "").strip()
    old = str(old_name or "")
    if not new or new == old:
        return False
    target = next((p for p in profiles if p.get("name") == old), None)
    if target is None:
        return False
    if any(p is not target and p.get("name") == new for p in profiles):
        return False
    target["name"] = new
    if str(pcfg.module.default_profile or "").strip() == old:
        pcfg.module.default_profile = new
    for params_attr, module_key, param_key in _PROFILE_REF_SLOTS:
        module_cfg = getattr(pcfg.module, params_attr, None)
        if not isinstance(module_cfg, dict):
            continue
        slot = module_cfg.get(module_key)
        if not isinstance(slot, dict):
            continue
        param = slot.get(param_key)
        if isinstance(param, dict) and str(param.get("value") or "") == old:
            param["value"] = new
    save_all_profiles(profiles, persist=persist)
    return True


def resolve_profile_name(
    current_name: str, *, vision: bool = False, image: bool = False
) -> str:
    model_key = "image_model" if image else "model"
    profiles = load_profiles()
    if vision:
        profiles = [p for p in profiles if p.get("vision_support", False)]
    elif image:
        profiles = [p for p in profiles if p.get("image_support", False)]

    def _usable(profile):
        return profile_is_usable(profile, model_key=model_key)

    explicit = next(
        (p for p in profiles if p.get("name") == str(current_name or "").strip()),
        None,
    )
    if _usable(explicit):
        return str(explicit.get("name", ""))
    fallback = next(
        (p for p in profiles if p.get("name") == get_default_profile_name()), None
    )
    if _usable(fallback):
        return str(fallback.get("name", ""))
    first = next((p for p in profiles if _usable(p)), None)
    return str(first.get("name", "")) if first else ""


def heal_profile_selector(cfg: Dict, *, vision: bool = False, image: bool = False) -> str:
    resolved = resolve_profile_name(cfg.get("value", ""), vision=vision, image=image)
    if resolved:
        cfg["value"] = resolved
    elif cfg.get("value", "") not in (cfg.get("options") or []):
        cfg["value"] = ""
    return str(cfg.get("value", "") or "")


# ── Network probes (requests instead of httpx) ──────────────────────


def _requests_proxies(proxy: str):
    proxy = str(proxy or "").strip()
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def probe_connection(host: str, api_key: str, proxy: str = "") -> None:
    import requests

    resp = requests.get(
        f"{host.rstrip('/')}/models",
        headers={"Authorization": f"Bearer {api_key}"},
        proxies=_requests_proxies(proxy),
        timeout=10,
    )
    resp.raise_for_status()


def probe_model_list(host: str, api_key: str, proxy: str = "") -> List[str]:
    import requests

    resp = requests.get(
        f"{host.rstrip('/')}/models",
        headers={"Authorization": f"Bearer {api_key}"},
        proxies=_requests_proxies(proxy),
        timeout=10,
    )
    resp.raise_for_status()
    models = resp.json().get("data", [])
    return sorted(m["id"] for m in models if isinstance(m, dict) and m.get("id"))


def _is_gemini_host(base_url: str) -> bool:
    return urlparse(base_url).netloc.lower() == "generativelanguage.googleapis.com"


def _join_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/" + path.strip("/")


def _image_models_url(image_base_url: str) -> str:
    base = image_base_url.rstrip("/")
    if _is_gemini_host(base):
        parsed = urlparse(base)
        path = parsed.path.rstrip("/")
        if ":generateContent" in path:
            path = path.split(":generateContent")[0].rstrip("/")
        if "/models" in path:
            path = path.split("/models")[0].rstrip("/")
        root = urlunparse(
            parsed._replace(path=path, params="", query="", fragment="")
        ).rstrip("/")
        return _join_url(root, "/models")
    fallback = base
    path = urlparse(base).path.rstrip("/")
    for action in ("/images/edits", "/images"):
        if path.endswith(action):
            fallback = base[: len(base) - len(action)]
            break
    return _join_url(fallback, "/models")


def _parse_image_models(payload, base_url: str) -> List[str]:
    if _is_gemini_host(base_url):
        models = payload.get("models", []) or []
        names = [m.get("name", "") if isinstance(m, dict) else "" for m in models]
        return [n.rsplit("/", 1)[-1] for n in names if n]
    data = payload.get("data", []) or []
    return [m.get("id", "") for m in data if isinstance(m, dict) and m.get("id")]


def fetch_image_models(
    image_base_url: str, api_key: str = "", proxy: str = "", timeout: float = 10
) -> List[str]:
    import requests

    if not image_base_url:
        raise ValueError("Image endpoint is required.")
    url = _image_models_url(image_base_url)
    headers = (
        {"x-goog-api-key": api_key or "", "Content-Type": "application/json"}
        if _is_gemini_host(image_base_url)
        else {"Authorization": f"Bearer {api_key or ''}"}
    )
    resp = requests.get(
        url,
        headers=headers,
        proxies=_requests_proxies(proxy),
        timeout=timeout,
    )
    resp.raise_for_status()
    return _parse_image_models(resp.json(), image_base_url)
