"""Pure-Python helpers for QML workbench tools (palette / translation prep).

The QML process is PySide6-only: legacy workbench modules import ``qtpy``
(``utils.global_styles`` -> ``utils.base_styles`` -> ``utils.face_resolver``)
and ``modules.*`` triggers PyQt imports through ``modules/__init__``.  This
module mirrors the legacy data formats without importing any Qt binding:

* project palette: ``fg_palette`` entries ``{"rgb": [r,g,b], "role": str}``
  plus the fork-only ``fg_palette_seq`` allocation counter;
* glossary file: JSON array of ``{"src", "dst", "info"}`` (plus ``.txt`` /
  ``.tsv`` readers matching ``modules/context/glossary.py``);
* story context: project-level ``llm_compact_memory`` record and per-page
  ``image_info[page]["llm_visual_summary"]``.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

_PLACEHOLDER_RE = re.compile(r"^[A-Z]{1,3}$")
PROJECT_COMPACT_MEMORY_VERSION = 1
PAGE_SUMMARY_KEY = "llm_visual_summary"
SYNOPSIS_KEY = "llm_compact_memory"
# Legacy utils/color_extract.py::PALETTE_DUP_DIST (LAB CIE76)
PALETTE_DUP_DIST = 10.0


# ── palette ───────────────────────────────────────────────────────────────


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_rgb(value: Any) -> list[int] | None:
    """len-3, 0..255 RGB list, otherwise None (mirrors proj_imgtrans)."""
    try:
        rgb = [int(v) for v in list(value)[:3]]
    except (TypeError, ValueError):
        return None
    if len(rgb) == 3 and all(0 <= v <= 255 for v in rgb):
        return rgb
    return None


def palette_seq_to_name(seq: int) -> str:
    name = ""
    seq = max(0, int(seq))
    while seq > 0:
        seq, rem = divmod(seq - 1, 26)
        name = chr(ord("A") + rem) + name
    return name


def palette_role_to_seq(name: str) -> int:
    text = str(name or "")
    if not _PLACEHOLDER_RE.match(text):
        return 0
    seq = 0
    for ch in text:
        seq = seq * 26 + (ord(ch) - ord("A") + 1)
    return seq


def is_placeholder_role(role: str) -> bool:
    return bool(_PLACEHOLDER_RE.match(str(role or "")))


def speaker_display_name(role: str) -> str:
    role = str(role or "")
    return f"Speaker {role}" if is_placeholder_role(role) else role


def normalize_role_input(text: str) -> str:
    value = str(text or "").strip()
    if value.startswith("Speaker ") and is_placeholder_role(value[len("Speaker ") :]):
        return value[len("Speaker ") :]
    return value


def parse_hex_color(text: Any) -> list[int] | None:
    if isinstance(text, (list, tuple)):
        return normalize_rgb(text)
    raw = str(text or "").strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) == 8:
        # Qt/QML colors stringify as #AARRGGBB; use the RGB channels.
        raw = raw[2:]
    if len(raw) != 6:
        return None
    try:
        return [int(raw[i : i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return None


def rgb_hex(rgb: Any) -> str:
    values = normalize_rgb(rgb) or [0, 0, 0]
    return "#{:02x}{:02x}{:02x}".format(*values)


def parse_palette_from_project(project_json: Any) -> tuple[list[dict], int]:
    """Load palette entries + allocation seq from the raw project dict."""
    data = project_json if isinstance(project_json, dict) else {}
    raw_entries = data.get("fg_palette", [])
    if not isinstance(raw_entries, list):
        raw_entries = []
    seq = max(0, _as_int(data.get("fg_palette_seq", 0)))
    entries: list[dict] = []
    for raw in raw_entries:
        if isinstance(raw, dict):
            rgb = normalize_rgb(raw.get("rgb"))
            role: str | None = str(raw.get("role") or "")
            extras = {
                key: copy.deepcopy(value)
                for key, value in raw.items()
                if key not in ("rgb", "role")
            }
        else:
            rgb = normalize_rgb(raw)
            role = None
            extras = {}
        if rgb is None:
            continue
        if role is None:
            seq += 1
            role = palette_seq_to_name(seq)
        entry = dict(extras)
        entry["rgb"] = list(rgb)
        entry["role"] = role
        entries.append(entry)
    if seq <= 0 and entries:
        seq = max(
            (palette_role_to_seq(str(entry.get("role") or "")) for entry in entries),
            default=0,
        )
    return entries, seq


def sync_palette_to_project(
    project_json: dict, entries: Iterable[Mapping[str, Any]], seq: int
) -> None:
    """Write palette entries back into the project dict (legacy JSON shape)."""
    normalized: list[dict] = []
    for entry in entries or []:
        rgb = normalize_rgb(entry.get("rgb") if isinstance(entry, Mapping) else entry)
        if rgb is None:
            continue
        item: dict[str, Any] = {}
        if isinstance(entry, Mapping):
            for key, value in entry.items():
                if key in ("rgb", "role"):
                    continue
                item[key] = copy.deepcopy(value)
        item["rgb"] = list(rgb)
        role = str(entry.get("role") or "") if isinstance(entry, Mapping) else ""
        if role:
            item["role"] = role
        normalized.append(item)
    if normalized:
        project_json["fg_palette"] = normalized
    else:
        project_json.pop("fg_palette", None)
    if int(seq or 0) > 0:
        project_json["fg_palette_seq"] = int(seq)
    else:
        project_json.pop("fg_palette_seq", None)


# ── color distance (LAB CIE76, pure Python) ───────────────────────────────


def _srgb_to_lab(rgb: Iterable[int]) -> tuple[float, float, float]:
    r, g, b = [max(0.0, min(255.0, float(v))) / 255.0 for v in list(rgb)[:3]]

    def linear(channel: float) -> float:
        if channel <= 0.04045:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    rl, gl, bl = linear(r), linear(g), linear(b)
    x = (rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375) / 0.95047
    y = rl * 0.2126729 + gl * 0.7151522 + bl * 0.0721750
    z = (rl * 0.0193339 + gl * 0.1191920 + bl * 0.9503041) / 1.08883

    def pivot(value: float) -> float:
        delta = 6.0 / 29.0
        if value > delta**3:
            return value ** (1.0 / 3.0)
        return value / (3.0 * delta * delta) + 4.0 / 29.0

    fx, fy, fz = pivot(x), pivot(y), pivot(z)
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def color_distance_lab(rgb_a: Iterable[int], rgb_b: Iterable[int]) -> float:
    la, aa, ba = _srgb_to_lab(rgb_a)
    lb, ab, bb = _srgb_to_lab(rgb_b)
    return math.sqrt((la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2)


def nearest_palette_distance(rgb: Iterable[int], entries: Iterable[Mapping]) -> float | None:
    best: float | None = None
    for entry in entries or []:
        entry_rgb = normalize_rgb(entry.get("rgb") if isinstance(entry, Mapping) else entry)
        if entry_rgb is None:
            continue
        dist = color_distance_lab(rgb, entry_rgb)
        if best is None or dist < best:
            best = dist
    return best


# ── glossary ──────────────────────────────────────────────────────────────


class GlossaryFormatError(ValueError):
    """Raised when a configured glossary cannot be parsed."""


def _clean_glossary_row(source: Any, translation: Any, note: Any) -> dict:
    if not isinstance(source, str):
        raise GlossaryFormatError('field "src" must be a string')
    if not isinstance(translation, str):
        raise GlossaryFormatError('field "dst" must be a string')
    if note is None:
        note = ""
    if not isinstance(note, str):
        raise GlossaryFormatError('field "info" must be a string')
    source = source.strip()
    translation = translation.strip()
    note = note.strip()
    if not source:
        raise GlossaryFormatError("source must not be empty")
    if not translation:
        raise GlossaryFormatError("translation must not be empty")
    return {"src": source, "dst": translation, "info": note}


def load_glossary_rows(path: str | os.PathLike) -> list[dict]:
    """Read a glossary file (json/txt/tsv); raises GlossaryFormatError."""
    raw_path = str(path or "").strip()
    if not raw_path:
        return []
    file_path = Path(raw_path)
    if not file_path.is_file():
        raise GlossaryFormatError(f'Glossary file not found: "{file_path}".')
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise GlossaryFormatError(str(exc)) from None
    suffix = file_path.suffix.casefold()
    rows: list[dict] = []
    if suffix == ".json":
        try:
            decoded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GlossaryFormatError(f"invalid JSON: {exc.msg}") from None
        if not isinstance(decoded, list):
            raise GlossaryFormatError("expected a JSON array")
        for index, item in enumerate(decoded, start=1):
            if not isinstance(item, dict):
                raise GlossaryFormatError(f"entry {index}: expected an object")
            if "src" not in item:
                raise GlossaryFormatError(f'entry {index}: missing "src"')
            if "dst" not in item:
                raise GlossaryFormatError(f'entry {index}: missing "dst"')
            rows.append(_clean_glossary_row(item["src"], item["dst"], item.get("info", "")))
    elif suffix in (".txt", ".tsv"):
        for line_number, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith(("#", "//", "\\\\")):
                continue
            if suffix == ".tsv" or "\t" in line:
                fields = line.split("\t")
                if len(fields) not in (2, 3):
                    raise GlossaryFormatError(
                        f"line {line_number}: expected two or three tab-separated fields"
                    )
                source, translation = fields[:2]
                note = fields[2] if len(fields) == 3 else ""
            else:
                if "->" not in line:
                    raise GlossaryFormatError(
                        f'line {line_number}: expected "source->translation"'
                    )
                source, translation_and_note = line.split("->", 1)
                if "#" in translation_and_note:
                    translation, note = translation_and_note.split("#", 1)
                else:
                    translation, note = translation_and_note, ""
            rows.append(_clean_glossary_row(source, translation, note))
    else:
        raise GlossaryFormatError(
            f'Unsupported glossary format for "{file_path}"; expected .json, .txt, or .tsv.'
        )
    # Deduplicate same source rows (case-insensitive) while keeping order.
    seen: set[str] = set()
    unique: list[dict] = []
    for row in rows:
        key = row["src"].casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def save_glossary_rows(path: str | os.PathLike, rows: Iterable[Mapping]) -> None:
    raw_path = str(path or "").strip()
    if not raw_path:
        raise GlossaryFormatError("No glossary path configured.")
    cleaned: list[dict] = []
    seen: set[str] = set()
    for index, row in enumerate(rows or [], start=1):
        if not isinstance(row, Mapping):
            raise GlossaryFormatError(f"entry {index}: expected an object")
        item = _clean_glossary_row(
            row.get("src", ""), row.get("dst", ""), row.get("info", "")
        )
        key = item["src"].casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
    file_path = Path(raw_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def extract_frequency_rows(pages: Mapping[str, Iterable], min_count: int = 2) -> list[dict]:
    """Pure-Python mirror of modules/context_agent/precollect.py."""
    from collections import Counter, defaultdict

    source_counter: Counter[str] = Counter()
    trans_map: dict[str, Counter[str]] = defaultdict(Counter)
    for blk_list in (pages or {}).values():
        for blk in blk_list or []:
            lines = getattr(blk, "source_lines", None)
            if lines is None:
                text = str(getattr(blk, "text", "") or "")
            else:
                text = "\n".join(str(line) for line in lines)
            src = text.strip()
            if not 2 <= len(src) <= 50:
                continue
            tr = str(getattr(blk, "translation", "") or "").strip()
            if not tr or tr == src:
                continue
            source_counter[src] += 1
            trans_map[src][tr] += 1
    rows: list[dict] = []
    for src, count in source_counter.most_common():
        if count < min_count:
            continue
        counts = trans_map.get(src)
        if not counts:
            continue
        rows.append({"src": src, "dst": counts.most_common(1)[0][0], "info": ""})
    return rows


# ── story context ─────────────────────────────────────────────────────────


def compact_memory_text(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("text", "")
    return value if isinstance(value, str) else ""


def load_story_from_project(project_json: Any) -> tuple[str, dict[str, str]]:
    data = project_json if isinstance(project_json, dict) else {}
    synopsis = compact_memory_text(data.get(SYNOPSIS_KEY, "")).strip()
    summaries: dict[str, str] = {}
    info = data.get("image_info")
    if isinstance(info, dict):
        for page_name, page_info in info.items():
            if not isinstance(page_info, dict):
                continue
            summary = page_info.get(PAGE_SUMMARY_KEY)
            if isinstance(summary, str) and summary.strip():
                summaries[str(page_name)] = summary.strip()
    return synopsis, summaries


def apply_story_to_project(
    project_json: dict,
    page_names: Iterable[str],
    synopsis: str,
    summaries: Mapping[str, str],
) -> int:
    """Write synopsis + per-page summaries; returns page count with a summary."""
    synopsis_text = str(synopsis or "").strip()
    if synopsis_text:
        project_json[SYNOPSIS_KEY] = {
            "version": PROJECT_COMPACT_MEMORY_VERSION,
            "text": synopsis_text,
            "covered_pages": [],
        }
    else:
        project_json.pop(SYNOPSIS_KEY, None)
    info = project_json.get("image_info")
    if not isinstance(info, dict):
        info = {}
        project_json["image_info"] = info
    wanted_pages = [str(name) for name in page_names or [] if str(name or "").strip()]
    for name in summaries or {}:
        if str(name) not in wanted_pages:
            wanted_pages.append(str(name))
    count = 0
    for page_name in wanted_pages:
        summary = str((summaries or {}).get(page_name, "") or "").strip()
        existing_page = info.get(page_name)
        if not isinstance(existing_page, dict):
            if not summary:
                continue
            existing_page = {}
            info[page_name] = existing_page
        if summary:
            existing_page[PAGE_SUMMARY_KEY] = summary
            count += 1
        else:
            existing_page.pop(PAGE_SUMMARY_KEY, None)
    return count
