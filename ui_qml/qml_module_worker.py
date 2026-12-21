#!/usr/bin/env python3
"""Standalone legacy-module worker for Settings -> Pipeline actions.

The QML process is pure PySide6 and must never import ``qtpy`` / ``PyQt6`` /
``QtWidgets`` or live module code.  Module parameter actions that need the
real legacy module implementation (``flush`` / ``updateParam``) therefore run
in this short-lived subprocess:

    <bundled-python> -u ui_qml/qml_module_worker.py --request <request.json>

Request JSON::

    {
      "action": "flush" | "pushbtn",
      "stage": "textdetector",
      "module": "ysgyolo",
      "param_key": "model path",
      "content": "",             # pushbtn only
      "params": {...},           # optional merged module params (pushbtn)
      "source": "...", "target": "..."  # optional translator languages
    }

Protocol (stdout, one JSON object per line, prefixed ``BT_MODULE_EVENT ``)::

    done: {"type": "done", "action": ..., "ok": true, "result": ..., "error": ""}

All other stdout/stderr output is plain diagnostic log text.  The worker
never touches ``config/config.json`` and never calls ``save_config()``.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import traceback
from pathlib import Path

EVENT_PREFIX = "BT_MODULE_EVENT "
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def emit(event: dict) -> None:
    event = dict(event)
    sys.stdout.write(
        EVENT_PREFIX
        + json.dumps(event, ensure_ascii=False, default=str)
        + "\n"
    )
    sys.stdout.flush()


def log(message: str) -> None:
    sys.stderr.write(str(message) + "\n")
    sys.stderr.flush()


def _quiet_legacy_runtime() -> None:
    """Keep the worker read-only: no log dirs, cache writes or GUI mode."""
    try:
        from utils import shared

        shared.HEADLESS = True
        shared.FLAG_QT6 = True
        shared.USE_PYSIDE6 = False
    except Exception:
        pass


def _resolve_class(stage: str, module_key: str):
    from utils.lazy_registry import init_lazy_module_registries
    from utils.registries import MODULETYPE_TO_REGISTRIES

    init_lazy_module_registries(stage)
    registry = MODULETYPE_TO_REGISTRIES.get(stage)
    if registry is None:
        raise RuntimeError(f"Unknown stage: {stage}")
    spec = registry.get_spec(module_key)
    if spec is not None:
        return registry.resolve_module(module_key), spec
    # Base-module registrations are added by the QML process without AST
    # scanning; mirror the two built-in ones here so generic actions can
    # still resolve them when explicitly requested.
    if stage == "translator" and module_key == "None":
        from modules.translators.base import TransNone

        return TransNone, None
    if stage == "inpainter" and module_key == "lama_large_512px":
        from modules.inpaint.base import LamaLarge

        return LamaLarge, None
    raise RuntimeError(f"Module '{module_key}' is not registered for {stage}.")


def _instantiate(cls, stage: str, request: dict):
    params = request.get("params")
    if not isinstance(params, dict):
        params = {}
    params = copy.deepcopy(params)
    if stage == "translator":
        source = str(request.get("source") or "Auto")
        target = str(request.get("target") or "Auto")
        try:
            return cls(source, target, raise_unsupported_lang=False, **params)
        except TypeError:
            pass
    try:
        return cls(**params)
    except TypeError:
        return cls()


def _read_param_value(module, param_key: str):
    params = getattr(module, "params", None)
    if isinstance(params, dict) and param_key in params:
        entry = params[param_key]
        if isinstance(entry, dict) and "value" in entry:
            return entry["value"]
        return entry
    return None


def _do_flush(request: dict) -> dict:
    stage = str(request.get("stage") or "")
    module_key = str(request.get("module") or "")
    param_key = str(request.get("param_key") or "")
    cls, _spec = _resolve_class(stage, module_key)
    module = _instantiate(cls, stage, request)
    flush = getattr(module, "flush", None)
    if not callable(flush):
        raise RuntimeError("This module does not support refreshing parameters.")
    result = flush(param_key)
    if result is None:
        raise RuntimeError("This module does not support refreshing this parameter.")
    if isinstance(result, str):
        options = [result]
    else:
        try:
            options = [str(item) for item in result if item is not None]
        except TypeError as exc:
            raise RuntimeError(f"Invalid flush result: {exc}") from exc
    return {"ok": True, "result": options, "error": ""}


def _do_pushbtn(request: dict) -> dict:
    stage = str(request.get("stage") or "")
    module_key = str(request.get("module") or "")
    param_key = str(request.get("param_key") or "")
    cls, _spec = _resolve_class(stage, module_key)
    declared = getattr(cls, "params", None)
    if isinstance(declared, dict) and param_key not in declared:
        raise RuntimeError(
            f"Module '{module_key}' does not declare parameter '{param_key}'."
        )
    module = _instantiate(cls, stage, request)
    params = getattr(module, "params", None)
    if isinstance(params, dict) and param_key not in params:
        raise RuntimeError(
            f"Module '{module_key}' does not declare parameter '{param_key}'."
        )
    update = getattr(module, "updateParam", None)
    if not callable(update):
        raise RuntimeError("This module does not support parameter actions.")
    update(param_key, request.get("content", ""))
    return {
        "ok": True,
        "result": {
            "param_key": param_key,
            "value": _read_param_value(module, param_key),
        },
        "error": "",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, help="Path to request JSON")
    args = parser.parse_args(argv)
    action = ""
    try:
        with open(args.request, "r", encoding="utf-8") as handle:
            request = json.load(handle)
        action = str(request.get("action") or "")
        _quiet_legacy_runtime()
        if action == "flush":
            result = _do_flush(request)
        elif action == "pushbtn":
            result = _do_pushbtn(request)
        else:
            raise RuntimeError(f"Unsupported module action: {action}")
    except Exception as exc:  # noqa: BLE001 - reported through protocol
        detail = f"{type(exc).__name__}: {exc}"
        log(traceback.format_exc())
        emit({"type": "done", "action": action, "ok": False, "result": None, "error": detail})
        return 0
    emit({"type": "done", "action": action, **result})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
