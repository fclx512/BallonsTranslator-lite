"""Tate-chu-yoko (縦中横) rewriting for QML rich-text markup.

The QML process cannot use the legacy Qt-TextDocument based implementation in
``ui.text_engine.annotations`` (PyQt6/QtWidgets boundary), so this module
rewrites the persisted semantic HTML directly:

* existing ``text-combine-upright`` spans are stripped (and unwrapped when they
  carry no other attributes);
* qualified runs of allowed characters (2..``max_length`` characters, never
  crossing element boundaries / ruby text) are wrapped in
  ``<span style="text-combine-upright: all" data-btrans-text-combine-id="...">``;
* every other tag, attribute, style, entity and text is preserved.
"""

from __future__ import annotations

import html
import re
import uuid
from html.parser import HTMLParser

_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
_SKIP_WRAP_TAGS = frozenset({"ruby", "rt", "rp", "script", "style"})
_TCY_STYLE_RE = re.compile(r"^\s*text-combine-upright\s*:", re.IGNORECASE)
_TCY_ID_ATTR = "data-btrans-text-combine-id"


class _Element:
    __slots__ = ("tag", "attrs", "children", "self_closing")

    def __init__(self, tag: str, attrs: list[tuple[str, str]], self_closing: bool = False):
        self.tag = tag
        self.attrs = attrs
        self.children: list[object] = []
        self.self_closing = self_closing


class _TreeParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Element("", [])
        self._stack: list[_Element] = [self.root]

    def handle_starttag(self, tag: str, attrs) -> None:
        node = _Element(tag, [(str(k), "" if v is None else str(v)) for k, v in attrs])
        self._stack[-1].children.append(node)
        if tag.lower() not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs) -> None:
        node = _Element(
            tag,
            [(str(k), "" if v is None else str(v)) for k, v in attrs],
            self_closing=True,
        )
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag.lower() == lowered:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if not data:
            return
        children = self._stack[-1].children
        if children and isinstance(children[-1], str):
            children[-1] += data
        else:
            children.append(data)


class _Context:
    def __init__(self, allowed: frozenset[str], max_length: int) -> None:
        self.allowed = allowed
        self.max_length = max(1, int(max_length))
        self.changed = False

    def wrap_text(self, text: str) -> str:
        allowed = self.allowed
        if not allowed or not text:
            return html.escape(text, quote=False)
        parts: list[str] = []
        index = 0
        while index < len(text):
            char = text[index]
            if char not in allowed or char == "\n":
                parts.append(html.escape(char, quote=False))
                index += 1
                continue
            end = index
            while end < len(text) and text[end] in allowed and text[end] != "\n":
                end += 1
            run = text[index:end]
            if 2 <= len(run) <= self.max_length:
                parts.append(
                    '<span style="text-combine-upright: all" '
                    f'{_TCY_ID_ATTR}="{uuid.uuid4().hex}">'
                    + html.escape(run, quote=False)
                    + "</span>"
                )
                self.changed = True
            else:
                parts.append(html.escape(run, quote=False))
            index = end
        return "".join(parts)


def _clean_attrs(attrs: list[tuple[str, str]], ctx: _Context) -> list[tuple[str, str]]:
    cleaned: list[tuple[str, str]] = []
    for key, value in attrs:
        lowered = key.lower()
        if lowered == _TCY_ID_ATTR:
            ctx.changed = True
            continue
        if lowered == "style":
            entries = [entry for entry in value.split(";") if entry.strip()]
            kept = [entry for entry in entries if not _TCY_STYLE_RE.match(entry)]
            if len(kept) != len(entries):
                ctx.changed = True
                value = "; ".join(entry.strip() for entry in kept)
                if not value:
                    continue
        cleaned.append((key, value))
    return cleaned


def _format_attrs(attrs: list[tuple[str, str]]) -> str:
    if not attrs:
        return ""
    return "".join(
        f' {key}="{html.escape(value, quote=True)}"' for key, value in attrs
    )


def _serialize(node, ctx: _Context, *, skip_wrap: bool = False) -> str:
    if isinstance(node, str):
        if skip_wrap:
            return html.escape(node, quote=False)
        return ctx.wrap_text(node)
    tag = node.tag
    lowered = tag.lower()
    attrs = node.attrs
    unwrapped = False
    if lowered == "span":
        attrs = _clean_attrs(attrs, ctx)
        if not attrs:
            unwrapped = True
    if unwrapped:
        return "".join(
            _serialize(child, ctx, skip_wrap=skip_wrap) for child in node.children
        )
    attr_text = _format_attrs(attrs)
    if lowered in _VOID_TAGS:
        return f"<{tag}{attr_text}>"
    if node.self_closing:
        return f"<{tag}{attr_text}/>"
    inner_skip = skip_wrap or lowered in _SKIP_WRAP_TAGS
    inner = "".join(
        _serialize(child, ctx, skip_wrap=inner_skip) for child in node.children
    )
    return f"<{tag}{attr_text}>{inner}</{tag}>"


def auto_tcy_rich_text(
    markup: str,
    allowed: frozenset[str],
    max_length: int,
) -> str:
    """Rewrite one rich-text HTML fragment; unchanged markup is returned verbatim."""
    original = str(markup or "")
    if not original:
        return original
    parser = _TreeParser()
    try:
        parser.feed(original)
        parser.close()
    except Exception:
        return original
    ctx = _Context(allowed, max_length)
    output = "".join(_serialize(child, ctx) for child in parser.root.children)
    return output if ctx.changed else original


def auto_tcy_plain_text(
    text: str,
    allowed: frozenset[str],
    max_length: int,
) -> tuple[str, bool]:
    """Wrap allowed runs in plain translation lines; returns (html_or_empty, changed)."""
    if not allowed or not text:
        return "", False
    ctx = _Context(allowed, max_length)
    lines = str(text).split("\n")
    output = "<br>".join(ctx.wrap_text(line) for line in lines)
    return (output, True) if ctx.changed else ("", False)


__all__ = ["auto_tcy_plain_text", "auto_tcy_rich_text"]
