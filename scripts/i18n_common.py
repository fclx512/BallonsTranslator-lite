"""Shared helpers for i18n_check.py (audit) and ts_auto_fill.py (sync).

Single source of truth for:
  - Python file discovery (ui/ + modules/ + utils/ + ui_qml/)
  - self.tr()/translate() extraction with class-context attribution
  - QML qsTranslate() extraction (qml/**/*.qml)
  - the orphan whitelist (contexts whose .ts entries are maintained by
    hand because the code calls self.tr(variable) indirectly)

Both consumers import this module; the whitelist MUST NOT be duplicated
elsewhere — a drifted copy would make ts_auto_fill prune hand-maintained
entries that i18n_check considers expected orphans.
"""

import ast
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TS_FILE = PROJECT_ROOT / "translate" / "zh_CN.ts"
QML_PY_DIR = PROJECT_ROOT / "ui_qml"
QML_DIR = PROJECT_ROOT / "qml"

# Contexts whose .ts entries are never matched by a literal self.tr() call
# and are maintained by hand in zh_CN.ts.  Currently empty: module param
# descriptions (ParamWidget) are extracted via the AST rule below, and the
# former indirect-lookup tables (_ShortcutRow / ShortcutEditor / Canvas /
# PieMenu* …) have all been converted to explicit-context
# QCoreApplication.translate() literals.
KNOWN_ORPHAN_CONTEXTS = frozenset()

# Match self.tr("...") / self.tr('...') — single-line, for the hardcoded-
# Chinese cleaner in i18n_check.
TR_CALL_RE = re.compile(r'self\.tr\("((?:[^"\\]|\\.)*)"\)')
TR_CALL_SQ_RE = re.compile(r"self\.tr\('((?:[^'\\]|\\.)*)'\)")


def find_py_files():
    """Python files in ui/, modules/ and utils/ — the legacy tr() corpus."""
    files = []
    for scan_dir in ("ui", "modules", "utils"):
        dir_path = PROJECT_ROOT / scan_dir
        if dir_path.is_dir():
            files.extend(dir_path.rglob("*.py"))
    return sorted(files)


def find_qml_py_files():
    """Python files in ui_qml/ — QML controllers with explicit translate()."""
    if not QML_PY_DIR.is_dir():
        return []
    return sorted(QML_PY_DIR.rglob("*.py"))


def find_qml_files():
    """QML files in qml/ using qsTranslate()."""
    if not QML_DIR.is_dir():
        return []
    return sorted(QML_DIR.rglob("*.qml"))


def extract_tr_calls(content: str):
    """Yield (context_class, tr_string) from Python source.

    Handles single-line ``self.tr("...")`` and multi-line variants
    where the string body is on a different line (e.g.
    ``self.tr(\\n    "text"\\n)``) via DOTALL regex.

    *Implicit* Python string concatenation across continuation lines
    is *not* supported (e.g. ``self.tr("part1 " "part2")``) — keep
    the whole translatable string as a single literal.

    A **trailing comma** after the last argument is tolerated
    (``self.tr("text",)`` / ``translate("ctx", "text",)``): multi-line
    calls naturally end that way, and missing one is silent — the string
    never reaches the .ts and ships in English.
    """
    # Position-index of class definitions so each tr() call is attributed
    # to its enclosing class (regardless of line breaks).
    class_positions = []  # (byte_offset, class_name)
    for m in re.finditer(r"^\s*class\s+(\w+)\s*[(:]", content, re.MULTILINE):
        class_positions.append((m.start(), m.group(1)))

    def _context_for(pos):
        for cp, cn in reversed(class_positions):
            if cp < pos:
                return cn
        return "Unknown"

    tr_re = re.compile(r'self\.tr\(\s*("(?:[^"\\]|\\.)*")\s*,?\s*\)', re.DOTALL)
    tr_sq_re = re.compile(r"self\.tr\(\s*('(?:[^'\\]|\\.)*')\s*,?\s*\)", re.DOTALL)
    # Explicit-context module-level tables (e.g. shortcut names in
    # ui/configpanel.py): first literal is the ts <context>.
    #
    # 两个参数各自的引号风格独立匹配——**不能**拆成「全双引号」与「全单引号」两条
    # 正则：``translate("ctx", '文本')`` 这种混合写法两条都匹配不到，字符串会静默
    # 漏进 .ts（`ui/model_downloads.py` 的缺文件提示就这么在中文界面里显示了很久
    # 英文，2026-09-20 发现）。一个参数一个 ``_STR``，四种组合都收。
    _STR = r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')'
    qt_translate_re = re.compile(
        r"QCoreApplication\.translate\(\s*" + _STR + r"\s*,\s*" + _STR + r"\s*,?\s*\)",
        re.DOTALL,
    )
    qt_translate_sq_re = re.compile(
        r"QCoreApplication\.translate\(\s*('(?:[^'\\]|\\.)*')\s*,\s*"
        r"('(?:[^'\\]|\\.)*')\s*,?\s*\)",
        re.DOTALL,
    )

    def _unquote(s):
        s = s[1:-1]  # strip surrounding quotes
        s = s.replace('\\"', '"').replace("\\'", "'")
        s = s.replace("\\\\", "\\")
        s = s.replace("\\n", "\n").replace("\\t", "\t")
        return s

    for tr_regex in (tr_re, tr_sq_re):
        for m in tr_regex.finditer(content):
            s = _unquote(m.group(1))
            # Skip format strings containing placeholders
            if "{" in s:
                continue
            yield (_context_for(m.start()), s)

    for qt_regex in (qt_translate_re, qt_translate_sq_re):
        for m in qt_regex.finditer(content):
            ctx = _unquote(m.group(1))
            s = _unquote(m.group(2))
            if "{" in s:
                continue
            yield (ctx, s)


