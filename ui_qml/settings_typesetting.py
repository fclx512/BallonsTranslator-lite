"""QML controller for Settings -> Typesetting and the Font Exclusion dialog."""

from __future__ import annotations

import math
import os
from typing import Dict, List, Optional, Sequence, Set

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QFontDatabase, QFontInfo, QFont, QGuiApplication

from utils import font_scan, shared
from utils.config import pcfg

from .settings_common import BaseSettingsController, signal_has_receivers

_TR = "ConfigPanel"


def _format_preset(values) -> str:
    return ", ".join(str(v) for v in (values or []))


def _parse_preset(text: str) -> list[float]:
    values: list[float] = []
    for part in str(text or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = float(part)
        except ValueError:
            continue
        if math.isfinite(value):
            values.append(value)
    return values


def _drop_unloadable_families(display_families, alias_to_canonical):
    """PySide6 equivalent of ``utils.shared._drop_unloadable_families``."""
    from PySide6.QtGui import QFont, QFontInfo, QGuiApplication

    if QGuiApplication.instance() is None:
        return display_families

    def norm(value: str) -> str:
        return " ".join(value.casefold().split())

    canon_of = {norm(f): f for f in display_families}
    for alias, canonical in alias_to_canonical.items():
        canon_of.setdefault(norm(alias), canonical)
    unloaded = []
    for family in display_families:
        resolved = QFontInfo(QFont(family)).family()
        target = canon_of.get(norm(family), norm(family))
        actual = canon_of.get(norm(resolved), norm(resolved)) if resolved else ""
        if actual != target:
            unloaded.append(family)
    if len(unloaded) > max(1, len(display_families) // 5):
        return display_families
    return [f for f in display_families if f not in set(unloaded)]


def _compute_simplify_map(
    families: Sequence[str],
    faces: Sequence[dict],
    styles_of,
    weight_of,
) -> Dict[str, str]:
    """PySide6 copy of ``utils.font_scan.compute_simplify_map``.

    The upstream helper imports ``qtpy.QtGui.QFontDatabase`` unconditionally
    even when callers pass every callback, and this test venv has no qtpy.
    """
    default = font_scan.merge_families(families, styles_of, weight_of, faces)
    display_set = set(default["display_families"])
    by_folded = {f.casefold(): f for f in families}
    name_faces: Dict[str, Set[str]] = {}
    name_langs: Dict[str, Set[int]] = {}
    for face in faces:
        for name, lang_ids in face["names"].items():
            name_faces.setdefault(name, set()).add(face["ps"])
            name_langs.setdefault(name, set()).update(lang_ids)

    def face_set(name: str) -> Optional[frozenset]:
        ps_set = name_faces.get(name.rstrip())
        return frozenset(ps_set) if ps_set else None

    def covers(base: str, suffix: str) -> bool:
        return any(s.strip().casefold() == suffix for s in styles_of(base))

    raw: Dict[str, str] = {}
    for alias in families:
        stripped = alias.rstrip()
        folded = stripped.casefold()
        hit = next(
            ((s, w) for s, w in font_scan._SIMPLIFY_SUFFIXES if folded.endswith(s)),
            None,
        )
        if hit is None:
            continue
        suffix, _weight = hit
        base = by_folded.get(stripped[: -len(suffix)].rstrip().casefold())
        if base is None or base == alias:
            continue
        if not covers(base, suffix):
            continue
        alias_faces, base_faces = face_set(alias), face_set(base)
        if alias_faces is not None and base_faces is not None:
            if not alias_faces <= base_faces:
                continue
        raw[alias] = base

    def pref_key(n: str):
        return (
            font_scan.LANG_ZH_CN not in name_langs.get(n.rstrip(), set()),
            font_scan.LANG_EN_US not in name_langs.get(n.rstrip(), set()),
            len(n),
            n,
        )

    survivors = [(f, face_set(f)) for f in families if f not in raw]
    for fam, fam_faces in survivors:
        if not fam_faces:
            continue
        best = None
        for other, other_faces in survivors:
            if other == fam or not other_faces:
                continue
            contained = other_faces > fam_faces or (
                other_faces == fam_faces and pref_key(other) < pref_key(fam)
            )
            if contained and (best is None or pref_key(other) < pref_key(best)):
                best = other
        if best is not None:
            raw[fam] = best

    combined = dict(default["alias_to_canonical"])
    combined.update(raw)
    resolved = font_scan.resolve_alias_chains(combined)
    return {
        alias: resolved[alias] for alias in raw if alias in display_set
    }


class FontListModel(QAbstractListModel):
    NameRole = int(Qt.ItemDataRole.UserRole) + 1
    DisplayRole = int(Qt.ItemDataRole.UserRole) + 2
    SelectedRole = int(Qt.ItemDataRole.UserRole) + 3
    LegacyRole = int(Qt.ItemDataRole.UserRole) + 4
    SimplifiedRole = int(Qt.ItemDataRole.UserRole) + 5

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.NameRole: b"name",
            self.DisplayRole: b"fontDisplay",
            self.SelectedRole: b"selected",
            self.LegacyRole: b"isLegacy",
            self.SimplifiedRole: b"isSimplified",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, self.DisplayRole):
            return row["display"]
        if role == self.NameRole:
            return row["name"]
        if role == self.SelectedRole:
            return bool(row["selected"])
        if role == self.LegacyRole:
            return bool(row["legacy"])
        if role == self.SimplifiedRole:
            return bool(row["simplified"])
        return None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = [dict(r) for r in rows]
        self.endResetModel()

    def set_checked(self, name: str, checked: bool) -> None:
        for i, row in enumerate(self._rows):
            if row["name"] == name:
                if bool(row["selected"]) == bool(checked):
                    return
                row["selected"] = bool(checked)
                idx = self.index(i, 0)
                self.dataChanged.emit(
                    idx, idx, [self.SelectedRole]
                )
                return


_QML_FONT_FACES: Optional[List[dict]] = None
_QML_FONT_FAMILIES: List[str] = []
_QML_FONT_DISPLAY: List[str] = []


def ensure_font_table() -> None:
    """Populate ``utils.shared`` font tables through PySide6 when still empty.

    Counterpart of ``utils.shared.init_font_list`` without importing qtpy
    inside the QML process. Failed/empty attempts are cached so repeated
    dropdown bindings do not rescan the system font directory.
    """
    global _QML_FONT_FACES, _QML_FONT_FAMILIES, _QML_FONT_DISPLAY
    if shared.ALL_FONT_FAMILIES or _QML_FONT_FACES is not None:
        return
    try:
        families = [
            f for f in QFontDatabase.families() if not f.startswith("@")
        ]

        def styles_of(family: str):
            return QFontDatabase.styles(family)

        def weight_of(family: str, style: str) -> int:
            return int(QFontDatabase.weight(family, style))

        faces = font_scan.scan_font_faces()
        data = font_scan.merge_families(families, styles_of, weight_of, faces)
        display = _drop_unloadable_families(
            data["display_families"], data["alias_to_canonical"]
        )
        shared.ALL_FONT_FAMILIES = display
        shared.FONT_STYLES = data["styles"]
        shared.FONT_FAMILY_ALIAS = data["canonical_to_aliases"]
        shared.FONT_PS_NAMES = data["ps_index"]
        _QML_FONT_FACES = faces
        _QML_FONT_FAMILIES = families
        _QML_FONT_DISPLAY = list(display)
    except Exception as exc:  # never let font enumeration crash the UI
        from utils.logger import logger as LOGGER

        LOGGER.warning(f"QML font enumeration failed: {exc}")
        _QML_FONT_FACES = []
        _QML_FONT_FAMILIES = []
        _QML_FONT_DISPLAY = []


class FontExclusionController(BaseSettingsController):
    availableChanged = Signal()
    excludedChanged = Signal()
    messageChanged = Signal()
    confirmChanged = Signal()
    fontExclusionChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._available_model = FontListModel(self)
        self._excluded_model = FontListModel(self)
        self._search = ""
        self._available: list[str] = []
        self._excluded: list[str] = []
        self._simplify_map: dict[str, str] = {}
        self._available_checked: set[str] = set()
        self._excluded_checked: set[str] = set()
        self._message_title = ""
        self._message_text = ""
        self._pending_simplify: dict[str, str] = {}
        self._confirm_title = ""
        self._confirm_text = ""
        self._fonts_ready = False
        self._font_faces: list[dict] = []
        self._font_families: list[str] = []

    @Property("QVariant", notify=availableChanged)
    def availableModel(self):
        return self._available_model

    @Property("QVariant", notify=excludedChanged)
    def excludedModel(self):
        return self._excluded_model

    @Property(str, notify=messageChanged)
    def messageTitle(self) -> str:
        return self._message_title

    @Property(str, notify=messageChanged)
    def messageText(self) -> str:
        return self._message_text

    @Property(bool, notify=confirmChanged)
    def confirmVisible(self) -> bool:
        return bool(self._confirm_text)

    @Property(str, notify=confirmChanged)
    def confirmTitle(self) -> str:
        return self._confirm_title

    @Property(str, notify=confirmChanged)
    def confirmText(self) -> str:
        return self._confirm_text

    @Property(str, notify=availableChanged)
    def searchText(self) -> str:
        return self._search

    # ── font database ────────────────────────────────────────

    def _ensure_fonts(self) -> None:
        if self._fonts_ready:
            return
        ensure_font_table()
        if shared.ALL_FONT_FAMILIES and not (
            _QML_FONT_FACES is not None
            and shared.ALL_FONT_FAMILIES == _QML_FONT_DISPLAY
        ):
            # External/test font tables (legacy init or fixtures) win.
            self._font_families = list(shared.ALL_FONT_FAMILIES)
            self._font_faces = []
        else:
            self._font_faces = list(_QML_FONT_FACES or [])
            self._font_families = list(_QML_FONT_FAMILIES)
        self._fonts_ready = True

    # ── dialog plumbing ──────────────────────────────────────

    @Slot()
    def prepareDialog(self) -> None:
        self._ensure_fonts()
        self._simplify_map = dict(pcfg.simplified_font_map or {})
        self._search = ""
        excluded = list(pcfg.excluded_fonts or [])
        self._available = [
            f
            for f in shared.get_filtered_font_list(pcfg.excluded_fonts)
            if f not in self._simplify_map
        ]
        self._excluded = list(excluded)
        hidden = set(self._excluded)
        for font in sorted(self._simplify_map):
            if font not in hidden:
                self._excluded.append(font)
                hidden.add(font)
        self._available_checked.clear()
        self._excluded_checked.clear()
        self._pending_simplify = {}
        self._confirm_title = ""
        self._confirm_text = ""
        self._message_title = ""
        self._message_text = ""
        self._rebuild_models()
        self.messageChanged.emit()
        self.confirmChanged.emit()

    def _row_for(self, font: str, excluded: bool, checked: set[str]) -> dict:
        simplified = excluded and font in self._simplify_map
        is_legacy = font in shared.LEGACY_FONTS
        display = font
        if simplified:
            display += f"（{QCoreApplication.translate('FontExcludeDialog', 'Simplified')}）"
        elif is_legacy:
            display = (
                f"{font} "
                f"[{QCoreApplication.translate('FontExcludeDialog', 'Legacy')}]"
            )
        return {
            "name": font,
            "display": display,
            "selected": font in checked,
            "legacy": is_legacy,
            "simplified": simplified,
        }

    def _matches(self, name: str) -> bool:
        return not self._search or self._search.lower() in name.lower()

    def _rebuild_models(self) -> None:
        self._available_model.set_rows(
            [
                self._row_for(f, False, self._available_checked)
                for f in self._available
                if self._matches(f)
            ]
        )
        self._excluded_model.set_rows(
            [
                self._row_for(f, True, self._excluded_checked)
                for f in self._excluded
                if self._matches(f)
            ]
        )
        self.availableChanged.emit()
        self.excludedChanged.emit()

    @Slot(str)
    def setSearchText(self, text: str) -> None:
        self._search = str(text or "")
        self._rebuild_models()

    @Slot(str, bool)
    def setAvailableChecked(self, name: str, checked: bool) -> None:
        name = str(name)
        if checked:
            self._available_checked.add(name)
        else:
            self._available_checked.discard(name)
        self._available_model.set_checked(name, checked)

    @Slot(str, bool)
    def setExcludedChecked(self, name: str, checked: bool) -> None:
        name = str(name)
        if checked:
            self._excluded_checked.add(name)
        else:
            self._excluded_checked.discard(name)
        self._excluded_model.set_checked(name, checked)

    def _move_to_hidden(self, name: str, simplified: bool = False) -> None:
        if name not in self._excluded:
            self._excluded.append(name)
        if simplified:
            self._simplify_map.setdefault(name, name)
        if name in self._available:
            self._available.remove(name)
        self._available_checked.discard(name)

    @Slot()
    def hideSelected(self) -> None:
        names = [f for f in self._available if f in self._available_checked]
        if not names:
            return
        for name in names:
            self._move_to_hidden(name)
        self._rebuild_models()

    @Slot()
    def showSelected(self) -> None:
        names = [f for f in self._excluded if f in self._excluded_checked]
        if not names:
            return
        for name in names:
            if name in self._excluded:
                self._excluded.remove(name)
            self._simplify_map.pop(name, None)
            if name not in self._available:
                self._available.append(name)
            self._excluded_checked.discard(name)
        self._rebuild_models()

    def _set_message(self, title: str, text: str) -> None:
        self._message_title = title
        self._message_text = text
        self.messageChanged.emit()

    @Slot()
    def clearMessage(self) -> None:
        self._message_title = ""
        self._message_text = ""
        self.messageChanged.emit()

    @Slot()
    def addLegacyFonts(self) -> None:
        exist_legacy = set(shared.ALL_FONT_FAMILIES) & set(shared.LEGACY_FONTS)
        to_add = sorted(exist_legacy - set(self._excluded))
        title = QCoreApplication.translate("FontExcludeDialog", "Legacy Fonts")
        if not to_add:
            self._set_message(
                title,
                QCoreApplication.translate(
                    "FontExcludeDialog",
                    "No additional legacy fonts detected on this system.",
                ),
            )
            return
        for font in to_add:
            self._move_to_hidden(font)
        text = QCoreApplication.translate(
            "FontExcludeDialog",
            "Added {count} legacy font(s) to the hidden list:\n\n{fonts}",
        )
        text = text.replace("{count}", str(len(to_add))).replace(
            "{fonts}", "\n".join(to_add)
        )
        self._set_message(title, text)
        self._rebuild_models()

    @Slot()
    def simplify(self) -> None:
        self._ensure_fonts()
        if not self._font_families:
            self._set_message(
                QCoreApplication.translate("FontExcludeDialog", "Simplify Font List"),
                QCoreApplication.translate(
                    "FontExcludeDialog",
                    "No simplifiable font entries detected.",
                ),
            )
            return
        try:
            mapping = _compute_simplify_map(
                self._font_families,
                self._font_faces,
                lambda family: QFontDatabase.styles(family),
                lambda family, style: int(QFontDatabase.weight(family, style)),
            )
        except Exception:
            mapping = {}
        hidden = set(self._excluded)
        mapping = {a: c for a, c in mapping.items() if a not in hidden}
        title = QCoreApplication.translate("FontExcludeDialog", "Simplify Font List")
        if not mapping:
            self._set_message(
                title,
                QCoreApplication.translate(
                    "FontExcludeDialog",
                    "No simplifiable font entries detected.",
                ),
            )
            return
        names = sorted(mapping)
        preview = "\n".join(names[:15])
        if len(names) > 15:
            preview += "\n..."
        text = QCoreApplication.translate(
            "FontExcludeDialog",
            "Detected {count} duplicate entries (weight/language variants):\n\n"
            "{fonts}\n\nHide them all? You can move them back later.",
        )
        text = text.replace("{count}", str(len(names))).replace(
            "{fonts}", preview
        )
        self._pending_simplify = dict(mapping)
        self._confirm_title = title
        self._confirm_text = text
        self.confirmChanged.emit()

    @Slot()
    def confirmSimplify(self) -> None:
        mapping = self._pending_simplify
        for font in sorted(mapping):
            self._move_to_hidden(font, simplified=True)
            self._simplify_map[font] = mapping[font]
        self._pending_simplify = {}
        self._confirm_title = ""
        self._confirm_text = ""
        self.confirmChanged.emit()
        self._rebuild_models()

    @Slot()
    def cancelSimplify(self) -> None:
        self._pending_simplify = {}
        self._confirm_title = ""
        self._confirm_text = ""
        self.confirmChanged.emit()

    @Slot()
    def acceptDialog(self) -> None:
        pcfg.excluded_fonts = list(self._excluded)
        pcfg.simplified_font_map = dict(self._simplify_map)
        self._save()
        self.fontExclusionChanged.emit()

    @Slot()
    def cancelDialog(self) -> None:
        self._available_checked.clear()
        self._excluded_checked.clear()


class TypesettingController(BaseSettingsController):
    fontSettingsChanged = Signal()
    letFntsizeFlagChanged = Signal()
    letFntstrokeFlagChanged = Signal()
    letAlignmentFlagChanged = Signal()
    letWritingModeFlagChanged = Signal()
    letFamilyFlagChanged = Signal()
    letFntcolorFlagChanged = Signal()
    maxFontSizeChanged = Signal()
    letUppercaseChanged = Signal()
    autoSqueezeAfterRunChanged = Signal()
    strokeAutoFollowChanged = Signal()
    letAutolayoutChanged = Signal()
    bubbleMarginChanged = Signal()
    consistentDialogueSizeChanged = Signal()
    fontSizePresetsChanged = Signal()
    lineSpacingPresetsChanged = Signal()
    letterSpacingPresetsChanged = Signal()
    opacityPresetsChanged = Signal()
    quickInsertCharactersChanged = Signal()
    symbolKeyboardSourceOnlyChanged = Signal()
    punctuationPositionChanged = Signal()
    compactPunctuationChanged = Signal()
    halfwidthCornerBracketsChanged = Signal()
    halfwidthHorizontalChanged = Signal()
    autoTateChuYokoChanged = Signal()
    tcyMaxLengthChanged = Signal()
    tcyNumbersChanged = Signal()
    tcyLettersChanged = Signal()
    tcyAdditionalCharsChanged = Signal()
    applyStatusChanged = Signal()
    autoTateChuYokoRequested = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._apply_status = ""

    @Property(str, notify=applyStatusChanged)
    def applyStatus(self) -> str:
        return self._apply_status

    # ── Default Font Format ──────────────────────────────────

    def _flag_prop(self, attr: str) -> int:
        return int(getattr(pcfg, attr, 0) or 0)

    def _set_flag(self, attr: str, value: int, signal) -> None:
        value = 1 if int(value) == 1 else 0
        if value == int(getattr(pcfg, attr, 0) or 0):
            return
        setattr(pcfg, attr, value)
        signal.emit()
        self._save()

    @Property(int, notify=letFntsizeFlagChanged)
    def letFntsizeFlag(self) -> int:
        return self._flag_prop("let_fntsize_flag")

    @Slot(int)
    def setLetFntsizeFlag(self, value: int) -> None:
        self._set_flag("let_fntsize_flag", value, self.letFntsizeFlagChanged)

    @Property(int, notify=letFntstrokeFlagChanged)
    def letFntstrokeFlag(self) -> int:
        return self._flag_prop("let_fntstroke_flag")

    @Slot(int)
    def setLetFntstrokeFlag(self, value: int) -> None:
        self._set_flag("let_fntstroke_flag", value, self.letFntstrokeFlagChanged)

    @Property(int, notify=letAlignmentFlagChanged)
    def letAlignmentFlag(self) -> int:
        return self._flag_prop("let_alignment_flag")

    @Slot(int)
    def setLetAlignmentFlag(self, value: int) -> None:
        self._set_flag("let_alignment_flag", value, self.letAlignmentFlagChanged)

    @Property(int, notify=letWritingModeFlagChanged)
    def letWritingModeFlag(self) -> int:
        return self._flag_prop("let_writing_mode_flag")

    @Slot(int)
    def setLetWritingModeFlag(self, value: int) -> None:
        self._set_flag(
            "let_writing_mode_flag", value, self.letWritingModeFlagChanged
        )

    @Property(int, notify=letFamilyFlagChanged)
    def letFamilyFlag(self) -> int:
        return self._flag_prop("let_family_flag")

    @Slot(int)
    def setLetFamilyFlag(self, value: int) -> None:
        self._set_flag("let_family_flag", value, self.letFamilyFlagChanged)

    @Property(int, notify=letFntcolorFlagChanged)
    def letFntcolorFlag(self) -> int:
        return self._flag_prop("let_fntcolor_flag")

    @Slot(int)
    def setLetFntcolorFlag(self, value: int) -> None:
        self._set_flag("let_fntcolor_flag", value, self.letFntcolorFlagChanged)

    @Property(int, notify=maxFontSizeChanged)
    def maxFontSize(self) -> int:
        return int(pcfg.max_font_size)

    @Slot(int)
    def setMaxFontSize(self, value: int) -> None:
        try:
            value = max(10, min(1000, int(value)))
        except (TypeError, ValueError):
            return
        if value == int(pcfg.max_font_size):
            return
        pcfg.max_font_size = value
        self.maxFontSizeChanged.emit()
        self._save()

    # ── Text formatting ──────────────────────────────────────

    @Property(bool, notify=letUppercaseChanged)
    def letUppercase(self) -> bool:
        return bool(pcfg.let_uppercase_flag)

    @Slot(bool)
    def setLetUppercase(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.let_uppercase_flag):
            return
        pcfg.let_uppercase_flag = enabled
        self.letUppercaseChanged.emit()
        self._save()

    @Property(bool, notify=autoSqueezeAfterRunChanged)
    def autoSqueezeAfterRun(self) -> bool:
        return bool(pcfg.auto_squeeze_after_run)

    @Slot(bool)
    def setAutoSqueezeAfterRun(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.auto_squeeze_after_run):
            return
        pcfg.auto_squeeze_after_run = enabled
        self.autoSqueezeAfterRunChanged.emit()
        self._save()

    @Property(bool, notify=strokeAutoFollowChanged)
    def strokeAutoFollow(self) -> bool:
        return bool(pcfg.stroke_auto_follow)

    @Slot(bool)
    def setStrokeAutoFollow(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.stroke_auto_follow):
            return
        pcfg.stroke_auto_follow = enabled
        self.strokeAutoFollowChanged.emit()
        self._save()

    @Property(bool, notify=letAutolayoutChanged)
    def letAutolayout(self) -> bool:
        return bool(pcfg.let_autolayout_flag)

    @Slot(bool)
    def setLetAutolayout(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.let_autolayout_flag):
            return
        pcfg.let_autolayout_flag = enabled
        self.letAutolayoutChanged.emit()
        self._save()

    @Property(float, notify=bubbleMarginChanged)
    def bubbleMargin(self) -> float:
        return float(pcfg.bubble_margin_ratio)

    @Slot(float)
    def setBubbleMargin(self, value: float) -> None:
        try:
            value = float(value)
        except (TypeError, ValueError):
            return
        value = max(0.0, min(1.0, round(value, 4)))
        if abs(value - float(pcfg.bubble_margin_ratio)) < 1e-9:
            return
        pcfg.bubble_margin_ratio = value
        self.bubbleMarginChanged.emit()
        self._save()

    @Property(bool, notify=consistentDialogueSizeChanged)
    def consistentDialogueSize(self) -> bool:
        return bool(pcfg.consistent_dialogue_size)

    @Slot(bool)
    def setConsistentDialogueSize(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.consistent_dialogue_size):
            return
        pcfg.consistent_dialogue_size = enabled
        self.consistentDialogueSizeChanged.emit()
        self._save()

    # ── Text Format Presets ─────────────────────────────────

    def _preset_set(self, attr: str, text: str, signal) -> None:
        values = _parse_preset(text)
        if values:
            setattr(pcfg, attr, values)
            self._save()
        # Always notify so an invalid edit reverts to the stored value.
        signal.emit()

    @Property(str, notify=fontSizePresetsChanged)
    def fontSizePresets(self) -> str:
        return _format_preset(pcfg.font_size_presets)

    @Slot(str)
    def setFontSizePresets(self, text: str) -> None:
        self._preset_set("font_size_presets", text, self.fontSizePresetsChanged)

    @Property(str, notify=lineSpacingPresetsChanged)
    def lineSpacingPresets(self) -> str:
        return _format_preset(pcfg.line_spacing_presets)

    @Slot(str)
    def setLineSpacingPresets(self, text: str) -> None:
        self._preset_set(
            "line_spacing_presets", text, self.lineSpacingPresetsChanged
        )

    @Property(str, notify=letterSpacingPresetsChanged)
    def letterSpacingPresets(self) -> str:
        return _format_preset(pcfg.letter_spacing_presets)

    @Slot(str)
    def setLetterSpacingPresets(self, text: str) -> None:
        self._preset_set(
            "letter_spacing_presets", text, self.letterSpacingPresetsChanged
        )

    @Property(str, notify=opacityPresetsChanged)
    def opacityPresets(self) -> str:
        return _format_preset(pcfg.opacity_presets)

    @Slot(str)
    def setOpacityPresets(self, text: str) -> None:
        self._preset_set("opacity_presets", text, self.opacityPresetsChanged)

    # ── Quick Symbol Palette ────────────────────────────────

    @Property(str, notify=quickInsertCharactersChanged)
    def quickInsertCharacters(self) -> str:
        return str(pcfg.quick_insert_characters or "")

    @Slot(str)
    def setQuickInsertCharacters(self, text: str) -> None:
        text = str(text or "")
        if text == str(pcfg.quick_insert_characters or ""):
            return
        pcfg.quick_insert_characters = text
        self.quickInsertCharactersChanged.emit()
        self._save()

    @Property(bool, notify=symbolKeyboardSourceOnlyChanged)
    def symbolKeyboardSourceOnly(self) -> bool:
        return bool(pcfg.symbol_keyboard_source_only)

    @Slot(bool)
    def setSymbolKeyboardSourceOnly(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.symbol_keyboard_source_only):
            return
        pcfg.symbol_keyboard_source_only = enabled
        self.symbolKeyboardSourceOnlyChanged.emit()
        self._save()

    # ── Vertical Text ───────────────────────────────────────

    @Property(int, notify=punctuationPositionChanged)
    def punctuationPosition(self) -> int:
        return 1 if int(pcfg.punctuation_position) == 1 else 0

    @Slot(int)
    def setPunctuationPosition(self, index: int) -> None:
        index = 1 if int(index) == 1 else 0
        if index == (1 if int(pcfg.punctuation_position) == 1 else 0):
            return
        pcfg.punctuation_position = index
        self.punctuationPositionChanged.emit()
        self._save()

    @Property(bool, notify=compactPunctuationChanged)
    def compactPunctuation(self) -> bool:
        return bool(pcfg.compact_vertical_punctuation_spacing)

    @Slot(bool)
    def setCompactPunctuation(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.compact_vertical_punctuation_spacing):
            return
        pcfg.compact_vertical_punctuation_spacing = enabled
        self.compactPunctuationChanged.emit()
        self._save()

    @Property(bool, notify=halfwidthCornerBracketsChanged)
    def halfwidthCornerBrackets(self) -> bool:
        return bool(pcfg.halfwidth_jp_corner_brackets)

    @Slot(bool)
    def setHalfwidthCornerBrackets(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.halfwidth_jp_corner_brackets):
            return
        pcfg.halfwidth_jp_corner_brackets = enabled
        self.halfwidthCornerBracketsChanged.emit()
        self._save()

    @Property(bool, notify=halfwidthHorizontalChanged)
    def halfwidthHorizontal(self) -> bool:
        return bool(pcfg.halfwidth_jp_corner_brackets_horizontal)

    @Slot(bool)
    def setHalfwidthHorizontal(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.halfwidth_jp_corner_brackets_horizontal):
            return
        pcfg.halfwidth_jp_corner_brackets_horizontal = enabled
        self.halfwidthHorizontalChanged.emit()
        self._save()

    @Property(bool, notify=autoTateChuYokoChanged)
    def autoTateChuYoko(self) -> bool:
        return bool(pcfg.auto_tate_chu_yoko.enabled)

    @Slot(bool)
    def setAutoTateChuYoko(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.auto_tate_chu_yoko.enabled):
            return
        pcfg.auto_tate_chu_yoko.enabled = enabled
        self.autoTateChuYokoChanged.emit()
        self._save()

    @Property(int, notify=tcyMaxLengthChanged)
    def tcyMaxLength(self) -> int:
        return int(pcfg.auto_tate_chu_yoko.max_length)

    @Slot(int)
    def setTcyMaxLength(self, value: int) -> None:
        try:
            value = max(1, min(99, int(value)))
        except (TypeError, ValueError):
            return
        if value == int(pcfg.auto_tate_chu_yoko.max_length):
            return
        pcfg.auto_tate_chu_yoko.max_length = value
        self.tcyMaxLengthChanged.emit()
        self._save()

    @Property(bool, notify=tcyNumbersChanged)
    def tcyNumbers(self) -> bool:
        return bool(pcfg.auto_tate_chu_yoko.include_numbers)

    @Slot(bool)
    def setTcyNumbers(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.auto_tate_chu_yoko.include_numbers):
            return
        pcfg.auto_tate_chu_yoko.include_numbers = enabled
        self.tcyNumbersChanged.emit()
        self._save()

    @Property(bool, notify=tcyLettersChanged)
    def tcyLetters(self) -> bool:
        return bool(pcfg.auto_tate_chu_yoko.include_letters)

    @Slot(bool)
    def setTcyLetters(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.auto_tate_chu_yoko.include_letters):
            return
        pcfg.auto_tate_chu_yoko.include_letters = enabled
        self.tcyLettersChanged.emit()
        self._save()

    @Property(str, notify=tcyAdditionalCharsChanged)
    def tcyAdditionalChars(self) -> str:
        return str(pcfg.auto_tate_chu_yoko.additional_chars or "")

    @Slot(str)
    def setTcyAdditionalChars(self, text: str) -> None:
        text = str(text or "")
        if text == str(pcfg.auto_tate_chu_yoko.additional_chars or ""):
            return
        pcfg.auto_tate_chu_yoko.additional_chars = text
        self.tcyAdditionalCharsChanged.emit()
        self._save()

    def _set_apply_status(self, text: str) -> None:
        text = str(text or "")
        if text == self._apply_status:
            return
        self._apply_status = text
        self.applyStatusChanged.emit()

    @Slot()
    def applyAutoTateChuYoko(self) -> None:
        # Legacy emits apply_auto_tate_chu_yoko_requested to MainWindow, which
        # runs the pass over the open project.  With a host connected we
        # forward the request; without one we report clearly instead of
        # claiming it applied anything.
        if not signal_has_receivers(self, "autoTateChuYokoRequested"):
            self._set_apply_status(
                QCoreApplication.translate(
                    "ConfigPanel",
                    "No project is open in the standalone settings window.",
                )
            )
            return
        self._set_apply_status(
            QCoreApplication.translate(
                "ConfigPanel",
                "Applied request to the main window; waiting for the result.",
            )
        )
        self.autoTateChuYokoRequested.emit()

    @Slot(bool, str)
    def reportApplyResult(self, success: bool, message: str = "") -> None:
        """Host callback to report the result of an Apply request."""
        text = str(message or "")
        if not text:
            text = QCoreApplication.translate(
                "ConfigPanel",
                "Applied." if success else "Apply failed.",
            )
        self._set_apply_status(text)
