"""Project-level style manager mixin for ``MainWindowController``.

Keeps the style-manager data flow (project ``base_styles``, derived variants,
ungrouped signature clusters, global library copy/save, undo-able batch
format edits) out of the already-large controller module.  Methods assume the
host controller provides the usual page list, snapshot/undo helpers, global
style library helpers and a ``projectStylesChanged`` signal.
"""

from __future__ import annotations

import hashlib

from PySide6.QtCore import Property, QCoreApplication, Slot

from utils.fontformat import FontFormat

from . import global_styles_qml, project_styles_qml

_STYLE_SNAPSHOT_ATTR = "style_snapshots"


def _variant_key_text(key: tuple) -> str:
    return hashlib.md5(repr(key).encode("utf-8")).hexdigest()[:12]


class ProjectStylesMixin:
    # ── state / payload sync ──────────────────────────────────

    def _seed_fontformat(self) -> FontFormat | None:
        try:
            from utils.config import pcfg

            seed = getattr(pcfg, "global_fontformat", None)
            if isinstance(seed, FontFormat):
                return seed.deepcopy()
        except Exception:
            pass
        return None

    def init_project_styles(self, raw_styles) -> None:
        self._project_styles = project_styles_qml.load_base_styles(
            raw_styles, self._seed_fontformat()
        )
        self._project_styles_message = ""

    def sync_project_styles_to_payload(self, payload: dict) -> None:
        styles = getattr(self, "_project_styles", None)
        if styles is None:
            if isinstance(payload.get("base_styles"), list):
                self.init_project_styles(payload.get("base_styles"))
                styles = self._project_styles
            else:
                self.init_project_styles(None)
                styles = self._project_styles
        payload["base_styles"] = project_styles_qml.serialize_base_styles(styles)

    def _ensure_project_styles(self) -> list[dict]:
        if not hasattr(self, "_project_styles"):
            raw = None
            if isinstance(getattr(self, "_project_json", None), dict):
                raw = self._project_json.get("base_styles")
            self.init_project_styles(raw)
        return self._project_styles

    def _style_blocks(self) -> list[tuple[str, object, FontFormat]]:
        blocks: list[tuple[str, object, FontFormat]] = []
        for page in getattr(self, "_pages", []) or []:
            for blk in page.blocks:
                blocks.append((page.name, blk.bid, blk.font_format))
        return blocks

    def _style_block_lookup(self) -> dict[tuple[str, object], object]:
        lookup: dict[tuple[str, object], object] = {}
        for page in getattr(self, "_pages", []) or []:
            for blk in page.blocks:
                lookup[(page.name, blk.bid)] = blk
        return lookup

    def _style_tree(self):
        return project_styles_qml.discover_style_tree(
            self._style_blocks(), self._ensure_project_styles()
        )

    def _emit_project_styles(self) -> None:
        signal = getattr(self, "projectStylesChanged", None)
        if signal is not None:
            signal.emit()

    def _persist_after_style_change(self) -> None:
        payload = None
        project_json = getattr(self, "_project_json", None)
        if isinstance(project_json, dict):
            payload = project_json
        if payload is not None:
            payload["base_styles"] = project_styles_qml.serialize_base_styles(
                self._ensure_project_styles()
            )
        self._emit_project_styles()
        if getattr(self, "_directory", "") and getattr(self, "_pages", []):
            try:
                self.save_project()
            except Exception:
                pass

    # ── summaries / payloads ──────────────────────────────────

    @staticmethod
    def _style_summary(ffmt: FontFormat) -> str:
        tokens = [
            str(ffmt.font_family or ""),
            f"{float(ffmt.font_size):g}px",
            QCoreApplication.translate(
                "StyleTreeWidget",
                "Vertical" if bool(ffmt.vertical) else "Horizontal",
            ),
        ]
        for attr in ("italic", "underline", "strikeout"):
            if bool(getattr(ffmt, attr, False)):
                tokens.append(
                    QCoreApplication.translate(
                        "StyleTreeWidget",
                        {
                            "italic": "Italic",
                            "underline": "Underline",
                            "strikeout": "Strikeout",
                        }[attr],
                    )
                )
        return " · ".join(token for token in tokens if token)

    def _style_fields(self, name: str, ffmt: FontFormat) -> dict:
        fields = global_styles_qml.field_values(name, ffmt)
        fields["summary"] = self._style_summary(ffmt)
        return fields

    @staticmethod
    def _group_blocks(blocks: list[tuple[str, object]]) -> list[dict]:
        grouped: dict[str, list[object]] = {}
        for page_name, bid in blocks:
            grouped.setdefault(page_name, []).append(bid)
        return [
            {
                "page": page_name,
                "count": len(ids),
                "blockId": ids[0],
                "blockIds": [str(value) for value in ids[:20]],
            }
            for page_name, ids in grouped.items()
        ]

    def _style_tree_payload(self) -> dict:
        tree = self._style_tree()
        nodes: list[dict] = []
        for node in tree.nodes:
            fields = self._style_fields(node.name, node.fontformat)
            variants: list[dict] = []
            for variant in node.variants:
                rep = self._variant_representative(node, variant)
                vfields = self._style_fields(
                    project_styles_qml.variant_display_name(
                        node.name, variant.overrides
                    ),
                    rep,
                )
                vfields["overrideSummary"] = project_styles_qml.overrides_summary(
                    variant.overrides
                )
                vfields["count"] = variant.count
                vfields["pageCount"] = variant.page_count
                vfields["blocks"] = self._group_blocks(variant.blocks)
                vfields["variantKey"] = _variant_key_text(variant.key)
                variants.append(vfields)
            nodes.append(
                {
                    "baseIndex": node.base_index,
                    "identity": [node.identity[0], node.identity[1]],
                    "name": node.name,
                    "summary": fields["summary"],
                    "fields": fields,
                    "count": node.total_count,
                    "pageCount": node.page_count,
                    "pureCount": node.pure.count,
                    "pureBlocks": self._group_blocks(node.pure.blocks),
                    "variants": variants,
                }
            )
        ungrouped: list[dict] = []
        for entry in tree.ungrouped:
            fields = self._style_fields(entry.fontformat.font_family, entry.fontformat)
            fields["signature"] = entry.signature
            fields["count"] = entry.count
            fields["pageCount"] = entry.page_count
            fields["blocks"] = self._group_blocks(entry.blocks)
            ungrouped.append(fields)
        return {"nodes": nodes, "ungrouped": ungrouped}

    @Property("QVariantMap", notify="projectStylesChanged")
    def projectStyleTree(self) -> dict:
        if not getattr(self, "_pages", []):
            return {"nodes": [], "ungrouped": []}
        return self._style_tree_payload()

    @Property(str, notify="projectStylesChanged")
    def projectStylesMessage(self) -> str:
        return str(getattr(self, "_project_styles_message", ""))

    def _variant_representative(self, node, variant):
        lookup = self._style_block_lookup()
        for key in variant.blocks:
            blk = lookup.get(key)
            if blk is not None:
                return blk.font_format
        return node.fontformat

    @staticmethod
    def _patch_changed(current: FontFormat, patch) -> dict:
        if not isinstance(patch, dict):
            return {}
        candidate = current.deepcopy()
        global_styles_qml.apply_patch(candidate, patch)
        changed: dict = {}
        for fname in list(project_styles_qml.DIFF_FIELDS) + [
            project_styles_qml.IDENTITY_FIELDS[0],
            project_styles_qml.IDENTITY_FIELDS[1],
        ]:
            if project_styles_qml.quantize_field(
                fname, getattr(current, fname)
            ) != project_styles_qml.quantize_field(
                fname, getattr(candidate, fname)
            ):
                changed[fname] = getattr(candidate, fname)
        return changed

    # ── apply changes ─────────────────────────────────────────

    def _apply_style_changes(
        self,
        changes: list[tuple[str, object, FontFormat, FontFormat]],
        *,
        label: str,
        style_snapshots: list[tuple] | None = None,
    ) -> bool:
        from .main_window_controller import _snapshot_block, _TextCommand

        if not changes:
            return False
        lookup = self._style_block_lookup()
        entries = []
        changed_blocks = []
        for page_name, bid, _old, new_ffmt in changes:
            blk = lookup.get((page_name, bid))
            if blk is None:
                continue
            before = _snapshot_block(blk)
            blk.font_format = new_ffmt.deepcopy()
            after = _snapshot_block(blk)
            if before != after:
                entries.append((page_name, bid, before, after))
                changed_blocks.append(blk)
        if not entries and not style_snapshots:
            return False
        if entries or style_snapshots:
            command = _TextCommand("style", entries)
            if style_snapshots:
                setattr(command, _STYLE_SNAPSHOT_ATTR, style_snapshots)
            self._push_undo_command(command)
        if changed_blocks:
            self._after_blocks_edited(changed_blocks)
        self._persist_after_style_change()
        return True

    @staticmethod
    def _style_entry_snapshot(entry: dict) -> dict:
        return {
            "name": str(entry.get("name") or ""),
            "fontformat": entry["fontformat"].deepcopy(),
        }

    @Slot(int, "QVariantMap", result=bool)
    def applyBaseStyle(self, index: int, patch) -> bool:
        styles = self._ensure_project_styles()
        idx = int(index)
        if not (0 <= idx < len(styles)):
            return False
        entry = styles[idx]
        base_ffmt: FontFormat = entry["fontformat"]
        changed = self._patch_changed(base_ffmt, patch)
        if not changed:
            return False
        new_ffmt = project_styles_qml.apply_changed(base_ffmt, changed)
        new_ident = project_styles_qml.identity(new_ffmt)
        old_ident = project_styles_qml.identity(base_ffmt)
        if new_ident != old_ident and any(
            other is not entry
            and project_styles_qml.identity(other["fontformat"]) == new_ident
            for other in styles
        ):
            self._project_styles_message = QCoreApplication.translate(
                "StyleDetail",
                "A project style with this font and orientation already exists. No changes were applied.",
            )
            self._emit_project_styles()
            return False
        changes = project_styles_qml.build_flatten_changes(
            self._style_blocks(), entry, changed
        )
        old_snapshot = self._style_entry_snapshot(entry)
        entry["fontformat"] = new_ffmt
        new_snapshot = self._style_entry_snapshot(entry)
        self._project_styles_message = ""
        return self._apply_style_changes(
            changes,
            label=QCoreApplication.translate("StyleDetail", "Edit base style"),
            style_snapshots=[(idx, old_snapshot, new_snapshot)],
        )

    @Slot(int, str, result=str)
    def renameBaseStyle(self, index: int, new_name: str) -> str:
        styles = self._ensure_project_styles()
        idx = int(index)
        if not (0 <= idx < len(styles)):
            return ""
        value = str(new_name or "").strip()
        entry = styles[idx]
        if not value or value == entry["name"]:
            return str(entry["name"])
        others = [other["name"] for i, other in enumerate(styles) if i != idx]
        final_name = project_styles_qml.unique_style_name(others, value)
        if final_name != entry["name"]:
            entry["name"] = final_name
            self._persist_after_style_change()
        return final_name

    @Slot(int, result=bool)
    def deleteBaseStyle(self, index: int) -> bool:
        styles = self._ensure_project_styles()
        idx = int(index)
        if not (0 <= idx < len(styles)):
            return False
        styles.pop(idx)
        self._project_styles_message = ""
        self._persist_after_style_change()
        return True

    @Slot(result=int)
    def cleanUnusedBaseStyles(self) -> int:
        styles = self._ensure_project_styles()
        if not styles:
            return 0
        tree = self._style_tree()
        unused = {node.base_index for node in tree.nodes if node.total_count == 0}
        if not unused:
            self._project_styles_message = QCoreApplication.translate(
                "FontStyleManager", "Every project style still has blocks."
            )
            self._emit_project_styles()
            return 0
        self._project_styles = [
            entry for idx, entry in enumerate(styles) if idx not in unused
        ]
        self._project_styles_message = QCoreApplication.translate(
            "FontStyleManager", "Removed %1 unused project style(s)."
        ).replace("%1", str(len(unused)))
        self._persist_after_style_change()
        return len(unused)

    def _find_variant(self, base_index: int, variant_key: str):
        tree = self._style_tree()
        for node in tree.nodes:
            if node.base_index != int(base_index):
                continue
            for variant in node.variants:
                if _variant_key_text(variant.key) == str(variant_key):
                    return node, variant
        return None, None

    @Slot(int, str, "QVariantMap", result=bool)
    def applyVariantStyle(self, base_index: int, variant_key: str, patch) -> bool:
        node, variant = self._find_variant(base_index, variant_key)
        if node is None or variant is None:
            return False
        rep = self._variant_representative(node, variant)
        changed = self._patch_changed(rep, patch)
        if not changed:
            return False
        changes = project_styles_qml.build_variant_changes(
            self._style_blocks(), variant.blocks, changed
        )
        self._project_styles_message = ""
        return self._apply_style_changes(
            changes,
            label=QCoreApplication.translate("StyleDetail", "Edit variant style"),
        )

    @Slot(int, str, result=bool)
    def resetVariantToBase(self, base_index: int, variant_key: str) -> bool:
        node, variant = self._find_variant(base_index, variant_key)
        if node is None or variant is None:
            return False
        changed = {}
        for fname in variant.overrides:
            if fname in ("font_family", "vertical"):
                continue
            changed[fname] = project_styles_qml.copy_value(
                getattr(node.fontformat, fname)
            )
        if not changed:
            return False
        changes = project_styles_qml.build_variant_changes(
            self._style_blocks(), variant.blocks, changed
        )
        self._project_styles_message = ""
        return self._apply_style_changes(
            changes,
            label=QCoreApplication.translate("StyleDetail", "Reset variant to base"),
        )

    def _find_ungrouped(self, signature: str):
        tree = self._style_tree()
        for entry in tree.ungrouped:
            if entry.signature == str(signature):
                return entry
        return None

    @Slot(str, "QVariantMap", result=bool)
    def applyUngroupedStyle(self, signature: str, patch) -> bool:
        entry = self._find_ungrouped(signature)
        if entry is None:
            return False
        rep = entry.fontformat
        changed = self._patch_changed(rep, patch)
        if not changed:
            return False
        new_ffmt = project_styles_qml.apply_changed(rep, changed)
        changes = project_styles_qml.build_signature_changes(
            self._style_blocks(), entry.signature, new_ffmt
        )
        self._project_styles_message = ""
        return self._apply_style_changes(
            changes,
            label=QCoreApplication.translate("StyleDetail", "Batch edit font style"),
        )

    @Slot(str, result=bool)
    def promoteUngroupedStyle(self, signature: str) -> bool:
        entry = self._find_ungrouped(signature)
        if entry is None:
            return False
        styles = self._ensure_project_styles()
        ident = project_styles_qml.identity(entry.fontformat)
        if any(
            project_styles_qml.identity(other["fontformat"]) == ident
            for other in styles
        ):
            self._project_styles_message = QCoreApplication.translate(
                "StyleDetail",
                "A base style with this font and orientation already exists.",
            )
            self._emit_project_styles()
            return False
        names = [other["name"] for other in styles]
        name = project_styles_qml.unique_style_name(
            names, entry.fontformat.font_family or "Style"
        )
        styles.append({"name": name, "fontformat": entry.fontformat.deepcopy()})
        self._project_styles_message = ""
        self._persist_after_style_change()
        return True

    # ── global library bridge ─────────────────────────────────

    @Slot(int, bool, result=str)
    def addBaseStyleToLibrary(self, index: int, overwrite: bool = False) -> str:
        styles = self._ensure_project_styles()
        idx = int(index)
        if not (0 <= idx < len(styles)):
            return ""
        entry = styles[idx]
        self._ensure_global_styles_loaded()
        existing = next(
            (
                item
                for item in self._global_styles
                if item["name"] == entry["name"]
            ),
            None,
        )
        if existing is not None and not bool(overwrite):
            return "exists"
        if existing is not None:
            existing["fontformat"] = entry["fontformat"].deepcopy()
        else:
            names = [item["name"] for item in self._global_styles]
            name = global_styles_qml.unique_name(names, entry["name"])
            self._global_styles.append(
                {"name": name, "fontformat": entry["fontformat"].deepcopy()}
            )
        self._save_global_styles()
        return "ok"

    @Slot(int, bool, result=str)
    def copyLibraryStyleToProject(
        self, global_index: int, overwrite: bool = False
    ) -> str:
        self._ensure_global_styles_loaded()
        gidx = int(global_index)
        if not (0 <= gidx < len(self._global_styles)):
            return ""
        source = self._global_styles[gidx]
        styles = self._ensure_project_styles()
        ident = project_styles_qml.identity(source["fontformat"])
        existing = next(
            (
                item
                for item in styles
                if project_styles_qml.identity(item["fontformat"]) == ident
            ),
            None,
        )
        if existing is not None and not bool(overwrite):
            return "exists"
        names = [item["name"] for item in styles if item is not existing]
        final_name = project_styles_qml.unique_style_name(names, source["name"])
        if existing is not None:
            existing["name"] = final_name
            existing["fontformat"] = source["fontformat"].deepcopy()
        else:
            styles.append(
                {
                    "name": final_name,
                    "fontformat": source["fontformat"].deepcopy(),
                }
            )
        self._project_styles_message = ""
        self._persist_after_style_change()
        return "ok"

    @Slot(str, int, result=bool)
    def navigateToStyleBlock(self, page_name: str, block_id: int) -> bool:
        pages = getattr(self, "_pages", []) or []
        for index, page in enumerate(pages):
            if page.name != str(page_name):
                continue
            self.selectPage(index)
            self.selectBlockOnly(int(block_id))
            return True
        return False

    # ── undo restoration hook ─────────────────────────────────

    def restore_style_snapshots(
        self, snapshots: list[tuple], *, use_before: bool
    ) -> None:
        styles = self._ensure_project_styles()
        for snapshot in snapshots or []:
            index, before, after = snapshot
            snap = before if use_before else after
            if not (0 <= int(index) < len(styles)):
                continue
            styles[int(index)]["name"] = snap["name"]
            styles[int(index)]["fontformat"] = snap["fontformat"].deepcopy()
        payload = getattr(self, "_project_json", None)
        if isinstance(payload, dict):
            payload["base_styles"] = project_styles_qml.serialize_base_styles(styles)
        mark_unsaved = getattr(self, "_mark_unsaved", None)
        if callable(mark_unsaved):
            mark_unsaved()
        self._emit_project_styles()
