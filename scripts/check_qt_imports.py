#!/usr/bin/env python3
"""检查应用代码是否绕过 qtpy 兼容层直接导入 Qt 绑定。

规则（`docs/项目概述.md` 关键设计约束）：统一 `from qtpy...` 导入，不直接
写 `PyQt5/PyQt6/PySide2/PySide6`。直接导入的代码在换绑定/换平台时静默失效，
且与全仓 390+ 处 qtpy 导入不一致。

扫描 `ui/`、`modules/`、`utils/` 与 `launch.py`（纯 AST，注释/字符串里的
字样不算）。唯一豁免：`ui/framelesswindow/win32_utils.py` 的 PySide6 分支
（该分支只在 USE_PYSIDE6 下定义 Windows 版本判断，不参与 qtpy 运行时）。

退出码：0 通过，1 发现直接 Qt 绑定导入。
"""

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCAN_DIRS = ("ui", "modules", "utils")
SCAN_FILES = ("launch.py",)
BANNED_ROOTS = {"PyQt5", "PyQt6", "PySide2", "PySide6"}

# 合法豁免：路径 -> 原因
ALLOWED = {
    "ui/framelesswindow/win32_utils.py": "USE_PYSIDE6 条件分支的版本工具",
}


def find_direct_qt_imports(src):
    """返回源码里直接导入 Qt 绑定的 [(lineno, root_module, stmt)]。"""
    tree = ast.parse(src)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in BANNED_ROOTS:
                    hits.append((node.lineno, root, f"import {alias.name}"))
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".", 1)[0]
            if root in BANNED_ROOTS:
                hits.append(
                    (node.lineno, root, f"from {node.module} import ...")
                )
    return hits


def _iter_files(root):
    root = Path(root)
    for d in SCAN_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            yield path
    for fn in SCAN_FILES:
        path = root / fn
        if path.is_file():
            yield path


def scan(root=ROOT):
    root = Path(root)
    problems = []
    allowed_hits = []
    for path in _iter_files(root):
        rel = path.relative_to(root).as_posix()
        try:
            hits = find_direct_qt_imports(
                path.read_text(encoding="utf-8")
            )
        except (SyntaxError, UnicodeDecodeError) as exc:
            problems.append(f"{rel}: 无法解析：{exc}")
            continue
        if not hits:
            continue
        if rel in ALLOWED:
            allowed_hits.append((rel, len(hits)))
            continue
        for lineno, mod, desc in hits:
            problems.append(f"{rel}:{lineno}: 直接 {desc} —— 改用 from qtpy...")
    return problems, allowed_hits


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    problems, allowed = scan()
    if problems:
        print(f"❌ Qt 导入: {len(problems)} 处绕过 qtpy：")
        for p in problems:
            print("  " + p)
        return 1
    if args.verbose:
        for rel, n in allowed:
            print(f"{rel}: {n} 处豁免（{ALLOWED[rel]}）")
        print("✅ Qt 导入: 应用代码统一走 qtpy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
