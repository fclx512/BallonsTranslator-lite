#!/usr/bin/env python3
"""检查 tr()/translate() 的首参是否可被翻译工具链提取。

规则（原 AGENTS.md「i18n 翻译」）：

- `self.tr()` 的首参必须是单个字符串字面量。f-string 与 `"..." + var`
  在运行时才拼出文本，`scripts/i18n_common.py::extract_tr_calls` 提取不到，
  对应文案永远不会被翻译。
- `QCoreApplication.translate()` 的前两个参数必须是字面量 context/source。

允许的例外：`ui/pie_menu.py` 里对用户自改名做的动态 translate（名字是运行时数据，
查不到也属预期）。它登记在 ALLOWED_DYNAMIC 中，只豁免这一处写法。
`self.tr(variable)` 形式的动态查表不在此检查范围（模块参数 description 依赖它，
由 `scripts/i18n_common.py::extract_param_descriptions` 单独提取）。

退出码：0 通过，1 发现不可提取的调用。
"""

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCAN_DIRS = ("ui",)

# (相对路径, 首参源码片段前缀) —— 动态查表是设计如此，登记豁免。
ALLOWED_DYNAMIC = {
    ("ui/pie_menu.py", "QCoreApplication.translate(PIE_MENU_TR_CONTEXT, name)"),
    # PipelineRunDialog.tr 是通用包装：source 由调用方的 self.tr("字面量") 传入，
    # 这里只负责 context 回落，不是模块级查表。
    ("ui/run_pipeline_dialog.py", 'QCoreApplication.translate("PipelineRunDialog", source'),
    ("ui/run_pipeline_dialog.py", 'QCoreApplication.translate("RunPipelineDialog", source'),
}


def _callee(node):
    """Return (name, receiver_source) for Call nodes, else (None, None)."""
    if not isinstance(node, ast.Call):
        return None, None
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr, ast.unparse(f.value)
    if isinstance(f, ast.Name):
        return f.id, None
    return None, None


def find_problems(src, rel):
    problems = []
    tree = ast.parse(src)
    for node in ast.walk(tree):
        name, recv = _callee(node)
        if name == "tr" and recv == "self":
            if not node.args:
                problems.append((node.lineno, "self.tr() 缺少参数"))
                continue
            arg = node.args[0]
            if isinstance(arg, ast.JoinedStr):
                problems.append((node.lineno, "self.tr(f\"...\") 是 f-string，无法提取/翻译"))
            elif isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
                problems.append((node.lineno, "self.tr(\"...\" + var) 是运行时拼接，无法提取/翻译"))
        elif name == "translate" and recv in ("QCoreApplication", "QtCore.QCoreApplication"):
            call_src = ast.get_source_segment(src, node) or ""
            literal = (len(node.args) >= 2
                       and all(isinstance(a, ast.Constant) and isinstance(a.value, str)
                               for a in node.args[:2]))
            allowed = any(rel == r and needle in call_src for r, needle in ALLOWED_DYNAMIC)
            if not literal and not allowed:
                problems.append((node.lineno,
                                 "QCoreApplication.translate() 的 context/source 必须是字面量"))
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    files = []
    for d in SCAN_DIRS:
        files.extend(sorted((ROOT / d).rglob("*.py")))
    total = 0
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        try:
            src = path.read_text(encoding="utf-8")
            problems = find_problems(src, rel)
        except (SyntaxError, UnicodeDecodeError) as exc:
            print(f"{rel}: 无法解析：{exc}")
            total += 1
            continue
        for lineno, msg in problems:
            print(f"{rel}:{lineno}: {msg}")
            total += 1
    if total:
        print(f"\n❌ 发现 {total} 处不可提取的翻译调用。"
              "改成单个字面量（需要插值时用 %s / {} 占位），或登记 ALLOWED_DYNAMIC。")
        return 1
    if args.verbose:
        print(f"✅ {len(files)} 个文件：tr()/translate() 首参均为可提取字面量")
    return 0


if __name__ == "__main__":
    sys.exit(main())
