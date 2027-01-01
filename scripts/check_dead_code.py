"""Static dead-code / duplicate-definition guard for active Python trees.

Checks the maintained QML/Agent/shared/script trees (``ui_qml``, ``tools``,
``utils``, ``modules``, ``scripts``) for two cheap, low-false-positive signals:

* duplicate top-level function/class names inside one module (the later
  definition silently replaces the earlier one);
* identical long function bodies copied across files (>= 25 AST statements,
  docstrings ignored). Frozen legacy ``ui/`` is intentionally outside the scan.

Prints one line on success; prints each finding on failure and exits 1.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_ROOTS = ("ui_qml", "tools", "utils", "modules", "scripts")
MIN_BODY_STATEMENTS = 25


def _body_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    statements = list(node.body)
    if statements and isinstance(statements[0], ast.Expr) and isinstance(
        getattr(statements[0], "value", None), ast.Constant
    ) and isinstance(statements[0].value.value, str):
        statements = statements[1:]
    dumped = "\n".join(
        ast.dump(statement, include_attributes=False) for statement in statements
    )
    return hashlib.sha1(dumped.encode("utf-8")).hexdigest()


def scan() -> list[str]:
    findings: list[str] = []
    body_groups: dict[str, list[str]] = {}
    for root_name in SCAN_ROOTS:
        root = ROOT / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, UnicodeError) as exc:
                findings.append(f"{path.relative_to(ROOT)}: cannot parse: {exc}")
                continue
            rel = path.relative_to(ROOT).as_posix()
            top_names: dict[str, int] = {}
            for node in tree.body:
                if not isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    continue
                if node.name in top_names:
                    findings.append(
                        f"{rel}: duplicate top-level definition `{node.name}` "
                        f"(lines {top_names[node.name]} and {node.lineno})"
                    )
                else:
                    top_names[node.name] = node.lineno
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                statements = list(node.body)
                if statements and isinstance(statements[0], ast.Expr) and isinstance(
                    getattr(statements[0], "value", None), ast.Constant
                ) and isinstance(statements[0].value.value, str):
                    statements = statements[1:]
                if len(statements) < MIN_BODY_STATEMENTS:
                    continue
                signature = _body_signature(node)
                body_groups.setdefault(signature, []).append(
                    f"{rel}::{node.name} (line {node.lineno})"
                )
    for locations in body_groups.values():
        if len(locations) > 1:
            findings.append(
                "duplicate long function body (>=%d statements): %s"
                % (MIN_BODY_STATEMENTS, ", ".join(locations))
            )
    return findings


def main() -> int:
    findings = scan()
    if findings:
        for finding in findings:
            print(f"FAIL {finding}")
        print(f"dead code check failed: {len(findings)} finding(s)")
        return 1
    print(
        "dead code check passed: no duplicate top-level definitions or copied long bodies"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
