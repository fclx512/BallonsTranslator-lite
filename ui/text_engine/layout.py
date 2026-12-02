import math
from functools import cached_property, lru_cache
from typing import TYPE_CHECKING, Iterator, List, Optional, Sequence, Tuple

from qtpy.QtCore import QPointF, QRectF, QSizeF, Signal
from qtpy.QtGui import (
    QAbstractTextDocumentLayout,
    QFont,
    QFontMetricsF,
    QPixmap,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFrame,
)

from utils.fontformat import FontFormat, LineSpacingType, TextAlignment, pt2px

from .annotations import (
    AnnotationProperty,
    emphasis_values,
    letter_spacing_value,
    line_spacing_values,
)
from .font_family import qfont_with_family

if TYPE_CHECKING:
    # Bubble shapes pull in OpenCV/Shapely; keep the layout module's own import
    # light and resolve the type only for static checking.
    from utils.bubble_shape import BubbleShape


def selection_segments_excluding(
    start: int,
    end: int,
    exclusions: Sequence[Tuple[int, int]],
) -> List[Tuple[int, int]]:
    """Subtract logical ranges from one selection range.

    >>> selection_segments_excluding(0, 6, ((1, 3), (4, 5)))
    [(0, 1), (3, 4), (5, 6)]
    """
    segments = [(start, end)] if end > start else []
    for exclusion_start, exclusion_end in exclusions:
        remaining = []
        for segment_start, segment_end in segments:
            if (
                exclusion_end <= segment_start
                or exclusion_start >= segment_end
            ):
                remaining.append((segment_start, segment_end))
                continue
            if segment_start < exclusion_start:
                remaining.append((segment_start, exclusion_start))
            if exclusion_end < segment_end:
                remaining.append((exclusion_end, segment_end))
        segments = remaining
    return segments


def paint_context_without_selection_ranges(
    document: QTextDocument,
    block: QTextBlock,
    context: QAbstractTextDocumentLayout.PaintContext,
    exclusions: Sequence[Tuple[int, int]],
) -> QAbstractTextDocumentLayout.PaintContext:
    """Copy a paint context while removing layout-owned selection cells.

    >>> callable(paint_context_without_selection_ranges)
    True
    """
    if not exclusions:
        return context
    delegated = QAbstractTextDocumentLayout.PaintContext()
    delegated.clip = QRectF(context.clip)
    delegated.cursorPosition = context.cursorPosition
    delegated.palette = context.palette
    delegated.selections = []
    block_length = max(0, block.length() - 1)
    for selection in context.selections:
        if not selection.cursor.hasSelection():
            delegated.selections.append(selection)
            continue
        local_start = max(
            0, selection.cursor.selectionStart() - block.position()
        )
        local_end = min(
            block_length,
            selection.cursor.selectionEnd() - block.position(),
        )
        for start, end in selection_segments_excluding(
            local_start, local_end, exclusions
        ):
            copied = QAbstractTextDocumentLayout.Selection()
            copied.cursor = QTextCursor(document)
            copied.cursor.setPosition(block.position() + start)
            copied.cursor.setPosition(
                block.position() + end,
                QTextCursor.MoveMode.KeepAnchor,
            )
            copied.format = selection.format
            delegated.selections.append(copied)
    return delegated

def _font_metrics(ffamily: str, size: float, weight: int, italic: bool) -> QFontMetricsF:
    # QFont's string constructor splits comma-bearing family names into a
    # fallback list. The shared boundary preserves one database family name.
    font = qfont_with_family(QFont(), ffamily)
    font.setPointSizeF(size)
    font.setWeight(weight)
    font.setItalic(italic)
    return QFontMetricsF(font)

def _rect_is_sane(rect: QRectF, size: float) -> bool:
    """Reject non-finite or absurdly large glyph boxes (font size × 50 cap)."""
    limit = max(size, 1.0) * 50
    coords = (rect.left(), rect.top(), rect.width(), rect.height())
    return all(math.isfinite(c) and abs(c) <= limit for c in coords)


