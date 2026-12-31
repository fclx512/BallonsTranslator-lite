pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

// Font Style Manager — global library templates + project base styles with
// derived variants + ungrouped block signatures.  Global library remains a
// pure template store; only explicit project operations apply parameters to
// blocks, all through MainWindow's undo-able style commands.
ApplicationWindow {
    id: window

    objectName: "fontStyleManagerWindow"
    visible: false
    width: 900
    height: 640
    minimumWidth: 760
    minimumHeight: 500
    title: qsTranslate("TitleBar", "Font Style Manager")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property var styleTreeData: ({ "nodes": [], "ungrouped": [] })
    property string selectedKey: ""
    property string mode: ""
    property int globalIndex: -1
    property int baseIndex: -1
    property string variantKey: ""
    property string signature: ""
    property var draft: ({})
    property var currentData: ({})
    property var blockChips: []
    property bool draftDirty: false
    property string statusText: ""
    property string pendingAction: ""
    property var expandedBases: ({})

    function fieldKeys() {
        return [
            "fontFamily", "fontSize", "vertical", "alignment", "fontWeight",
            "italic", "underline", "strikeout", "textColor", "strokeWidth",
            "strokeColor", "opacity", "lineSpacing", "letterSpacing"
        ]
    }

    function buildPatch() {
        var patch = {}
        var keys = fieldKeys()
        for (var i = 0; i < keys.length; i++) {
            if (window.draft[keys[i]] !== undefined)
                patch[keys[i]] = window.draft[keys[i]]
        }
        return patch
    }

    function refreshTree() {
        window.styleTreeData = MainWindow.projectStyleTree
    }

    function findNode(baseIndex) {
        var nodes = window.styleTreeData.nodes || []
        for (var i = 0; i < nodes.length; i++) {
            if (Number(nodes[i].baseIndex) === Number(baseIndex))
                return nodes[i]
        }
        return null
    }

    function findVariant(node, key) {
        if (node === null)
            return null
        var variants = node.variants || []
        for (var i = 0; i < variants.length; i++) {
            if (String(variants[i].variantKey) === String(key))
                return variants[i]
        }
        return null
    }

    function findUngrouped(signature) {
        var items = window.styleTreeData.ungrouped || []
        for (var i = 0; i < items.length; i++) {
            if (String(items[i].signature) === String(signature))
                return items[i]
        }
        return null
    }

    function blockChipsFor(blocks) {
        var chips = []
        for (var i = 0; i < (blocks || []).length; i++) {
            var item = blocks[i]
            chips.push({
                "page": String(item.page || ""),
                "styleCount": Number(item.count || 0),
                "blockId": Number(item.blockId)
            })
        }
        return chips
    }

    function toggleBaseExpanded(baseIndex) {
        var key = String(baseIndex)
        var next = {}
        for (var k in window.expandedBases) {
            if (window.expandedBases[k])
                next[k] = true
        }
        if (next[key])
            delete next[key]
        else
            next[key] = true
        window.expandedBases = next
        window.rebuildRows()
    }

    function rebuildRows() {
        styleRows.clear()
        var nodes = (window.styleTreeData.nodes || []).slice()
        nodes.sort(function(a, b) {
            const countDiff = Number(b.count || 0) - Number(a.count || 0)
            return countDiff !== 0 ? countDiff : Number(a.baseIndex) - Number(b.baseIndex)
        })
        if (nodes.length > 0) {
            styleRows.append({
                "rowType": "section",
                "rowKey": "section:project",
                "styleName": qsTranslate("StyleTreeWidget", "Project Styles"),
                "summary": "",
                "styleCount": nodes.length,
                "globalIndex": -1,
                "baseIndex": -1,
                "variantKey": "",
                "signature": "",
                "tag": "",
                "expanded": false,
                "hasVariants": false,
                "fgColor": "",
                "strokeColor": "",
                "hasStroke": false
            })
        }
        for (var n = 0; n < nodes.length; n++) {
            var node = nodes[n]
            var nodeFields = node.fields || {}
            var variants = node.variants || []
            var expanded = !!window.expandedBases[String(node.baseIndex)]
            styleRows.append({
                "rowType": "base",
                "rowKey": "base:" + Number(node.baseIndex),
                "globalIndex": -1,
                "baseIndex": Number(node.baseIndex),
                "variantKey": "",
                "signature": "",
                "styleName": String(node.name || ""),
                "summary": String(node.summary || ""),
                "styleCount": Number(node.count || 0),
                "tag": "",
                "expanded": expanded,
                "hasVariants": variants.length > 0,
                "fgColor": String(nodeFields.textColor || "#000000"),
                "strokeColor": String(nodeFields.strokeColor || "#000000"),
                "hasStroke": Number(nodeFields.strokeWidth || 0) > 0
            })
            if (!expanded)
                continue
            for (var v = 0; v < variants.length; v++) {
                var variant = variants[v]
                var variantFields = variant.fields || {}
                styleRows.append({
                    "rowType": "variant",
                    "rowKey": "variant:" + Number(node.baseIndex) + ":" + String(variant.variantKey),
                    "globalIndex": -1,
                    "baseIndex": Number(node.baseIndex),
                    "variantKey": String(variant.variantKey),
                    "signature": "",
                    "styleName": String(variant.overrideSummary || ""),
                    "summary": String(node.name || ""),
                    "styleCount": Number(variant.count || 0),
                    "tag": "",
                    "expanded": false,
                    "hasVariants": false,
                    "fgColor": String(variantFields.textColor || nodeFields.textColor || "#000000"),
                    "strokeColor": String(variantFields.strokeColor || nodeFields.strokeColor || "#000000"),
                    "hasStroke": Number(variantFields.strokeWidth || nodeFields.strokeWidth || 0) > 0
                })
            }
        }
        var ungrouped = window.styleTreeData.ungrouped || []
        if (ungrouped.length > 0) {
            styleRows.append({
                "rowType": "section",
                "rowKey": "section:ungrouped",
                "styleName": qsTranslate("FontStyleManager", "Ungrouped"),
                "summary": "",
                "styleCount": ungrouped.length,
                "globalIndex": -1,
                "baseIndex": -1,
                "variantKey": "",
                "signature": "",
                "tag": "",
                "expanded": false,
                "hasVariants": false,
                "fgColor": "",
                "strokeColor": "",
                "hasStroke": false
            })
        }
        for (var u = 0; u < ungrouped.length; u++) {
            var entry = ungrouped[u]
            var entryName = String(entry.name || "")
            if (entry.fontSize !== undefined && entryName.indexOf("px") < 0)
                entryName += " " + String(Math.round(Number(entry.fontSize))) + "px"
            styleRows.append({
                "rowType": "sig",
                "rowKey": "sig:" + String(entry.signature),
                "globalIndex": -1,
                "baseIndex": -1,
                "variantKey": "",
                "signature": String(entry.signature),
                "styleName": entryName,
                "summary": String(entry.summary || ""),
                "styleCount": Number(entry.count || 0),
                "tag": "",
                "expanded": false,
                "hasVariants": false,
                "fgColor": String(entry.textColor || "#000000"),
                "strokeColor": String(entry.strokeColor || "#000000"),
                "hasStroke": Number(entry.strokeWidth || 0) > 0
            })
        }
        var styles = MainWindow.globalStyles
        if (styles.length > 0) {
            styleRows.append({
                "rowType": "section",
                "rowKey": "section:global",
                "styleName": qsTranslate("StyleTreeWidget", "Global Style Library"),
                "summary": "",
                "styleCount": styles.length,
                "globalIndex": 0,
                "baseIndex": -1,
                "variantKey": "",
                "signature": "",
                "tag": "",
                "expanded": false,
                "hasVariants": false,
                "fgColor": "",
                "strokeColor": "",
                "hasStroke": false
            })
            for (var i = 0; i < styles.length; i++) {
                var style = styles[i]
                styleRows.append({
                    "rowType": "global",
                    "rowKey": "global:" + String(style.name || ""),
                    "globalIndex": i,
                    "baseIndex": -1,
                    "variantKey": "",
                    "signature": "",
                    "styleName": String(style.name || ""),
                    "summary": String(style.summary || ""),
                    "styleCount": 0,
                    "tag": qsTranslate("StyleTreeWidget", "Template"),
                    "expanded": false,
                    "hasVariants": false,
                    "fgColor": String(style.textColor || "#000000"),
                    "strokeColor": String(style.strokeColor || "#000000"),
                    "hasStroke": Number(style.strokeWidth || 0) > 0
                })
            }
        }
        var keep = window.selectedKey
        var target = -1
        for (var r = 0; r < styleRows.count; r++) {
            if (styleRows.get(r).rowKey === keep) {
                target = r
                break
            }
        }
        if (target < 0 && keep.indexOf("variant:") === 0) {
            var baseKey = "base:" + keep.split(":")[1]
            for (var q = 0; q < styleRows.count; q++) {
                if (styleRows.get(q).rowKey === baseKey) {
                    target = q
                    break
                }
            }
        }
        if (target < 0)
            target = preferredRowIndex()
        if (target >= 0)
            window.selectRow(target, true)
        else
            window.clearSelection()
    }

    function preferredRowIndex() {
        var usedProject = -1
        var anyProject = -1
        var anyGlobal = -1
        for (var r = 0; r < styleRows.count; r++) {
            var row = styleRows.get(r)
            if (row.rowType === "base" || row.rowType === "sig") {
                if (anyProject < 0)
                    anyProject = r
                if (usedProject < 0 && Number(row.styleCount) > 0)
                    usedProject = r
            } else if (row.rowType === "global" && anyGlobal < 0) {
                anyGlobal = r
            }
        }
        if (usedProject >= 0)
            return usedProject
        if (anyProject >= 0)
            return anyProject
        return anyGlobal
    }

    function clearSelection() {
        window.selectedKey = ""
        window.mode = ""
        window.globalIndex = -1
        window.baseIndex = -1
        window.variantKey = ""
        window.signature = ""
        window.draft = {}
        window.currentData = {}
        window.blockChips = []
        window.draftDirty = false
    }

    function selectKey(key) {
        for (var r = 0; r < styleRows.count; r++) {
            if (styleRows.get(r).rowKey === key) {
                window.selectRow(r, true)
                return true
            }
        }
        window.clearSelection()
        return false
    }

    function selectBaseByIdentity(family, vertical) {
        var nodes = window.styleTreeData.nodes || []
        for (var n = 0; n < nodes.length; n++) {
            var fields = nodes[n].fields || {}
            if (String(fields.fontFamily || "") === String(family || "")
                    && !!fields.vertical === !!vertical) {
                if (window.selectKey("base:" + Number(nodes[n].baseIndex)))
                    return true
            }
        }
        return false
    }

    function selectRow(index, force) {
        if (index < 0 || index >= styleRows.count)
            return
        var row = styleRows.get(index)
        if (row.rowType === "section")
            return
        if (!force && window.selectedKey === row.rowKey && window.mode === row.rowType)
            return
        window.selectedKey = row.rowKey
        window.statusText = ""
        window.draftDirty = false
        var keys = fieldKeys()
        if (row.rowType === "global") {
            var styles = MainWindow.globalStyles
            var gi = Number(row.globalIndex)
            if (gi < 0 || gi >= styles.length)
                return
            var style = styles[gi]
            window.mode = "global"
            window.globalIndex = gi
            window.baseIndex = -1
            window.variantKey = ""
            window.signature = ""
            window.currentData = style
            var fields = {}
            for (var i = 0; i < keys.length; i++) {
                if (style[keys[i]] !== undefined)
                    fields[keys[i]] = style[keys[i]]
            }
            window.draft = fields
            window.blockChips = []
        } else if (row.rowType === "base") {
            var node = findNode(row.baseIndex)
            if (node === null)
                return
            window.mode = "base"
            window.globalIndex = -1
            window.baseIndex = Number(node.baseIndex)
            window.variantKey = ""
            window.signature = ""
            window.currentData = node
            window.draft = Object.assign({}, node.fields || {})
            window.blockChips = blockChipsFor(node.pureBlocks || [])
        } else if (row.rowType === "variant") {
            var vnode = findNode(row.baseIndex)
            var variant = findVariant(vnode, row.variantKey)
            if (variant === null)
                return
            window.mode = "variant"
            window.globalIndex = -1
            window.baseIndex = Number(row.baseIndex)
            window.variantKey = String(row.variantKey)
            window.signature = ""
            window.currentData = variant
            window.draft = {}
            for (var j = 0; j < keys.length; j++) {
                if (variant[keys[j]] !== undefined)
                    window.draft[keys[j]] = variant[keys[j]]
            }
            window.blockChips = blockChipsFor(variant.blocks || [])
        } else if (row.rowType === "sig") {
            var entry = findUngrouped(row.signature)
            if (entry === null)
                return
            window.mode = "sig"
            window.globalIndex = -1
            window.baseIndex = -1
            window.variantKey = ""
            window.signature = String(row.signature)
            window.currentData = entry
            window.draft = {}
            for (var k = 0; k < keys.length; k++) {
                if (entry[keys[k]] !== undefined)
                    window.draft[keys[k]] = entry[keys[k]]
            }
            window.blockChips = blockChipsFor(entry.blocks || [])
        }
    }

    function refreshFromController() {
        var keep = window.selectedKey
        window.refreshTree()
        window.rebuildRows()
        if (keep.length > 0)
            window.selectKey(keep)
    }

    function onFieldEdited(key, value) {
        var updated = Object.assign({}, window.draft)
        updated[key] = value
        window.draft = updated
        if (window.mode === "global") {
            var p = {}
            p[key] = value
            MainWindow.updateGlobalStyle(window.globalIndex, p)
        } else {
            window.draftDirty = true
            window.statusText = ""
        }
    }

    function applyProjectChanges() {
        if (!window.draftDirty)
            return
        var patch = buildPatch()
        var ok = false
        if (window.mode === "base") {
            var keepIdx = window.baseIndex
            ok = MainWindow.applyBaseStyle(keepIdx, patch)
            window.refreshTree()
            window.rebuildRows()
            window.selectKey("base:" + keepIdx)
        } else if (window.mode === "variant") {
            var baseIdx = window.baseIndex
            var vkey = window.variantKey
            ok = MainWindow.applyVariantStyle(baseIdx, vkey, patch)
            window.refreshTree()
            window.rebuildRows()
            window.selectKey("base:" + baseIdx)
        } else if (window.mode === "sig") {
            var family = String(window.draft.fontFamily || "")
            var vertical = !!window.draft.vertical
            var sig = window.signature
            ok = MainWindow.applyUngroupedStyle(sig, patch)
            window.refreshTree()
            window.rebuildRows()
            if (!window.selectKey("sig:" + sig))
                window.selectBaseByIdentity(family, vertical)
        }
        if (!ok)
            window.statusText = MainWindow.projectStylesMessage
        window.draftDirty = false
    }

    function hintText() {
        if (window.mode === "global")
            return qsTranslate("StyleDetail", "Global style — template only; copy it into the project to apply")
        if (window.mode === "base")
            return qsTranslate("StyleDetail", "Base style edits flatten changed parameters onto every block of this style; per-block overrides survive.")
        if (window.mode === "variant")
            return qsTranslate("StyleDetail", "Variant edits only this variant's blocks; Reset to Base writes base values back.")
        if (window.mode === "sig")
            return qsTranslate("StyleDetail", "Ungrouped signature — Apply replaces all matched blocks; Promote creates a base style.")
        return ""
    }

    function summaryLine() {
        if (window.mode === "variant")
            return String(window.currentData.overrideSummary || "")
        if (window.mode === "sig")
            return qsTranslate("StyleDetail", "Signature %1").replace("%1", window.signature)
        return String(window.draft.summary || "")
    }

    function renameGlobalStyleField(newValue) {
        var finalName = MainWindow.renameGlobalStyle(window.globalIndex, newValue)
        window.selectedKey = "global:" + String(finalName)
        window.refreshFromController()
    }

    function renameBaseStyleField(newValue) {
        var baseIdx = window.baseIndex
        MainWindow.renameBaseStyle(baseIdx, newValue)
        window.selectedKey = "base:" + Number(baseIdx)
        window.refreshFromController()
    }

    function copyGlobalToProject() {
        var res = MainWindow.copyLibraryStyleToProject(window.globalIndex, false)
        if (res === "exists") {
            window.pendingAction = "copy"
            overwriteDialog.open()
        } else if (res === "ok") {
            window.statusText = ""
            window.refreshFromController()
        }
    }

    function addBaseToLibrary() {
        var res = MainWindow.addBaseStyleToLibrary(window.baseIndex, false)
        if (res === "exists") {
            window.pendingAction = "add"
            overwriteDialog.open()
        } else if (res === "ok") {
            window.statusText = ""
            window.refreshFromController()
        }
    }

    function unusedBaseCount() {
        var nodes = window.styleTreeData.nodes || []
        var count = 0
        for (var i = 0; i < nodes.length; i++) {
            if (Number(nodes[i].count || 0) === 0)
                count += 1
        }
        return count
    }

    function requestCleanUnused() {
        if (unusedBaseCount() === 0)
            MainWindow.cleanUnusedBaseStyles()
        else
            cleanConfirmDialog.open()
    }

    function deleteSelected() {
        if (window.mode === "global") {
            MainWindow.deleteGlobalStyle(window.globalIndex)
            window.clearSelection()
            window.refreshFromController()
        } else if (window.mode === "base") {
            MainWindow.deleteBaseStyle(window.baseIndex)
            window.clearSelection()
            window.refreshFromController()
        }
    }

    function resetVariant() {
        var baseIdx = window.baseIndex
        var vkey = window.variantKey
        if (MainWindow.resetVariantToBase(baseIdx, vkey)) {
            window.refreshTree()
            window.rebuildRows()
            window.selectKey("base:" + baseIdx)
        } else {
            window.statusText = MainWindow.projectStylesMessage
        }
    }

    function promoteUngrouped() {
        if (MainWindow.promoteUngroupedStyle(window.signature)) {
            window.refreshTree()
            window.rebuildRows()
        } else {
            window.statusText = MainWindow.projectStylesMessage
        }
    }

    Component.onCompleted: {
        MainWindow.reloadGlobalStyles()
        window.refreshTree()
        window.rebuildRows()
    }
    onVisibleChanged: {
        if (visible) {
            MainWindow.reloadGlobalStyles()
            window.refreshFromController()
            window.statusText = ""
        }
    }

    Connections {
        target: MainWindow
        function onGlobalStylesChanged() {
            if (window.mode === "global" && window.globalIndex >= 0) {
                var styles = MainWindow.globalStyles
                if (window.globalIndex < styles.length) {
                    window.selectedKey = "global:" + String(styles[window.globalIndex].name || "")
                }
            }
            window.rebuildRows()
        }
        function onProjectStylesChanged() {
            window.refreshTree()
            window.rebuildRows()
        }
    }

    ListModel { id: styleRows }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.space3

            // ── left: global library / project styles / ungrouped ──
            ColumnLayout {
                Layout.fillWidth: false
                Layout.preferredWidth: 280
                Layout.maximumWidth: 280
                Layout.fillHeight: true
                spacing: Theme.space2

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: Theme.bgRecessed
                    radius: Theme.radiusMd
                    border.width: 1
                    border.color: Theme.border
                    clip: true

                    ListView {
                        id: styleList
                        objectName: "fontStyleList"
                        anchors.fill: parent
                        anchors.margins: Theme.space1
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        spacing: Theme.space1
                        model: styleRows

                        delegate: Rectangle {
                            id: styleRow
                            required property int index
                            required property string rowType
                            required property string rowKey
                            required property string styleName
                            required property string summary
                            required property int styleCount
                            required property int globalIndex
                            required property int baseIndex
                            required property string variantKey
                            required property string signature
                            required property string tag
                            required property bool expanded
                            required property bool hasVariants
                            required property string fgColor
                            required property string strokeColor
                            required property bool hasStroke

                            readonly property bool isSection: rowType === "section"
                            readonly property bool canExpand: rowType === "base" && hasVariants

                            width: styleList.width
                            height: isSection
                                    ? Theme.controlHeight - Theme.space1
                                    : Theme.controlHeight + Theme.space2 + (rowType === "variant" ? 0 : Theme.spaceHalf)
                            radius: Theme.radiusSm
                            color: isSection
                                   ? Theme.bgRecessed
                                   : (window.selectedKey === rowKey
                                      ? Theme.accentSelected : Theme.bgCard)
                            border.width: isSection ? 0 : 1
                            border.color: window.selectedKey === rowKey
                                          ? Theme.accent : Theme.border

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.space1
                                anchors.rightMargin: Theme.space2
                                anchors.topMargin: Theme.spaceHalf
                                anchors.bottomMargin: Theme.spaceHalf
                                spacing: Theme.space1

                                Item {
                                    visible: !styleRow.isSection
                                    Layout.preferredWidth: styleRow.canExpand ? 14 : 0
                                    Layout.preferredHeight: 14

                                    Text {
                                        anchors.centerIn: parent
                                        text: styleRow.expanded ? "▾" : "▸"
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textSecondary
                                    }
                                }
                                Rectangle {
                                    visible: !styleRow.isSection
                                    Layout.preferredWidth: 14
                                    Layout.preferredHeight: 14
                                    radius: 3
                                    color: styleRow.hasStroke ? styleRow.strokeColor : styleRow.fgColor
                                    border.width: styleRow.hasStroke ? 0 : 1
                                    border.color: Theme.border

                                    Rectangle {
                                        visible: styleRow.hasStroke
                                        anchors.centerIn: parent
                                        width: 7
                                        height: 7
                                        radius: 2
                                        color: styleRow.fgColor
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme.space1

                                        Text {
                                            Layout.fillWidth: true
                                            text: styleRow.styleName
                                            font.family: Theme.fontFamily
                                            font.pixelSize: styleRow.isSection
                                                            ? Theme.fontSizeSmall : Theme.fontSizeBody
                                            font.weight: styleRow.isSection
                                                         ? Font.DemiBold : Font.DemiBold
                                            color: styleRow.isSection
                                                   ? Theme.textSecondary : Theme.textPrimary
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            visible: !styleRow.isSection && styleRow.tag.length > 0
                                            text: styleRow.tag
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.accent
                                        }
                                        Text {
                                            visible: !styleRow.isSection && styleRow.tag.length === 0
                                            text: String(styleRow.styleCount)
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.textSecondary
                                        }
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        visible: !styleRow.isSection && styleRow.summary.length > 0
                                        text: styleRow.summary
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textSecondary
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                enabled: !styleRow.isSection
                                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                onClicked: function(mouse) {
                                    if (styleRow.canExpand && mouse.x <= Theme.space4 + 6) {
                                        window.toggleBaseExpanded(styleRow.baseIndex)
                                        return
                                    }
                                    window.selectRow(styleRow.index, true)
                                }
                            }
                        }
                    }
                }
                AppButton {
                    objectName: "fontStyleNewButton"
                    Layout.fillWidth: true
                    variant: "ghost"
                    text: qsTranslate("FontStyleManager", "New Library Style")
                    tip: qsTranslate("FontStyleManager", "Create a new style in the global style library")
                    onClicked: {
                        var idx = MainWindow.newGlobalStyle()
                        var styles = MainWindow.globalStyles
                        var newName = idx >= 0 && idx < styles.length
                                      ? String(styles[idx].name || "") : ""
                        window.refreshTree()
                        window.rebuildRows()
                        window.selectKey("global:" + newName)
                    }
                }
                AppButton {
                    objectName: "fontStyleCleanButton"
                    Layout.fillWidth: true
                    variant: "ghost"
                    text: qsTranslate("FontStyleManager", "Clean Unused Styles")
                    tip: qsTranslate("FontStyleManager", "Delete project styles that no text block uses any more")
                    onClicked: window.requestCleanUnused()
                }
            }

            // ── right: selected style detail ──────────────────
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.space2

                Text {
                    Layout.fillWidth: true
                    visible: window.mode.length === 0
                    text: qsTranslate("StyleDetail", "Select a style on the left to edit it")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textMuted
                }
                Text {
                    Layout.fillWidth: true
                    visible: window.mode.length > 0
                    text: window.hintText()
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                }
                Text {
                    Layout.fillWidth: true
                    visible: window.mode.length > 0 && window.summaryLine().length > 0
                    text: window.summaryLine()
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textMuted
                    elide: Text.ElideRight
                }

                ScrollView {
                    id: detailScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    enabled: window.mode.length > 0

                    ColumnLayout {
                        width: detailScroll.availableWidth
                        spacing: Theme.space2

                        Text {
                            visible: window.mode === "global" || window.mode === "base"
                            text: qsTranslate("StyleDetail", "Base style name")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        AppTextField {
                            objectName: "fontStyleNameField"
                            Layout.fillWidth: true
                            visible: window.mode === "global" || window.mode === "base"
                            fieldValue: window.mode === "global"
                                        ? String((MainWindow.globalStyles[window.globalIndex] || {}).name || "")
                                        : String((window.currentData || {}).name || "")
                            onEdited: function(newValue) {
                                if (window.mode === "global")
                                    window.renameGlobalStyleField(newValue)
                                else if (window.mode === "base")
                                    window.renameBaseStyleField(newValue)
                            }
                        }

                        StyleFieldsForm {
                            Layout.fillWidth: true
                            visible: window.mode.length > 0
                            fields: window.draft
                            onFieldEdited: function(key, value) {
                                window.onFieldEdited(key, value)
                            }
                        }

                        Text {
                            visible: window.blockChips.length > 0
                            text: qsTranslate("StyleDetail", "Blocks")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        Flow {
                            Layout.fillWidth: true
                            Layout.preferredHeight: implicitHeight
                            visible: window.blockChips.length > 0
                            spacing: Theme.space1
                            Repeater {
                                model: window.blockChips
                                delegate: AppButton {
                                    required property var modelData
                                    text: String(modelData.page) + " (" + String(modelData.count) + ")"
                                    onClicked: MainWindow.navigateToStyleBlock(
                                        String(modelData.page), Number(modelData.blockId)
                                    )
                                }
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2
                    visible: window.mode.length > 0

                    AppButton {
                        objectName: "fontStyleApplyButton"
                        visible: window.mode === "base" || window.mode === "variant" || window.mode === "sig"
                        enabled: window.draftDirty
                        variant: "primary"
                        text: qsTranslate("StyleDetail", "Apply Changes")
                        onClicked: window.applyProjectChanges()
                    }
                    AppButton {
                        objectName: "fontStyleResetButton"
                        visible: window.mode === "variant"
                        text: qsTranslate("StyleDetail", "Reset to Base")
                        onClicked: window.resetVariant()
                    }
                    AppButton {
                        objectName: "fontStylePromoteButton"
                        visible: window.mode === "sig"
                        text: qsTranslate("StyleDetail", "Promote to Base Style")
                        onClicked: window.promoteUngrouped()
                    }
                    AppButton {
                        objectName: "fontStyleAddToLibraryButton"
                        visible: window.mode === "base"
                        text: qsTranslate("StyleDetail", "Add to Library")
                        onClicked: window.addBaseToLibrary()
                    }
                    AppButton {
                        objectName: "fontStyleCopyToProjectButton"
                        visible: window.mode === "global"
                        text: qsTranslate("StyleDetail", "Copy to Project")
                        onClicked: window.copyGlobalToProject()
                    }
                    AppButton {
                        objectName: "fontStyleDuplicateButton"
                        visible: window.mode === "global" && window.globalIndex >= 0
                        text: qsTranslate("Canvas", "Copy")
                        onClicked: {
                            var idx = MainWindow.duplicateGlobalStyle(window.globalIndex)
                            var styles = MainWindow.globalStyles
                            var dupName = idx >= 0 && idx < styles.length
                                          ? String(styles[idx].name || "") : ""
                            window.refreshTree()
                            window.rebuildRows()
                            window.selectKey("global:" + dupName)
                        }
                    }
                    Item { Layout.fillWidth: true }
                }
            }
        }

        Text {
            objectName: "fontStyleMessage"
            Layout.fillWidth: true
            visible: window.statusText.length > 0
                     || MainWindow.globalStylesMessage.length > 0
                     || MainWindow.projectStylesMessage.length > 0
            text: window.statusText.length > 0
                  ? window.statusText
                  : (MainWindow.projectStylesMessage.length > 0
                     ? MainWindow.projectStylesMessage
                     : MainWindow.globalStylesMessage)
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            AppButton {
                objectName: "fontStyleDeleteButton"
                visible: window.mode === "global" || window.mode === "base"
                text: window.mode === "global"
                      ? qsTranslate("StyleDetail", "Delete from Library")
                      : qsTranslate("StyleDetail", "Delete Style")
                tip: window.mode === "global"
                     ? qsTranslate("StyleDetail", "Remove this entry from the global style library")
                     : qsTranslate("StyleDetail", "Delete base style")
                onClicked: deleteConfirmDialog.open()
            }
            Item { Layout.fillWidth: true }
        }
    }

    ConfirmDialog {
        id: deleteConfirmDialog
        dialogTitle: window.mode === "global"
                     ? qsTranslate("StyleDetail", "Delete from Library")
                     : qsTranslate("StyleDetail", "Delete Base Style")
        message: window.mode === "global"
                 ? qsTranslate("StyleDetail", "Remove this entry from the global style library")
                 : qsTranslate("StyleDetail", "Delete base style “%1”? No block parameters change; its blocks move to Ungrouped.")
                   .replace("%1", String((window.currentData || {}).name || ""))
        confirmText: qsTranslate("ConfigPanel", "Delete")
        cancelText: qsTranslate("ConfigPanel", "Cancel")
        onConfirmed: window.deleteSelected()
    }

    ConfirmDialog {
        id: cleanConfirmDialog
        dialogTitle: qsTranslate("FontStyleManager", "Clean Unused Styles")
        message: qsTranslate("StyleDetail", "Delete %1 unused project style(s)? No block parameters change; the styles just leave the list.")
                 .replace("%1", String(window.unusedBaseCount()))
        confirmText: qsTranslate("ConfigPanel", "Delete")
        cancelText: qsTranslate("ConfigPanel", "Cancel")
        onConfirmed: {
            MainWindow.cleanUnusedBaseStyles()
            window.refreshFromController()
        }
    }

    ConfirmDialog {
        id: overwriteDialog
        dialogTitle: window.pendingAction === "copy"
                     ? qsTranslate("StyleDetail", "Copy to Project")
                     : qsTranslate("StyleDetail", "Add to Library")
        message: window.pendingAction === "copy"
                 ? qsTranslate("StyleDetail", "A base style with the same font and orientation already exists in this project. Overwrite its parameters with the library style?")
                 : qsTranslate("StyleDetail", "A library style with this name already exists. Overwrite it with this base style?")
        confirmText: qsTranslate("StyleDetail", "Overwrite")
        cancelText: qsTranslate("ConfigPanel", "Cancel")
        onConfirmed: {
            if (window.pendingAction === "copy")
                MainWindow.copyLibraryStyleToProject(window.globalIndex, true)
            else if (window.pendingAction === "add")
                MainWindow.addBaseStyleToLibrary(window.baseIndex, true)
            window.pendingAction = ""
            window.refreshFromController()
        }
    }
}
