#!/usr/bin/env python3
"""快捷键登记契约检查（纯 AST，不导入 Qt）。

把 `docs/基础速查/快捷键.md` 的硬规则变成可执行门禁：

1. `ui/configpanel.py::DEFAULT_SHORTCUTS`、`_ACTION_NAMES`、`_SHORTCUT_GROUPS`
   三个定义的动作集合必须一致；分组里不得重复/漏项。
2. `ui/mainwindow.py::_install_shortcuts()` 必须为每个 action_id 注册
   （`self._make_shortcuts("action_id", ...)` 或工具映射表里的 action_id），
   不得出现未定义的 action_id。
3. `ui/` 内不得新增 `QAction.setShortcut()`（硬编码快捷键无法被快捷键编辑器
   覆盖）。存量标准菜单/上下文菜单快捷键按文件计数登记，只许降不许升。

退出码：0 通过，1 发现契约漂移。
"""

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 存量硬编码快捷键（按文件计数，不按行号，避免行漂移）。只许降，不许升。
# context_menu_config / mainwindowbars 是文件菜单与快捷菜单的标准键；
# text_engine/editing/context_menu.py 是上游对照拷贝的编辑上下文菜单。
LEGACY_SET_SHORTCUT_ALLOWANCE = {
    "ui/context_menu_config.py": 1,
    "ui/mainwindowbars.py": 3,
    "ui/text_engine/editing/context_menu.py": 6,
}