@lru_cache(maxsize=2048)
def get_punc_rect(char: str, ffamily: str, size: float, weight: int, italic: bool) -> List[QRectF]:
    fm = _font_metrics(ffamily, size, weight, italic)
    tbr = fm.tightBoundingRect(char)
    # DirectWrite cannot outline some glyphs (e.g. zero-advance glyphs in
    # certain fonts) and returns a sentinel rect near 1e5; such a value used
    # as a layout advance blows the canvas up. Fall back to boundingRect.
    if not _rect_is_sane(tbr, size):
        tbr = fm.boundingRect(char)
    br = [tbr, fm.boundingRect(char)]
    return br

@lru_cache(maxsize=2048)
def get_char_width(char: str, ffamily: str, size: float, weight: int, italic: bool) -> int:
    fm = _font_metrics(ffamily, size, weight, italic)
    return fm.horizontalAdvance(char)

def _block_cursor_position(block: QTextBlock, cursor_position: int) -> int:
    layout = block.layout()
    if cursor_position < -1:
        if not layout.preeditAreaText():
            return -1
        # Qt encodes IME preedit cursor positions as -(preeditCursor + 2).
        return layout.preeditAreaPosition() - (cursor_position + 2)

    block_position = block.position()
    if block_position <= cursor_position < block_position + block.length():
        return cursor_position - block_position
    return -1


class CharFontFormat:
    def __init__(
        self,
        fcmt: QTextCharFormat,
        letter_spacing_fallback: float = 1.0,
    ) -> None:
        font = fcmt.font()
        self.font = font
        self.font_metrics = QFontMetricsF(font)
        self.letter_spacing = letter_spacing_value(
            fcmt,
            letter_spacing_fallback,
        )

    @cached_property
    def br(self) -> QRectF:
        # return get_punc_rect('啊', self.family, self.size, self.weight, self.font.italic())[1]
        _, br1 = get_punc_rect('啊', self.family, self.size, self.weight, self.font.italic())
        _, br2 = get_punc_rect('木', self.family, self.size, self.weight, self.font.italic())
        return QRectF(min(br1.left(), br2.left()), br2.top(), max(br1.right(), br2.right()) - min(br1.left(), br2.left()), br2.height())

    @cached_property
    def tbr(self) -> QRectF:
        # return get_punc_rect('啊', self.family, self.size, self.weight, self.font.italic())[0]
        br1, _ = get_punc_rect('啊', self.family, self.size, self.weight, self.font.italic())
        br2, _ = get_punc_rect('木', self.family, self.size, self.weight, self.font.italic())
        return QRectF(min(br1.left(), br2.left()), br2.top(), max(br1.right(), br2.right()) - min(br1.left(), br2.left()), br2.height())

    @cached_property
    def space_width(self) -> int:
        return get_char_width(' ', self.family, self.size, self.weight, self.font.italic())

    def punc_rect(self, punc: str, family: str = None) -> List[QRectF]:
        if family is None:
            family = self.family
        return get_punc_rect(punc, family, self.size, self.weight, self.font.italic())

    @property
    def family(self) -> str:
        return self.font.family()

    @property
    def weight(self) -> float:
        return self.font.weight()

    @property
    def size(self) -> float:
        return self.font.pointSizeF()

