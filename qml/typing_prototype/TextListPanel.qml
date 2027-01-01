import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/components"
import "."

Item {
    id: root

    // Right-click on the source/translation editors opens this text-editing
    // menu (Undo/Redo/Cut/Copy/Paste/Delete/Quick Insert).  The TextAreas
    // swallow the press themselves so Qt's default menu never appears too.
    EditorContextMenu {
        id: textEditContextMenu
    }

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

    readonly property int rowSpacing: Theme.space2
    readonly property int dragPilePeek: 18
    readonly property real dragDimAlpha: 0.15
    readonly property real grabScale: 1.05
    readonly property real scalePress: 0.97
    readonly property int scaleInMs: 160
    readonly property int grabDipMs: 17
    readonly property int scaleOutMs: 110
    readonly property int chaseMs: 90
    readonly property int settleMs: 140
    readonly property int retargetDeadzone: 2
    readonly property int staggerMs: 14
    readonly property int autoScrollEdge: 30
    readonly property real autoScrollRamp: 0.3
    readonly property real autoScrollMinStop: 0.5
    readonly property int dragStartDistance: 10
    readonly property Item dragOverlay: Overlay.overlay
            ? Overlay.overlay
            : (root.Window.window ? root.Window.window.contentItem : root)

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
        blockListView.ensureRowVisible(row)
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
        property bool available: true
        signal clicked()

        readonly property real preferredWidth: labelText.implicitWidth + Theme.space4

        width: preferredWidth
        height: Theme.controlHeightSm
        radius: Theme.radiusSm
        opacity: toggle.available ? 1.0 : 0.45
        color: !toggle.available ? "transparent"
             : toggle.active ? Theme.accent
             : toggleMouse.containsMouse ? Theme.accentSelected : "transparent"

        Text {
            id: labelText
            anchors.centerIn: parent
            text: toggle.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: toggle.active ? Font.DemiBold : Font.Normal
            color: !toggle.available ? Theme.textDisabled
                 : toggle.active ? Theme.inverseText : Theme.textPrimary
        }

        MouseArea {
            id: toggleMouse
            anchors.fill: parent
            hoverEnabled: true
            enabled: toggle.available
            cursorShape: toggle.available ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: toggle.clicked()
        }
    }

    component TextActionButton: Rectangle {
        id: button
        property string label: ""
        property bool primary: false
        property bool available: true
        signal clicked()

        width: buttonLabel.implicitWidth + Theme.space3
        height: Theme.controlHeightSm
        radius: Theme.radiusSm
        opacity: button.available ? 1.0 : 0.45
        color: !button.available ? "transparent"
             : button.primary
               ? (buttonMouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.88) : Theme.accent)
               : (buttonMouse.containsMouse ? Theme.bgHover : Theme.bgButton)
        border.width: button.primary ? 0 : 1
        border.color: Theme.border

        Text {
            id: buttonLabel
            anchors.centerIn: parent
            text: button.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: button.primary ? Font.DemiBold : Font.Normal
            color: button.primary ? Theme.inverseText : Theme.textPrimary
        }

        MouseArea {
            id: buttonMouse
            anchors.fill: parent
            hoverEnabled: true
            enabled: button.available
            cursorShape: button.available ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: button.clicked()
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

    // Translate Sentence / Translate Page used to live in a permanent row
    // here; they are occasional actions and are reached from the canvas
    // context menu (translate_sentence / translate_page) instead.
    Flickable {
        id: blockListView
        objectName: "blockListView"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: header.bottom
        anchors.topMargin: Theme.space1
        anchors.bottom: parent.bottom
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        contentWidth: width
        contentHeight: contentRoot.height
        interactive: !blockListView.reordering && !blockListView.settling

        property bool reordering: false
        property bool settling: false
        property bool dragPending: false
        property bool reflowQueued: false
        property int dropRow: -1
        property int dragPressBlockId: -1
        property real dragPressVpX: 0
        property real dragPressVpY: 0
        property real dragCursorVpY: 0
        property var dragCards: []
        property var restCards: []
        property var dragAllCards: []
        property var dragOriginalOrder: []
        property var dragOffsets: []
        property var restTargets: ({})
        property var pendingFinalYById: ({})
        property var pendingStartYById: ({})
        property var pendingScaleById: ({})
        property var pendingRankById: ({})
        property int pendingSettleDuration: 0
        property int gapSlot: 0
        property real baseY: 0
        property real gapHeight: 0
        property real cardWidth: 0
        property real pileGrabDy: 0
        property real autoSpeed: 0
        property real autoTarget: 0
        property real scrollAcc: 0

        readonly property int count: blockRepeater.count

        function allCards() {
            const out = []
            for (let i = 0; i < blockRepeater.count; ++i) {
                const card = blockRepeater.itemAt(i)
                if (card)
                    out.push(card)
            }
            return out
        }

        function onCardCreated(card) {
            if (!card)
                return
            const id = String(card.blockId)
            if (blockListView.pendingStartYById[id] !== undefined) {
                card.stopYAnim()
                card.x = 0
                card.y = blockListView.pendingStartYById[id]
                const sc = blockListView.pendingScaleById[id]
                card.scale = sc !== undefined ? sc : 1.0
            } else if (blockListView.pendingFinalYById[id] !== undefined) {
                card.stopYAnim()
                card.x = 0
                card.y = blockListView.pendingFinalYById[id]
            }
            blockListView.requestReflow()
        }

        function requestReflow() {
            if (blockListView.reordering || blockListView.settling || blockListView.reflowQueued)
                return
            blockListView.reflowQueued = true
            Qt.callLater(blockListView.runQueuedReflow)
        }

        function runQueuedReflow() {
            blockListView.reflowQueued = false
            blockListView.reflowRows()
        }

        function reflowRows() {
            if (blockListView.reordering || blockListView.settling)
                return
            let y = 0
            const n = blockRepeater.count
            for (let i = 0; i < n; ++i) {
                const card = blockRepeater.itemAt(i)
                if (!card)
                    continue
                card.stopYAnim()
                card.x = 0
                card.y = y
                if (card.scale !== 1.0 && card.parent === contentRoot)
                    card.scale = 1.0
                y += card.height + root.rowSpacing
            }
            contentRoot.height = n > 0 ? Math.max(0, y - root.rowSpacing) : 0
        }

        function ensureRowVisible(row) {
            const card = blockRepeater.itemAt(row)
            if (!card)
                return
            const top = card.y
            const bottom = card.y + card.height
            const maxY = Math.max(0, contentHeight - height)
            if (top < contentY) {
                contentY = Math.max(0, Math.min(maxY, top))
            } else if (bottom > contentY + height) {
                contentY = Math.max(0, Math.min(maxY, bottom - height))
            }
        }

        function positionViewAtIndex(row, mode) {
            blockListView.ensureRowVisible(row)
        }

        function forceLayout() {
        }

        function dragPointerPressed(card, mouseArea, mouse) {
            if (blockListView.settling || blockListView.reordering)
                return
            const ctrl = (mouse.modifiers & Qt.ControlModifier) !== 0
            const shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
            if (!card.selected) {
                if (shift)
                    MainWindow.selectBlockRange(card.blockId, ctrl)
                else
                    MainWindow.clickBlock(card.blockId, ctrl)
            }
            const p = mouseArea.mapToItem(blockListView, mouse.x, mouse.y)
            blockListView.dragPending = true
            blockListView.dragPressBlockId = card.blockId
            blockListView.dragPressVpX = p.x
            blockListView.dragPressVpY = p.y
        }

        function dragPointerMoved(mouseArea, mouse) {
            if (blockListView.settling)
                return
            const p = mouseArea.mapToItem(blockListView, mouse.x, mouse.y)
            if (blockListView.reordering) {
                blockListView.dragCursorVpY = p.y
                blockListView.updateDragFrame()
                return
            }
            if (!blockListView.dragPending)
                return
            const dx = p.x - blockListView.dragPressVpX
            const dy = p.y - blockListView.dragPressVpY
            if (dx * dx + dy * dy < root.dragStartDistance * root.dragStartDistance)
                return
            if (blockListView.beginRowsDrag(p.y)) {
                blockListView.dragCursorVpY = p.y
                blockListView.updateDragFrame()
            }
        }

        function dragPointerReleased() {
            if (blockListView.reordering) {
                blockListView.finishDrag()
                return
            }
            blockListView.dragPending = false
        }

        function beginRowsDrag(cursorVpY) {
            const cards = blockListView.allCards()
            const n = cards.length
            const drags = []
            const rest = []
            for (let i = 0; i < n; ++i) {
                if (cards[i].selected)
                    drags.push(cards[i])
                else
                    rest.push(cards[i])
            }
            if (n < 2 || drags.length === 0 || drags.length === n) {
                blockListView.dragPending = false
                return false
            }
            const overlay = root.dragOverlay
            if (!overlay) {
                blockListView.dragPending = false
                return false
            }
            blockListView.reordering = true
            blockListView.dragPending = false
            blockListView.settling = false
            MainWindow.setHoveredBlock(-1)
            blockListView.dragCards = drags
            blockListView.restCards = rest
            blockListView.dragAllCards = cards
            blockListView.dragOriginalOrder = cards.map(function(c) { return c.blockId })
            const offsets = []
            let gapHeight = 0
            for (let i = 0; i < drags.length; ++i) {
                offsets.push(i * root.dragPilePeek)
                gapHeight = Math.max(gapHeight, offsets[i] + drags[i].height)
            }
            blockListView.dragOffsets = offsets
            blockListView.gapHeight = gapHeight
            blockListView.cardWidth = blockListView.width - 2
            blockListView.baseY = 0
            blockListView.pileGrabDy = -(drags[0].height / 2)
            blockListView.dragCursorVpY = cursorVpY
            blockListView.gapSlot = Math.min(drags[0].index, rest.length)
            blockListView.restTargets = ({})

            const yContent = cursorVpY + blockListView.contentY
            const pileTop = yContent + blockListView.pileGrabDy
            const viewTop = blockListView.mapToItem(overlay, 0, 0)
            for (let i = 0; i < drags.length; ++i) {
                const card = drags[i]
                const oldContentY = card.y
                const currentOverlayX = viewTop.x + card.x
                const currentOverlayY = viewTop.y + oldContentY - blockListView.contentY
                card.stopYAnim()
                card.startGrabScale()
                card.parent = overlay
                card.x = currentOverlayX
                card.y = currentOverlayY
                card.z = 1000 + i
                const targetY = viewTop.y + blockListView.dragCursorVpY
                        + blockListView.pileGrabDy + offsets[i]
                card.moveToY(targetY, true, root.chaseMs + i * root.staggerMs)
            }

            const arr = blockListView.computeArrangement()
            blockListView.restTargets = arr.targets
            dragGapFrame.x = 0
            dragGapFrame.width = blockListView.cardWidth
            dragGapFrame.height = blockListView.gapHeight
            dragGapFrame.y = arr.gapTop
            dragGapFrame.requestPaint()
            for (let i = 0; i < rest.length; ++i) {
                const card = rest[i]
                card.moveToY(arr.targets[String(card.blockId)], true, root.settleMs)
            }
            blockListView.autoSpeed = 0
            blockListView.autoTarget = 0
            blockListView.scrollAcc = 0
            return true
        }

        function computeArrangement() {
            const targets = ({})
            let y = blockListView.baseY
            let gapTop = blockListView.baseY
            let placed = false
            const rest = blockListView.restCards
            for (let i = 0; i < rest.length; ++i) {
                if (i === blockListView.gapSlot) {
                    gapTop = y
                    y += blockListView.gapHeight + root.rowSpacing
                    placed = true
                }
                const card = rest[i]
                targets[String(card.blockId)] = y
                y += card.height + root.rowSpacing
            }
            if (!placed)
                gapTop = y
            return { targets: targets, gapTop: gapTop }
        }

        function applyArrangement(animate) {
            const arr = blockListView.computeArrangement()
            blockListView.restTargets = arr.targets
            for (let i = 0; i < blockListView.restCards.length; ++i) {
                const card = blockListView.restCards[i]
                card.moveToY(arr.targets[String(card.blockId)], animate, root.settleMs)
            }
            dragGapFrame.moveToY(arr.gapTop, animate, root.settleMs)
        }

        function updateGap(yCursor) {
            while (true) {
                if (blockListView.gapSlot > 0) {
                    const above = blockListView.restCards[blockListView.gapSlot - 1]
                    const mid = blockListView.restTargets[String(above.blockId)]
                            + above.height / 2
                    if (yCursor <= mid) {
                        blockListView.gapSlot -= 1
                        blockListView.applyArrangement(true)
                        continue
                    }
                }
                if (blockListView.gapSlot < blockListView.restCards.length) {
                    const below = blockListView.restCards[blockListView.gapSlot]
                    const mid = blockListView.restTargets[String(below.blockId)]
                            + below.height / 2
                    if (yCursor > mid) {
                        blockListView.gapSlot += 1
                        blockListView.applyArrangement(true)
                        continue
                    }
                }
                break
            }
        }

        function updateDragFrame() {
            if (!blockListView.reordering)
                return
            const overlay = root.dragOverlay
            if (!overlay)
                return
            const viewTop = blockListView.mapToItem(overlay, 0, 0)
            const yContent = blockListView.dragCursorVpY + blockListView.contentY
            for (let i = 0; i < blockListView.dragCards.length; ++i) {
                const card = blockListView.dragCards[i]
                const ty = viewTop.y + blockListView.dragCursorVpY
                        + blockListView.pileGrabDy + blockListView.dragOffsets[i]
                card.moveToY(ty, true, root.chaseMs, root.retargetDeadzone)
            }
            blockListView.updateGap(yContent)
            const vpH = blockListView.height
            const edge = root.autoScrollEdge
            if (blockListView.dragCursorVpY < edge) {
                blockListView.autoTarget =
                        -Math.max(3.0, (edge - blockListView.dragCursorVpY) * 0.25)
            } else if (blockListView.dragCursorVpY > vpH - edge) {
                blockListView.autoTarget = Math.max(
                    3.0, (blockListView.dragCursorVpY - (vpH - edge)) * 0.25)
            } else {
                blockListView.autoTarget = 0.0
            }
            if (blockListView.autoTarget !== 0 && !autoScrollTimer.running)
                autoScrollTimer.start()
        }

        function autoScrollTick() {
            if (!blockListView.reordering) {
                blockListView.stopAutoScroll()
                return
            }
            const ramp = blockListView.autoTarget !== 0 ? root.autoScrollRamp : 0.55
            blockListView.autoSpeed +=
                    (blockListView.autoTarget - blockListView.autoSpeed) * ramp
            if (blockListView.autoTarget === 0
                    && Math.abs(blockListView.autoSpeed) < root.autoScrollMinStop) {
                blockListView.stopAutoScroll()
                return
            }
            blockListView.scrollAcc += blockListView.autoSpeed
            const step = Math.trunc(blockListView.scrollAcc)
            if (step !== 0) {
                blockListView.scrollAcc -= step
                const maxY = Math.max(0, blockListView.contentHeight - blockListView.height)
                blockListView.contentY = Math.max(
                    0, Math.min(maxY, blockListView.contentY + step))
            }
            blockListView.updateDragFrame()
        }

        function stopAutoScroll() {
            autoScrollTimer.stop()
            blockListView.autoSpeed = 0
            blockListView.autoTarget = 0
            blockListView.scrollAcc = 0
        }

        function teardownDrag(releaseScale) {
            blockListView.stopAutoScroll()
            const drags = blockListView.dragCards
            const overlay = root.dragOverlay
            for (let i = 0; i < drags.length; ++i) {
                const card = drags[i]
                card.stopYAnim()
                let contentY = card.y
                if (overlay && card.parent === overlay) {
                    const mapped = contentRoot.mapFromItem(overlay, card.x, card.y)
                    contentY = mapped.y
                }
                card.parent = contentRoot
                card.x = 0
                card.y = contentY
                card.z = 0
                if (releaseScale)
                    card.startReleaseScale()
            }
            blockListView.reordering = false
            blockListView.dragPending = false
            blockListView.dropRow = -1
        }

        function finishDrag() {
            if (!blockListView.reordering) {
                blockListView.dragPending = false
                return
            }
            const drags = blockListView.dragCards.slice()
            const rest = blockListView.restCards.slice()
            const all = blockListView.dragAllCards.slice()
            const slot = blockListView.gapSlot
            const n = blockListView.count
            const targetRow = slot < rest.length ? rest[slot].index : n
            const newOrder = rest.slice(0, slot).concat(drags, rest.slice(slot))
            const newIds = newOrder.map(function(c) { return c.blockId })
            const changed = newIds.join(",") !== blockListView.dragOriginalOrder.join(",")
            const scaleById = ({})
            for (let i = 0; i < drags.length; ++i)
                scaleById[String(drags[i].blockId)] = drags[i].scale
            blockListView.settling = true
            blockListView.teardownDrag(false)
            const startYById = ({})
            for (let i = 0; i < all.length; ++i) {
                all[i].stopYAnim()
                startYById[String(all[i].blockId)] = all[i].y
            }
            const finalY = ({})
            let y = 0
            for (let i = 0; i < newOrder.length; ++i) {
                const card = newOrder[i]
                finalY[String(card.blockId)] = y
                y += card.height + root.rowSpacing
            }
            const total = newOrder.length > 0 ? Math.max(0, y - root.rowSpacing) : 0
            contentRoot.height = total
            const rankById = ({})
            let maxStagger = 0
            for (let i = 0; i < drags.length; ++i) {
                rankById[String(drags[i].blockId)] = i
                maxStagger = Math.max(maxStagger, i * root.staggerMs)
            }
            blockListView.pendingStartYById = startYById
            blockListView.pendingFinalYById = finalY
            blockListView.pendingScaleById = scaleById
            blockListView.pendingRankById = rankById
            blockListView.pendingSettleDuration = root.settleMs + maxStagger + 20
            blockListView.dragCards = []
            blockListView.restCards = []
            blockListView.dragAllCards = []
            blockListView.dragOffsets = []
            if (changed) {
                // Commit immediately so undo/history stay in sync; the rebuilt
                // delegates start from the snapshot and settle with animation.
                MainWindow.reorderSelectedBlocksBefore(targetRow)
                Qt.callLater(blockListView.beginDeferredSettle)
            } else {
                for (let i = 0; i < all.length; ++i) {
                    const card = all[i]
                    const id = String(card.blockId)
                    const r = rankById[id]
                    const duration = root.settleMs + (r === undefined ? 0 : r * root.staggerMs)
                    card.moveToY(finalY[id], true, duration)
                }
                for (let i = 0; i < drags.length; ++i)
                    drags[i].startReleaseScale()
                dragSettleTimer.interval = blockListView.pendingSettleDuration
                dragSettleTimer.restart()
            }
        }

        function beginDeferredSettle() {
            if (!blockListView.settling)
                return
            const cards = blockListView.allCards()
            const finalY = blockListView.pendingFinalYById
            const startY = blockListView.pendingStartYById
            const rankById = blockListView.pendingRankById
            const scaleById = blockListView.pendingScaleById
            let maxDuration = root.settleMs
            for (let i = 0; i < cards.length; ++i) {
                const card = cards[i]
                const id = String(card.blockId)
                const target = finalY[id]
                if (target === undefined)
                    continue
                if (startY[id] !== undefined && Math.abs(card.y - startY[id]) > 0.5
                        && Math.abs(card.y - target) > 0.5)
                    card.y = startY[id]
                const r = rankById[id]
                const duration = root.settleMs + (r === undefined ? 0 : r * root.staggerMs)
                if (duration > maxDuration)
                    maxDuration = duration
                card.moveToY(target, true, duration)
                const sc = scaleById[id]
                if (sc !== undefined) {
                    card.scale = sc
                    card.startReleaseScale()
                }
            }
            blockListView.pendingSettleDuration = maxDuration + 20
            dragSettleTimer.interval = blockListView.pendingSettleDuration
            dragSettleTimer.restart()
        }

        function completeSettle() {
            if (!blockListView.settling)
                return
            blockListView.settling = false
            blockListView.pendingStartYById = ({})
            blockListView.pendingFinalYById = ({})
            blockListView.pendingScaleById = ({})
            blockListView.pendingRankById = ({})
            blockListView.reflowRows()
        }

        function cancelDrag() {
            if (!blockListView.reordering) {
                blockListView.dragPending = false
                return
            }
            const drags = blockListView.dragCards.slice()
            const all = blockListView.dragAllCards.slice()
            blockListView.settling = true
            blockListView.teardownDrag(true)
            for (let i = 0; i < all.length; ++i)
                all[i].stopYAnim()
            const finalY = ({})
            let y = 0
            for (let i = 0; i < all.length; ++i) {
                const card = all[i]
                finalY[String(card.blockId)] = y
                y += card.height + root.rowSpacing
            }
            const total = all.length > 0 ? Math.max(0, y - root.rowSpacing) : 0
            contentRoot.height = total
            const rank = ({})
            for (let i = 0; i < drags.length; ++i)
                rank[String(drags[i].blockId)] = i
            let maxStagger = 0
            for (let i = 0; i < all.length; ++i) {
                const card = all[i]
                const id = String(card.blockId)
                const r = rank[id]
                const duration = root.settleMs + (r === undefined ? 0 : r * root.staggerMs)
                if (r !== undefined)
                    maxStagger = Math.max(maxStagger, r * root.staggerMs)
                card.moveToY(finalY[id], true, duration)
            }
            blockListView.pendingStartYById = ({})
            blockListView.pendingFinalYById = ({})
            blockListView.pendingScaleById = ({})
            blockListView.pendingRankById = ({})
            blockListView.pendingSettleDuration = root.settleMs + maxStagger + 20
            blockListView.dragCards = []
            blockListView.restCards = []
            blockListView.dragAllCards = []
            blockListView.dragOffsets = []
            dragSettleTimer.interval = blockListView.pendingSettleDuration
            dragSettleTimer.restart()
        }

        Timer {
            id: dragSettleTimer
            interval: 10
            repeat: false
            onTriggered: blockListView.completeSettle()
        }

        Timer {
            id: autoScrollTimer
            interval: 16
            repeat: true
            onTriggered: blockListView.autoScrollTick()
        }

        Item {
            id: contentRoot
            x: 0
            y: 0
            width: blockListView.width
            height: 0

            Repeater {
                id: blockRepeater
                model: Blocks

            delegate: Rectangle {
                id: blockCard
                required property int index
                required property int blockId
                required property int order
                required property string sourceText
                required property string translationText
                required property bool selected

                readonly property bool sentenceCardVisible: MainWindow.sentenceTranslateVisible
                        && MainWindow.sentenceTranslateBlockId === blockCard.blockId

                objectName: "textCard_" + blockCard.blockId
                width: blockListView.width - 2
                height: Math.max(
                    Theme.controlHeightSm,
                    cardColumn.height + 2 * Theme.spaceHalf
                )
                radius: Theme.radiusMd
                color: blockCard.selected
                       || (!blockListView.reordering && cardMouse.containsMouse)
                       || (!blockListView.reordering
                           && MainWindow.hoveredBlockId === blockCard.blockId)
                       ? Theme.accentSelected : Theme.bgRecessed
                x: 0
                y: 0
                transformOrigin: Item.Top
                scale: 1.0

                function stopYAnim() {
                    rowYAnim.stop()
                }

                function moveToY(targetY, animate, duration, deadZone) {
                    const dz = deadZone === undefined ? 0 : deadZone
                    if (Math.abs(blockCard.y - targetY) < 0.01)
                        return
                    if (rowYAnim.running && Math.abs(rowYAnim.to - targetY) <= dz)
                        return
                    if (!animate || !Theme.animationEnabled) {
                        rowYAnim.stop()
                        blockCard.y = targetY
                        return
                    }
                    rowYAnim.stop()
                    rowYAnim.duration = (duration === undefined || duration === null)
                        ? root.settleMs : duration
                    rowYAnim.to = targetY
                    rowYAnim.restart()
                }

                function startGrabScale() {
                    if (!Theme.animationEnabled) {
                        blockCard.scale = 1.0
                        return
                    }
                    releaseScaleAnim.stop()
                    grabScaleAnim.stop()
                    blockCard.scale = 1.0
                    grabScaleAnim.restart()
                }

                function startReleaseScale() {
                    if (!Theme.animationEnabled) {
                        blockCard.scale = 1.0
                        return
                    }
                    grabScaleAnim.stop()
                    releaseScaleAnim.stop()
                    releaseScaleAnim.restart()
                }

                NumberAnimation {
                    id: rowYAnim
                    target: blockCard
                    property: "y"
                    duration: root.settleMs
                    easing.type: Easing.OutCubic
                }

                SequentialAnimation {
                    id: grabScaleAnim
                    NumberAnimation {
                        target: blockCard
                        property: "scale"
                        to: root.scalePress
                        duration: root.grabDipMs
                        easing.type: Easing.OutCubic
                    }
                    NumberAnimation {
                        target: blockCard
                        property: "scale"
                        to: root.grabScale
                        duration: root.scaleInMs - root.grabDipMs
                        easing.type: Easing.OutCubic
                    }
                }

                NumberAnimation {
                    id: releaseScaleAnim
                    target: blockCard
                    property: "scale"
                    to: 1.0
                    duration: root.scaleOutMs
                    easing.type: Easing.OutCubic
                }

                Component.onCompleted: blockListView.onCardCreated(blockCard)
                onHeightChanged: blockListView.requestReflow()

                HoverHandler {
                    onHoveredChanged: {
                        if (blockListView.reordering)
                            return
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
                    enabled: !blockListView.reordering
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
                        font.pixelSize: Theme.fontSizeBody
                        font.weight: Font.Bold
                        color: Theme.textPrimary
                    }

                    MouseArea {
                        id: dragMouse
                        anchors.fill: parent
                        enabled: blockListView.count >= 2 && !blockListView.settling
                        acceptedButtons: Qt.LeftButton
                        cursorShape: blockListView.reordering
                                     ? Qt.ClosedHandCursor
                                     : Qt.SizeAllCursor

                        onPressed: function(mouse) {
                            mouse.accepted = true
                            blockListView.dragPointerPressed(blockCard, dragMouse, mouse)
                        }
                        onPositionChanged: function(mouse) {
                            blockListView.dragPointerMoved(dragMouse, mouse)
                        }
                        onReleased: function(mouse) {
                            blockListView.dragPointerReleased()
                        }
                        onCanceled: blockListView.cancelDrag()
                    }
                }

                Column {
                    id: cardColumn
                    anchors.left: parent.left
                    anchors.leftMargin: 28
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.space1
                    anchors.top: parent.top
                    anchors.topMargin: Theme.spaceHalf
                    height: childrenRect.height
                    spacing: Theme.space1

                    TextArea {
                        id: sourceArea
                        objectName: "sourceTextEditor"
                        property int blockId: blockCard.blockId
                        visible: root.showSource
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
                        // Swallow the press so TextArea never shows Qt's
                        // default menu; the text-editing menu opens instead.
                        MouseArea {
                            anchors.fill: parent
                            acceptedButtons: Qt.RightButton
                            onPressed: function(mouse) {
                                mouse.accepted = true
                                var win = blockCard.Window.window
                                if (!win)
                                    return
                                var p = sourceArea.mapToItem(
                                    win.contentItem, mouse.x, mouse.y)
                                textEditContextMenu.openAt(sourceArea, win.contentItem, p.x, p.y)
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
                        // Swallow the press so TextArea never shows Qt's
                        // default menu; the text-editing menu opens instead.
                        MouseArea {
                            anchors.fill: parent
                            acceptedButtons: Qt.RightButton
                            onPressed: function(mouse) {
                                mouse.accepted = true
                                var win = blockCard.Window.window
                                if (!win)
                                    return
                                var p = translationArea.mapToItem(
                                    win.contentItem, mouse.x, mouse.y)
                                textEditContextMenu.openAt(translationArea, win.contentItem, p.x, p.y)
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

                    Rectangle {
                        id: sentenceCard
                        objectName: "sentenceTranslateCard"
                        visible: blockCard.sentenceCardVisible
                        width: cardColumn.width
                        height: visible ? sentenceInner.implicitHeight + Theme.space2 : 0
                        radius: Theme.radiusSm
                        color: Theme.bgCard
                        border.width: 1
                        border.color: Theme.withAlpha(Theme.accent, 0.55)

                        Column {
                            id: sentenceInner
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.leftMargin: Theme.space1
                            anchors.rightMargin: Theme.space1
                            anchors.topMargin: Theme.space1
                            spacing: Theme.spaceHalf

                            Item {
                                width: sentenceInner.width
                                height: Theme.controlHeightSm

                                Text {
                                    anchors.left: parent.left
                                    anchors.right: sentenceHeaderButtons.left
                                    anchors.rightMargin: Theme.space1
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: qsTranslate("ReviewTranslate", "Translate Sentence")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                    elide: Text.ElideRight
                                }

                                Row {
                                    id: sentenceHeaderButtons
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.spaceHalf

                                    TextActionButton {
                                        objectName: "sentenceTranslateRetry"
                                        label: qsTranslate("ReviewTranslate", "Retry")
                                        available: !MainWindow.sentenceTranslateBusy
                                        onClicked: MainWindow.retryTranslateSentence()
                                    }
                                    TextActionButton {
                                        objectName: "sentenceTranslateClose"
                                        label: qsTranslate("ReviewTranslate", "Close")
                                        onClicked: MainWindow.closeSentenceTranslate()
                                    }
                                }
                            }

                            Text {
                                visible: MainWindow.sentenceTranslateBusy
                                width: sentenceInner.width
                                text: qsTranslate("ReviewTranslate", "Generating candidates…")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                                wrapMode: Text.Wrap
                            }

                            Text {
                                visible: !MainWindow.sentenceTranslateBusy
                                         && String(MainWindow.sentenceTranslateError || "").length > 0
                                width: sentenceInner.width
                                text: String(MainWindow.sentenceTranslateError || "")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.danger
                                wrapMode: Text.Wrap
                            }

                            Repeater {
                                model: MainWindow.sentenceTranslateCandidates

                                delegate: Rectangle {
                                    id: sentenceCandidate
                                    required property var modelData
                                    required property int index
                                    width: sentenceInner.width
                                    height: sentenceCandidateInner.implicitHeight + Theme.space1
                                    radius: Theme.radiusSm
                                    color: sentenceCandidateMouse.containsMouse
                                           ? Theme.accentSelected : Theme.bgRecessed
                                    border.width: 1
                                    border.color: Theme.border

                                    Column {
                                        id: sentenceCandidateInner
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.top: parent.top
                                        anchors.leftMargin: Theme.space1
                                        anchors.rightMargin: Theme.space1
                                        anchors.topMargin: Theme.spaceHalf
                                        spacing: Theme.spaceHalf

                                        Text {
                                            width: sentenceCandidateInner.width
                                            text: String(sentenceCandidate.modelData.text || "")
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeBody
                                            color: Theme.textPrimary
                                            wrapMode: Text.Wrap
                                        }
                                        Text {
                                            visible: String(sentenceCandidate.modelData.reason || "").length > 0
                                            width: sentenceCandidateInner.width
                                            text: String(sentenceCandidate.modelData.reason || "")
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.textSecondary
                                            wrapMode: Text.Wrap
                                        }
                                    }

                                    MouseArea {
                                        id: sentenceCandidateMouse
                                        objectName: "sentenceCandidate_" + sentenceCandidate.index
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: MainWindow.applySentenceCandidate(sentenceCandidate.index)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            }

            Rectangle {
                id: dragDim
                visible: blockListView.reordering
                x: 0
                y: 0
                width: contentRoot.width
                height: contentRoot.height
                color: Qt.rgba(0, 0, 0, root.dragDimAlpha)
                z: 50
            }

            Canvas {
                id: dragGapFrame
                objectName: "blockDropIndicator"
                visible: blockListView.reordering
                x: 0
                y: 0
                width: 0
                height: 0
                z: 51

                NumberAnimation {
                    id: gapYAnim
                    target: dragGapFrame
                    property: "y"
                    duration: root.settleMs
                    easing.type: Easing.OutCubic
                }

                function moveToY(targetY, animate, duration) {
                    if (Math.abs(dragGapFrame.y - targetY) < 0.01)
                        return
                    if (!animate || !Theme.animationEnabled) {
                        gapYAnim.stop()
                        dragGapFrame.y = targetY
                        return
                    }
                    gapYAnim.stop()
                    gapYAnim.duration = (duration === undefined || duration === null)
                        ? root.settleMs : duration
                    gapYAnim.to = targetY
                    gapYAnim.restart()
                }

                onWidthChanged: dragGapFrame.requestPaint()
                onHeightChanged: dragGapFrame.requestPaint()
                onVisibleChanged: {
                    if (visible)
                        dragGapFrame.requestPaint()
                }
                onPaint: {
                    const ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    if (width <= 0 || height <= 0)
                        return
                    const accent = Theme.accent
                    const r = Math.round(accent.r * 255)
                    const g = Math.round(accent.g * 255)
                    const b = Math.round(accent.b * 255)
                    const penWidth = 3
                    const inset = Math.floor(penWidth / 2) + 1
                    const rx = inset
                    const ry = inset
                    const rw = width - 2 * inset
                    const rh = height - 2 * inset
                    const radius = 6
                    if (rw <= 0 || rh <= 0)
                        return
                    ctx.beginPath()
                    ctx.moveTo(rx + radius, ry)
                    ctx.lineTo(rx + rw - radius, ry)
                    ctx.arcTo(rx + rw, ry, rx + rw, ry + radius, radius)
                    ctx.lineTo(rx + rw, ry + rh - radius)
                    ctx.arcTo(rx + rw, ry + rh, rx + rw - radius, ry + rh, radius)
                    ctx.lineTo(rx + radius, ry + rh)
                    ctx.arcTo(rx, ry + rh, rx, ry + rh - radius, radius)
                    ctx.lineTo(rx, ry + radius)
                    ctx.arcTo(rx, ry, rx + radius, ry, radius)
                    ctx.closePath()
                    ctx.fillStyle = "rgba(" + r + "," + g + "," + b + ",0.18)"
                    ctx.fill()
                    ctx.setLineDash([9, 5.4])
                    ctx.lineWidth = penWidth
                    ctx.strokeStyle = "rgb(" + r + "," + g + "," + b + ")"
                    ctx.stroke()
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

    Shortcut {
        sequence: "Escape"
        enabled: blockListView.reordering
        onActivated: blockListView.cancelDrag()
    }

    Connections {
        target: root.Window.window
        function onActiveChanged() {
            if (!active && blockListView.reordering)
                blockListView.cancelDrag()
        }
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
                    blockListView.ensureRowVisible(row)
            }
        }
        function onCurrentPageIndexChanged() {
            blockListView.cancelDrag()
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
            if (!MainWindow.softKeyboardEnabled)
                return
            var se = root.sourceEditor
            var te = root.translationEditor
            if (se && se.activeFocus)
                root.syncSoftKeyboardFor("source")
            else if (te && te.activeFocus)
                root.syncSoftKeyboardFor("translation")
        }
    }

    Component.onCompleted: {
        if (MainWindow.selectedBlockCount === 1) {
            var row = MainWindow.currentBlockRow(MainWindow.singleSelectedBlockId)
            if (row >= 0)
                blockListView.ensureRowVisible(row)
        }
    }
}
