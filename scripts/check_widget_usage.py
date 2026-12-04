#!/usr/bin/env python3
"""检查 ui/ 下是否新出现原生输入控件实例化。

原 AGENTS.md 规则：输入类控件必须用 `ui/custom_widget` 的封装类
（`ConfigComboBox` / `NoArrowsSpinBox` 族 / `ConfigLineEdit` / `ConfigTextEdit`），
因为圆角输入样式走类名选择器，原生类会静默掉样式。

存量代码有 11 处历史遗留（登记在 LEGACY_ALLOWANCE，按文件计数，不按行号，
避免行漂移）。本检查只阻止**新增**：任一文件超出基线计数即失败。
修掉历史遗留后应把对应计数下调，不能上调。

扫描范围排除 `ui/custom_widget/`（封装类自身）与 `ui/text_engine/`
（fork 适配层，AGENTS.md 已声明不在约束内）。

退出码：0 通过，1 发现新增的原生控件。
"""

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RAW_WIDGETS = {
    "QComboBox": "ConfigComboBox",
    "QSpinBox": "NoArrowsSpinBox",
    "QDoubleSpinBox": "NoArrowsDoubleSpinBox",
    "QLineEdit": "ConfigLineEdit",
    "QTextEdit": "ConfigTextEdit",
}

# 按文件计数的存量基线（2026-12-04 清点）。只许降，不许升。
LEGACY_ALLOWANCE = {
    "ui/fontstyle_manager.py": 1,
    "ui/style_format_editor.py": 3,
    "ui/update_checker.py": 1,
}

EXCLUDE_PARTS = {"custom_widget", "text_engine"}


def count_raw(path):
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
        if name in RAW_WIDGETS:
            hits.append((node.lineno, name))
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    problems = []
    scanned = 0
    for path in sorted((ROOT / "ui").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if EXCLUDE_PARTS & set(path.relative_to(ROOT / "ui").parts):
            continue
        scanned += 1
        try:
            hits = count_raw(path)
        except (SyntaxError, UnicodeDecodeError) as exc:
            print(f"{rel}: 无法解析：{exc}")
            problems.append(rel)
            continue
        allowed = LEGACY_ALLOWANCE.get(rel, 0)
        if len(hits) > allowed:
            for lineno, name in hits[allowed:]:
                print(f"{rel}:{lineno}: 原生 {name}() —— 改用 {RAW_WIDGETS[name]}")
            problems.append(rel)
        elif args.verbose and hits:
            print(f"{rel}: {len(hits)} 处存量（基线 {allowed}）")
    if problems:
        print(f"\n❌ {len(problems)} 个文件新增了原生输入控件；"
              "封装类见 `docs/基础速查/打包控件功能使用说明.md`。")
        return 1
    if args.verbose:
        print(f"✅ {scanned} 个文件：无新增原生输入控件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
