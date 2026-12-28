import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/components"
import "."

Item {
    id: root

    property var hostWindow: null
    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property bool symbolConvertEnabled: false
    property string lastFocusedTarget: "translation"
    property var sourceEditor: null
    property var translationEditor: null
    property int sourceCursor: 0
    property int sourceSelectionStart: 0
    property int sourceSelectionEnd: 0
    property int translationCursor: 0
    property int translationSelectionStart: 0
    property int translationSelectionEnd: 0
    property int pendingFocusBlockId: -1
    property string pendingFocusField: "translation"
    property int pendingFocusStart: 0
    property int pendingFocusEnd: 0
    property int pendingFocusAttempts: 0

    readonly property bool showSource: MainWindow.showSourceText
    readonly property bool showTranslation: MainWindow.showTranslationText

    implicitHeight: Theme.space10 * 6

    function captureSelection(editor) {
        if (!editor)
            return
        var isSource = String(editor.objectName || "") === "sourceTextEditor"
        if (isSource) {
            root.sourceCursor = editor.cursorPosition
            root.sourceSelectionStart = editor.selectionStart
            root.sourceSelectionEnd = editor.selectionEnd
            root.lastFocusedTarget = "source"
        } else {
            root.translationCursor = editor.cursorPosition
            root.translationSelectionStart = editor.selectionStart
            root.translationSelectionEnd = editor.selectionEnd
            root.lastFocusedTarget = "translation"
        }
        root.selectionStart = editor.selectionStart
        root.selectionEnd = editor.selectionEnd
        root.selectedText = editor.selectedText
    }

    function resetStoredSelection() {
        root.sourceCursor = 0
        root.sourceSelectionStart = 0
        root.sourceSelectionEnd = 0
        root.translationCursor = 0
        root.translationSelectionStart = 0
        root.translationSelectionEnd = 0
        root.selectionStart = 0
        root.selectionEnd = 0
        root.selectedText = ""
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

    function editorForTarget(target) {
        var editor = target === "source" ? root.sourceEditor : root.translationEditor
        var blockId = MainWindow.singleSelectedBlockId >= 0
                ? MainWindow.singleSelectedBlockId : MainWindow.selectedBlockId
        if (editor && editor.blockId === blockId)
            return editor
        var editorName = target === "source"
                ? "sourceTextEditor" : "translationTextEditor"
        return root.findEditor(blockListView.contentItem, editorName, blockId)
    }

    function applyPendingFocus() {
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
        var editor = root.findEditor(
            blockListView.contentItem, editorName, root.pendingFocusBlockId
        )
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
        root.captureSelection(editor)
    }

    function requestEditorFocus(blockId, field) {
        root.pendingFocusBlockId = blockId
        root.pendingFocusField = field
        root.pendingFocusStart = 0
        root.pendingFocusEnd = 0
        root.pendingFocusAttempts = 0
        root.applyPendingFocus()
    }

    function requestSearchResultFocus() {
        root.pendingFocusBlockId = MainWindow.searchResultFocusBlockId
        root.pendingFocusField = MainWindow.searchResultFocusField
        root.pendingFocusStart = MainWindow.searchResultFocusStart
        root.pendingFocusEnd = MainWindow.searchResultFocusEnd
        root.pendingFocusAttempts = 0
        root.applyPendingFocus()
    }

    function closeSoftKeyboard() {
        if (root.hostWindow && root.hostWindow.isSectionOpen("symbol"))
            root.hostWindow.toggleSection("symbol")
    }

    function syncSoftKeyboardFor(target) {
        if (!MainWindow.softKeyboardEnabled || !root.visible || !root.hostWindow)
            return
        if (MainWindow.softKeyboardSourceOnly && target !== "source")
            return
        if (!root.hostWindow.isSectionOpen("symbol"))
            root.hostWindow.toggleSection("symbol")
    }

    function convertSymbols(text) {
        var source = String(text === null || text === undefined ? "" : text)
        var pairs = [
            ["！！", "\u203c"], ["!!", "\u203c"],
            ["！？", "\u2049"], ["？！", "\u2049"],
            ["!?", "\u2049"], ["?!", "\u2049"]
        ]
        var out = []
        var i = 0
        while (i < source.length) {
            var matched = false
            for (var p = 0; p < pairs.length; ++p) {
                var pattern = pairs[p][0]
                if (source.substr(i, pattern.length) === pattern) {
                    out.push(pairs[p][1])
                    i += pattern.length
                    matched = true
                    break
                }
            }
            if (!matched) {
                out.push(source.charAt(i))
                i += 1
            }
        }
        return out.join("")
    }

    function updateStoredSelection(target, cursor, start, end, selected) {
        if (target === "source") {
            root.sourceCursor = cursor
            root.sourceSelectionStart = start
            root.sourceSelectionEnd = end
        } else {
            root.translationCursor = cursor
            root.translationSelectionStart = start
            root.translationSelectionEnd = end
        }
        root.lastFocusedTarget = target === "source" ? "source" : "translation"
        root.selectionStart = start
        root.selectionEnd = end
        root.selectedText = selected || ""
    }

    function performInsert(text, target, mode) {
        if (MainWindow.selectedBlockCount <= 0)
            return
        var isSource = target === "source"
        var editor = root.editorForTarget(isSource ? "source" : "translation")
        var current = isSource ? MainWindow.selectedSourceText
                               : MainWindow.selectedTranslationText
        var insertText = String(text === null || text === undefined ? "" : text)
        var nextText = current
        var nextCursor = current.length
        if (mode === "replace") {
            nextText = insertText
            nextCursor = insertText.length
        } else if (mode === "append") {
            nextText = current + insertText
            nextCursor = nextText.length
        } else {
            var start = isSource ? root.sourceSelectionStart
                                 : root.translationSelectionStart
            var end = isSource ? root.sourceSelectionEnd
                               : root.translationSelectionEnd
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
                var cursor = editor ? editor.cursorPosition
                                    : (isSource ? root.sourceCursor
                                                : root.translationCursor)
                cursor = Math.max(0, Math.min(current.length, cursor))
                start = cursor
                end = cursor
            }
            nextText = current.slice(0, start) + insertText + current.slice(end)
            nextCursor = start + insertText.length
        }
        if (isSource)
            MainWindow.setSelectedSourceText(nextText)
        else
            MainWindow.setSelectedTranslationText(nextText)
        root.updateStoredSelection(
            isSource ? "source" : "translation",
            nextCursor, nextCursor, nextCursor, ""
        )
        if (editor) {
            editor.cursorPosition = nextCursor
            editor.deselect()
        }
    }

    function performBackspace(target) {
        if (MainWindow.selectedBlockCount <= 0)
            return
        var isSource = target === "source"
        var editor = root.editorForTarget(isSource ? "source" : "translation")
        var current = isSource ? MainWindow.selectedSourceText
                               : MainWindow.selectedTranslationText
        if (!current)
            return
        var start = isSource ? root.sourceSelectionStart
                             : root.translationSelectionStart
        var end = isSource ? root.sourceSelectionEnd
                           : root.translationSelectionEnd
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
            var cursor = editor ? editor.cursorPosition
                                : (isSource ? root.sourceCursor
                                            : root.translationCursor)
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
        root.updateStoredSelection(
            isSource ? "source" : "translation",
            nextCursor, nextCursor, nextCursor, ""
        )
        if (editor) {
            editor.cursorPosition = nextCursor
            editor.deselect()
        }
    }

    component ListToggle: Rectangle {
        id: toggle
        property string label: ""
        property bool active: false
        signal clicked()

        readonly property real preferredWidth: labelText.implicitWidth + Theme.space4

        width: preferredWidth
        height: Theme.controlHeightSm
        radius: Theme.radiusSm
        color: toggle.active ? Theme.accent
             : toggleMouse.containsMouse ? Theme.accentSelected : "transparent"

        Text {
            id: labelText
            anchors.centerIn: parent
            text: toggle.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: toggle.active ? Font.DemiBold : Font.Normal
            color: toggle.active ? Theme.inverseText : Theme.textPrimary
        }

        MouseArea {
            id: toggleMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: toggle.clicked()
        }
    }

    Item {
        id: header
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: Theme.controlHeightSm

        ListToggle {
            id: sourceToggle
            objectName: "sourceTab"
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            label: qsTranslate("TextPanel", "Source")
            active: root.showSource
            onClicked: MainWindow.setShowSourceText(!root.showSource)
        }
        ListToggle {
            id: translationToggle
            objectName: "translationTab"
            anchors.left: sourceToggle.right
            anchors.leftMargin: Theme.spaceHalf
            anchors.verticalCenter: parent.verticalCenter
            label: qsTranslate("TextPanel", "Translation")
            active: root.showTranslation
            onClicked: MainWindow.setShowTranslationText(!root.showTranslation)
        }
        ProtoChip {
            id: convertButton
            objectName: "symbolConvertButton"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.controlHeightSm
            height: Theme.controlHeightSm
            icon.source: "../shell/assets/rail_convert.svg"
            tip: qsTranslate("FontFormatPanel", "Auto Symbol Conversion")
            selected: root.hostWindow && root.hostWindow.isSectionOpen("convert")
            onClicked: {
                if (root.hostWindow)
                    root.hostWindow.toggleSection("convert")
            }
        }
        ProtoChip {
            id: symbolButton
            objectName: "softKeyboardButton"
            anchors.right: convertButton.left
            anchors.rightMargin: Theme.spaceHalf
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.controlHeightSm
            height: Theme.controlHeightSm
            icon.source: "../shell/assets/rail_symbol.svg"
            tip: qsTranslate("FontFormatPanel", "Soft Keyboard")
            selected: root.hostWindow && root.hostWindow.isSectionOpen("symbol")
            onClicked: {
                if (root.hostWindow)
                    root.hostWindow.toggleSection("symbol")
            }
        }
    }

    ListView {
        id: blockListView
        objectName: "blockListView"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: header.bottom
        anchors.topMargin: Theme.space2
        anchors.bottom: parent.bottom
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: !blockListView.reordering
        property bool reordering: false
        property int dropRow: -1
        model: Blocks
        spacing: Theme.space2

        delegate: Rectangle {
            id: blockCard
            required property int index
            required property int blockId
            required property int order
            required property string sourceText
            required property string translationText
            required property bool selected

            readonly property real editorStackHeight: {
                var h = 0
                if (root.showSource)
                    h += sourceArea.height
                if (root.showTranslation)
                    h += (root.showSource ? Theme.space1 : 0)
                         + translationArea.height
                return h
            }

            objectName: "textCard_" + blockCard.blockId
            width: blockListView.width - 2
            height: Math.max(
                Theme.controlHeightSm,
                editorStackHeight + 2 * Theme.spaceHalf
            )
            radius: Theme.radiusMd
            color: blockCard.selected
                   || cardMouse.containsMouse
                   || MainWindow.hoveredBlockId === blockCard.blockId
                   ? Theme.accentSelected : Theme.bgRecessed

            HoverHandler {
                onHoveredChanged: {
                    if (hovered)
                        MainWindow.setHoveredBlock(blockCard.blockId)
                    else if (MainWindow.hoveredBlockId === blockCard.blockId)
                        MainWindow.setHoveredBlock(-1)
                }
            }

            Component.onDestruction: {
                if (MainWindow.hoveredBlockId === blockCard.blockId)
                    MainWindow.setHoveredBlock(-1)
            }

            MouseArea {
                id: cardMouse
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                cursorShape: Qt.PointingHandCursor
                onClicked: function(mouse) {
                    if (mouse.button !== Qt.LeftButton)
                        return
                    var ctrl = (mouse.modifiers & Qt.ControlModifier) !== 0
                    var shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
                    if (shift)
                        MainWindow.selectBlockRange(blockCard.blockId, ctrl)
                    else
                        MainWindow.clickBlock(blockCard.blockId, ctrl)
                }
                onPressed: function(mouse) {
                    if (mouse.button !== Qt.RightButton)
                        return
                    var win = blockCard.Window.window
                    if (!win) {
                        mouse.accepted = true
                        return
                    }
                    var p = blockCard.mapToItem(win.contentItem, mouse.x, mouse.y)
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
                             && MainWindow.selectedBlockCount < blockListView.count
                    acceptedButtons: Qt.LeftButton
                    cursorShape: blockListView.reordering
                                 ? Qt.ClosedHandCursor
                                 : Qt.SizeAllCursor

                    function rowAt(mouse) {
                        var p = dragMouse.mapToItem(blockListView, mouse.x, mouse.y)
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
                        var idx = rowAt(mouse)
                        if (idx >= 0)
                            blockListView.dropRow = idx
                        var p = dragMouse.mapToItem(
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
                        var target = blockListView.dropRow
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

            Item {
                id: cardColumn
                anchors.left: parent.left
                anchors.leftMargin: 28
                anchors.right: parent.right
                anchors.rightMargin: Theme.space1
                anchors.top: parent.top
                anchors.topMargin: Theme.spaceHalf
                height: blockCard.editorStackHeight

                TextArea {
                    id: sourceArea
                    objectName: "sourceTextEditor"
                    property int blockId: blockCard.blockId
                    visible: root.showSource
                    x: 0
                    y: 0
                    width: cardColumn.width
                    height: implicitHeight
                    implicitHeight: Math.max(
                        Theme.space10 + Theme.space1,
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
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.withAlpha(Theme.textPrimary, 0.8)
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.inverseText
                    background: Rectangle {
                        objectName: "sourceEditorBackground"
                        radius: Theme.radiusSm
                        color: sourceArea.activeFocus
                               ? Theme.bgCard : Theme.withAlpha(Theme.bgInput, 0.5)
                        border.width: 1
                        border.color: sourceArea.activeFocus
                                      ? Theme.accent : Theme.border
                        readonly property int outlineWidth: border.width
                        readonly property color outlineColor: border.color
                    }
                    onActiveFocusChanged: {
                        if (activeFocus) {
                            root.sourceEditor = sourceArea
                            root.lastFocusedTarget = "source"
                            MainWindow.clickBlock(blockCard.blockId, false)
                            MainWindow.beginTextEdit(blockCard.blockId, 0)
                            MainWindow.requestBlockVisible(blockCard.blockId)
                            root.captureSelection(sourceArea)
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
                            root.captureSelection(sourceArea)
                            root.syncSoftKeyboardFor("source")
                        }
                    }
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: function(eventPoint) {
                            var p = sourceArea.mapToItem(
                                root,
                                eventPoint.position.x,
                                eventPoint.position.y
                            )
                            textEditContextMenu.openAt(
                                sourceArea, root, p.x, p.y
                            )
                        }
                    }
                    onCursorPositionChanged: if (activeFocus) root.captureSelection(sourceArea)
                    onSelectionStartChanged: if (activeFocus) root.captureSelection(sourceArea)
                    onSelectionEndChanged: if (activeFocus) root.captureSelection(sourceArea)
                    onSelectedTextChanged: if (activeFocus) root.captureSelection(sourceArea)
                    onTextChanged: {
                        if (text !== blockCard.sourceText) {
                            var nextText = text
                            if (root.symbolConvertEnabled && sourceArea.activeFocus)
                                nextText = root.convertSymbols(nextText)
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
                    x: 0
                    y: root.showSource ? sourceArea.height + Theme.space1 : 0
                    width: cardColumn.width
                    height: implicitHeight
                    implicitHeight: Math.max(
                        Theme.space10 + Theme.space1,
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
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.inverseText
                    background: Rectangle {
                        objectName: "translationEditorBackground"
                        radius: Theme.radiusSm
                        color: translationArea.activeFocus
                               ? Theme.bgCard : Theme.bgInput
                        border.width: 1
                        border.color: translationArea.activeFocus
                                      ? Theme.accent
                                      : Theme.withAlpha(Theme.accent, 0.55)
                        readonly property int outlineWidth: border.width
                        readonly property color outlineColor: border.color
                    }
                    onActiveFocusChanged: {
                        if (activeFocus) {
                            root.translationEditor = translationArea
                            root.lastFocusedTarget = "translation"
                            MainWindow.clickBlock(blockCard.blockId, false)
                            MainWindow.beginTextEdit(blockCard.blockId, 1)
                            MainWindow.requestBlockVisible(blockCard.blockId)
                            root.captureSelection(translationArea)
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
                            root.captureSelection(translationArea)
                            root.syncSoftKeyboardFor("translation")
                        }
                    }
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: function(eventPoint) {
                            var p = translationArea.mapToItem(
                                root,
                                eventPoint.position.x,
                                eventPoint.position.y
                            )
                            textEditContextMenu.openAt(
                                translationArea, root, p.x, p.y
                            )
                        }
                    }
                    onCursorPositionChanged: if (activeFocus) root.captureSelection(translationArea)
                    onSelectionStartChanged: if (activeFocus) root.captureSelection(translationArea)
                    onSelectionEndChanged: if (activeFocus) root.captureSelection(translationArea)
                    onSelectedTextChanged: if (activeFocus) root.captureSelection(translationArea)
                    onTextChanged: {
                        if (text !== blockCard.translationText) {
                            var nextText = text
                            if (root.symbolConvertEnabled && translationArea.activeFocus)
                                nextText = root.convertSymbols(nextText)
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
        anchors.centerIn: blockListView
        width: blockListView.width - Theme.space4
        visible: blockListView.count === 0
        horizontalAlignment: Text.AlignHCenter
        text: qsTranslate("MainWindow", "No text blocks on current page")
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textMuted
        wrapMode: Text.Wrap
    }

    Timer {
        id: focusRetryTimer
        interval: 16
        repeat: false
        onTriggered: root.applyPendingFocus()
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
        function onCurrentPageIndexChanged() {
            root.resetStoredSelection()
            blockListView.contentY = 0
        }
        function onPanelEditorFocusRequested(blockId, field) {
            root.requestEditorFocus(blockId, field)
        }
        function onSearchResultFocusChanged() {
            root.requestSearchResultFocus()
        }
        function onSoftKeyboardChanged() {
            if (!MainWindow.softKeyboardEnabled) {
                root.closeSoftKeyboard()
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

    EditorContextMenu {
        id: textEditContextMenu
    }

    Component.onCompleted: {
        if (MainWindow.selectedBlockCount === 1) {
            var row = MainWindow.currentBlockRow(MainWindow.singleSelectedBlockId)
            if (row >= 0)
                blockListView.positionViewAtIndex(row, ListView.Contain)
        }
    }
}
