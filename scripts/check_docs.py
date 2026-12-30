#!/usr/bin/env python3
"""校验文档里的文件路径 / 符号引用是否仍指向真实位置。

扫描 `AGENTS.md`、`docs/` 与 `scripts/README.md`、`scripts/probes/README.md` 的
反引号引用，识别两类可校验形式：

1. 仓库相对路径：`ui/configpanel.py`、`utils/config.py`
2. 符号引用：`ui/configpanel.py::DEFAULT_SHORTCUTS`（文件存在 + 符号可定位）

约定（见 AGENTS.md「文档规范」）：引用文件用仓库相对路径；引用符号用
`路径::符号` 取代易漂移的行号。

默认跳过（不校验）：
- 归档/日志类文档：`经验教训.md`
  —— 这些记录历史事实或引用上游仓库，路径随历史/跨库而变。
- 裸文件名（如 `config.json`、`快捷键.md`）—— 无目录前缀无法定位。
- 模板语言文件（`translate/xx.ts`、`translate/ja_JP.ts`）—— 示例而非真实文件。
- 上游仓库路径（`ballontranslator/`、`BallonsTranslator/`、`resources/`）—— 跨库。
- 围栏代码块、URL、被 gitignore 的运行时文件（`config/config.json`）。

用法：
  python scripts/check_docs.py             # 校验，失效引用退出码 1
  python scripts/check_docs.py --verbose   # 同时打印被跳过的引用

附加检查：
- `docs/基础速查/*.md` 与 `docs/技术实现/*.md` 必须全部登记在
  `docs/项目概述.md` 第四节文档索引——防索引漂移。
- scripts/ 顶层每个可执行脚本（*.py/*.bat/*.sh）必须在 scripts/README.md
  表格行中登记（正文里随口提一句不算）——防"工作途中新增脚本忘记写文档"。

退出码：0 通过，1 存在失效引用、漏登脚本或文档索引缺项。
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKIP_DOCS = {
    "docs/基础速查/经验教训.md",
}

# 运行时或 gitignore 才存在的路径，检查器视为合法缺失
KNOWN_ABSENT = {
    "config/config.json",
    "config/global_styles.json",
}

# 可识别的文件扩展名（小写）
FILE_EXTS = {
    "py", "md", "json", "css", "bat", "sh", "toml", "txt", "ts", "qm",
    "jsx", "svg", "xml", "ini", "cfg", "yaml", "yml", "png", "jpg",
}

# 仓库根下允许以裸文件名引用的文件（无需目录前缀）
ROOT_FILES = {
    "launch.py", "launch.bat", "pyproject.toml", "README.md", "AGENTS.md",
    "requirements.txt", ".gitignore",
}

# 跨仓库（上游 BallonsTranslator）路径前缀 —— 本仓库不存在，跳过
UPSTREAM_PREFIXES = ("ballontranslator/", "BallonsTranslator/", "resources/")
# 运行时/gitignore 目录（随本机环境存在或缺失）：文档提及的示意路径跳过
RUNTIME_PREFIXES = ("tmp/", "ballontrans_pylibs_win/", "release_assets/")

DOC_INDEX_REL = "docs/项目概述.md"
DOC_INDEX_DIRS = ("docs/基础速查", "docs/技术实现")

INLINE_CODE = re.compile(r"`([^`\n]+)`")
FENCE = re.compile(r"^\s*(```|~~~)")
FILEISH = re.compile(r"^[\w./-]+\.([A-Za-z0-9]+)$")
TRANSLATE_TPL = re.compile(r"^translate/[^/]+\.(ts|qm)$")
# 文档规范：不写行号（`file.py:123`）；相对 markdown 链接目标必须存在。
LINE_REF = re.compile(r"`([^`\s]+\.(?:py|md|json|ts|qm|css|bat|sh|yaml|yml|toml)):\d+(?:-\d+)?`")
MD_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\)")


def _ext(fileish_token):
    m = FILEISH.match(fileish_token)
    return m.group(1).lower() if m else None


def is_fileish(token):
    return _ext(token) in FILE_EXTS


def _looks_like_url(token):
    return token.startswith(("http://", "https://", "www.", "ftp://"))


def _real_translate_files():
    d = ROOT / "translate"
    if not d.is_dir():
        return set()
    return {p.relative_to(ROOT).as_posix() for p in d.glob("*.ts")} | {
        p.relative_to(ROOT).as_posix() for p in d.glob("*.qm")
    }


def _identifier_in_file(identifier, text):
    return (
        re.search(
            r"(?<![A-Za-z0-9_])" + re.escape(identifier) + r"(?![A-Za-z0-9_])",
            text,
        )
        is not None
    )


def symbol_in_file(symbol, text):
    """符号是否存在：独立标识符，或点分形式的各段标识符均在文件中。"""
    if _identifier_in_file(symbol, text):
        return True
    parts = [part for part in symbol.split(".") if part]
    return len(parts) > 1 and all(_identifier_in_file(part, text) for part in parts)


def resolve_path(token, real_translate, root=None):
    """把仓库相对路径解析为绝对 Path；无法/无需定位返回 None。"""
    root = Path(root or ROOT)
    if token in KNOWN_ABSENT:
        return None  # 已知合法缺失
    if TRANSLATE_TPL.match(token) and token not in real_translate:
        return None  # 模板语言文件（示例）
    if token.startswith(UPSTREAM_PREFIXES):
        return None  # 跨仓库上游路径
    if token.startswith(RUNTIME_PREFIXES):
        return None  # 运行时/gitignore 目录，非仓库跟踪文件
    if "/" in token:
        return root / token
    if token in ROOT_FILES:
        return root / token
    return None  # 裸文件名，无法可靠定位


def _skip_doc(rel):
    if rel.as_posix() in SKIP_DOCS:
        return True
    return False


def _scan_roots():
    """活文档扫描根：AGENTS.md + docs/ + 开发脚本说明。"""
    return [
        ROOT / "AGENTS.md",
        ROOT / "docs",
        ROOT / "scripts" / "README.md",
        ROOT / "scripts" / "probes" / "README.md",
    ]


def iter_md_files():
    for root in _scan_roots():
        if root.is_file():
            yield root
        elif root.is_dir():
            for p in sorted(root.rglob("*.md")):
                if ".obsidian" in p.parts:
                    continue
                if _skip_doc(p.relative_to(ROOT)):
                    continue
                yield p


def scan():
    """返回 (broken, skipped)，元素为 (文件, 行号, token, 原因)。"""
    broken = []
    skipped = []
    real_translate = _real_translate_files()
    for md in iter_md_files():
        try:
            text = md.read_text(encoding="utf-8")
        except Exception as exc:  # 编码异常等，视为失效可读
            broken.append((md, 0, "<unreadable>", f"读取失败: {exc}"))
            continue
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue  # 忽略围栏代码块里的示意路径
            for token in INLINE_CODE.findall(line):
                token = token.strip()
                if not token or _looks_like_url(token):
                    continue
                if "::" in token:
                    path_part, symbol = token.split("::", 1)
                    symbol = symbol.strip().rstrip("()")
                    if not symbol:
                        continue
                    if not is_fileish(path_part.strip()):
                        # 占位示例（如 `路径::符号`），非真实文件引用，跳过
                        skipped.append((md, lineno, token, "占位符号示例，跳过"))
                        continue
                    p = resolve_path(path_part.strip(), real_translate)
                    if p is None or not p.is_file():
                        broken.append((md, lineno, token, "文件不存在"))
                        continue
                    content = p.read_text(encoding="utf-8", errors="replace")
                    if not symbol_in_file(symbol, content):
                        broken.append((md, lineno, token, f"符号 `{symbol}` 未找到"))
                elif is_fileish(token):
                    p = resolve_path(token, real_translate)
                    if p is None:
                        skipped.append((md, lineno, token, "裸文件名/模板/跨库，跳过"))
                    elif not p.is_file():
                        broken.append((md, lineno, token, "文件不存在"))
            # 行号引用（AGENTS.md 文档规范：不写行号，行号易漂移）
            for m in LINE_REF.finditer(line):
                broken.append((md, lineno, m.group(0), "行号引用，改用 `路径::符号`"))
            # 相对 markdown 链接：目标必须存在（锚点/URL/跨库除外）
            for m in MD_LINK.finditer(line):
                target = m.group(1).strip()
                if (not target
                        or target.startswith(("#", "/", "http://", "https://", "mailto:"))
                        or re.match(r"^[A-Za-z]:[\\/]", target)
                        or target.startswith(UPSTREAM_PREFIXES)
                        or any(ch in target for ch in "{}<>*")):
                    continue
                target = target.split("#", 1)[0]
                if not target:
                    continue
                if TRANSLATE_TPL.match(target) and target not in real_translate:
                    continue
                if not (md.parent / target).resolve().exists():
                    broken.append((md, lineno, m.group(0), "链接目标不存在"))
    return broken, skipped


def check_scripts_readme(root=None):
    """scripts/ 顶层可执行脚本必须在 scripts/README.md 表格行中登记。

    仅要求脚本名出现在表格第一列（``| `scripts/name.py` |``），正文里
    顺带提一句或出现在别处不算登记。子目录（scripts/probes/）自带说明，
    不在本检查范围。
    """
    root = Path(root or ROOT)
    readme = root / "scripts" / "README.md"
    readme_text = readme.read_text(encoding="utf-8") if readme.is_file() else ""
    missing = []
    scripts_dir = root / "scripts"
    if not scripts_dir.is_dir():
        return missing
    for p in sorted(scripts_dir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in {".py", ".bat", ".sh"}:
            continue
        row = re.compile(
            r"^\s*\|\s*`?scripts/" + re.escape(p.name) + r"`?\s*\|",
            re.M,
        )
        if not row.search(readme_text):
            missing.append(p.name)
    return missing


def check_docs_index(root=None):
    """docs/基础速查 与 docs/技术实现 下的活文档都必须登记在项目概述索引。

    豁免文档（SKIP_DOCS，如 经验教训.md 历史记录）不要求入索引；目录里
    没有受管文档时也不要求索引文件存在（供最小化/裁剪条件仓库使用）。
    """
    root = Path(root or ROOT)
    candidates = []
    for rel_dir in DOC_INDEX_DIRS:
        directory = root / rel_dir
        if not directory.is_dir():
            continue
        for p in sorted(directory.glob("*.md")):
            rel = p.relative_to(root).as_posix()
            if rel in SKIP_DOCS:
                continue
            candidates.append(p)
    if not candidates:
        return []
    index = root / DOC_INDEX_REL
    if not index.is_file():
        return [DOC_INDEX_REL]
    text = index.read_text(encoding="utf-8")
    missing = []
    for p in candidates:
        pattern = r"(?<![\w.-])" + re.escape(p.name) + r"(?![\w.-])"
        if not re.search(pattern, text):
            missing.append(p.relative_to(root).as_posix())
    return missing


def main():
    parser = argparse.ArgumentParser(description="校验文档路径/符号引用")
    parser.add_argument("--verbose", action="store_true", help="同时打印被跳过的引用")
    args = parser.parse_args()

    broken, skipped = scan()

    failed = False
    if broken:
        failed = True
        print(f"❌ docs: {len(broken)} 处失效引用：")
        for md, lineno, token, reason in broken:
            rel = md.relative_to(ROOT)
            print(f"  {rel}:{lineno}  `{token}`  → {reason}")
        if skipped:
            print(f"  （另有 {len(skipped)} 处被跳过，--verbose 查看）")

    missing_scripts = check_scripts_readme()
    if missing_scripts:
        failed = True
        print(f"❌ docs: {len(missing_scripts)} 个脚本未登记到 scripts/README.md 表格：")
        for name in missing_scripts:
            print(f"  scripts/{name}")

    missing_index = check_docs_index()
    if missing_index:
        failed = True
        print(f"❌ docs: {len(missing_index)} 个文档未登记到 docs/项目概述.md 文档索引：")
        for rel in missing_index:
            print(f"  {rel}")

    if failed:
        sys.exit(1)

    total = sum(1 for _ in iter_md_files())
    print(
        f"✅ docs: {total} 个活文档，路径/符号引用全部有效；"
        "scripts/ 脚本登记齐全；文档索引完整"
    )
    if args.verbose and skipped:
        print("  --verbose 跳过的引用：")
        for md, lineno, token, reason in skipped:
            rel = md.relative_to(ROOT)
            print(f"  {rel}:{lineno}  `{token}`  → {reason}")


if __name__ == "__main__":
    main()
