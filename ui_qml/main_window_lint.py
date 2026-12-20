"""Run pyside6-qmllint over the main-window shell/canvas QML (0 warnings gate)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qml"
LINT_MODULE_DIR = ROOT / "ui_qml" / "qmllint"


def main() -> int:
    tool = Path(sys.executable).parent / "pyside6-qmllint.exe"
    if not tool.exists():
        tool = Path(sys.executable).parent / "pyside6-qmllint"
    files = [str(QML_DIR / "MainWindow.qml")]
    files += sorted(str(p) for p in (QML_DIR / "shell").rglob("*.qml"))
    files += sorted(str(p) for p in (QML_DIR / "canvas").rglob("*.qml"))
    cmd = [
        str(tool),
        "-I",
        str(QML_DIR),
        "-I",
        str(LINT_MODULE_DIR),
        *files,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    output = (result.stdout or "") + (result.stderr or "")
    if output.strip():
        print(output.rstrip())
    errors = [
        line
        for line in output.splitlines()
        if line.startswith("Error:") or ": error:" in line
    ]
    warnings = [line for line in output.splitlines() if line.startswith("Warning:")]
    if result.returncode != 0 or errors or warnings:
        print(
            f"qmllint failed ({len(errors)} errors, {len(warnings)} warnings, "
            f"exit {result.returncode})"
        )
        return 1
    print(f"qmllint: {len(files)} QML files, 0 errors, 0 warnings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
