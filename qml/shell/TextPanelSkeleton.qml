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

    // Local display / unsupported controls remain view-only.
    property bool showSource: true
    property bool showTranslation: true
    property bool showStylePresets: true

    // Currently focused row editor (ListView delegates are created per block).
    property Item sourceEditor: null
    property Item translationEditor: null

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
        var options = base.slice()
        var text = String(Math.round(value * 100) / 100)
        if (options.indexOf(text) < 0)
            options.push(text)
        return options
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // Panel rail: symbol, convert | annotation, emphasis | transform,
        // bubble, history (same order as TextPanel.__init__).
        Item {
            Layout.preferredWidth: root.railWidth
            Layout.fillHeight: true

            ColumnLayout {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.topMargin: Theme.space1
                spacing: Theme.space1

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
                    onClicked: root.openRailPanel("convert", convertRailButton)
                }
                Item { Layout.preferredHeight: Theme.space3 }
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
                    onClicked: root.openRailPanel("emphasis", emphasisRailButton)
                }
                Item { Layout.preferredHeight: Theme.space3 }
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
                    onClicked: root.openRailPanel("history", historyRailButton)
                }
                Item { Layout.fillHeight: true }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.space1
            Layout.bottomMargin: Theme.space1
            Layout.leftMargin: Theme.space1
            Layout.rightMargin: Theme.space1
            spacing: Theme.space2

            // ── Format frame (FontFormatPanel skeleton) ──────────
            Rectangle {
                id: formatFrame
                Layout.fillWidth: true
                Layout.preferredHeight: formatColumn.implicitHeight + 2 * Theme.space1
                implicitHeight: formatColumn.implicitHeight + 2 * Theme.space1
                color: Theme.bgCard
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    id: formatColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.space1
                    spacing: Theme.space2

                    // Zone A: style preset title capsule + new/clear/reset row.
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm
                            radius: Theme.radiusSm
                            color: Theme.bgInput
                            border.width: 1
                            border.color: Theme.border

                            Text {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.leftMargin: Theme.space2
                                anchors.rightMargin: Theme.space2
                                anchors.verticalCenter: parent.verticalCenter
                                text: MainWindow.formatPanelTitle
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.showStylePresets = !root.showStylePresets
                            }
                        }
                        Shared.AppButton {
                            objectName: "resetGlobalFormatButton"
                            Layout.preferredHeight: Theme.controlHeightSm
                            text: qsTranslate("FontFormatPanel", "Reset")
                            tip: qsTranslate("FontFormatPanel", "Reset the new-block default format")
                            variant: "ghost"
                            leftPadding: Theme.space2
                            rightPadding: Theme.space2
                            onClicked: MainWindow.resetGlobalFormat()
                        }
                    }

                    ColumnLayout {
                        visible: root.showStylePresets
                        Layout.fillWidth: true
                        spacing: Theme.space1

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space1

                            Shared.AppButton {
                                objectName: "newStyleButton"
                                Layout.preferredWidth: Theme.controlHeightSm
                                Layout.preferredHeight: Theme.controlHeightSm
                                leftPadding: 0
                                rightPadding: 0
                                text: "+"
                                tip: qsTranslate("TextStylePresetPanel", "New Text Style")
                                variant: "secondary"
                                onClicked: MainWindow.addStylePreset()
                            }
                            Shared.AppButton {
                                objectName: "clearStyleButton"
                                Layout.preferredWidth: Theme.controlHeightSm
                                Layout.preferredHeight: Theme.controlHeightSm
                                leftPadding: 0
                                rightPadding: 0
                                text: "×"
                                tip: qsTranslate("TextStylePresetPanel", "Remove All")
                                variant: "secondary"
                                onClicked: clearStylesConfirm.open()
                            }
                            Item { Layout.fillWidth: true }
                        }

                        Flow {
                            id: stylePresetFlow
                            objectName: "stylePresetFlow"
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

                    // Row 1: color | family | style
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Rectangle {
                            objectName: "textColorSwatch"
                            Layout.preferredWidth: Theme.space6
                            Layout.preferredHeight: Theme.space6
                            radius: Theme.radiusSm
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

                        Rectangle {
                            objectName: "paletteButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space6
                            radius: Theme.radiusSm
                            color: "transparent"
                            border.width: 1
                            border.color: Theme.border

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
                            ToolTip.text: qsTranslate("FontFormatPanel", "Colors and speakers…")
                            ToolTip.delay: 400
                        }

                        Shared.AppComboBox {
                            id: fontFamilyCombo
                            objectName: "fontFamilyCombo"
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            tip: qsTranslate("FontFormatPanel", "Font Family")
                            model: {
                                var current = MainWindow.selectedFontFamily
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
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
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

                    // Row 2: align | B I U S | vertical / tcy / roman
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceHalf

                        IconButton {
                            objectName: "alignLeftButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_alignl.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedAlignment === 0
                            onClicked: MainWindow.setSelectedAlignment(0)
                        }
                        IconButton {
                            objectName: "alignCenterButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_alignc.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedAlignment === 1
                            onClicked: MainWindow.setSelectedAlignment(1)
                        }
                        IconButton {
                            objectName: "alignRightButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_alignr.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedAlignment === 2
                            onClicked: MainWindow.setSelectedAlignment(2)
                        }
                        Rectangle {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: Theme.iconSize
                            color: Theme.border
                        }
                        IconButton {
                            objectName: "boldButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_bold.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedBold
                            onClicked: MainWindow.setSelectedBold(!MainWindow.selectedBold)
                        }
                        IconButton {
                            objectName: "italicButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_italic.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedItalic
                            onClicked: MainWindow.setSelectedItalic(!MainWindow.selectedItalic)
                        }
                        IconButton {
                            objectName: "underlineButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_underline.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedUnderline
                            onClicked: MainWindow.setSelectedUnderline(!MainWindow.selectedUnderline)
                        }
                        IconButton {
                            objectName: "strikeoutButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_strikeout.svg")
                            iconSize: Theme.iconSize
                            tip: qsTranslate("FormatGroupBtn", "Strike-through")
                            checked: MainWindow.selectedStrikeout
                            onClicked: MainWindow.setSelectedStrikeout(!MainWindow.selectedStrikeout)
                        }
                        Rectangle {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: Theme.iconSize
                            color: Theme.border
                        }
                        IconButton {
                            objectName: "verticalButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_vertical.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.selectedVertical
                            onClicked: MainWindow.setSelectedVertical(!MainWindow.selectedVertical)
                        }
                        IconButton {
                            objectName: "tcyButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_tate_chu_yoko.svg")
                            iconSize: Theme.iconSize
                            tip: qsTranslate("FontFormatPanel", "Combine the selected text into one upright vertical cell")
                            checked: MainWindow.selectedTcyEnabled
                            onClicked: root.toggleTcy()
                        }
                        IconButton {
                            objectName: "romanAlignmentButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_roman_alignment.svg")
                            iconSize: Theme.iconSize
                            tip: qsTranslate("FontFormatPanel", "Standard Vertical Roman Alignment")
                            checked: MainWindow.selectedRomanAlignment
                            onClicked: MainWindow.setSelectedRomanAlignment(!MainWindow.selectedRomanAlignment)
                        }
                        Item { Layout.fillWidth: true }
                    }

                    // Row 3: font size / line spacing / letter spacing
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Shared.AppComboBox {
                            id: fontSizeCombo
                            objectName: "fontSizeCombo"
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            tip: qsTranslate("FontFormatPanel", "Change font size")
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
                            Layout.preferredWidth: Theme.space5
                            Layout.preferredHeight: Theme.controlHeightSm
                            ToolTip.visible: lineSpacingDragMouse.containsMouse
                                         && !lineSpacingDragMouse.pressed
                            ToolTip.text: qsTranslate("FontFormatPanel", "Change line spacing")
                            ToolTip.delay: 400

                            Image {
                                id: lineSpacingIcon
                                anchors.centerIn: parent
                                source: Qt.resolvedUrl("assets/fontfmt_linespacing.svg")
                                sourceSize.width: Theme.iconSize
                                sourceSize.height: Theme.iconSize
                                visible: false
                            }
                            MultiEffect {
                                anchors.fill: lineSpacingIcon
                                source: lineSpacingIcon
                                colorization: 1.0
                                colorizationColor: Theme.iconNormal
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
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            tip: qsTranslate("FontFormatPanel", "Change line spacing")
                            model: root.numberOptions(
                                ["0.8", "1.0", "1.2", "1.5", "1.8", "2.0"],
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
                            Layout.preferredWidth: Theme.space5
                            Layout.preferredHeight: Theme.controlHeightSm
                            ToolTip.visible: letterSpacingDragMouse.containsMouse
                                         && !letterSpacingDragMouse.pressed
                            ToolTip.text: qsTranslate("FontFormatPanel", "Change letter spacing")
                            ToolTip.delay: 400

                            Image {
                                id: letterSpacingIcon
                                anchors.centerIn: parent
                                source: Qt.resolvedUrl("assets/fontfmt_letterspacing.svg")
                                sourceSize.width: Theme.iconSize
                                sourceSize.height: Theme.iconSize
                                visible: false
                            }
                            MultiEffect {
                                anchors.fill: letterSpacingIcon
                                source: letterSpacingIcon
                                colorization: 1.0
                                colorizationColor: Theme.iconNormal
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
                            Layout.fillWidth: true
                            Layout.minimumWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            tip: qsTranslate("FontFormatPanel", "Change letter spacing")
                            model: root.numberOptions(
                                ["0.8", "1.0", "1.15", "1.3", "1.5"],
                                MainWindow.selectedLetterSpacing
                            )
                            currentIndex: root.indexOfNumber(letterSpacingCombo.model, MainWindow.selectedLetterSpacing)
                            onActivated: function(index) {
                                MainWindow.setSelectedLetterSpacing(parseFloat(letterSpacingCombo.model[index]))
                            }
                        }
                    }

                    // Row 4: line-spacing type + bubble constraint
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Text {
                            text: qsTranslate("FontFormatPanel", "Line Spacing Type")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                        }
                        Shared.AppComboBox {
                            id: lineSpacingTypeCombo
                            objectName: "lineSpacingTypeCombo"
                            Layout.preferredWidth: Theme.space10 * 3
                            Layout.preferredHeight: Theme.controlHeightSm
                            tip: qsTranslate("FontFormatPanel", "Line spacing type")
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
                        IconButton {
                            id: bubbleShapeButton
                    objectName: "bubbleShapeButton"
                            Layout.preferredWidth: Theme.space5 + Theme.spaceHalf
                            Layout.preferredHeight: Theme.space5 + Theme.spaceHalf
                            iconSource: Qt.resolvedUrl("assets/fontfmt_bubble_shape.svg")
                            iconSize: Theme.iconSize
                            tip: qsTranslate("FontFormatPanel", "Wrap text along the bubble outline when on; turn off for rectangular wrapping")
                            checked: root.activeRailPanel === "bubble"
                            onClicked: root.openRailPanel("bubble", bubbleShapeButton)
                        }
                    }

                }
            }

            // Appearance summary row (canvas overlays live in legacy for now)
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppButton {
                    id: effectsSummaryButton
                    objectName: "effectsSummaryButton"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("FontFormatPanel", "Text Effects")
                          + " · " + MainWindow.effectsCountLabel
                    variant: "secondary"
                    selected: root.activeRailPanel === "effects"
                    onClicked: root.openRailPanel("effects", effectsSummaryButton)
                }
                Shared.AppButton {
                    id: transformSummaryButton
                    objectName: "transformSummaryButton"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("FontFormatPanel", "Text Transform")
                          + " · " + MainWindow.transformsCountLabel
                    variant: "secondary"
                    selected: root.activeRailPanel === "transform"
                    onClicked: root.openRailPanel("transform", transformSummaryButton)
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            // ── Text edit frame (TextEditList skeleton) ─────────
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.bgCard
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme.space1
                    spacing: Theme.space1

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 0

                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm - Theme.spaceHalf

                            Rectangle {
                                anchors.fill: parent
                                color: root.showSource ? Theme.accent : "transparent"
                                radius: Theme.radiusSm
                            }
                            Text {
                                anchors.centerIn: parent
                                text: qsTranslate("TextPanel", "Source")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: root.showSource ? Theme.inverseText : Theme.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.showSource = !root.showSource
                            }
                        }
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm - Theme.spaceHalf

                            Rectangle {
                                anchors.fill: parent
                                color: root.showTranslation ? Theme.accent : "transparent"
                                radius: Theme.radiusSm
                            }
                            Text {
                                anchors.centerIn: parent
                                text: qsTranslate("TextPanel", "Translation")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: root.showTranslation ? Theme.inverseText : Theme.textPrimary
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.showTranslation = !root.showTranslation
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
                        model: Blocks
                        spacing: Theme.space1

                        delegate: Rectangle {
                            id: blockCard
                            objectName: "blockCard"
                            required property int index
                            required property int blockId
                            required property int order
                            required property string sourceText
                            required property string translationText
                            required property bool selected

                            width: blockListView.width
                            height: cardRow.implicitHeight + 2 * Theme.space1
                            radius: Theme.radiusSm
                            color: cardMouse.containsMouse && !blockCard.selected
                                   ? Theme.bgHover : Theme.bgCard
                            border.width: 1
                            border.color: blockCard.selected ? Theme.accent : Theme.border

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
                                cursorShape: Qt.PointingHandCursor
                                onClicked: MainWindow.clickBlock(blockCard.blockId, false)
                            }

                            Rectangle {
                                visible: blockCard.selected
                                anchors.left: parent.left
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                anchors.topMargin: Theme.space1
                                anchors.bottomMargin: Theme.space1
                                anchors.leftMargin: Theme.spaceHalf
                                width: Theme.space1
                                radius: Theme.spaceHalf
                                color: Theme.accent
                            }

                            RowLayout {
                                id: cardRow
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.leftMargin: Theme.space2
                                anchors.rightMargin: Theme.space1
                                anchors.topMargin: Theme.space1
                                spacing: Theme.space1

                                // Legacy drag handle zone + index badge.
                                Item {
                                    Layout.preferredWidth: Theme.space4 + Theme.spaceHalf
                                    Layout.fillHeight: true

                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: Math.max(
                                            Theme.space4 + Theme.spaceHalf,
                                            orderBadge.implicitWidth + Theme.space1
                                        )
                                        height: Theme.space4 + Theme.spaceHalf
                                        radius: Theme.radiusSm
                                        color: Theme.bgButton
                                        border.width: 1
                                        border.color: Theme.border
                                        Text {
                                            id: orderBadge
                                            anchors.centerIn: parent
                                            text: String(blockCard.order)
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall - Theme.spaceHalf
                                            font.weight: Font.DemiBold
                                            color: Theme.textSecondary
                                        }
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.space1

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
                                        leftPadding: Theme.space2
                                        rightPadding: Theme.space2
                                        topPadding: Theme.space1
                                        bottomPadding: Theme.space1
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeBody
                                        color: Theme.textPrimary
                                        selectionColor: Theme.accent
                                        selectedTextColor: Theme.inverseText
                                        background: Rectangle {
                                            radius: Theme.radiusSm
                                            color: Theme.bgInput
                                            border.width: 1
                                            border.color: sourceArea.activeFocus
                                                          ? Theme.accent : Theme.border
                                        }
                                        onActiveFocusChanged: {
                                            if (activeFocus) {
                                                root.sourceEditor = sourceArea
                                                root.lastFocusedTarget = "source"
                                                MainWindow.clickBlock(blockCard.blockId, false)
                                                root.captureEditorSelection()
                                                root.syncSoftKeyboardFor("source")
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
                                        onCursorPositionChanged: if (activeFocus) root.captureEditorSelection()
                                        onSelectionStartChanged: if (activeFocus) root.captureEditorSelection()
                                        onSelectionEndChanged: if (activeFocus) root.captureEditorSelection()
                                        onSelectedTextChanged: if (activeFocus) root.captureEditorSelection()
                                        onTextChanged: {
                                            if (text !== blockCard.sourceText) {
                                                var nextText = text
                                                if (root.symbolConvertEnabled && sourceArea.activeFocus)
                                                    nextText = panelOps.convertSymbols(nextText)
                                                MainWindow.setBlockSourceText(
                                                    blockCard.blockId, nextText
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
                                        leftPadding: Theme.space2
                                        rightPadding: Theme.space2
                                        topPadding: Theme.space1
                                        bottomPadding: Theme.space1
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeBody
                                        color: Theme.textPrimary
                                        selectionColor: Theme.accent
                                        selectedTextColor: Theme.inverseText
                                        background: Rectangle {
                                            radius: Theme.radiusSm
                                            color: Theme.bgInput
                                            border.width: 1
                                            border.color: translationArea.activeFocus
                                                          ? Theme.accent : Theme.border
                                        }
                                        onActiveFocusChanged: {
                                            if (activeFocus) {
                                                root.translationEditor = translationArea
                                                root.lastFocusedTarget = "translation"
                                                MainWindow.clickBlock(blockCard.blockId, false)
                                                root.captureEditorSelection()
                                                root.syncSoftKeyboardFor("translation")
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
                                        onCursorPositionChanged: if (activeFocus) root.captureEditorSelection()
                                        onSelectionStartChanged: if (activeFocus) root.captureEditorSelection()
                                        onSelectionEndChanged: if (activeFocus) root.captureEditorSelection()
                                        onSelectedTextChanged: if (activeFocus) root.captureEditorSelection()
                                        onTextChanged: {
                                            if (text !== blockCard.translationText) {
                                                var nextText = text
                                                if (root.symbolConvertEnabled && translationArea.activeFocus)
                                                    nextText = panelOps.convertSymbols(nextText)
                                                MainWindow.setBlockTranslationText(
                                                    blockCard.blockId, nextText
                                                )
                                            }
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
    }
    TextPanelOps {
        id: panelOps
    }

    Connections {
        target: MainWindow
        function onSelectionChanged() {
            root.resetStoredSelection()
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
