"""Unified QML spike launcher.

Usage::

    python -m ui_qml --window settings --lang zh_CN      # default
    python -m ui_qml --window main --lang zh_CN          # main shell + canvas POC
    python -m ui_qml --window run-pipeline --lang zh_CN  # standalone run dialog
"""

from __future__ import annotations

import sys


def _split_window_arg(argv: list[str]) -> tuple[str, list[str]]:
    window = "settings"
    rest: list[str] = []
    index = 0
    while index < len(argv):
        value = argv[index]
        if value == "--window":
            if index + 1 >= len(argv):
                raise SystemExit("--window requires a value: settings | main | run-pipeline")
            window = argv[index + 1]
            index += 2
            continue
        rest.append(value)
        index += 1
    return window, rest


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    window, rest = _split_window_arg(raw)
    if window in ("settings", "config"):
        from .app import run

        return run(rest)
    if window in ("main", "main-window"):
        from .main_window_demo import main as run_main

        return run_main(rest)
    if window in ("run-pipeline", "pipeline", "run"):
        from .run_pipeline_demo import main as run_pipeline

        return run_pipeline(rest)
    raise SystemExit(
        f"Unknown --window value: {window!r} (expected settings | main | run-pipeline)"
    )


if __name__ == "__main__":
    raise SystemExit(main())