def _str_const(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _dict_str_keys(node):
    if not isinstance(node, ast.Dict):
        return None
    keys = []
    for k in node.keys:
        v = _str_const(k)
        if v is None:
            return None
        keys.append(v)
    return keys


def _group_ids(node):
    """_SHORTCUT_GROUPS 的值：[(group_title_node, [action_id, ...]), ...]。"""
    if not isinstance(node, (ast.List, ast.Tuple)):
        return None
    groups = []
    for item in node.elts:
        if not isinstance(item, (ast.Tuple, ast.List)) or len(item.elts) != 2:
            return None
        ids_node = item.elts[1]
        if not isinstance(ids_node, (ast.List, ast.Tuple)):
            return None
        ids = [_str_const(e) for e in ids_node.elts]
        if any(x is None for x in ids):
            return None
        groups.append(ids)
    return groups


def extract_config_defs(src):
    """从 configpanel.py 源码提取三类注册表，任一缺失返回 None。"""
    tree = ast.parse(src)
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            value = node.value
        else:
            continue
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id == "DEFAULT_SHORTCUTS":
                found["defaults"] = _dict_str_keys(value)
            elif target.id == "_ACTION_NAMES":
                found["names"] = _dict_str_keys(value)
            elif target.id == "_SHORTCUT_GROUPS":
                found["groups"] = _group_ids(value)
    if not all(k in found for k in ("defaults", "names", "groups")):
        return None
    return found


def extract_install_shortcuts(src):
    """从 mainwindow.py 源码提取 _install_shortcuts 注册的 action_id 集合。

    只认显式调用 `_make_shortcuts("id", ...)`、`_get_shortcut_keys("id")` 与
    `drawpanel_info = {"hand": "hand_tool", ...}` 映射值；docstring / 注释里
    出现的字符串不算注册。
    """
    tree = ast.parse(src)
    func = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "_install_shortcuts":
                func = node
                break
    if func is None:
        return None
    registered = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr in (
                "_make_shortcuts",
                "_get_shortcut_keys",
            ):
                if node.args:
                    val = _str_const(node.args[0])
                    if val is not None:
                        registered.add(val)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "drawpanel_info":
                    if isinstance(node.value, ast.Dict):
                        for v in node.value.values:
                            val = _str_const(v)
                            if val is not None:
                                registered.add(val)
    return registered


def check_config_consistency(defs):
    problems = []
    if defs is None:
        return ["ui/configpanel.py: 找不到 DEFAULT_SHORTCUTS/_ACTION_NAMES/_SHORTCUT_GROUPS"]
    defaults = defs["defaults"]
    names = defs["names"]
    groups = defs["groups"]
    default_set = set(defaults)
    name_set = set(names)
    seen = []
    for ids in groups:
        seen.extend(ids)
    grouped_set = set(seen)

    for missing in sorted(default_set - name_set):
        problems.append(f"DEFAULT_SHORTCUTS 动作 {missing!r} 缺少 _ACTION_NAMES 显示名")
    for extra in sorted(name_set - default_set):
        problems.append(f"_ACTION_NAMES 动作 {extra!r} 未在 DEFAULT_SHORTCUTS 定义")
    dupes = sorted({x for x in seen if seen.count(x) > 1})
    for dup in dupes:
        problems.append(f"_SHORTCUT_GROUPS 动作 {dup!r} 重复出现")
    for missing in sorted(default_set - grouped_set):
        problems.append(f"DEFAULT_SHORTCUTS 动作 {missing!r} 未加入 _SHORTCUT_GROUPS 分组")
    for extra in sorted(grouped_set - default_set):
        problems.append(f"_SHORTCUT_GROUPS 动作 {extra!r} 未在 DEFAULT_SHORTCUTS 定义")
    return problems


def check_registration(defs, registered):
    problems = []
    if defs is None:
        return problems
    if registered is None:
        return ["ui/mainwindow.py: 找不到 _install_shortcuts()"]
    default_set = set(defs["defaults"])
    for missing in sorted(default_set - registered):
        problems.append(
            f"动作 {missing!r} 未在 ui/mainwindow.py::_install_shortcuts() 注册"
        )
    for extra in sorted(registered - default_set):
        problems.append(
            f"ui/mainwindow.py::_install_shortcuts() 注册了未定义动作 {extra!r}"
        )
    return problems


def find_set_shortcut_calls(src):
    """返回源码中 `.setShortcut(...)` 调用的行号列表。"""
    tree = ast.parse(src)
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else (
            f.id if isinstance(f, ast.Name) else ""
        )
        if name == "setShortcut":
            hits.append(node.lineno)
    return hits


def check_set_shortcut_usage(root=ROOT, allowance=None):
    """扫描 ui/：任一文件超过存量基线即失败；返回 (problems, verbose_lines)。"""
    root = Path(root)
    allowance = (
        LEGACY_SET_SHORTCUT_ALLOWANCE if allowance is None else allowance
    )
    problems = []
    verbose = []
    ui_dir = root / "ui"
    if not ui_dir.is_dir():
        return problems, verbose
    for path in sorted(ui_dir.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        try:
            hits = find_set_shortcut_calls(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError) as exc:
            problems.append(f"{rel}: 无法解析：{exc}")
            continue
        allowed = allowance.get(rel, 0)
        if len(hits) > allowed:
            problems.append(
                f"{rel}: 新增 setShortcut() {len(hits) - allowed} 处"
                f"（基线 {allowed}，行 {hits}）——改用 _install_shortcuts() 的 QShortcut"
            )
        elif hits:
            verbose.append(f"{rel}: {len(hits)} 处存量（基线 {allowed}）")
    return problems, verbose


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    problems = []
    config_src = (ROOT / "ui" / "configpanel.py").read_text(encoding="utf-8")
    main_src = (ROOT / "ui" / "mainwindow.py").read_text(encoding="utf-8")
    defs = extract_config_defs(config_src)
    problems.extend(check_config_consistency(defs))
    registered = extract_install_shortcuts(main_src)
    problems.extend(check_registration(defs, registered))

    sc_problems, verbose = check_set_shortcut_usage()
    problems.extend(sc_problems)

    if problems:
        print(f"❌ shortcuts: {len(problems)} 处契约问题：")
        for p in problems:
            print("  " + p)
        return 1
    if args.verbose:
        for line in verbose:
            print(line)
        print(
            f"✅ shortcuts: {len(defs['defaults'])} 个动作定义/显示/分组/注册一致"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
