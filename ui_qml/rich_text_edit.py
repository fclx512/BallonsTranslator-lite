"""Propagate plain-text edits into semantic ``rich_text`` HTML.

Upstream edits a live ``QTextDocument``: typing/deleting only touches the
affected character range and keeps every untouched span, ruby reading,
emphasis mark, TCY group and per-span effect declaration.  The QML process
cannot use the legacy Qt-TextDocument helpers (they go through ``qtpy`` /
PyQt6), so this module performs the same minimal edit directly on the stored
HTML tree.  Every mutation is validated by comparing the extracted plain text
with the requested result; on any structural doubt the caller falls back to
clearing ``rich_text`` (the previous behaviour) instead of writing a stale
markup.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_SKIP_TEXT_TAGS = frozenset({"head", "style", "title", "script", "rt", "rp"})
_BLOCK_BREAK_TAGS = frozenset(
    {
        "p",
        "div",
        "li",
        "ul",
        "ol",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
    }
)
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


@dataclass
class _Text:
    raw: str
    parent: "_Element | _Root | None" = field(default=None, repr=False)
    dirty: bool = False

    def decoded(self) -> str:
        return html.unescape(self.raw)

    def serialized(self) -> str:
        if not self.dirty:
            return self.raw
        return html.escape(self.decoded(), quote=False)


@dataclass
class _Raw:
    raw: str
    parent: "_Element | _Root | None" = field(default=None, repr=False)

    def serialized(self) -> str:
        return self.raw


@dataclass
class _Element:
    tag: str
    raw_open: str
    raw_close: str = ""
    children: list = field(default_factory=list)
    self_closing: bool = False
    parent: "_Element | _Root | None" = field(default=None, repr=False)

    def serialized(self) -> str:
        body = "".join(child.serialized() for child in self.children)
        return self.raw_open + body + self.raw_close


@dataclass
class _Root:
    children: list = field(default_factory=list)
    parent: None = field(default=None, repr=False)

    def serialized(self) -> str:
        return "".join(child.serialized() for child in self.children)


@dataclass
class _TextPiece:
    node: _Text
    start: int = 0
    end: int = 0


@dataclass
class _BreakPiece:
    kind: str  # "br" or "block"
    node: _Element | None
    start: int = 0
    end: int = 0


def _tokenize(source: str) -> list[tuple[str, str, str, bool]]:
    """Split HTML into ``(kind, raw, name, self_closing)`` tokens."""
    tokens: list[tuple[str, str, str, bool]] = []
    index = 0
    length = len(source)
    while index < length:
        lt = source.find("<", index)
        if lt < 0:
            tokens.append(("text", source[index:], "", False))
            break
        if lt > index:
            tokens.append(("text", source[index:lt], "", False))
        if source.startswith("<!--", lt):
            end = source.find("-->", lt + 4)
            end_pos = length if end < 0 else end + 3
            tokens.append(("raw", source[lt:end_pos], "", False))
            index = end_pos
            continue
        if lt + 1 < length and source[lt + 1] in ("!", "?"):
            end = source.find(">", lt + 2)
            end_pos = length if end < 0 else end + 1
            tokens.append(("raw", source[lt:end_pos], "", False))
            index = end_pos
            continue
        cursor = lt + 1
        quote = ""
        while cursor < length:
            char = source[cursor]
            if quote:
                if char == quote:
                    quote = ""
            elif char in ("'", '"'):
                quote = char
            elif char == ">":
                break
            cursor += 1
        if cursor >= length:
            tokens.append(("text", source[lt:], "", False))
            break
        raw = source[lt : cursor + 1]
        inner = raw[1:-1].strip()
        if inner.startswith("/"):
            tokens.append(("close", raw, inner[1:].strip().lower(), False))
        else:
            match = re.match(r"^[^\s/>]+", inner)
            name = match.group(0).lower() if match else ""
            self_closing = (
                name in _VOID_TAGS
                or inner.endswith("/")
                or not name
            )
            tokens.append(("open", raw, name, self_closing))
        index = cursor + 1
    return tokens


def _parse_html(source: str) -> _Root:
    root = _Root()
    stack: list[_Element | _Root] = [root]
    for kind, raw, name, self_closing in _tokenize(source):
        if kind == "text":
            parent = stack[-1]
            parent_tag = parent.tag if isinstance(parent, _Element) else ""
            # Qt's exported HTML pretty-prints block tags with newlines
            # (``<body>\n<p>…</p>\n<p>…</p>``); those inter-tag line breaks are
            # not text content.  Keep them only inside a text block where
            # white-space: pre-wrap makes them significant.
            if (
                "\n" in raw
                and not raw.strip()
                and parent_tag not in _BLOCK_BREAK_TAGS
            ):
                continue
            node = _Text(raw, parent=parent)
            stack[-1].children.append(node)
        elif kind == "raw":
            node = _Raw(raw, parent=stack[-1])
            stack[-1].children.append(node)
        elif kind == "open":
            element = _Element(
                name, raw, self_closing=self_closing, parent=stack[-1]
            )
            stack[-1].children.append(element)
            if not self_closing:
                stack.append(element)
        elif kind == "close":
            for depth in range(len(stack) - 1, 0, -1):
                candidate = stack[depth]
                if isinstance(candidate, _Element) and candidate.tag == name:
                    candidate.raw_close = raw
                    del stack[depth:]
                    break
    return root


def _plain_chunks(
    node: object,
    chunks: list[str],
    pieces: list[object],
    state: list[object],
) -> None:
    """Collect visible plain text and the pieces owning each range.

    Mirrors ``qml/shell/panels/TextPanelOps.qml`` visible-text extraction:
    skipped tags (head/style/rt/rp...) are ignored, ``<br>`` is a newline and
    block elements separate paragraphs with a single newline.
    """
    if isinstance(node, _Root):
        for child in node.children:
            _plain_chunks(child, chunks, pieces, state)
        return
    if isinstance(node, _Text):
        text = node.decoded()
        if not text:
            return
        piece = _TextPiece(node, int(state[0]), int(state[0]) + len(text))
        chunks.append(text)
        pieces.append(piece)
        state[0] = piece.end
        state[1] = text[-1]
        return
    if isinstance(node, _Raw):
        return
    if not isinstance(node, _Element):
        return
    tag = node.tag
    if tag in _SKIP_TEXT_TAGS:
        return
    if tag == "br":
        start = int(state[0])
        chunks.append("\n")
        pieces.append(_BreakPiece("br", node, start, start + 1))
        state[0] = start + 1
        state[1] = "\n"
        return
    is_block = tag in _BLOCK_BREAK_TAGS
    if is_block and state[0] and state[1] != "\n":
        start = int(state[0])
        chunks.append("\n")
        pieces.append(_BreakPiece("block", node, start, start + 1))
        state[0] = start + 1
        state[1] = "\n"
    for child in node.children:
        _plain_chunks(child, chunks, pieces, state)
    if is_block and state[0] and state[1] != "\n":
        start = int(state[0])
        chunks.append("\n")
        pieces.append(_BreakPiece("block", node, start, start + 1))
        state[0] = start + 1
        state[1] = "\n"


def _extract(root: _Root) -> tuple[str, list[object]]:
    chunks: list[str] = []
    pieces: list[object] = []
    # [current offset, last emitted character]
    state: list[object] = [0, ""]
    _plain_chunks(root, chunks, pieces, state)
    text = "".join(chunks)
    text = re.sub(r"\n+$", "", text)
    return text, pieces


def plain_text_from_html(markup: str) -> str:
    """Return the visible plain text of one stored rich-text markup."""
    return _extract(_parse_html(str(markup or "")))[0]


def _replace_node(
    parent: _Element | _Root, node: object, replacements: list[object]
) -> None:
    try:
        index = parent.children.index(node)
    except ValueError:
        return
    parent.children[index : index + 1] = replacements
    for item in replacements:
        item.parent = parent


def _text_with_breaks(
    parent: _Element | _Root, text: str
) -> list[object]:
    """Build sibling nodes for ``text`` turning newlines into ``<br>``."""
    lines = text.split("\n")
    nodes: list[object] = []
    for index, line in enumerate(lines):
        if line:
            node = _Text(html.escape(line, quote=False), parent=parent)
            node.dirty = True
            nodes.append(node)
        if index < len(lines) - 1:
            nodes.append(
                _Element(
                    "br",
                    "<br />",
                    self_closing=True,
                    parent=parent,
                )
            )
    return nodes


def _apply_edit(
    root: _Root,
    pieces: list[object],
    start: int,
    end: int,
    inserted: str,
) -> bool:
    """Apply one contiguous replacement; return False if unsafe."""
    removal = end > start
    if not inserted and not removal:
        return True

    anchor: _TextPiece | None = None
    if removal:
        for piece in pieces:
            if not isinstance(piece, _TextPiece):
                continue
            if piece.end > start and piece.start < end:
                anchor = piece
                break
    else:
        for piece in pieces:
            if isinstance(piece, _TextPiece) and piece.start < start <= piece.end:
                anchor = piece
        if anchor is None:
            for piece in pieces:
                if isinstance(piece, _TextPiece) and piece.start <= start <= piece.end:
                    anchor = piece
                    break
        if anchor is None:
            for piece in pieces:
                if isinstance(piece, _TextPiece) and piece.start >= start:
                    anchor = piece
                    break
        if anchor is None:
            for piece in reversed(pieces):
                if isinstance(piece, _TextPiece):
                    anchor = piece
                    break
    if anchor is None and inserted:
        return False

    # Reject edits that delete a virtual block boundary; merging paragraphs
    # with arbitrary nested styles is not safe without a full document model.
    if removal:
        for piece in pieces:
            if (
                isinstance(piece, _BreakPiece)
                and piece.kind == "block"
                and piece.start >= start
                and piece.end <= end
            ):
                return False
        for piece in pieces:
            if isinstance(piece, _BreakPiece) and removal:
                if piece.start >= start and piece.end <= end:
                    if piece.kind == "br" and piece.node is not None:
                        parent = piece.node.parent
                        if parent is not None and piece.node in parent.children:
                            parent.children.remove(piece.node)

    anchor_node = anchor.node if anchor is not None else None
    anchor_parent = anchor_node.parent if anchor_node is not None else None
    if anchor is not None and anchor_parent is None:
        return False

    # Mutate text nodes first.  Only the anchor receives inserted text; all
    # other overlapping text nodes lose their covered slice.
    if anchor is not None:
        for piece in pieces:
            if not isinstance(piece, _TextPiece):
                continue
            text = piece.node.decoded()
            changed = False
            if piece is anchor:
                if removal:
                    local_start = max(start, piece.start) - piece.start
                    local_end = min(end, piece.end) - piece.start
                    local_start = max(0, min(len(text), local_start))
                    local_end = max(local_start, min(len(text), local_end))
                    text = text[:local_start] + inserted + text[local_end:]
                    changed = True
                elif start >= piece.start and start <= piece.end:
                    local = start - piece.start
                    text = text[:local] + inserted + text[local:]
                    changed = True
            elif removal and piece.end > start and piece.start < end:
                local_start = max(start, piece.start) - piece.start
                local_end = min(end, piece.end) - piece.start
                local_start = max(0, min(len(text), local_start))
                local_end = max(local_start, min(len(text), local_end))
                text = text[:local_start] + text[local_end:]
                changed = True
            if not changed:
                continue
            if "\n" in text:
                node_parent = piece.node.parent
                if node_parent is None:
                    return False
                replacements = _text_with_breaks(node_parent, text)
                _replace_node(node_parent, piece.node, replacements)
            else:
                piece.node.raw = html.escape(text, quote=False)
                piece.node.dirty = True
    return True


def update_rich_text_for_edit(
    markup: str, new_plain: str, old_plain: str | None = None
) -> str | None:
    """Update ``markup`` for a plain-text change.

    Compatible with the agent/inline-edit contract: ``old_plain`` defaults to
    the markup's extracted plain text when omitted.
    """
    before = plain_text_from_html(str(markup or "")) if old_plain is None else str(old_plain or "")
    return _update_rich_text_for_edit(str(markup or ""), before, str(new_plain or ""))


def _update_rich_text_for_edit(
    markup: str, before_plain: str, after_plain: str
) -> str | None:
    """Update ``markup`` for a plain-text change.

    Returns the new markup, the original markup when the text did not change,
    or ``None`` when the edit cannot be mapped safely onto the stored HTML.
    """
    source = str(markup or "")
    if not source:
        return None
    before = str(before_plain or "")
    after = str(after_plain or "")
    if "\r" in before or "\r" in after:
        return None
    if before == after:
        return source
    if not after:
        return None
    root = _parse_html(source)
    extracted, pieces = _extract(root)
    if extracted != before:
        return None

    # Common prefix / suffix in code-point space; both strings already match.
    limit = min(len(before), len(after))
    prefix = 0
    while prefix < limit and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    max_suffix = min(len(before) - prefix, len(after) - prefix)
    while (
        suffix < max_suffix
        and before[len(before) - 1 - suffix] == after[len(after) - 1 - suffix]
    ):
        suffix += 1
    start = prefix
    end = len(before) - suffix
    inserted = after[prefix : len(after) - suffix]

    if not _apply_edit(root, pieces, start, end, inserted):
        return None
    result = root.serialized()
    if plain_text_from_html(result) != after:
        return None
    return result


def _find_element(node: object, tag: str) -> _Element | None:
    if isinstance(node, _Element):
        if node.tag == tag:
            return node
        for child in node.children:
            found = _find_element(child, tag)
            if found is not None:
                return found
    elif isinstance(node, _Root):
        for child in node.children:
            found = _find_element(child, tag)
            if found is not None:
                return found
    return None


def inline_rich_display_html(markup: str, color: str | None = None) -> str:
    """Prepare stored rich markup for QML's RichText inline editor.

    Strips document wrappers so block-level font properties apply, injects
    the block text color (QML TextEdit does not propagate its ``color`` into
    rich documents), and refuses annotation markup (ruby readings) that the
    stock QTextDocument parser would expose as literal visible text.
    """
    source = str(markup or "")
    if not source:
        return ""
    lowered = source.lower()
    if (
        "<ruby" in lowered
        or "<rt" in lowered
        or "data-btrans-runtime-ruby" in lowered
    ):
        return ""
    root = _parse_html(source)
    body = _find_element(root, "body")
    if body is not None:
        children = body.children
    else:
        html_element = _find_element(root, "html")
        children = (
            html_element.children if html_element is not None else root.children
        )
    inner_parts: list[str] = []
    for child in children:
        if isinstance(child, _Element) and child.tag in ("head", "style"):
            continue
        if isinstance(child, _Raw):
            raw_upper = child.raw.upper()
            if "DOCTYPE" in raw_upper or child.raw.startswith("<?"):
                continue
        inner_parts.append(child.serialized())
    inner = "".join(inner_parts)
    if not inner.strip():
        return ""
    color_text = str(color or "").strip()
    if color_text:
        safe_color = html.escape(color_text, quote=True)
        return f'<div style="color:{safe_color}">{inner}</div>'
    return inner


__all__ = [
    "inline_rich_display_html",
    "plain_text_from_html",
    "update_rich_text_for_edit",
]


def rich_text_for_plain_edit(
    rich_text: str, new_plain: str, old_plain: str | None = None
) -> str:
    updated = update_rich_text_for_edit(rich_text, new_plain, old_plain)
    return "" if updated is None else updated