def extract_param_descriptions(content: str, fpath: Path):
    """Yield ("ParamWidget", description) from module param dict literals.

    Module params are plain data (``{"param": {"value": …, "description":
    "…"}}``) rendered via ``ParamWidget.tr(params["description"])`` — a
    value lookup the regex extractor cannot see.  This AST rule covers it:

    - files under ``modules/`` (except the agent packages ``translators/
      agent/`` and ``context_agent/``, whose "description" keys are LLM
      function-calling prompts that must stay English): every dict
      literal with a string ``description`` key;
    - everywhere else: only dicts that *also* carry a ``value`` key, so
      LLM tool schemas (``utils/ai_tools.py``, whose descriptions are
      already Chinese prompt text) stay out.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return
    rel = fpath.relative_to(PROJECT_ROOT).parts
    llm_prompt_packages = {"agent", "context_agent"}
    module_scope = (
        len(rel) >= 1 and rel[0] == "modules" and llm_prompt_packages.isdisjoint(rel)
    )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = [
            k.value if isinstance(k, ast.Constant) and isinstance(k.value, str)
            else None
            for k in node.keys
        ]
        if "description" not in keys:
            continue
        if not module_scope and "value" not in keys:
            continue
        val = node.values[keys.index("description")]
        if not (isinstance(val, ast.Constant) and isinstance(val.value, str)):
            continue
        desc = val.value
        if "{" in desc:
            continue
        yield ("ParamWidget", desc)


def extract_qml_py_translate_calls(content: str):
    """Yield (context, source) from explicit translate() calls in ui_qml/.

    Covers both ``QCoreApplication.translate("ctx", "src")`` and the local
    wrapper ``translate("ctx", "src")`` imported from settings_common (used
    by the QML settings controllers).  Dynamic lookups whose context/source
    are variables stay out of coverage, matching the legacy extractor.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or len(node.args) < 2:
            continue
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
            receiver = None
        elif isinstance(func, ast.Attribute):
            name = func.attr
            try:
                receiver = ast.unparse(func.value)
            except Exception:
                receiver = None
        else:
            continue
        if name != "translate":
            continue
        if receiver is not None and receiver.split(".")[-1] != "QCoreApplication":
            continue
        context_arg, source_arg = node.args[0], node.args[1]
        if not (
            isinstance(context_arg, ast.Constant)
            and isinstance(source_arg, ast.Constant)
            and isinstance(context_arg.value, str)
            and isinstance(source_arg.value, str)
        ):
            continue
        yield (context_arg.value, source_arg.value)


def _strip_qml_comments(content: str) -> str:
    """Remove // and /* */ comments while keeping string literals intact."""
    result: list[str] = []
    index = 0
    length = len(content)
    quote: str | None = None
    escape = False
    while index < length:
        char = content[index]
        if quote is not None:
            result.append(char)
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            result.append(char)
            index += 1
            continue
        if content.startswith("//", index):
            newline = content.find("\n", index)
            if newline < 0:
                break
            result.append("\n")
            index = newline + 1
            continue
        if content.startswith("/*", index):
            end = content.find("*/", index + 2)
            if end < 0:
                break
            result.append("\n" * content.count("\n", index, end + 2))
            index = end + 2
            continue
        result.append(char)
        index += 1
    return "".join(result)


_QML_STRING_LITERAL = r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''
_QML_QS_TRANSLATE_RE = re.compile(
    r"(?<![\w$])qsTranslate\s*\(\s*"
    + _QML_STRING_LITERAL
    + r"\s*,\s*"
    + _QML_STRING_LITERAL
    + r"\s*(?:,|\))",
    re.DOTALL,
)


def _decode_qml_literal(token: str) -> str:
    try:
        value = ast.literal_eval(token)
        if isinstance(value, str):
            return value
    except Exception:
        pass
    body = token[1:-1]
    body = body.replace("\\n", "\n").replace("\\t", "\t").replace("\\r", "\r")
    body = body.replace('\\"', '"').replace("\\'", "'").replace("\\\\", "\\")
    return body


def extract_qml_translate_calls(content: str):
    """Yield (context, source) from literal qsTranslate() calls in QML."""
    cleaned = _strip_qml_comments(content)
    for match in _QML_QS_TRANSLATE_RE.finditer(cleaned):
        context = _decode_qml_literal(match.group(1))
        source = _decode_qml_literal(match.group(2))
        if context and source:
            yield (context, source)


def gather_tr_calls():
    """Return set of (context, source) from legacy + QML sources."""
    result = set()
    for fpath in find_py_files():
        try:
            content = fpath.read_text(encoding="utf-8")
        except Exception:
            continue
        result.update(extract_tr_calls(content))
        result.update(extract_param_descriptions(content, fpath))
    for fpath in find_qml_py_files():
        try:
            content = fpath.read_text(encoding="utf-8")
        except Exception:
            continue
        result.update(extract_qml_py_translate_calls(content))
    for fpath in find_qml_files():
        try:
            content = fpath.read_text(encoding="utf-8")
        except Exception:
            continue
        result.update(extract_qml_translate_calls(content))
    return result


def is_obsolete_ts_msg(msg):
    """<message> or its <translation> carries type="obsolete"."""
    trans = msg.find("translation")
    return msg.get("type") == "obsolete" or (
        trans is not None and trans.get("type") == "obsolete"
    )


def reconfigure_stdout():
    """Windows GBK console can't encode certain Unicode chars (e.g. U+9FFF)."""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
