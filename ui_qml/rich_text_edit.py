"""Plain-text edits that preserve legacy rich-text HTML structure.

The QML canvas edits plain text through a hidden QML ``TextEdit`` while the
block is painted from ``BlockRecord.rich_text``. Text changes confined to a
single text node are spliced back into the HTML so spans, ruby, emphasis and
tate-chu-yoko survive; edits that cross tags, entities or paragraph
boundaries return ``None`` so callers can fall back to clearing rich text.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

_HTML_TAG_RE = re.compile(r"<[^>]*>")
_ENTITY_RE = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]+);")
_TAG_NAME_RE = re.compile(r"</?\s*([A-Za-z][A-Za-z0-9]*)")

_VOID_TAGS = frozenset(
    {
        "br", "img", "hr", "input", "meta", "link", "area",
        "base", "col", "embed", "param", "source", "track", "wbr",
    }
)
_SKIP_TAGS = frozenset({"head", "style", "title", "script"})
_BLOCK_TAGS = frozenset(
    {
        "p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6",
        "blockquote", "pre",
    }
)


@dataclass
class _PlainToken:
    char: str
    raw_start: int | None
    raw_end: int | None
    protected: bool


def plain_text_from_html(rich_text: str) -> str:
    from .block_text_renderer import (
        _paragraphs_plain_text,
        _parse_rich_text,
        _RunStyle,
    )

    if not rich_text:
        return ""
    parsed = _parse_rich_text(str(rich_text), _RunStyle())
    if parsed is not None:
        return _paragraphs_plain_text(parsed)
    return html.unescape(_HTML_TAG_RE.sub("", str(rich_text)))


def _decode_segment(
    segment: str, base_offset: int
) -> list[_PlainToken]:
    tokens: list[_PlainToken] = []
    pos = 0
    for match in _ENTITY_RE.finditer(segment):
        if match.start() > pos:
            plain = segment[pos:match.start()]
            for index, char in enumerate(plain):
                raw = base_offset + pos + index
                tokens.append(_PlainToken(char, raw, raw + 1, False))
        entity = match.group(0)
        decoded = html.unescape(entity)
        raw_start = base_offset + match.start()
        raw_end = base_offset + match.end()
        for char in decoded:
            tokens.append(_PlainToken(char, raw_start, raw_end, False))
        pos = match.end()
    if pos < len(segment):
        plain = segment[pos:]
        for index, char in enumerate(plain):
            raw = base_offset + pos + index
            tokens.append(_PlainToken(char, raw, raw + 1, False))
    return tokens


def _walk_plain_tokens(rich_text: str) -> list[_PlainToken]:
    tokens: list[_PlainToken] = []
    skip_stack: list[str] = []
    annotation_depth = 0
    block_pending = False
    has_text = False
    pos = 0
    for match in _HTML_TAG_RE.finditer(rich_text):
        if match.start() > pos:
            segment = rich_text[pos:match.start()]
            if not skip_stack and annotation_depth == 0 and segment:
                if block_pending and has_text and tokens:
                    tokens.append(_PlainToken("\n", None, None, True))
                    block_pending = False
                tokens.extend(_decode_segment(segment, pos))
                if segment:
                    has_text = True
        tag_text = match.group(0)
        start, end = match.span()
        pos = end
        if tag_text.startswith("<!--"):
            continue
        name_match = _TAG_NAME_RE.match(tag_text)
        if name_match is None:
            continue
        tag = name_match.group(1).lower()
        closing = tag_text.startswith("</")
        self_closing = tag_text.endswith("/>")
        if skip_stack:
            if tag in _SKIP_TAGS:
                if closing:
                    skip_stack.pop()
                elif not self_closing:
                    skip_stack.append(tag)
            continue
        if tag in _SKIP_TAGS and not closing and not self_closing:
            skip_stack.append(tag)
            continue
        if tag in ("rt", "rp"):
            if closing:
                annotation_depth = max(0, annotation_depth - 1)
            elif not self_closing:
                annotation_depth += 1
            continue
        if annotation_depth > 0:
            continue
        if tag == "br":
            if has_text:
                block_pending = False
            if block_pending and has_text and tokens:
                tokens.append(_PlainToken("\n", None, None, True))
            tokens.append(_PlainToken("\n", start, end, True))
            block_pending = False
            has_text = True
            continue
        if tag in _BLOCK_TAGS:
            if has_text and tokens and not block_pending:
                block_pending = True
            continue
    if pos < len(rich_text):
        segment = rich_text[pos:]
        if not skip_stack and annotation_depth == 0 and segment:
            if block_pending and has_text and tokens:
                tokens.append(_PlainToken("\n", None, None, True))
            tokens.extend(_decode_segment(segment, pos))
    return tokens


def _raw_boundary(tokens: list[_PlainToken], position: int) -> int | None:
    if not tokens:
        return None
    if position <= 0:
        return tokens[0].raw_start
    if position >= len(tokens):
        return tokens[-1].raw_end
    previous = tokens[position - 1]
    following = tokens[position]
    if previous.protected:
        return following.raw_start
    return previous.raw_end


def update_rich_text_for_edit(
    rich_text: str, new_plain: str, old_plain: str | None = None
) -> str | None:
    """Splice a plain-text edit into ``rich_text``.

    Returns the updated HTML, the original HTML when text is unchanged, or
    ``None`` when the edit changes structure (newlines, tags, entities
    spanning the edit) and rich text must be cleared.
    """
    if not rich_text:
        return None
    old = plain_text_from_html(rich_text) if old_plain is None else str(old_plain)
    new = str(new_plain)
    if old == new:
        return rich_text
    prefix = 0
    limit = min(len(old), len(new))
    while prefix < limit and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < len(old) - prefix
        and suffix < len(new) - prefix
        and old[len(old) - 1 - suffix] == new[len(new) - 1 - suffix]
    ):
        suffix += 1
    old_end = len(old) - suffix
    new_end = len(new) - suffix
    old_segment = old[prefix:old_end]
    new_segment = new[prefix:new_end]
    if "\n" in new_segment or "\n" in old_segment:
        return None
    tokens = _walk_plain_tokens(rich_text)
    if "".join(token.char for token in tokens) != old:
        return None
    if old_segment:
        if old_end > len(tokens) or old_end <= prefix:
            return None
        span = tokens[prefix:old_end]
        if any(token.protected for token in span):
            return None
        raw_start = span[0].raw_start
        raw_end = span[-1].raw_end
        if raw_start is None or raw_end is None:
            return None
        raw_slice = rich_text[raw_start:raw_end]
        if "<" in raw_slice or ">" in raw_slice:
            return None
        replacement = html.escape(new_segment, quote=False)
        updated = (
            rich_text[:raw_start] + replacement + rich_text[raw_end:]
        )
    else:
        boundary = _raw_boundary(tokens, prefix)
        if boundary is None:
            return None
        replacement = html.escape(new_segment, quote=False)
        updated = (
            rich_text[:boundary] + replacement + rich_text[boundary:]
        )
    if plain_text_from_html(updated) != new:
        return None
    return updated


def rich_text_for_plain_edit(
    rich_text: str, new_plain: str, old_plain: str | None = None
) -> str:
    updated = update_rich_text_for_edit(rich_text, new_plain, old_plain)
    return "" if updated is None else updated
