#!/usr/bin/env python3
"""Headless LLM worker for Translate Sentence / Translate Page.

Runs in the bundled/root Python environment (profiles, openai/httpx) and
emits newline-delimited protocol events consumed by
``ui_qml/review_translate_bridge.py``:

    BT_REVIEW_TRANSLATE_EVENT {"type":"batch", ...}
    BT_REVIEW_TRANSLATE_EVENT {"type":"done", ...}

Job JSON::

    {
      "work_dir": "...", "config_path": ".../config.json",
      "request_id": 1, "project_dir": "...", "page_name": "001.jpg",
      "page_index": 0, "total_pages": 10,
      "blocks": [{"id": 0, "source": "...", "translation": "...", "vertical": true}],
      "target_ids": [0, 2],
      "neighbor_context": "...",
      "source_lang": "日本語", "target_lang": "简体中文",
      "ui_language": "zh_CN",
      "fake_result": {...}   # TEST ONLY: skip API and return deterministic candidates
    }
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
import traceback
from pathlib import Path

EVENT_PREFIX = "BT_REVIEW_TRANSLATE_EVENT "
PROTOCOL_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def emit(event: dict) -> None:
    event = dict(event)
    event.setdefault("protocol", PROTOCOL_VERSION)
    sys.stdout.write(
        EVENT_PREFIX + json.dumps(event, ensure_ascii=False, default=str) + "\n"
    )
    sys.stdout.flush()


def log(message: str) -> None:
    sys.stderr.write(str(message) + "\n")
    sys.stderr.flush()


def _isolate(work_dir: Path, config_path: Path) -> None:
    from utils import shared

    shared.cache_data = None
    shared.CONFIG_PATH = str(config_path)
    shared.LOGGING_PATH = str(work_dir / "logs")
    shared.DEFAULT_TEXTSTYLE_DIR = str(work_dir / "textstyles")
    shared.GLOBAL_STYLES_PATH = str(work_dir / "global_styles.json")
    shared.CUSTOM_THEME_PATH = str(work_dir / "custom_themes.json")
    shared.cache_dir = str(work_dir / "cache")
    shared.cache_path = str(work_dir / "cache" / "cache.json")
    shared.HEADLESS = True
    shared.FLAG_QT6 = True
    shared.USE_PYSIDE6 = False
    os.makedirs(shared.LOGGING_PATH, exist_ok=True)


def _block_map(job: dict) -> dict[int, dict]:
    blocks: dict[int, dict] = {}
    for item in job.get("blocks") or []:
        if not isinstance(item, dict):
            continue
        try:
            bid = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        blocks[bid] = item
    return blocks


def _fake_batches(job: dict) -> list[tuple[list[int], dict[int, list[dict]]]]:
    from ui_qml import review_translate as rt

    block_by_id = _block_map(job)
    target_ids = [int(item) for item in (job.get("target_ids") or []) if int(item) in block_by_id]
    fake = job.get("fake_result")
    fake_map: dict[int, list[dict]] = {}
    if isinstance(fake, dict):
        if "blocks" in fake and isinstance(fake.get("blocks"), dict):
            raw_map = fake["blocks"]
        else:
            raw_map = fake
        for key, value in raw_map.items():
            try:
                bid = int(key)
            except (TypeError, ValueError):
                continue
            fake_map[bid] = rt._candidate_list(value)
    batches = rt.batch_target_ids(target_ids, block_by_id)
    result = []
    for batch_ids in batches:
        result.append((batch_ids, {bid: fake_map.get(bid, []) for bid in batch_ids if fake_map.get(bid)}))
    return result


def _build_translator(job: dict, warnings: list[str]):
    from modules.translators.trans_llm_api import LLM_API_Translator
    from utils.config import pcfg
    from utils.profile_manager import resolve_profile_name

    saved = {}
    translator_params = getattr(pcfg.module, "translator_params", None)
    if isinstance(translator_params, dict):
        raw = translator_params.get("LLM_API_Translator")
        if isinstance(raw, dict):
            saved = raw
    kwargs = {
        key: copy.deepcopy(value)
        for key, value in saved.items()
        if key in getattr(LLM_API_Translator, "params", {})
    }
    source_lang = str(job.get("source_lang") or pcfg.module.translate_source or "日本語")
    target_lang = str(job.get("target_lang") or pcfg.module.translate_target or "简体中文")
    translator = LLM_API_Translator(
        source_lang,
        target_lang,
        raise_unsupported_lang=False,
        **kwargs,
    )
    selected = str(translator.get_param_value("active_profile") or "")
    resolved = resolve_profile_name(selected)
    if not resolved:
        from utils.profile_manager import profile_usage_hint

        explicit = str(getattr(pcfg.module, "default_profile", "") or "").strip()
        hint = profile_usage_hint(explicit) if explicit else "no usable profile found"
        raise RuntimeError(
            "No usable LLM profile is configured. Open Settings -> Model Management "
            "and fill API host, model and API key (or a local endpoint), then retry. "
            f"({hint})"
        )
    translator.updateParam("active_profile", resolved)
    if not translator._effective_model:
        raise RuntimeError(
            "The active LLM profile has no model selected. Set it in Settings -> Model Management."
        )
    return translator, source_lang, target_lang


def _project_glossary_entries(warnings: list[str]) -> list[dict[str, str]]:
    from ui_qml import review_translate as rt
    from utils.config import pcfg

    path = str(getattr(pcfg.module, "llm_glossary_path", "") or "").strip()
    if not path:
        return []
    try:
        from modules.context.glossary import load_glossary

        return rt.normalize_glossary_entries(load_glossary(path))
    except Exception as exc:
        warnings.append(f"project glossary could not be read: {exc}")
        return []


def _run(job: dict) -> int:
    request_id = job.get("request_id")
    page_name = str(job.get("page_name") or "")
    work_dir = Path(str(job.get("work_dir") or Path(job.get("config_path", "")).parent)).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    emit(
        {
            "type": "started",
            "request_id": request_id,
            "page_name": page_name,
            "target_ids": [int(item) for item in (job.get("target_ids") or [])],
        }
    )

    from ui_qml import review_translate as rt

    block_by_id = _block_map(job)
    target_ids = [
        int(item)
        for item in (job.get("target_ids") or [])
        if int(item) in block_by_id
    ]
    if not target_ids:
        raise RuntimeError("No target blocks with source text to translate.")

    # TEST seam: deterministic candidates without network/config loading.
    if isinstance(job.get("fake_result"), dict):
        batches = _fake_batches(job)
        all_blocks: dict[str, list[dict]] = {}
        warnings: list[str] = []
        for index, (batch_ids, blocks) in enumerate(batches, 1):
            warnings.extend(
                f"block {bid}: no candidates returned"
                for bid in batch_ids
                if bid not in blocks
            )
            payload_blocks = {str(bid): blocks[bid] for bid in batch_ids if bid in blocks}
            all_blocks.update(payload_blocks)
            emit(
                {
                    "type": "batch",
                    "request_id": request_id,
                    "page_name": page_name,
                    "blocks": payload_blocks,
                    "batch_index": index,
                    "batch_count": len(batches),
                }
            )
        emit(
            {
                "type": "done",
                "request_id": request_id,
                "page_name": page_name,
                "ok": True,
                "result": {"blocks": all_blocks, "warnings": warnings},
            }
        )
        return 0

    config_path = Path(str(job.get("config_path") or "")).resolve()
    if not config_path.is_file():
        raise RuntimeError(f"Isolated config file not found: {config_path}")
    _isolate(work_dir, config_path)
    from utils import shared

    try:
        shared.load_cache()
    except Exception:
        pass
    os.chdir(ROOT)

    from utils.config import load_config

    load_config(str(config_path))

    warnings: list[str] = []
    docs_info = rt.read_workdir_docs(str(job.get("project_dir") or ""))
    warnings.extend(docs_info.get("warnings") or [])
    workdir_entries = list(docs_info.get("glossary_entries") or [])
    project_entries = _project_glossary_entries(warnings)
    glossary_entries = rt.merge_glossary_entries(workdir_entries, project_entries)
    missing_doc_glossary = bool(docs_info.get("docs", {}).get("glossary")) and not workdir_entries
    if missing_doc_glossary:
        warnings.append("glossary.md has no parseable table rows")

    translator, source_lang, target_lang = _build_translator(job, warnings)
    reason_language = rt.reason_language_name(str(job.get("ui_language") or "zh_CN"))
    page_blocks = [
        block
        for block in job.get("blocks") or []
        if isinstance(block, dict) and int(block.get("id", -1)) in block_by_id
    ]
    page_blocks.sort(key=lambda item: int(item.get("id", 0)))
    page_index = int(job.get("page_index", -1))
    total_pages = int(job.get("total_pages", 0))
    neighbor_context = str(job.get("neighbor_context") or "")
    docs_payload = docs_info.get("docs") or {}

    batches = rt.batch_target_ids(target_ids, block_by_id)
    all_blocks: dict[str, list[dict]] = {}
    attempt_cap = max(1, min(3, int(getattr(translator, "retry_attempts", 3) or 3)))
    retry_wait = max(0.1, min(8.0, float(getattr(translator, "retry_timeout", 5) or 5)))

    for batch_index, batch_ids in enumerate(batches, 1):
        messages = rt.build_candidate_messages(
            target_ids=batch_ids,
            page_blocks=page_blocks,
            docs=docs_payload,
            glossary_entries=glossary_entries,
            neighbor_context=neighbor_context,
            source_lang=source_lang,
            target_lang=target_lang,
            reason_language=reason_language,
            page_name=page_name,
            page_index=page_index,
            total_pages=total_pages,
        )
        schema = rt.candidate_json_schema(batch_ids)
        last_error: Exception | None = None
        normalized: dict[int, list[dict]] = {}
        for attempt in range(1, attempt_cap + 1):
            try:
                raw = translator.request_review_json(
                    messages,
                    schema=schema,
                    usage_page_key=page_name,
                )
                if not raw:
                    raise RuntimeError("Empty response from LLM.")
                payload = rt.extract_json_object(raw)
                normalized, batch_warnings = rt.normalize_candidates(payload, batch_ids)
                warnings.extend(batch_warnings)
                missing = [bid for bid in batch_ids if bid not in normalized]
                if missing and attempt < attempt_cap:
                    raise ValueError(
                        "Response missing requested ids: "
                        + ", ".join(str(bid) for bid in missing)
                    )
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001 - reported through protocol
                last_error = exc
                if type(exc).__name__ in (
                    "AuthenticationError",
                    "PermissionDeniedError",
                    "BadRequestError",
                ):
                    break
                log(f"review translate batch {batch_index} attempt {attempt} failed: {exc}")
                if attempt < attempt_cap:
                    time.sleep(retry_wait)
        if last_error is not None:
            raise RuntimeError(f"Review translation failed: {last_error}")
        payload_blocks = {
            str(bid): normalized[bid] for bid in batch_ids if bid in normalized
        }
        all_blocks.update(payload_blocks)
        emit(
            {
                "type": "batch",
                "request_id": request_id,
                "page_name": page_name,
                "blocks": payload_blocks,
                "batch_index": batch_index,
                "batch_count": len(batches),
            }
        )

    emit(
        {
            "type": "done",
            "request_id": request_id,
            "page_name": page_name,
            "ok": True,
            "result": {
                "blocks": {key: all_blocks.get(key, []) for key in sorted(all_blocks, key=int)},
                "warnings": warnings,
                "context_sources": docs_info.get("sources") or [],
            },
        }
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review-time translation worker")
    parser.add_argument("--job", required=True, help="Path to job JSON")
    args = parser.parse_args(argv)
    job: dict = {}
    try:
        job = json.loads(Path(args.job).read_text(encoding="utf-8"))
        return _run(job)
    except Exception as exc:  # noqa: BLE001 - reported through protocol
        log(traceback.format_exc())
        emit(
            {
                "type": "done",
                "request_id": job.get("request_id") if isinstance(job, dict) else None,
                "page_name": str(job.get("page_name") or "") if isinstance(job, dict) else "",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
