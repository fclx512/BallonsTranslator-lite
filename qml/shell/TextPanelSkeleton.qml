pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components" as Shared
import "components"
import "panels"

// Right-panel text/format editor: controls are bound to the selected block(s)
// through MainWindowController; multi-selection applies changes to every
// selected block.
Item {
    id: root

    objectName: "textPanelSkeleton"
    readonly property int railWidth: Theme.space8 - Theme.space1 // 28px PanelRail
    readonly property int railButton: Theme.controlHeightSm - Theme.spaceHalf // 26px
    readonly property Item windowActiveFocusItem: Window.activeFocusItem
    onWindowActiveFocusItemChanged: {
        if (railPopup.opened && root.activeRailPanel === "symbol")
            root.maybeCloseSymbolKeyboard()
    }

    // Local display controls backed by pcfg.show_source_text/show_trans_text.
    property bool showSource: MainWindow.showSourceText
    property bool showTranslation: MainWindow.showTranslationText
    property bool showStylePresets: true

    // Currently focused row editor (ListView delegates are created per block).
    property var sourceEditor: null
    property var translationEditor: null

    // Pending search-result focus request (MainWindowController drives it).
    property int pendingFocusBlockId: -1
    property string pendingFocusField: "translation"
    property int pendingFocusStart: 0
    property int pendingFocusEnd: 0
    property int pendingFocusAttempts: 0

    // Rail popups + legacy input assist.
    property string activeRailPanel: ""
    property int railAnchorY: Theme.space1
    property string railMessage: ""
    property bool symbolConvertEnabled: false
    property string lastFocusedTarget: "translation"
    property int translationCursor: 0
    property int translationSelectionStart: 0
    property int translationSelectionEnd: 0
    property string translationSelectedText: ""
    property int sourceCursor: 0
    property int sourceSelectionStart: 0
    property int sourceSelectionEnd: 0

    onVisibleChanged: {
        if (!visible)
            root.closeSymbolKeyboard()
    }

    function captureEditorSelection() {
        var te = root.translationEditor
        if (te && (te.activeFocus || te.selectedText.length > 0)) {
            root.translationCursor = te.cursorPosition
            root.translationSelectionStart = te.selectionStart
            root.translationSelectionEnd = te.selectionEnd
            root.translationSelectedText = te.selectedText
        }
        var se = root.sourceEditor
        if (se && (se.activeFocus || se.selectedText.length > 0)) {
            root.sourceCursor = se.cursorPosition
            root.sourceSelectionStart = se.selectionStart
            root.sourceSelectionEnd = se.selectionEnd
        }
    }

    function resetStoredSelection() {
        root.translationCursor = 0
        root.translationSelectionStart = 0
        root.translationSelectionEnd = 0
        root.translationSelectedText = ""
        root.sourceCursor = 0
        root.sourceSelectionStart = 0
        root.sourceSelectionEnd = 0
    }

    function findEditor(item, editorName, blockId) {
        if (!item)
            return null
        if (item.objectName === editorName && item.blockId === blockId)
            return item
        var children = item.children || []
        for (var i = 0; i < children.length; ++i) {
            var found = root.findEditor(children[i], editorName, blockId)
            if (found)
                return found
        }
        return null
    }

    function applyPendingSearchFocus() {
        if (root.pendingFocusBlockId < 0 || !root.visible)
            return
        var row = MainWindow.currentBlockRow(root.pendingFocusBlockId)
        if (row < 0) {
            root.pendingFocusBlockId = -1
            return
        }
        if (root.pendingFocusField === "source") {
            if (!MainWindow.showSourceText)
                MainWindow.setShowSourceText(true)
        } else {
            if (!MainWindow.showTranslationText)
                MainWindow.setShowTranslationText(true)
        }
        blockListView.positionViewAtIndex(row, ListView.Contain)
        blockListView.forceLayout()
        var editorName = root.pendingFocusField === "source"
                ? "sourceTextEditor" : "translationTextEditor"
        var editor = root.findEditor(blockListView.contentItem, editorName,
                                     root.pendingFocusBlockId)
        if (!editor || !editor.visible) {
            if (root.pendingFocusAttempts < 12) {
                root.pendingFocusAttempts += 1
                focusRetryTimer.restart()
            }
            return
        }
        root.pendingFocusBlockId = -1
        root.pendingFocusAttempts = 0
        if (root.pendingFocusField === "source") {
            root.sourceEditor = editor
            root.lastFocusedTarget = "source"
        } else {
            root.translationEditor = editor
            root.lastFocusedTarget = "translation"
        }
        editor.forceActiveFocus()
        var docLen = String(editor.text).length
        var start = Math.max(0, Math.min(docLen, root.pendingFocusStart))
        var end = Math.max(start, Math.min(docLen, root.pendingFocusEnd))
        editor.select(start, end)
        root.captureEditorSelection()
    }

    function requestSearchResultFocus() {
        root.pendingFocusBlockId = MainWindow.searchResultFocusBlockId
        root.pendingFocusField = MainWindow.searchResultFocusField
        root.pendingFocusStart = MainWindow.searchResultFocusStart
        root.pendingFocusEnd = MainWindow.searchResultFocusEnd
        root.pendingFocusAttempts = 0
        root.applyPendingSearchFocus()
    }

    function requestEditorFocus(blockId, field) {
        root.pendingFocusBlockId = blockId
        root.pendingFocusField = field
        root.pendingFocusStart = 0
        root.pendingFocusEnd = 0
        root.pendingFocusAttempts = 0
        root.applyPendingSearchFocus()
    }

    function railTitle(key) {
        if (key === "symbol")
            return qsTranslate("FontFormatPanel", "Soft Keyboard")
        if (key === "convert")
            return qsTranslate("FontFormatPanel", "Auto Symbol Conversion")
        if (key === "annotation")
            return qsTranslate("FontFormatPanel", "Annotations")
        if (key === "emphasis")
            return qsTranslate("FontFormatPanel", "Emphasis Marks")
        if (key === "effects" || key === "transform")
            return qsTranslate("FontFormatPanel", "Text Appearance")
        if (key === "bubble")
            return qsTranslate("FontFormatPanel", "Bubble")
        if (key === "history")
            return qsTranslate("FontFormatPanel", "History")
        return ""
    }

    function componentForKey(key) {
        if (key === "symbol") return symbolPanelComponent
        if (key === "convert") return convertPanelComponent
        if (key === "annotation") return rubyPanelComponent
        if (key === "emphasis") return emphasisPanelComponent
        if (key === "effects") return appearanceEffectsComponent
        if (key === "transform") return appearanceTransformComponent
        if (key === "bubble") return bubblePanelComponent
        if (key === "history") return historyPanelComponent
        return null
    }

    function openSymbolKeyboard() {
        if (railPopup.opened && root.activeRailPanel === "symbol")
            return
        root.openRailPanel("symbol", symbolRailButton)
    }

    function closeSymbolKeyboard() {
        if (railPopup.opened && root.activeRailPanel === "symbol")
            railPopup.close()
    }

    function focusInsideRailPopup(item) {
        var node = item
        while (node) {
            if (node === railPopup.contentItem || node === railPopup)
                return true
            node = node.parent
        }
        return false
    }

    function maybeCloseSymbolKeyboard() {
        if (!MainWindow.softKeyboardEnabled)
            return
        if (!(railPopup.opened && root.activeRailPanel === "symbol"))
            return
        var se = root.sourceEditor
        var te = root.translationEditor
        if ((se && se.activeFocus) || (te && te.activeFocus))
            return
        if (focusInsideRailPopup(Window.activeFocusItem))
            return
        railPopup.close()
    }

    function syncSoftKeyboardFor(target) {
        if (!MainWindow.softKeyboardEnabled || !root.visible)
            return
        if (MainWindow.softKeyboardSourceOnly && target !== "source")
            return
        root.openSymbolKeyboard()
    }

    function toggleTcy() {
        if (MainWindow.selectedBlockCount <= 0)
            return
        var enable = !MainWindow.selectedTcyEnabled
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var whole = true
            var start = 0
            var end = 0
            if (block.primary && root.translationSelectedText.length > 0) {
                start = root.translationSelectionStart
                end = root.translationSelectionEnd
                if (end > start && end <= String(block.translation).length)
                    whole = false
            }
            var result = panelOps.applyTcy(
                block.richText,
                block.translation,
                start,
                end,
                whole,
                enable
            )
            out.push(result.ok ? result.html : block.richText)
        }
        MainWindow.setSelectedRichTextList(out)
    }

    function performBackspace(target) {
        if (MainWindow.selectedBlockCount <= 0)
            return
        var isSource = target === "source"
        var editor = isSource ? root.sourceEditor : root.translationEditor
        var current = isSource ? MainWindow.selectedSourceText
                               : MainWindow.selectedTranslationText
        if (!current)
            return
        var start = isSource ? root.sourceSelectionStart : root.translationSelectionStart
        var end = isSource ? root.sourceSelectionEnd : root.translationSelectionEnd
        if (editor && editor.activeFocus) {
            start = editor.selectionStart
            end = editor.selectionEnd
        }
        if (end < start) {
            var swap = start
            start = end
            end = swap
        }
        if (start < 0 || end < 0 || start > current.length || end > current.length) {
            var cursor = editor ? editor.cursorPosition : current.length
            cursor = Math.max(0, Math.min(current.length, cursor))
            start = cursor
            end = cursor
        }
        var nextText
        var nextCursor
        if (end > start) {
            nextText = current.slice(0, start) + current.slice(end)
            nextCursor = start
        } else if (start > 0) {
            nextText = current.slice(0, start - 1) + current.slice(start)
            nextCursor = start - 1
        } else {
            return
        }
        if (isSource)
            MainWindow.setSelectedSourceText(nextText)
        else
            MainWindow.setSelectedTranslationText(nextText)
        if (editor) {
            editor.cursorPosition = nextCursor
            editor.deselect()
        }
        root.lastFocusedTarget = isSource ? "source" : "translation"
        root.railMessage = ""
    }

    function openRailPanel(key, anchor) {
        if (railPopup.opened && root.activeRailPanel === key) {
            railPopup.close()
            return
        }
        root.activeRailPanel = key
        root.railMessage = ""
        root.captureEditorSelection()
        panelLoader.sourceComponent = root.componentForKey(key)
        railPopup.panelKey = key
        var anchorY = Theme.space1
        if (anchor) {
            var point = anchor.mapToItem(root, 0, 0)
            anchorY = point.y
        }
        root.railAnchorY = anchorY
        railPopup.open()
    }

    function performInsert(text, target, mode) {
        if (MainWindow.selectedBlockCount <= 0) {
            root.railMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var insertText = String(text === null || text === undefined ? "" : text)
        var isSource = target === "source"
        var editor = isSource ? root.sourceEditor : root.translationEditor
        var current = isSource ? MainWindow.selectedSourceText
                               : MainWindow.selectedTranslationText
        var nextText = current
        var nextCursor = current.length
        if (mode === "replace") {
            nextText = insertText
            nextCursor = insertText.length
        } else if (mode === "append") {
            nextText = current + insertText
            nextCursor = nextText.length
        } else {
            var start = isSource ? root.sourceSelectionStart : root.translationSelectionStart
            var end = isSource ? root.sourceSelectionEnd : root.translationSelectionEnd
            if (editor && editor.activeFocus) {
                start = editor.selectionStart
                end = editor.selectionEnd
                if (end < start) {
                    var swap = start
                    start = end
                    end = swap
                }
            }
            if (start < 0 || end < start || end > current.length) {
                var cursor = editor ? editor.cursorPosition : current.length
                cursor = Math.max(0, Math.min(current.length, cursor))
                start = cursor
                end = cursor
            }
            nextText = current.slice(0, start) + insertText + current.slice(end)
            nextCursor = start + insertText.length
        }
        if (isSource) {
            MainWindow.setSelectedSourceText(nextText)
        } else {
            MainWindow.setSelectedTranslationText(nextText)
        }
        if (editor) {
            editor.cursorPosition = nextCursor
            editor.deselect()
        }
        root.lastFocusedTarget = isSource ? "source" : "translation"
        root.railMessage = qsTranslate("TextPanel", "Inserted")
    }

    function indexOfNumber(options, value) {
        for (var i = 0; i < options.length; ++i) {
            if (Math.abs(parseFloat(options[i]) - value) < 0.005)
                return i
        }
        return 0
    }

    function numberOptions(base, value) {
        var options = []
        for (var i = 0; i < base.length; ++i) {
            var item = String(Number(base[i]))
            if (options.indexOf(item) < 0)
                options.push(item)
        }
        var text = String(Math.round(value * 100) / 100)
        if (options.indexOf(text) < 0)
            options.push(text)
        return options
    }

    // Legacy format-row toggle (AlignmentChecker / QFontChecker): 30px cells,
    // dark accent fill with a light glyph when checked.
    component FormatIconButton: Item {
        id: fmtButton
        property string iconSource: ""
        property bool checked: false
        property bool grouped: false
        property string tip: ""
        signal clicked()

        implicitWidth: grouped ? 30 : 31
        implicitHeight: grouped ? 26 : 30

        Rectangle {
            anchors.fill: parent
            color: fmtButton.checked ? Theme.accent : "transparent"
            border.width: fmtButton.grouped ? 0 : 2
            border.color: fmtButton.checked
                          ? Theme.accent
                          : (fmtHover.containsMouse ? Theme.accent : "transparent")
        }
        Image {
            id: fmtIcon
            anchors.centerIn: parent
            width: 16
            height: 16
            source: fmtButton.iconSource
            sourceSize.width: 16
            sourceSize.height: 16
            visible: false
        }
        MultiEffect {
            anchors.fill: fmtIcon
            source: fmtIcon
            colorization: 1.0
            colorizationColor: fmtButton.checked
                               ? Theme.inverseText : Theme.iconActive
        }
        MouseArea {
            id: fmtHover
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: fmtButton.clicked()
        }
        ToolTip.visible: fmtButton.tip.length > 0 && fmtHover.containsMouse
        ToolTip.text: fmtButton.tip
        ToolTip.delay: 400
    }

    // Legacy TextAreaStyleButton (+ / × circular preset buttons).
    component PresetIconButton: Item {
        id: presetButton
        property string iconSource: ""
        property bool destructive: false
        property string tip: ""
        signal clicked()

        implicitWidth: 27
        implicitHeight: 27

        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: presetHover.containsMouse
                   ? (presetButton.destructive ? Theme.danger : Theme.bgHover)
                   : Theme.bgCard
        }
        Image {
            id: presetIcon
            anchors.centerIn: parent
            width: 14
            height: 14
            source: presetButton.iconSource
            sourceSize.width: 14
            sourceSize.height: 14
            visible: false
        }
        MultiEffect {
            anchors.fill: presetIcon
            source: presetIcon
            colorization: 1.0
            colorizationColor: presetHover.containsMouse && presetButton.destructive
                               ? Theme.inverseText : Theme.iconActive
        }
        MouseArea {
            id: presetHover
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: presetButton.clicked()
        }
        ToolTip.visible: presetButton.tip.length > 0 && presetHover.containsMouse
        ToolTip.text: presetButton.tip
        ToolTip.delay: 400
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.space2

        // ── Top row: left rail + format frame (legacy format_row) ─────
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: formatFrame.implicitHeight
            spacing: 0

            // Panel rail: symbol, convert | annotation, emphasis | transform,
            // bubble, history (same order as TextPanel.__init__).
            Item {
                Layout.preferredWidth: root.railWidth
                Layout.preferredHeight: parent.height

                ColumnLayout {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: Theme.space1 + Theme.spaceHalf
                    spacing: Theme.space2

                    IconButton {
                        id: symbolRailButton
                        objectName: "railSymbolButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_symbol.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "Soft Keyboard")
                        checked: root.activeRailPanel === "symbol"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("symbol", symbolRailButton)
                    }
                    IconButton {
                        id: convertRailButton
                        objectName: "railConvertButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_convert.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "Auto Symbol Conversion")
                        checked: root.activeRailPanel === "convert"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("convert", convertRailButton)
                    }
                    Item { Layout.preferredHeight: Theme.space1 }
                    IconButton {
                        id: annotationRailButton
                        objectName: "railAnnotationButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_annotation.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "Annotations")
                        checked: root.activeRailPanel === "annotation"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("annotation", annotationRailButton)
                    }
                    IconButton {
                        id: emphasisRailButton
                        objectName: "railEmphasisButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_emphasis.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "Emphasis Marks")
                        checked: root.activeRailPanel === "emphasis"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("emphasis", emphasisRailButton)
                    }
                    Item { Layout.preferredHeight: Theme.space1 }
                    IconButton {
                        id: transformRailButton
                        objectName: "railTransformButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_transform.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "Text Appearance: Effects and Transforms")
                        checked: root.activeRailPanel === "effects" || root.activeRailPanel === "transform"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("effects", transformRailButton)
                    }
                    IconButton {
                        id: bubbleRailButton
                        objectName: "railBubbleButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_bubble.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "Bubble")
                        checked: root.activeRailPanel === "bubble"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("bubble", bubbleRailButton)
                    }
                    IconButton {
                        id: historyRailButton
                        objectName: "railHistoryButton"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: root.railButton
                        Layout.preferredHeight: root.railButton
                        iconSource: Qt.resolvedUrl("assets/rail_history.svg")
                        iconSize: Theme.space5
                        tip: qsTranslate("FontFormatPanel", "History")
                        checked: root.activeRailPanel === "history"
                        checkable: false
                        outlineOnHover: true
                        normalIconColor: Theme.textPrimary
                        hoverIconColor: Theme.textPrimary
                        checkedBackground: Theme.accent
                        checkedBorderColor: Theme.accent
                        checkedIconColor: Theme.inverseText
                        onClicked: root.openRailPanel("history", historyRailButton)
                    }
                    Item { Layout.fillHeight: true }
                }
            }

            // ── Format frame (FontFormatPanel skeleton) ──────────
            Rectangle {
                id: formatFrame
                Layout.fillWidth: true
                Layout.preferredHeight: formatColumn.implicitHeight + 14
                implicitHeight: formatColumn.implicitHeight + 14
                color: Theme.bgCard
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    id: formatColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.leftMargin: 5
                    anchors.rightMargin: 5
                    anchors.topMargin: 5
                    spacing: Theme.space2

                    // Zone A: style preset title capsule + new/clear row.
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(20, titleLeft.implicitHeight)
                        spacing: Theme.space1

                        ColumnLayout {
                            id: titleLeft
                            Layout.fillWidth: true
                            spacing: 0

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 20
                                radius: Theme.radiusSm
                                color: capsuleHover.containsMouse
                                       ? Theme.accentSelected
                                       : Qt.rgba(0.5, 0.5, 0.5, 0.08)
                                Text {
                                    anchors.left: parent.left
                                    anchors.leftMargin: Theme.space1
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 2 * Theme.space1
                                    text: MainWindow.formatPanelTitle
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeBody
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                }
                                MouseArea {
                                    id: capsuleHover
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: root.showStylePresets = !root.showStylePresets
                                }
                            }

                            ColumnLayout {
                                visible: root.showStylePresets
                                Layout.fillWidth: true
                                Layout.leftMargin: 9
                                Layout.rightMargin: 9
                                Layout.topMargin: 9
                                Layout.bottomMargin: 9
                                spacing: Theme.space1

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10

                                    PresetIconButton {
                                        objectName: "newStyleButton"
                                        iconSource: Qt.resolvedUrl("../assets/icons/add.svg")
                                        tip: qsTranslate("TextStylePresetPanel", "New Text Style")
                                        onClicked: MainWindow.addStylePreset()
                                    }
                                    PresetIconButton {
                                        objectName: "clearStyleButton"
                                        iconSource: Qt.resolvedUrl("assets/titlebar_close.svg")
                                        tip: qsTranslate("TextStylePresetPanel", "Remove All")
                                        destructive: true
                                        onClicked: clearStylesConfirm.open()
                                    }
                                    Item { Layout.fillWidth: true }
                                }

                                Flow {
                                    id: stylePresetFlow
                                    objectName: "stylePresetFlow"
                                    visible: root.showStylePresets && childrenRect.height > 0
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: childrenRect.height
                                    spacing: Theme.space1

                                    Repeater {
                                        model: MainWindow.stylePresets

                                        Rectangle {
                                            id: presetBadge
                                            required property var modelData
                                            width: presetRow.implicitWidth + Theme.space2
                                            height: Theme.controlHeightSm
                                            radius: Theme.radiusSm
                                            color: presetBadge.modelData.active
                                                   ? Theme.accentSelected : Theme.bgInput
                                            border.width: 1
                                            border.color: presetBadge.modelData.active
                                                          ? Theme.accent : Theme.border

                                            MouseArea {
                                                anchors.fill: parent
                                                z: -1
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: MainWindow.activateStylePreset(
                                                    presetBadge.modelData.index
                                                )
                                            }

                                            RowLayout {
                                                id: presetRow
                                                anchors.fill: parent
                                                anchors.leftMargin: Theme.space1
                                                anchors.rightMargin: Theme.space1
                                                spacing: Theme.space1

                                                Rectangle {
                                                    Layout.preferredWidth: Theme.space3
                                                    Layout.preferredHeight: Theme.space3
                                                    radius: width / 2
                                                    color: presetBadge.modelData.color
                                                    border.width: 1
                                                    border.color: Theme.border

                                                    MouseArea {
                                                        anchors.fill: parent
                                                        cursorShape: Qt.PointingHandCursor
                                                        onClicked: MainWindow.activateStylePreset(
                                                            presetBadge.modelData.index
                                                        )
                                                    }
                                                }
                                                TextInput {
                                                    objectName: "stylePresetName"
                                                    Layout.preferredWidth: Math.max(
                                                        Theme.space10,
                                                        String(presetBadge.modelData.name).length
                                                            * Theme.fontSizeSmall + Theme.space2
                                                    )
                                                    Layout.preferredHeight: Theme.controlHeightSm - Theme.space1
                                                    verticalAlignment: TextInput.AlignVCenter
                                                    text: presetBadge.modelData.name
                                                    selectByMouse: true
                                                    clip: true
                                                    color: Theme.textPrimary
                                                    selectionColor: Theme.accent
                                                    selectedTextColor: Theme.inverseText
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: Theme.fontSizeSmall
                                                    onEditingFinished: {
                                                        if (text !== presetBadge.modelData.name)
                                                            MainWindow.renameStylePreset(
                                                                presetBadge.modelData.index, text
                                                            )
                                                    }
                                                    Keys.onReturnPressed: function(event) {
                                                        focus = false
                                                        event.accepted = true
                                                    }
                                                }
                                                Text {
                                                    text: "×"
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: Theme.fontSizeSmall
                                                    color: Theme.textSecondary
                                                    MouseArea {
                                                        anchors.fill: parent
                                                        cursorShape: Qt.PointingHandCursor
                                                        onClicked: MainWindow.deleteStylePreset(
                                                            presetBadge.modelData.index
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Shared.AppButton {
                            objectName: "resetGlobalFormatButton"
                            Layout.alignment: Qt.AlignVCenter
                            Layout.preferredWidth: 40
                            Layout.preferredHeight: 32
                            leftPadding: Theme.space1
                            rightPadding: Theme.space1
                            text: qsTranslate("FontFormatPanel", "Reset")
                            tip: qsTranslate("FontFormatPanel", "Reset the new-block default format")
                            variant: "ghost"
                            onClicked: MainWindow.resetGlobalFormat()
                        }
                    }

                    // Zone B: basic options (flat rows, 30px high).
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: Theme.space1
                        Layout.rightMargin: Theme.space1
                        Layout.topMargin: Theme.space1
                        Layout.bottomMargin: Theme.space1
                        spacing: Theme.space2

                        // Row 1: color | palette | family (3) | style (2)
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 30
                            spacing: Theme.space2

                            Rectangle {
                                objectName: "textColorSwatch"
                                Layout.preferredWidth: 28
                                Layout.preferredHeight: 28
                                Layout.alignment: Qt.AlignVCenter
                                radius: Theme.radiusMd
                                color: MainWindow.selectedTextColor
                                border.width: 1
                                border.color: Theme.border

                                MouseArea {
                                    id: colorSwatchMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: colorDialog.open()
                                }
                                ToolTip.visible: colorSwatchMouse.containsMouse
                                ToolTip.text: qsTranslate("FontFormatPanel", "Change font color")
                                ToolTip.delay: 400
                            }

                            Item {
                                id: paletteButton
                                objectName: "paletteButton"
                                property string tip: qsTranslate("FontFormatPanel", "Colors and speakers…")
                                Layout.preferredWidth: 22
                                Layout.preferredHeight: 30
                                Layout.alignment: Qt.AlignVCenter

                                Rectangle {
                                    anchors.fill: parent
                                    radius: Theme.radiusSm
                                    color: Theme.bgButton
                                }
                                Text {
                                    anchors.centerIn: parent
                                    text: "…"
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeBody
                                    color: Theme.textPrimary
                                }
                                MouseArea {
                                    id: paletteMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: MainWindow.triggerAction("workbench_fg_palette")
                                }
                                ToolTip.visible: paletteMouse.containsMouse
                                ToolTip.text: paletteButton.tip
                                ToolTip.delay: 400
                            }

                            Shared.AppComboBox {
                                id: fontFamilyCombo
                                objectName: "fontFamilyCombo"
                                Layout.preferredWidth: 148
                                Layout.preferredHeight: 28
                                Layout.alignment: Qt.AlignVCenter
                                textLeftPadding: Theme.space2
                                textRightPadding: -10
                                indicatorRightMargin: Theme.space1
                                tip: qsTranslate("FontFormatPanel", "Font Family")
                                font.pixelSize: 14
                                model: {
                                    var current = MainWindow.selectedFontFamily
                                    if (MainWindow.fontFamilyOptionsRevision < 0)
                                        return []
                                    var options = MainWindow.fontFamilyOptions()
                                    if (current.length > 0 && options.indexOf(current) < 0)
                                        options.unshift(current)
                                    return options
                                }
                                currentIndex: Math.max(0, fontFamilyCombo.model.indexOf(MainWindow.selectedFontFamily))
                                onActivated: function(index) {
                                    MainWindow.setSelectedFontFamily(fontFamilyCombo.model[index])
                                }
                            }
                            Shared.AppComboBox {
                                id: styleCombo
                                objectName: "fontStyleCombo"
                                Layout.preferredWidth: 92
                                Layout.preferredHeight: 30
                                Layout.alignment: Qt.AlignVCenter
                                textLeftPadding: Theme.space2
                                textRightPadding: -Theme.space1
                                indicatorRightMargin: Theme.space2
                                tip: qsTranslate("FontFormatPanel", "Font Style")
                                model: ["Regular", "Bold", "Italic"]
                                currentIndex: MainWindow.selectedItalic ? 2
                                             : (MainWindow.selectedBold ? 1 : 0)
                                onActivated: function(index) {
                                    if (index === 0) {
                                        MainWindow.setSelectedBold(false)
                                        MainWindow.setSelectedItalic(false)
                                    } else if (index === 1) {
                                        MainWindow.setSelectedBold(true)
                                        MainWindow.setSelectedItalic(false)
                                    } else {
                                        MainWindow.setSelectedBold(false)
                                        MainWindow.setSelectedItalic(true)
                                    }
                                }
                            }
                        }

                        // Row 2: align | strike/italic/underline | vertical/tcy/roman
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 30
                            spacing: Theme.space2

                            Rectangle {
                                Layout.preferredWidth: 94
                                Layout.preferredHeight: 30
                                color: "transparent"
                                border.width: 2
                                border.color: Theme.border

                                Row {
                                    anchors.fill: parent
                                    anchors.margins: Theme.spaceHalf
                                    spacing: 0

                                    FormatIconButton {
                                        objectName: "alignLeftButton"
                                        grouped: true
                                        iconSource: Qt.resolvedUrl("assets/fontfmt_alignl.svg")
                                        checked: MainWindow.selectedAlignment === 0
                                        onClicked: MainWindow.setSelectedAlignment(0)
                                    }
                                    FormatIconButton {
                                        objectName: "alignCenterButton"
                                        grouped: true
                                        iconSource: Qt.resolvedUrl("assets/fontfmt_alignc.svg")
                                        checked: MainWindow.selectedAlignment === 1
                                        onClicked: MainWindow.setSelectedAlignment(1)
                                    }
                                    FormatIconButton {
                                        objectName: "alignRightButton"
                                        grouped: true
                                        iconSource: Qt.resolvedUrl("assets/fontfmt_alignr.svg")
                                        checked: MainWindow.selectedAlignment === 2
                                        onClicked: MainWindow.setSelectedAlignment(2)
                                    }
                                }
                            }
                            Rectangle {
                                Layout.preferredWidth: 1
                                Layout.preferredHeight: 16
                                Layout.alignment: Qt.AlignVCenter
                                color: Qt.rgba(0.5, 0.5, 0.5, 0.25)
                            }
                            Row {
                                spacing: 0
                                FormatIconButton {
                                    objectName: "strikeoutButton"
                                    iconSource: Qt.resolvedUrl("assets/fontfmt_strikeout.svg")
                                    tip: qsTranslate("FormatGroupBtn", "Strike-through")
                                    checked: MainWindow.selectedStrikeout
                                    onClicked: MainWindow.setSelectedStrikeout(!MainWindow.selectedStrikeout)
                                }
                                FormatIconButton {
                                    objectName: "italicButton"
                                    iconSource: Qt.resolvedUrl("assets/fontfmt_italic.svg")
                                    checked: MainWindow.selectedItalic
                                    onClicked: MainWindow.setSelectedItalic(!MainWindow.selectedItalic)
                                }
                                FormatIconButton {
                                    objectName: "underlineButton"
                                    iconSource: Qt.resolvedUrl("assets/fontfmt_underline.svg")
                                    checked: MainWindow.selectedUnderline
                                    onClicked: MainWindow.setSelectedUnderline(!MainWindow.selectedUnderline)
                                }
                            }
                            Rectangle {
                                Layout.preferredWidth: 1
                                Layout.preferredHeight: 16
                                Layout.alignment: Qt.AlignVCenter
                                color: Qt.rgba(0.5, 0.5, 0.5, 0.25)
                            }
                            Row {
                                spacing: 0
                                FormatIconButton {
                                    objectName: "verticalButton"
                                    iconSource: Qt.resolvedUrl("assets/fontfmt_vertical.svg")
                                    checked: MainWindow.selectedVertical
                                    onClicked: MainWindow.setSelectedVertical(!MainWindow.selectedVertical)
                                }
                                FormatIconButton {
                                    objectName: "tcyButton"
                                    iconSource: Qt.resolvedUrl("assets/fontfmt_tate_chu_yoko.svg")
                                    tip: qsTranslate("FontFormatPanel", "Combine the selected text into one upright vertical cell")
                                    checked: MainWindow.selectedTcyEnabled
                                    onClicked: root.toggleTcy()
                                }
                                FormatIconButton {
                                    objectName: "romanAlignmentButton"
                                    iconSource: Qt.resolvedUrl("assets/fontfmt_roman_alignment.svg")
                                    tip: qsTranslate("FontFormatPanel", "Standard Vertical Roman Alignment")
                                    checked: MainWindow.selectedRomanAlignment
                                    onClicked: MainWindow.setSelectedRomanAlignment(!MainWindow.selectedRomanAlignment)
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        // Row 3: font size / line spacing / letter spacing
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 30
                            spacing: Theme.space2

                            Shared.AppComboBox {
                                id: fontSizeCombo
                                objectName: "fontSizeCombo"
                                Layout.preferredWidth: 70
                                Layout.preferredHeight: 30
                                Layout.alignment: Qt.AlignVCenter
                                textLeftPadding: Theme.space1
                                textRightPadding: -Theme.space2
                                indicatorSize: Theme.iconSizeSm
                                indicatorRightMargin: Theme.spaceHalf
                                tip: qsTranslate("FontFormatPanel", "Change font size")
                                font.pixelSize: Theme.fontSizeSmall
                                model: root.numberOptions(
                                    ["12", "16", "20", "24", "28", "32", "36", "42", "48", "56", "64"],
                                    MainWindow.selectedFontSize
                                )
                                currentIndex: root.indexOfNumber(fontSizeCombo.model, MainWindow.selectedFontSize)
                                onActivated: function(index) {
                                    MainWindow.setSelectedFontSize(parseFloat(fontSizeCombo.model[index]))
                                }
                            }
                            Item {
                                id: lineSpacingDragHandle
                                objectName: "lineSpacingLabel"
                                Layout.preferredWidth: 25
                                Layout.preferredHeight: 25
                                Layout.alignment: Qt.AlignVCenter
                                ToolTip.visible: lineSpacingDragMouse.containsMouse
                                             && !lineSpacingDragMouse.pressed
                                ToolTip.text: qsTranslate("FontFormatPanel", "Change line spacing")
                                ToolTip.delay: 400

                                Image {
                                    id: lineSpacingIcon
                                    anchors.centerIn: parent
                                    source: Qt.resolvedUrl("assets/fontfmt_linespacing.svg")
                                    sourceSize.width: 25
                                    sourceSize.height: 25
                                    visible: false
                                }
                                MultiEffect {
                                    anchors.fill: lineSpacingIcon
                                    source: lineSpacingIcon
                                    colorization: 1.0
                                    colorizationColor: Theme.iconActive
                                }
                                MouseArea {
                                    id: lineSpacingDragMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    preventStealing: true
                                    cursorShape: Qt.SizeVerCursor
                                    property real startMouseY: 0
                                    property real startValue: 0
                                    onPressed: function(mouse) {
                                        startMouseY = mouse.y
                                        startValue = MainWindow.selectedLineSpacing
                                        MainWindow.beginFormatSpacingDrag()
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed)
                                            return
                                        var value = Math.max(
                                            0.1,
                                            startValue + (startMouseY - mouse.y) * 0.01
                                        )
                                        MainWindow.previewSelectedSpacing(0, value)
                                    }
                                    onReleased: MainWindow.commitSelectedSpacing()
                                    onCanceled: MainWindow.commitSelectedSpacing()
                                }
                            }
                            Shared.AppComboBox {
                                id: lineSpacingCombo
                                objectName: "lineSpacingCombo"
                                Layout.preferredWidth: 70
                                Layout.preferredHeight: 30
                                Layout.alignment: Qt.AlignVCenter
                                textLeftPadding: Theme.space1
                                textRightPadding: -Theme.space2
                                indicatorSize: Theme.iconSizeSm
                                indicatorRightMargin: Theme.spaceHalf
                                tip: qsTranslate("FontFormatPanel", "Change line spacing")
                                font.pixelSize: Theme.fontSizeSmall
                                model: root.numberOptions(
                                    ["1", "1.1", "1.2", "1.5", "2"],
                                    MainWindow.selectedLineSpacing
                                )
                                currentIndex: root.indexOfNumber(lineSpacingCombo.model, MainWindow.selectedLineSpacing)
                                onActivated: function(index) {
                                    MainWindow.setSelectedLineSpacing(parseFloat(lineSpacingCombo.model[index]))
                                }
                            }
                            Item {
                                id: letterSpacingDragHandle
                                objectName: "letterSpacingLabel"
                                Layout.preferredWidth: 28
                                Layout.preferredHeight: 28
                                Layout.alignment: Qt.AlignVCenter
                                ToolTip.visible: letterSpacingDragMouse.containsMouse
                                             && !letterSpacingDragMouse.pressed
                                ToolTip.text: qsTranslate("FontFormatPanel", "Change letter spacing")
                                ToolTip.delay: 400

                                Image {
                                    id: letterSpacingIcon
                                    anchors.centerIn: parent
                                    source: Qt.resolvedUrl("assets/fontfmt_letterspacing.svg")
                                    sourceSize.width: 25
                                    sourceSize.height: 25
                                    visible: false
                                }
                                MultiEffect {
                                    anchors.fill: letterSpacingIcon
                                    source: letterSpacingIcon
                                    colorization: 1.0
                                    colorizationColor: Theme.iconActive
                                }
                                MouseArea {
                                    id: letterSpacingDragMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    preventStealing: true
                                    cursorShape: Qt.SizeHorCursor
                                    property real startMouseX: 0
                                    property real startValue: 0
                                    onPressed: function(mouse) {
                                        startMouseX = mouse.x
                                        startValue = MainWindow.selectedLetterSpacing
                                        MainWindow.beginFormatSpacingDrag()
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed)
                                            return
                                        var value = Math.max(
                                            0.1,
                                            startValue + (mouse.x - startMouseX) * 0.01
                                        )
                                        MainWindow.previewSelectedSpacing(1, value)
                                    }
                                    onReleased: MainWindow.commitSelectedSpacing()
                                    onCanceled: MainWindow.commitSelectedSpacing()
                                }
                            }
                            Shared.AppComboBox {
                                id: letterSpacingCombo
                                objectName: "letterSpacingCombo"
                                Layout.preferredWidth: 70
                                Layout.preferredHeight: 30
                                Layout.alignment: Qt.AlignVCenter
                                textLeftPadding: Theme.space1
                                textRightPadding: -Theme.space2
                                indicatorSize: Theme.iconSizeSm
                                indicatorRightMargin: Theme.spaceHalf
                                tip: qsTranslate("FontFormatPanel", "Change letter spacing")
                                font.pixelSize: Theme.fontSizeSmall
                                model: root.numberOptions(
                                    ["0", "0.5", "1", "1.5", "2"],
                                    MainWindow.selectedLetterSpacing
                                )
                                currentIndex: root.indexOfNumber(letterSpacingCombo.model, MainWindow.selectedLetterSpacing)
                                onActivated: function(index) {
                                    MainWindow.setSelectedLetterSpacing(parseFloat(letterSpacingCombo.model[index]))
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        // Row 4: line-spacing type + bubble constraint
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 30
                            spacing: Theme.space2

                            Text {
                                Layout.preferredWidth: 48
                                Layout.alignment: Qt.AlignVCenter
                                text: qsTranslate("FontFormatPanel", "Line Spacing Type")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                            }
                            Shared.AppComboBox {
                                id: lineSpacingTypeCombo
                                objectName: "lineSpacingTypeCombo"
                                Layout.preferredWidth: 48
                                Layout.preferredHeight: 24
                                Layout.alignment: Qt.AlignVCenter
                                textLeftPadding: Theme.space1
                                textRightPadding: -Theme.space2
                                indicatorSize: Theme.iconSizeSm
                                indicatorRightMargin: Theme.spaceHalf
                                tip: qsTranslate("FontFormatPanel", "Line spacing type")
                                font.pixelSize: Theme.fontSizeSmall
                                model: [
                                    qsTranslate("FontFormatPanel", "Proportional"),
                                    qsTranslate("FontFormatPanel", "Distance")
                                ]
                                currentIndex: MainWindow.selectedLineSpacingType
                                onActivated: function(index) {
                                    MainWindow.setSelectedLineSpacingType(index)
                                }
                            }
                            Item { Layout.fillWidth: true }
                            FormatIconButton {
                                id: bubbleShapeButton
                                objectName: "bubbleShapeButton"
                                iconSource: Qt.resolvedUrl("assets/fontfmt_bubble_shape.svg")
                                tip: qsTranslate("FontFormatPanel", "Wrap text along the bubble outline when on; turn off for rectangular wrapping")
                                checked: root.activeRailPanel === "bubble"
                                onClicked: root.openRailPanel("bubble", bubbleShapeButton)
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: Qt.rgba(0.5, 0.5, 0.5, 0.25)
                    }

                    // Appearance summary row (canvas overlays live in legacy for now)
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 32
                        Layout.leftMargin: 22
                        Layout.rightMargin: 22
                        spacing: 30

                        Shared.AppButton {
                            id: effectsSummaryButton
                            objectName: "effectsSummaryButton"
                            Layout.preferredWidth: 122
                            Layout.preferredHeight: 32
                            leftPadding: 6
                            rightPadding: 6
                            text: qsTranslate("FontFormatPanel", "Text Effects")
                                  + " · " + MainWindow.effectsCountLabel
                            variant: "secondary"
                            selected: root.activeRailPanel === "effects"
                            onClicked: root.openRailPanel("effects", effectsSummaryButton)
                        }
                        Shared.AppButton {
                            id: transformSummaryButton
                            objectName: "transformSummaryButton"
                            Layout.preferredWidth: 122
                            Layout.preferredHeight: 32
                            leftPadding: 6
                            rightPadding: 6
                            text: qsTranslate("FontFormatPanel", "Text Transform")
                                  + " · " + MainWindow.transformsCountLabel
                            variant: "secondary"
                            selected: root.activeRailPanel === "transform"
                            onClicked: root.openRailPanel("transform", transformSummaryButton)
                        }
                    }
                }
            }
        }

        // ── Text edit frame (TextEditList skeleton) ─────────
        Rectangle {
            id: textEditFrame
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgCard
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 5
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 28
                    spacing: 0

                    Item {
                        id: sourceTab
                        Layout.fillWidth: true
                        Layout.preferredHeight: 28

                        Rectangle {
                            anchors.fill: parent
                            color: root.showSource
                                   ? Theme.accent
                                   : (sourceTabMouse.containsMouse ? Theme.accentSelected : "transparent")
                        }
                        Text {
                            anchors.centerIn: parent
                            text: qsTranslate("TextPanel", "Source")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: root.showSource ? Theme.inverseText : Theme.textPrimary
                        }
                        MouseArea {
                            id: sourceTabMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: MainWindow.setShowSourceText(!root.showSource)
                        }
                    }
                    Item {
                        id: translationTab
                        Layout.fillWidth: true
                        Layout.preferredHeight: 28

                        Rectangle {
                            anchors.fill: parent
                            color: root.showTranslation
                                   ? Theme.accent
                                   : (translationTabMouse.containsMouse ? Theme.accentSelected : "transparent")
                        }
                        Text {
                            anchors.centerIn: parent
                            text: qsTranslate("TextPanel", "Translation")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: root.showTranslation ? Theme.inverseText : Theme.textPrimary
                        }
                        MouseArea {
                            id: translationTabMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: MainWindow.setShowTranslationText(!root.showTranslation)
                        }
                    }
                }

                ListView {
                    id: blockListView
                    objectName: "blockListView"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    interactive: !blockListView.reordering
                    property bool reordering: false
                    property int dropRow: -1
                    model: Blocks
                    spacing: Theme.space2

                    delegate: Rectangle {
                        id: blockCard
                        objectName: "blockCard"
                        required property int index
                        required property int blockId
                        required property int order
                        required property string sourceText
                        required property string translationText
                        required property bool selected

                        width: blockListView.width - 2
                        height: cardColumn.implicitHeight + 2 * Theme.spaceHalf
                        radius: Theme.radiusMd
                        color: blockCard.selected || cardMouse.containsMouse
                               || MainWindow.hoveredBlockId === blockCard.blockId
                               ? Theme.accentSelected : Theme.bgCard
                        border.width: 1
                        border.color: blockCard.selected
                                      || MainWindow.hoveredBlockId === blockCard.blockId
                                      ? Theme.accent : Theme.border

                        HoverHandler {
                            onHoveredChanged: {
                                if (hovered)
                                    MainWindow.setHoveredBlock(blockCard.blockId)
                                else if (MainWindow.hoveredBlockId === blockCard.blockId)
                                    MainWindow.setHoveredBlock(-1)
                            }
                        }

                        Behavior on color {
                            enabled: Theme.animationEnabled
                            ColorAnimation { duration: Theme.motionFast }
                        }

                        // Background click selects the block; row TextAreas
                        // sit above it and receive their own editing clicks.
                        MouseArea {
                            id: cardMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            cursorShape: Qt.PointingHandCursor
                            onClicked: function(mouse) {
                                if (mouse.button !== Qt.LeftButton)
                                    return
                                const ctrl = (mouse.modifiers & Qt.ControlModifier) !== 0
                                const shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
                                if (shift)
                                    MainWindow.selectBlockRange(blockCard.blockId, ctrl)
                                else
                                    MainWindow.clickBlock(blockCard.blockId, ctrl)
                            }
                            onPressed: function(mouse) {
                                if (mouse.button !== Qt.RightButton)
                                    return
                                const win = blockCard.Window.window
                                if (!win) {
                                    mouse.accepted = true
                                    return
                                }
                                const p = blockCard.mapToItem(
                                    win.contentItem, mouse.x, mouse.y
                                )
                                MainWindow.requestContextMenuAt(p.x, p.y)
                                mouse.accepted = true
                            }
                        }

                        Rectangle {
                            visible: blockCard.selected
                            z: 2
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 4
                            radius: 1
                            color: Theme.accent
                        }

                        Rectangle {
                            objectName: "blockDropIndicator"
                            visible: blockListView.reordering
                                     && blockListView.dropRow === blockCard.index
                            z: 3
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.topMargin: -Theme.space1
                            height: 2
                            color: Theme.accent
                        }

                        Item {
                            id: dragArea
                            objectName: "blockDragArea"
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.space1
                            anchors.verticalCenter: parent.verticalCenter
                            width: 22
                            height: 26

                            Text {
                                anchors.centerIn: parent
                                text: String(blockCard.order)
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                font.weight: Font.Bold
                                color: Theme.textPrimary
                            }

                            MouseArea {
                                id: dragMouse
                                anchors.fill: parent
                                enabled: MainWindow.selectedBlockCount >= 2
                                         && MainWindow.selectedBlockCount
                                            < blockListView.count
                                acceptedButtons: Qt.LeftButton
                                cursorShape: blockListView.reordering
                                             ? Qt.ClosedHandCursor
                                             : Qt.SizeAllCursor

                                function rowAt(mouse) {
                                    const p = dragMouse.mapToItem(
                                        blockListView, mouse.x, mouse.y
                                    )
                                    return blockListView.indexAt(
                                        p.x, p.y + blockListView.contentY
                                    )
                                }

                                onPressed: function(mouse) {
                                    mouse.accepted = true
                                    blockListView.reordering = true
                                    blockListView.dropRow = blockCard.index
                                }
                                onPositionChanged: function(mouse) {
                                    if (!blockListView.reordering)
                                        return
                                    const idx = rowAt(mouse)
                                    if (idx >= 0)
                                        blockListView.dropRow = idx
                                    const p = dragMouse.mapToItem(
                                        blockListView, mouse.x, mouse.y
                                    )
                                    if (p.y < Theme.space8)
                                        blockListView.contentY = Math.max(
                                            0, blockListView.contentY - Theme.space4
                                        )
                                    else if (p.y > blockListView.height - Theme.space8)
                                        blockListView.contentY += Theme.space4
                                }
                                onReleased: function(mouse) {
                                    if (!blockListView.reordering)
                                        return
                                    const target = blockListView.dropRow
                                    blockListView.reordering = false
                                    blockListView.dropRow = -1
                                    if (target >= 0)
                                        MainWindow.reorderSelectedBlocksBefore(target)
                                }
                                onCanceled: {
                                    blockListView.reordering = false
                                    blockListView.dropRow = -1
                                }
                            }
                        }

                        ColumnLayout {
                            id: cardColumn
                            anchors.left: parent.left
                            anchors.leftMargin: 28
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.space1
                            anchors.top: parent.top
                            anchors.topMargin: Theme.spaceHalf
                            spacing: Theme.spaceHalf

                            TextArea {
                                id: sourceArea
                                objectName: "sourceTextEditor"
                                property int blockId: blockCard.blockId
                                visible: root.showSource
                                Layout.fillWidth: true
                                implicitHeight: Math.max(
                                    45,
                                    contentHeight + topPadding + bottomPadding
                                )
                                text: blockCard.sourceText
                                wrapMode: TextEdit.Wrap
                                selectByMouse: true
                                persistentSelection: false
                                clip: true
                                hoverEnabled: true
                                leftPadding: Theme.space1
                                rightPadding: Theme.space1
                                topPadding: Theme.spaceHalf
                                bottomPadding: Theme.spaceHalf
                                font.family: Theme.fontFamily
                                font.pixelSize: 17
                                color: Theme.textPrimary
                                selectionColor: Theme.accent
                                selectedTextColor: Theme.inverseText
                                background: Rectangle {
                                    radius: Theme.radiusMd
                                    color: Theme.bgRecessed
                                    border.width: 1
                                    border.color: sourceArea.activeFocus || sourceArea.hovered
                                                  ? Theme.accent
                                                  : Qt.rgba(0.5, 0.5, 0.5, 0.2)
                                }
                                onActiveFocusChanged: {
                                    if (activeFocus) {
                                        root.sourceEditor = sourceArea
                                        root.lastFocusedTarget = "source"
                                        MainWindow.clickBlock(blockCard.blockId, false)
                                        MainWindow.beginTextEdit(blockCard.blockId, 0)
                                        MainWindow.requestBlockVisible(blockCard.blockId)
                                        root.captureEditorSelection()
                                        root.syncSoftKeyboardFor("source")
                                    } else {
                                        MainWindow.endTextEdit(blockCard.blockId, 0)
                                    }
                                }
                                Keys.onPressed: function(event) {
                                    if (MainWindow.handlePanelEditorNavigationKey(
                                            event.key, event.modifiers)) {
                                        event.accepted = true
                                    }
                                }
                                TapHandler {
                                    onTapped: {
                                        root.sourceEditor = sourceArea
                                        root.lastFocusedTarget = "source"
                                        root.captureEditorSelection()
                                        root.syncSoftKeyboardFor("source")
                                    }
                                }
                                TapHandler {
                                    acceptedButtons: Qt.RightButton
                                    onTapped: function(eventPoint) {
                                        const win = blockCard.Window.window
                                        if (!win)
                                            return
                                        const p = sourceArea.mapToItem(
                                            win.contentItem,
                                            eventPoint.position.x,
                                            eventPoint.position.y
                                        )
                                        MainWindow.requestContextMenuAt(p.x, p.y)
                                    }
                                }
                                onCursorPositionChanged: if (activeFocus) root.captureEditorSelection()
                                onSelectionStartChanged: if (activeFocus) root.captureEditorSelection()
                                onSelectionEndChanged: if (activeFocus) root.captureEditorSelection()
                                onSelectedTextChanged: if (activeFocus) root.captureEditorSelection()
                                onTextChanged: {
                                    if (text !== blockCard.sourceText) {
                                        var nextText = text
                                        if (root.symbolConvertEnabled && sourceArea.activeFocus)
                                            nextText = panelOps.convertSymbols(nextText)
                                        MainWindow.setTextEditValue(
                                            blockCard.blockId, 0, nextText
                                        )
                                    }
                                }
                            }

                            TextArea {
                                id: translationArea
                                objectName: "translationTextEditor"
                                property int blockId: blockCard.blockId
                                visible: root.showTranslation
                                Layout.fillWidth: true
                                implicitHeight: Math.max(
                                    45,
                                    contentHeight + topPadding + bottomPadding
                                )
                                text: blockCard.translationText
                                wrapMode: TextEdit.Wrap
                                selectByMouse: true
                                persistentSelection: false
                                clip: true
                                hoverEnabled: true
                                leftPadding: Theme.space1
                                rightPadding: Theme.space1
                                topPadding: Theme.spaceHalf
                                bottomPadding: Theme.spaceHalf
                                font.family: Theme.fontFamily
                                font.pixelSize: 17
                                color: Theme.textPrimary
                                selectionColor: Theme.accent
                                selectedTextColor: Theme.inverseText
                                background: Rectangle {
                                    radius: Theme.radiusMd
                                    color: Theme.bgButton
                                    border.width: 1
                                    border.color: translationArea.activeFocus || translationArea.hovered
                                                  ? Theme.accent
                                                  : Qt.rgba(0.5, 0.5, 0.5, 0.2)
                                }
                                onActiveFocusChanged: {
                                    if (activeFocus) {
                                        root.translationEditor = translationArea
                                        root.lastFocusedTarget = "translation"
                                        MainWindow.clickBlock(blockCard.blockId, false)
                                        MainWindow.beginTextEdit(blockCard.blockId, 1)
                                        MainWindow.requestBlockVisible(blockCard.blockId)
                                        root.captureEditorSelection()
                                        root.syncSoftKeyboardFor("translation")
                                    } else {
                                        MainWindow.endTextEdit(blockCard.blockId, 1)
                                    }
                                }
                                Keys.onPressed: function(event) {
                                    if (MainWindow.handlePanelEditorNavigationKey(
                                            event.key, event.modifiers)) {
                                        event.accepted = true
                                    }
                                }
                                TapHandler {
                                    onTapped: {
                                        root.translationEditor = translationArea
                                        root.lastFocusedTarget = "translation"
                                        root.captureEditorSelection()
                                        root.syncSoftKeyboardFor("translation")
                                    }
                                }
                                TapHandler {
                                    acceptedButtons: Qt.RightButton
                                    onTapped: function(eventPoint) {
                                        const win = blockCard.Window.window
                                        if (!win)
                                            return
                                        const p = translationArea.mapToItem(
                                            win.contentItem,
                                            eventPoint.position.x,
                                            eventPoint.position.y
                                        )
                                        MainWindow.requestContextMenuAt(p.x, p.y)
                                    }
                                }
                                onCursorPositionChanged: if (activeFocus) root.captureEditorSelection()
                                onSelectionStartChanged: if (activeFocus) root.captureEditorSelection()
                                onSelectionEndChanged: if (activeFocus) root.captureEditorSelection()
                                onSelectedTextChanged: if (activeFocus) root.captureEditorSelection()
                                onTextChanged: {
                                    if (text !== blockCard.translationText) {
                                        var nextText = text
                                        if (root.symbolConvertEnabled && translationArea.activeFocus)
                                            nextText = panelOps.convertSymbols(nextText)
                                        MainWindow.setTextEditValue(
                                            blockCard.blockId, 1, nextText
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                Text {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: blockListView.count === 0
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    text: qsTranslate("MainWindow", "No text blocks on current page")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textMuted
                    wrapMode: Text.Wrap
                }
            }
        }
    }
    TextPanelOps {
        id: panelOps
    }

    Timer {
        id: focusRetryTimer
        interval: 16
        repeat: false
        onTriggered: root.applyPendingSearchFocus()
    }

    Connections {
        target: MainWindow
        function onSelectionChanged() {
            root.resetStoredSelection()
            if (MainWindow.selectedBlockCount === 1) {
                var row = MainWindow.currentBlockRow(MainWindow.singleSelectedBlockId)
                if (row >= 0)
                    blockListView.positionViewAtIndex(row, ListView.Contain)
            }
        }
        function onSearchResultFocusChanged() {
            root.requestSearchResultFocus()
        }
        function onPanelEditorFocusRequested(blockId, field) {
            root.requestEditorFocus(blockId, field)
        }
        function onSoftKeyboardChanged() {
            if (!MainWindow.softKeyboardEnabled) {
                root.closeSymbolKeyboard()
                return
            }
            var se = root.sourceEditor
            var te = root.translationEditor
            if (se && se.activeFocus)
                root.syncSoftKeyboardFor("source")
            else if (te && te.activeFocus)
                root.syncSoftKeyboardFor("translation")
        }
    }

    Component {
        id: symbolPanelComponent
        SymbolPanel {
            onInsertRequested: function(text, target, mode) {
                root.performInsert(text, target, mode)
            }
            onBackspaceRequested: function(target) {
                root.performBackspace(target)
            }
        }
    }

    Component {
        id: convertPanelComponent
        ConvertPanel {
            symbolConvertEnabled: root.symbolConvertEnabled
            onSymbolConvertRequested: function(enabled) {
                root.symbolConvertEnabled = enabled
            }
        }
    }

    Component {
        id: rubyPanelComponent
        RubyPanel {
            selectionStart: root.translationSelectionStart
            selectionEnd: root.translationSelectionEnd
            selectedText: root.translationSelectedText
        }
    }

    Component {
        id: emphasisPanelComponent
        EmphasisPanel {
            selectionStart: root.translationSelectionStart
            selectionEnd: root.translationSelectionEnd
            selectedText: root.translationSelectedText
        }
    }

    Component {
        id: appearanceEffectsComponent
        AppearancePanel {
            initialPage: 0
            selectionStart: root.translationSelectionStart
            selectionEnd: root.translationSelectionEnd
            selectedText: root.translationSelectedText
        }
    }

    Component {
        id: appearanceTransformComponent
        AppearancePanel {
            initialPage: 1
            selectionStart: root.translationSelectionStart
            selectionEnd: root.translationSelectionEnd
            selectedText: root.translationSelectedText
        }
    }

    Component {
        id: bubblePanelComponent
        BubblePanel {}
    }

    Component {
        id: historyPanelComponent
        HistoryPanel {}
    }

    Popup {
        id: railPopup
        objectName: "railPopup"
        property string panelKey: ""

        width: Theme.space10 * 8 + Theme.space4
        height: Math.min(
            Theme.space10 * 14,
            (panelLoader.implicitHeight > 0 ? panelLoader.implicitHeight : Theme.space10 * 6)
                + Theme.space10 * 2
        ) + (root.railMessage.length > 0 ? Theme.space8 : 0)
        x: -width - Theme.space1
        y: Math.max(
            Theme.space1,
            Math.min(root.railAnchorY, Math.max(Theme.space1, root.height - height))
        )
        padding: 0
        modal: false
        // The soft keyboard also dismisses on outside presses, including
        // non-focusable MouseAreas that never move Window.activeFocusItem.
        closePolicy: Popup.CloseOnEscape
            | (railPopup.panelKey === "symbol" ? Popup.CloseOnPressOutside : 0)
        onClosed: {
            root.activeRailPanel = ""
            panelLoader.sourceComponent = null
        }

        background: Rectangle {
            color: Theme.bgCard
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.margins: Theme.space2
                spacing: Theme.space2

                Text {
                    Layout.fillWidth: true
                    text: root.railTitle(railPopup.panelKey)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                IconButton {
                    objectName: "railPopupClose"
                    Layout.preferredWidth: Theme.space6
                    Layout.preferredHeight: Theme.space6
                    iconSource: Qt.resolvedUrl("assets/titlebar_close.svg")
                    iconSize: Theme.iconSizeSm
                    checkable: false
                    tip: qsTranslate("RailDockPanel", "Close")
                    onClicked: railPopup.close()
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            Loader {
                id: panelLoader
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: Theme.space2
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                visible: root.railMessage.length > 0
                color: Theme.border
            }
            Text {
                Layout.fillWidth: true
                Layout.margins: Theme.space2
                visible: root.railMessage.length > 0
                text: root.railMessage
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
                wrapMode: Text.Wrap
            }
        }
    }

    Shared.ConfirmDialog {
        id: clearStylesConfirm
        objectName: "clearStylesConfirm"
        message: qsTranslate("TextStylePresetPanel", "Remove all styles?")
        onConfirmed: MainWindow.clearStylePresets()
    }

    ColorDialog {
        id: colorDialog
        title: qsTranslate("FontFormatPanel", "Text Color")
        selectedColor: MainWindow.selectedTextColor
        onAccepted: MainWindow.setSelectedTextColor(selectedColor)
    }
}