class SceneTextLayout(QAbstractTextDocumentLayout):
    size_enlarged = Signal()
    def __init__(self, doc: QTextDocument, fontformat: FontFormat) -> None:
        super().__init__(doc)
        self.max_height = 0
        self.max_width = 0
        self.available_width = 0
        self.available_height = 0
        # Contour-band flow state: the profile is built once per shape, slots
        # are the accepted band rectangles, and the remaining fields feed the
        # consumer's line/column bookkeeping.
        self.flow_profile = None
        self.flow_slots: List[QRectF] = []
        self.flow_line = 0
        self.flow_overflow = False
        self.flow_vertical = False
        self.flow_step = 1.
        self.flow_ink: Optional[QRectF] = None
        self.flow_breaks: Optional[List[int]] = None
        self.flow_actual_ends: List[int] = []
        self.line_spacing = fontformat.line_spacing
        self.letter_spacing = fontformat.letter_spacing
        self.linespacing_type = fontformat.line_spacing_type
        self.fontformat = fontformat
        self.render_delegate = None
        self.layout_generation = 0
        self.render_failure_handler = None
        self.defer_cursor_paint = False
        self.deferred_cursor_position = -1
        # Installed only for one native paint call while effects capture Qt's
        # authoritative selection/IME context; the renderer clears it in
        # finally before returning to the event loop.
        self.paint_context_observer = None
        self.publishing_size_enlargement = False
        # QWidgetTextControl routes its mouse and drag hit tests through this
        # layout.  Nonlinear visual effects can therefore restore source
        # coordinates here without replacing Qt's editing state machine.
        self.input_point_mapper = None

        self.x_offset_lst = []
        self.y_offset_lst = []

        self.block_charfmt_lst = []
        self.block_qcharfmt_lst = []
        self.block_ideal_width = []
        self.need_ideal_width = False
        self.block_ideal_height = []
        self.need_ideal_height = False
        self._map_charidx2frag = []
        self._max_font_size = -1

        self.foreground_pixmap: QPixmap = None
        self.relayout_on_changed = True

        # Effect padding is derived layout state, not rich-text content.
        # QTextDocument margins create undo entries in supported Qt bindings.
        self._effect_padding = max(0.0, float(doc.documentMargin()))

        # relative bottom/right
        self.shrink_height = 0
        self.shrink_width = 0

        # The upstream vertical-stroke renderer clones a document and reuses
        # the already-computed draw offsets.  Keep that neutral-state path
        # intact; feature rendering only replaces it while Glyph Slant is
        # active.
        self._is_painting_stroke = False
        self._draw_offset = []
        self.text_padding = 0

    def source_cursor_rect(self, cursor_position: int):
        """Return a layout-owned caret rectangle, or defer to Qt.

        Horizontal layout uses Qt's native cursor geometry. Vertical layout
        overrides this because its caret is horizontal.

        >>> SceneTextLayout.source_cursor_rect(None, 0) is None
        True
        """
        return None

    def annotation_ink_bounds(self) -> QRectF:
        """Return annotation paint overflow without changing layout bounds."""
        return QRectF()

    def base_ink_bounds(self) -> QRectF:
        """Return layout-owned base-text paint overflow, when required."""
        return QRectF()

    def _begin_layout_generation(self):
        self.layout_generation += 1

    def _emit_size_enlarged(self) -> None:
        """Publish a resize without exposing half-settled paint geometry."""
        self.publishing_size_enlargement = True
        try:
            self.size_enlarged.emit()
        finally:
            self.publishing_size_enlargement = False

    def map_input_point(self, point: QPointF) -> QPointF:
        mapper = self.input_point_mapper
        return QPointF(point) if mapper is None else mapper(QPointF(point))

    def _report_render_failure(self, error, effect_pass=False):
        handler = self.render_failure_handler
        if handler is not None:
            handler(error, effect_pass)

    def set_flow_shape(self, shape: Optional['BubbleShape']) -> None:
        """Attach (or clear) the contour used for banded text flow."""
        from .bubble_layout import BubbleProfile

        if shape is None:
            self.flow_profile = None
        elif self.flow_profile is None or self.flow_profile.shape != shape:
            self.flow_profile = BubbleProfile(shape)
        self.flow_slots = []
        self.flow_overflow = False

    def flow_layout_passes(self, vertical: bool = False) -> Iterator[None]:
        """Try contour bands until Qt consumes the document inside them.

        >>> callable(SceneTextLayout.flow_layout_passes)
        True
        """
        from .bubble_layout import balanced_flow_breaks, measure_flow_units

        self.flow_overflow = False
        self.flow_breaks = None
        self.flow_ink = None
        if self.flow_profile is None:
            yield
            return
        self.flow_vertical = vertical
        if not vertical:
            ink = QRectF()
            block = self.document().firstBlock()
            while block.isValid():
                fragments = block.begin()
                for cfmt in self.block_charfmt_lst[block.blockNumber()]:
                    ink = ink.united(
                        cfmt.font_metrics.tightBoundingRect(
                            fragments.fragment().text()
                        )
                    )
                    fragments += 1
                block = block.next()
            if not ink.isEmpty():
                self.flow_ink = ink
        # Match layoutBlock's tight column ink; ordinary font bounds can be
        # narrower on CoreText and falsely reject every candidate font size.
        metrics = self.block_ideal_height
        if vertical:
            metrics = [
                fmt.tbr.width()
                for formats in self.block_charfmt_lst
                for fmt in formats
            ]
        elif self.flow_ink is not None:
            metrics = [self.flow_ink.height()]
        extent = max(max(metrics, default=self.max_font_size(to_px=True)), 1.) + .5
        formats = [
            fmt
            for block_formats in self.block_qcharfmt_lst
            for fmt in block_formats
        ]
        if any(fmt.hasProperty(AnnotationProperty.RUBY_TEXT) for fmt in formats):
            extent += self.max_font_size(to_px=True) * .75 + 2.
        if any(emphasis_values(fmt)[0] != 'none' for fmt in formats):
            extent += self.max_font_size(to_px=True) * .5
        # Ink, not the interline leading, is constrained by the bubble edge.
        block = self.document().firstBlock()
        step = extent
        while block.isValid():
            spacing, kind = self.block_line_spacing(block)
            step = max(step, self.calculate_line_spacing(extent, spacing, kind))
            block = block.next()
        self.flow_step = step
        width, height = self.available_width, self.available_height
        across, inline = (width, height) if vertical else (height, width)
        # Keep half an ink band of breathing room, with a four-pixel floor.
        inset = max(4., extent / 2)
        maximum = max(
            1,
            min(64, int(max(0., across - inset * 2 - extent) / step) + 1),
        )
        units = []
        fallback = None
        # FontFormat.vertical_alignment (upstream v1.5.22) defaults to Center,
        # which is this fork's historical flow behavior; explicit Top/Bottom
        # narrows the shared band towards the occupied edge.
        vertical_alignment = getattr(self.fontformat, 'vertical_alignment', None)
        vertical_alignment_name = getattr(
            vertical_alignment, 'name', vertical_alignment
        )
        for count in range(1, maximum + 1):
            self.flow_slots = []
            self.flow_line = 0
            self.flow_overflow = False
            self.flow_actual_ends = []
            slack = across - ((count - 1) * step + extent)
            origin = slack / 2
            # Traced frames can include empty margin outside the usable body.
            # Keep the first/last band inside the occupied range; a zero band
            # would otherwise reject every column count.
            occupied_low, occupied_high = self.flow_profile.across_bounds(vertical)
            occupied_low *= across
            occupied_high *= across
            if vertical and self.fontformat.alignment == TextAlignment.Left:
                origin = max(inset, occupied_low)
            elif vertical and self.fontformat.alignment == TextAlignment.Right:
                origin = min(slack - inset, max(inset, occupied_high - extent))
            elif count > 1:
                origin = min(
                    max(origin, occupied_low),
                    max(occupied_low, occupied_high - extent),
                )
            starts = [origin + index * step for index in range(count)]
            spans = [
                self.flow_profile.band(
                    start / max(across, 1),
                    (start + extent) / max(across, 1),
                    vertical,
                )
                for start in starts
            ]
            def unusable(span) -> bool:
                low, high = span
                return high <= low or (high - low) * inline <= inset * 2 + .5

            if any(unusable(span) for span in spans):
                # A preferred edge alignment can land in the empty margin of a
                # traced frame; recentre this count before giving up on it.
                centered = slack / 2
                if abs(centered - origin) > .5:
                    origin = centered
                    starts = [origin + index * step for index in range(count)]
                    spans = [
                        self.flow_profile.band(
                            start / max(across, 1),
                            (start + extent) / max(across, 1),
                            vertical,
                        )
                        for start in starts
                    ]
            # A plan reaching into the empty margin cannot produce a usable
            # band; let a smaller count win instead of widening the frame.
            if (
                count > 1
                and (
                    any(unusable(span) for span in spans)
                    or starts[0] < occupied_low - .5
                    or starts[-1] + extent > occupied_high + .5
                )
            ):
                continue
            common_left = max(low for low, _ in spans)
            common_right = min(high for _, high in spans)
            # Keep one visual axis, but derive it from the usable spans rather
            # than the frame center, which can lie in a tail or near a cut.
            center = sum((low + high) / 2 for low, high in spans) / count
            center = min(max(center, common_left), common_right)
            for start, (low, high) in zip(starts, spans):
                half = max(0., min(center - low, high - center) * inline - inset)
                begin, length = center * inline - half, half * 2
                # Keep a common top/bottom across columns without reserving
                # unused space on the opposite side of an irregular bubble.
                if vertical and vertical_alignment_name == 'Top':
                    begin = common_left * inline + inset
                    length = max(0., high * inline - inset - begin)
                elif vertical and vertical_alignment_name == 'Bottom':
                    begin = low * inline + inset
                    length = max(0., common_right * inline - inset - begin)
                self.flow_slots.append(
                    QRectF(start, begin, extent, length)
                    if vertical
                    else QRectF(begin, start, length, extent)
                )
            if vertical:
                self.flow_slots.reverse()
            if units:
                self.flow_breaks = balanced_flow_breaks(
                    units,
                    [
                        slot.height() if vertical else slot.width()
                        for slot in self.flow_slots
                    ],
                )
            yield
            if not self.flow_overflow and self.flow_line == count:
                if not units or (
                    self.flow_breaks is not None
                    and self.flow_actual_ends == self.flow_breaks
                ):
                    return
                # Keep a fully occupied native wrap for editing if no legal
                # plan succeeds; the final trial can leave many empty bands.
                if fallback is None:
                    fallback = self.flow_slots, self.flow_breaks
            if count == 1:
                units = measure_flow_units(self, vertical)
        if fallback is not None and self.flow_slots is not fallback[0]:
            self.flow_slots, self.flow_breaks = fallback
            self.flow_line = 0
            self.flow_actual_ends = []
            self.flow_overflow = False
            yield
        # Native wrapping may split a protected word or punctuation run. It
        # remains editable, but must not qualify as a successful automatic fit.
        self.flow_overflow = True

    def flow_rect(self, index: int) -> QRectF:
        if index >= len(self.flow_slots):
            self.flow_overflow = True
            # Overset remains editable in successive rows/columns, rather
            # than stacking every exhausted line at the frame origin.
            last = self.flow_slots[-1]
            distance = (index - len(self.flow_slots) + 1) * self.flow_step
            if self.flow_vertical:
                return QRectF(
                    last.left() - distance,
                    0,
                    last.width(),
                    max(1., self.available_height),
                )
            return QRectF(
                0,
                last.top() + distance,
                max(1., self.available_width),
                last.height(),
            )
        rect = self.flow_slots[index]
        if rect.width() < 1 or rect.height() < 1:
            self.flow_overflow = True
        return rect

    def setMaxSize(self, max_width: int, max_height: int, relayout=True):
        self.max_height = max_height
        self.max_width = max_width
        doc_margin = self._effect_padding * 2
        self.available_width = max(max_width -  doc_margin, 0)
        self.available_height = max(max_height - doc_margin, 0)
        if relayout:
            self.reLayoutForResize()

    def reLayoutForResize(self):
        self.reLayout()

    def block_line_spacing(
        self,
        block: QTextBlock,
    ) -> tuple[float, LineSpacingType]:
        return line_spacing_values(
            block.blockFormat(),
            self.line_spacing,
            self.linespacing_type,
        )

    def calculate_line_spacing(
        self,
        size: float,
        line_spacing: float = 1,
        linespacing_type: Optional[LineSpacingType] = None,
    ) -> float:
        if linespacing_type is None:
            linespacing_type = self.linespacing_type
        if linespacing_type == LineSpacingType.Proportional:
            return line_spacing * size
        elif linespacing_type == LineSpacingType.Distance:
            return line_spacing * 10 + size
        else:
            raise Exception(f'Invalid line spacing type: {linespacing_type}')

    def identity_linespacing(
        self,
        linespacing_type: Optional[LineSpacingType] = None,
    ) -> float:
        if linespacing_type is None:
            linespacing_type = self.linespacing_type
        if linespacing_type == LineSpacingType.Proportional:
            return 1.
        elif linespacing_type == LineSpacingType.Distance:
            return 0.
        else:
            raise Exception(f'Invalid line spacing type: {linespacing_type}')

    def blockBoundingRect(self, block: QTextBlock) -> QRectF:
        if not block.isValid():
            return QRectF()
        br = block.layout().boundingRect()
        rect = QRectF(0, 0, br.width(), br.height())
        return rect

    def setEffectPadding(self, padding):
        self._effect_padding = max(0.0, float(padding))
        doubled_margin = self._effect_padding * 2
        self.max_height = doubled_margin + self.available_height
        self.max_width = doubled_margin + self.available_width

    def effectPadding(self) -> float:
        return self._effect_padding

    def documentSize(self) -> QSizeF:
        return QSizeF(self.max_width, self.max_height)

    def pageCount(self) -> int:
        return 1

    def frameBoundingRect(self, frame: QTextFrame) -> QRectF:
        return QRectF(
            0,
            0,
            max(self.document().pageSize().width(), self.max_width),
            2147483647,
        )

    def documentChanged(self, position: int, charsRemoved: int, charsAdded: int) -> None:
        if not self.relayout_on_changed:
            return
        self.reLayoutEverything()

    def reLayoutEverything(self):
        self._max_font_size = -1
        block = self.document().firstBlock()
        self.block_charfmt_lst = []
        self.block_qcharfmt_lst = []
        self.block_ideal_width = []
        self.block_ideal_height = []
        self._map_charidx2frag = []
        while block.isValid():
            charfmt_lst, qcharfmt_lst, ideal_width, char_idx = [], [], -1, 0
            ideal_height = 0
            charidx_map = {}
            it = block.begin()
            frag_idx = 0
            while not it.atEnd():
                fragment = it.fragment()
                fcmt = fragment.charFormat()
                cfmt = CharFontFormat(fcmt, self.letter_spacing)
                charfmt_lst.append(cfmt)
                qcharfmt_lst.append(QTextCharFormat(fcmt))
                if cfmt.size > self._max_font_size:
                    self._max_font_size = cfmt.size

                if self.need_ideal_width:
                    w_ = cfmt.br.width()
                    if ideal_width < w_:
                        ideal_width = w_

                if self.need_ideal_height:
                    h_ = cfmt.punc_rect('木fg')[0].height()
                    if ideal_height < h_:
                        ideal_height = h_

                text_len = fragment.length()
                for _ in range(text_len):
                    charidx_map[char_idx] = frag_idx
                    char_idx += 1
                it += 1
                frag_idx += 1

            self.block_charfmt_lst.append(charfmt_lst)
            self.block_qcharfmt_lst.append(qcharfmt_lst)
            self.block_ideal_width.append(ideal_width)
            self.block_ideal_height.append(ideal_height)
            self._map_charidx2frag.append(charidx_map)
            block = block.next()
        self.reLayout()

    def max_font_size(self, to_px=False) -> float:
        fs = self._max_font_size if self._max_font_size > 0 else self.document().defaultFont().pointSizeF()
        if to_px:
            fs = pt2px(fs)
        return fs

    def minSize(self):
        return (self.shrink_height + self.text_padding, self.shrink_width + self.text_padding)

    def get_char_fontfmt(self, block_number: int, char_idx: int) -> CharFontFormat:
        charidx2frag_map = self._map_charidx2frag[block_number]
        if len(charidx2frag_map) == 0:
            return None
        if char_idx not in charidx2frag_map:    # caused by inputmethod
            char_idx = len(charidx2frag_map) - 1
        frag_idx = charidx2frag_map[char_idx]
        return self.block_charfmt_lst[block_number][frag_idx]

    def fragment_format_ranges(
        self,
        block_number: int,
        start: int,
        end: int,
    ) -> Tuple[Tuple[int, int, QTextCharFormat], ...]:
        """Return indexed QTextCharFormat runs intersecting one block range."""
        position_map = self._map_charidx2frag[block_number]
        if not position_map or end <= start:
            return ()
        start = max(0, start)
        end = min(end, len(position_map))
        if end <= start:
            return ()
        ranges = []
        range_start = start
        fragment_index = position_map[start]
        for position in range(start + 1, end):
            candidate = position_map[position]
            if candidate == fragment_index:
                continue
            ranges.append((
                range_start,
                position,
                self.block_qcharfmt_lst[block_number][fragment_index],
            ))
            range_start = position
            fragment_index = candidate
        ranges.append((
            range_start,
            end,
            self.block_qcharfmt_lst[block_number][fragment_index],
        ))
        return tuple(ranges)
