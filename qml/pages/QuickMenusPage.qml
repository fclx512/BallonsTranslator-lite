pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "quickMenusPage"
    spacing: Theme.space3
    Layout.fillWidth: true

    property int selectedSlot: 0
    property int dragHoverSlot: -1
    property bool dragActive: false
    property real dragSceneX: 0
    property real dragSceneY: 0
    property int dragSourceSlot: -1
    property int dragSourceIndex: -1
    property string dragCmdId: ""
    property bool dragOverPalette: false
    readonly property int cardHeight: Theme.space6
    readonly property int cardSpacing: Theme.spaceHalf

    function addPaletteCommand(cmdId) {
        var target = page.selectedSlot
        var count = SettingsQuickMenus.previewSlotCount
        if (target < 0 || target >= count)
            target = 0
        SettingsQuickMenus.addCommand(target, 99, String(cmdId || ""), -1, -1)
    }

    function dropCommand(slotIndex, cmdId) {
        var text = String(cmdId || "")
        if (!text)
            return false
        var count = SettingsQuickMenus.previewSlotCount
        if (count <= 0)
            return false
        var target = Math.max(0, Math.min(Number(slotIndex), count - 1))
        page.selectedSlot = target
        page.dragHoverSlot = -1
        SettingsQuickMenus.addCommand(target, 99, text, -1, -1)
        return true
    }

    function beginCardDrag(slotIndex, cmdIndex, cmdId, sceneX, sceneY) {
        page.dragSourceSlot = Number(slotIndex)
        page.dragSourceIndex = Number(cmdIndex)
        page.dragCmdId = String(cmdId || "")
        page.dragActive = true
        page.updateDragHover(sceneX, sceneY)
    }

    function finishCardDrag() {
        var srcSlot = page.dragSourceSlot
        var srcIndex = page.dragSourceIndex
        var cmdId = page.dragCmdId
        var overPalette = page.dragOverPalette
        var target = page.dragHoverSlot
        var sceneX = page.dragSceneX
        var sceneY = page.dragSceneY
        page.dragHoverSlot = -1
        page.dragActive = false
        page.dragOverPalette = false
        page.dragSourceSlot = -1
        page.dragSourceIndex = -1
        page.dragCmdId = ""
        if (srcSlot < 0 || !cmdId)
            return
        if (overPalette) {
            SettingsQuickMenus.removeCommand(srcSlot, srcIndex)
            return
        }
        var item = page.slotAtScene(sceneX, sceneY)
        if (target < 0)
            target = item ? page.slotIndexFromName(item.objectName) : -1
        if (target < 0)
            return
        var insertIndex = item
                ? page.insertIndexForSlot(item, sceneX, sceneY)
                : 999
        if (target === srcSlot && srcIndex < insertIndex)
            insertIndex -= 1
        page.selectedSlot = target
        SettingsQuickMenus.addCommand(target, insertIndex, cmdId, srcSlot, srcIndex)
    }

    function insertIndexForSlot(slotItem, sceneX, sceneY) {
        var commands = slotItem.commands || []
        var count = commands.length
        if (count <= 0)
            return 0
        var local = slotItem.mapFromItem(null, sceneX, sceneY)
        if (SettingsQuickMenus.currentIsList) {
            var rowHeight = page.cardHeight
            var row = Math.floor(local.y / rowHeight)
            if (local.y - row * rowHeight > rowHeight / 2)
                row += 1
            return Math.max(0, Math.min(row, count))
        }
        var step = page.cardHeight + page.cardSpacing
        var rel = local.y - slotItem.height / 2
        var idx = Math.round(rel / step + (count - 1) / 2)
        return Math.max(0, Math.min(idx, count))
    }

    function paletteContainsScene(sceneX, sceneY) {
        var areas = [commandPaletteFlow, togglePaletteFlow]
        for (var i = 0; i < areas.length; i++) {
            var area = areas[i]
            if (!area || area.width <= 0 || area.height <= 0)
                continue
            var local = area.mapFromItem(null, sceneX, sceneY)
            if (local.x >= 0 && local.x <= area.width
                    && local.y >= 0 && local.y <= area.height)
                return true
        }
        return false
    }

    function slotIndexFromName(name) {
        var idx = String(name || "").lastIndexOf("_")
        if (idx < 0)
            return -1
        var parsed = parseInt(String(name).substring(idx + 1), 10)
        return isNaN(parsed) ? -1 : parsed
    }

    function slotAtScene(sceneX, sceneY) {
        var prefix = SettingsQuickMenus.currentIsList ? "quickListSlot_" : "quickRingSlot_"
        var area = SettingsQuickMenus.currentIsList ? listArea : ringArea
        var stack = [area]
        while (stack.length > 0) {
            var parent = stack.pop()
            var kids = parent.children || []
            for (var i = 0; i < kids.length; i++) {
                var child = kids[i]
                var name = String(child.objectName || "")
                if (name.indexOf(prefix) === 0) {
                    var local = child.mapFromItem(null, sceneX, sceneY)
                    if (local.x >= 0 && local.x <= child.width
                            && local.y >= 0 && local.y <= child.height) {
                        return child
                    }
                } else if (child.children && child.children.length > 0) {
                    stack.push(child)
                }
            }
        }
        return null
    }

    function updateDragHover(sceneX, sceneY) {
        page.dragSceneX = sceneX
        page.dragSceneY = sceneY
        page.dragOverPalette = page.paletteContainsScene(sceneX, sceneY)
        var target = page.dragOverPalette
                ? null
                : page.slotAtScene(sceneX, sceneY)
        page.dragHoverSlot = target ? page.slotIndexFromName(target.objectName) : -1
    }

    function finishDrag(cmdId) {
        var target = page.dragHoverSlot
        if (target < 0) {
            var item = page.slotAtScene(page.dragSceneX, page.dragSceneY)
            target = item ? page.slotIndexFromName(item.objectName) : -1
        }
        if (target >= 0)
            page.dropCommand(target, cmdId)
        page.dragHoverSlot = -1
        page.dragOverPalette = false
        page.dragActive = false
    }

    function colorForKey(key) {
        if (key === "accentDetect")
            return Theme.accentDetect
        if (key === "accentOCR")
            return Theme.accentOCR
        if (key === "accentInpaint")
            return Theme.accentInpaint
        if (key === "accentTranslate")
            return Theme.accentTranslate
        if (key === "danger")
            return Theme.danger
        return Theme.accent
    }

    Item {
        id: keyCatcher
        Layout.preferredWidth: 0
        Layout.preferredHeight: 0
        focus: SettingsQuickMenus.triggerRecording
        Keys.onPressed: function(event) {
            if (SettingsQuickMenus.triggerRecording) {
                if (!event.isAutoRepeat)
                    SettingsQuickMenus.commitTriggerRecording(event.key, event.modifiers)
                event.accepted = true
            }
        }
    }

    Connections {
        target: SettingsQuickMenus
        function onTriggerRecordingChanged() {
            if (SettingsQuickMenus.triggerRecording)
                keyCatcher.forceActiveFocus()
        }
    }

    ConfirmDialog {
        id: resetConfirm
        dialogTitle: qsTranslate("PieMenuEditor", "Reset")
        message: qsTranslate("PieMenuEditor", "Reset all quick menus to the default layout?")
        confirmText: qsTranslate("ConfigPanel", "Yes")
        cancelText: qsTranslate("ConfigPanel", "No")
        onConfirmed: SettingsQuickMenus.resetDefaults()
    }

    Rectangle {
        Layout.fillWidth: true
        color: Theme.bgCard
        radius: Theme.radiusLg
        border.width: 1
        border.color: Theme.border
        implicitHeight: toolbarColumn.implicitHeight + Theme.space2 + Theme.space3

        ColumnLayout {
            id: toolbarColumn
            x: Theme.space3
            y: Theme.space2
            width: parent.width - Theme.space3 * 2
            spacing: Theme.space2

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Flickable {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeight
                contentWidth: tabsRow.width
                clip: true
                flickableDirection: Flickable.HorizontalFlick

                RowLayout {
                    id: tabsRow
                    height: Theme.controlHeight
                    spacing: Theme.space1

                    Repeater {
                        model: SettingsQuickMenus.tabsModel

                        delegate: RowLayout {
                            id: tabDelegate
                            required property string modelData
                            required property int index

                            spacing: 0

                            AppButton {
                                objectName: "quickMenuTab" + tabDelegate.index
                                variant: tabDelegate.index === SettingsQuickMenus.currentIndex ? "secondary" : "ghost"
                                selected: tabDelegate.index === SettingsQuickMenus.currentIndex
                                text: tabDelegate.modelData
                                onClicked: {
                                    page.selectedSlot = 0
                                    SettingsQuickMenus.setCurrentIndex(tabDelegate.index)
                                }
                            }
                            IconButton {
                                iconSource: "../assets/icons/close.svg"
                                iconTint: Theme.textSecondary
                                tip: qsTranslate("PieMenuEditor", "Close Tab")
                                onClicked: SettingsQuickMenus.deleteMenu(tabDelegate.index)
                            }
                        }
                    }
                }
            }

            AppButton {
                objectName: "newQuickMenuButton"
                text: qsTranslate("PieMenuEditor", "New Menu")
                onClicked: SettingsQuickMenus.newMenu()
            }
            AppButton {
                text: qsTranslate("PieMenuEditor", "Reset to Defaults")
                onClicked: resetConfirm.open()
            }
            AppButton {
                text: qsTranslate("PieMenuEditor", "Save as Default")
                onClicked: SettingsQuickMenus.saveAsDefault()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceRow

            Text {
                text: qsTranslate("PieMenuEditor", "Name:")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            AppTextField {
                objectName: "quickMenuNameField"
                Layout.fillWidth: true
                enabled: SettingsQuickMenus.currentHasMenu
                fieldValue: SettingsQuickMenus.currentName
                onEdited: function(text) {
                    SettingsQuickMenus.setName(text)
                }
            }

            Text {
                text: qsTranslate("PieMenuEditor", "Trigger Key:")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            AppButton {
                objectName: "quickMenuTriggerButton"
                enabled: SettingsQuickMenus.currentHasMenu
                selected: SettingsQuickMenus.triggerRecording
                Layout.preferredWidth: Theme.comboWidthShort
                tip: SettingsQuickMenus.triggerPlaceholder
                text: SettingsQuickMenus.triggerRecording
                      ? "…"
                      : (SettingsQuickMenus.currentTriggerDisplay.length > 0
                         ? SettingsQuickMenus.currentTriggerDisplay
                         : SettingsQuickMenus.triggerPlaceholder)
                onClicked: {
                    if (SettingsQuickMenus.triggerRecording)
                        SettingsQuickMenus.cancelTriggerRecording()
                    else
                        SettingsQuickMenus.startTriggerRecording()
                }
            }
            IconButton {
                visible: SettingsQuickMenus.currentHasTrigger
                iconSource: "../assets/icons/close.svg"
                iconTint: Theme.textSecondary
                tip: qsTranslate("PieMenuEditor", "Clear trigger key")
                onClicked: SettingsQuickMenus.clearTrigger()
            }
            Rectangle {
                visible: SettingsQuickMenus.conflictVisible
                radius: height / 2
                color: Theme.withAlpha(Theme.danger, 0.14)
                implicitWidth: conflictText.implicitWidth + Theme.space4
                implicitHeight: conflictText.implicitHeight + Theme.space1

                Text {
                    id: conflictText
                    anchors.centerIn: parent
                    text: SettingsQuickMenus.conflictText
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.danger
                }
            }
            Item { Layout.fillWidth: true }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceRow

            Text {
                text: qsTranslate("PieMenuEditor", "Style:")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            AppComboBox {
                objectName: "quickMenuStyleCombo"
                enabled: SettingsQuickMenus.currentHasMenu
                Layout.preferredWidth: Theme.comboWidthShort
                model: [
                    qsTranslate("PieMenuEditor", "Ring"),
                    qsTranslate("PieMenuEditor", "List")
                ]
                currentIndex: SettingsQuickMenus.currentStyleIndex
                onActivated: function(index) {
                    SettingsQuickMenus.setStyleIndex(index)
                }
            }

            Text {
                visible: !SettingsQuickMenus.currentIsList
                text: qsTranslate("PieMenuEditor", "Sectors:")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            AppComboBox {
                visible: !SettingsQuickMenus.currentIsList
                enabled: SettingsQuickMenus.currentHasMenu
                Layout.preferredWidth: Theme.comboWidthShort
                model: ["4", "6", "8"]
                currentIndex: SettingsQuickMenus.currentSectorsIndex
                onActivated: function(index) {
                    SettingsQuickMenus.setSectorsIndex(index)
                }
            }

            Text {
                visible: SettingsQuickMenus.currentIsList
                text: qsTranslate("PieMenuEditor", "Direction:")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            AppComboBox {
                visible: SettingsQuickMenus.currentIsList
                enabled: SettingsQuickMenus.currentHasMenu
                Layout.preferredWidth: Theme.comboWidthShort
                model: [
                    qsTranslate("PieMenuEditor", "Right"),
                    qsTranslate("PieMenuEditor", "Left")
                ]
                currentIndex: SettingsQuickMenus.currentDirectionIndex
                onActivated: function(index) {
                    SettingsQuickMenus.setDirectionIndex(index)
                }
            }
            Item { Layout.fillWidth: true }
        }
        }
    }

    // ── Live preview ────────────────────────────────────────
    Rectangle {
        id: previewFrame
        Layout.fillWidth: true
        Layout.preferredHeight: Theme.controlHeight * 11 + Theme.space2
        radius: Theme.radiusMd
        color: Theme.bgRecessed
        border.width: 1
        border.color: Theme.border

        readonly property real previewScale: 0.72

        Item {
            id: ringArea
            anchors.fill: parent
            visible: !SettingsQuickMenus.currentIsList

            Item {
                id: ringStage
                width: 500
                height: 500
                x: (ringArea.width - width * previewFrame.previewScale) / 2
                y: (ringArea.height - height * previewFrame.previewScale) / 2
                transformOrigin: Item.TopLeft
                scale: previewFrame.previewScale

                Repeater {
                    model: SettingsQuickMenus.previewModel

                    delegate: Rectangle {
                        required property int slotIndex
                        required property int slotCount

                        property real spokeAngle: -Math.PI / 2
                                                  + slotIndex * 2 * Math.PI
                                                    / Math.max(1, slotCount)

                        width: 142 - 42
                        height: 1
                        x: 250 + Math.cos(spokeAngle) * 42
                        y: 250 + Math.sin(spokeAngle) * 42
                        color: Theme.border
                        opacity: 0.75
                        transformOrigin: Item.Left
                        rotation: -90 + slotIndex * 360 / Math.max(1, slotCount)
                    }
                }

                Rectangle {
                    x: 250 - 42
                    y: 250 - 42
                    width: 84
                    height: 84
                    radius: 42
                    color: "transparent"
                    border.width: 2
                    border.color: Theme.border
                }

                Text {
                    x: 250 - width / 2
                    y: 250 - 42 - 26
                    width: 160
                    horizontalAlignment: Text.AlignHCenter
                    text: SettingsQuickMenus.currentDisplayName
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }

                Repeater {
                    model: SettingsQuickMenus.previewModel

                    delegate: Item {
                        id: ringSlot
                        objectName: "quickRingSlot_" + slotIndex
                        required property int slotIndex
                        required property var commands
                        required property int slotCount

                        property real angle: -Math.PI / 2
                                             + slotIndex * 2 * Math.PI
                                               / Math.max(1, slotCount)

                        width: Math.max(120, ringSlotCards.childrenRect.width)
                        height: Math.max(Theme.controlHeightSm, ringSlotCards.childrenRect.height)
                        x: 250 + 142 * Math.cos(angle) - width / 2
                        y: 250 + 142 * Math.sin(angle) - height / 2
                        z: 2

                        Rectangle {
                            anchors.fill: parent
                            visible: ringSlot.commands.length === 0
                                     && (page.selectedSlot === ringSlot.slotIndex
                                         || page.dragHoverSlot === ringSlot.slotIndex)
                            radius: Theme.radiusMd
                            color: page.dragHoverSlot === ringSlot.slotIndex
                                   ? Theme.accentSelected : "transparent"
                            border.width: 1
                            border.color: Theme.accent
                        }

                        MouseArea {
                            anchors.fill: parent
                            onClicked: page.selectedSlot = ringSlot.slotIndex
                        }

                        Column {
                            id: ringSlotCards
                            anchors.centerIn: parent
                            spacing: page.cardSpacing

                            Repeater {
                                model: ringSlot.commands

                                delegate: Rectangle {
                                    id: ringChip
                                    objectName: "quickRingCard_" + ringSlot.slotIndex + "_" + index
                                    required property var modelData
                                    required property int index

                                    width: ringChipRow.implicitWidth + 16
                                    height: page.cardHeight
                                    radius: Theme.radiusMd
                                    color: Theme.bgCard
                                    border.width: 1
                                    border.color: page.dragActive
                                                  && page.dragSourceSlot === ringSlot.slotIndex
                                                  && page.dragSourceIndex === index
                                                  ? Theme.accent : Theme.border
                                    opacity: page.dragActive
                                             && page.dragSourceSlot === ringSlot.slotIndex
                                             && page.dragSourceIndex === index
                                             ? 0.45 : 1.0

                                    MouseArea {
                                        anchors.fill: parent
                                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                                        onClicked: function(mouse) {
                                            if (mouse.button === Qt.RightButton) {
                                                SettingsQuickMenus.removeCommand(ringSlot.slotIndex, ringChip.index)
                                            } else {
                                                page.selectedSlot = ringSlot.slotIndex
                                            }
                                        }
                                    }

                                    DragHandler {
                                        id: ringChipDrag
                                        target: null
                                        acceptedButtons: Qt.LeftButton
                                        onActiveChanged: {
                                            if (active) {
                                                page.beginCardDrag(
                                                    ringSlot.slotIndex,
                                                    ringChip.index,
                                                    ringChip.modelData.cmdId,
                                                    centroid.scenePosition.x,
                                                    centroid.scenePosition.y)
                                            } else {
                                                page.finishCardDrag()
                                            }
                                        }
                                        onCentroidChanged: {
                                            if (active)
                                                page.updateDragHover(
                                                    centroid.scenePosition.x,
                                                    centroid.scenePosition.y)
                                        }
                                    }

                                    Row {
                                        id: ringChipRow
                                        anchors.centerIn: parent
                                        spacing: 4

                                        Rectangle {
                                            visible: ringChip.modelData.isToggle
                                            anchors.verticalCenter: parent.verticalCenter
                                            width: 12
                                            height: 12
                                            radius: 3
                                            color: "transparent"
                                            border.width: 1
                                            border.color: Theme.textMuted
                                        }
                                        Text {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: ringChip.modelData.label
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.textPrimary
                                        }
                                        Text {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: String(ringSlot.slotIndex + 1)
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.textMuted
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Item {
            id: listArea
            anchors.fill: parent
            visible: SettingsQuickMenus.currentIsList

            Column {
                id: listPanels
                width: 260
                height: childrenRect.height
                spacing: Theme.space1
                x: SettingsQuickMenus.currentDirectionIndex === 1
                   ? Theme.space4
                   : listArea.width - width - Theme.space4
                y: (listArea.height - height) / 2

                Repeater {
                    model: SettingsQuickMenus.previewModel

                    delegate: Item {
                        id: listPanel
                        objectName: "quickListSlot_" + slotIndex
                        required property int slotIndex
                        required property var commands

                        width: listPanels.width
                        height: Math.max(Theme.controlHeightSm, listPanelRows.childrenRect.height)

                        Rectangle {
                            anchors.fill: parent
                            visible: listPanel.commands.length > 0
                                     || page.selectedSlot === listPanel.slotIndex
                                     || page.dragHoverSlot === listPanel.slotIndex
                            radius: Theme.radiusMd
                            color: page.dragHoverSlot === listPanel.slotIndex
                                   ? Theme.accentSelected : Theme.bgCard
                            border.width: page.dragHoverSlot === listPanel.slotIndex ? 2 : 1
                            border.color: page.selectedSlot === listPanel.slotIndex
                                          || page.dragHoverSlot === listPanel.slotIndex
                                          ? Theme.accent : Theme.border
                        }

                        MouseArea {
                            anchors.fill: parent
                            onClicked: page.selectedSlot = listPanel.slotIndex
                        }

                        Column {
                            id: listPanelRows
                            width: parent.width
                            spacing: 0

                            Repeater {
                                model: listPanel.commands

                                delegate: Rectangle {
                                    id: listChip
                                    objectName: "quickListCard_" + listPanel.slotIndex + "_" + index
                                    required property var modelData
                                    required property int index

                                    width: listPanelRows.width
                                    height: page.cardHeight
                                    radius: Theme.radiusSm
                                    color: "transparent"
                                    opacity: page.dragActive
                                             && page.dragSourceSlot === listPanel.slotIndex
                                             && page.dragSourceIndex === index
                                             ? 0.45 : 1.0

                                    MouseArea {
                                        anchors.fill: parent
                                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                                        onClicked: function(mouse) {
                                            if (mouse.button === Qt.RightButton) {
                                                SettingsQuickMenus.removeCommand(listPanel.slotIndex, listChip.index)
                                            } else {
                                                page.selectedSlot = listPanel.slotIndex
                                            }
                                        }
                                    }

                                    DragHandler {
                                        id: listChipDrag
                                        target: null
                                        acceptedButtons: Qt.LeftButton
                                        onActiveChanged: {
                                            if (active) {
                                                page.beginCardDrag(
                                                    listPanel.slotIndex,
                                                    listChip.index,
                                                    listChip.modelData.cmdId,
                                                    centroid.scenePosition.x,
                                                    centroid.scenePosition.y)
                                            } else {
                                                page.finishCardDrag()
                                            }
                                        }
                                        onCentroidChanged: {
                                            if (active)
                                                page.updateDragHover(
                                                    centroid.scenePosition.x,
                                                    centroid.scenePosition.y)
                                        }
                                    }

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: Theme.space2
                                        anchors.rightMargin: Theme.space2
                                        spacing: Theme.space1

                                        Rectangle {
                                            visible: listChip.modelData.isToggle
                                            Layout.preferredWidth: 12
                                            Layout.preferredHeight: 12
                                            Layout.alignment: Qt.AlignVCenter
                                            radius: 3
                                            color: "transparent"
                                            border.width: 1
                                            border.color: Theme.textMuted
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            text: listChip.modelData.label
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.textPrimary
                                            elide: Text.ElideRight
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ── Command palette ─────────────────────────────────────
    Text {
        Layout.fillWidth: true
        text: SettingsQuickMenus.paletteHint
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
        wrapMode: Text.Wrap
    }

    Flow {
        id: commandPaletteFlow
        objectName: "quickCommandPalette"
        Layout.fillWidth: true
        spacing: Theme.space2

        Repeater {
            model: SettingsQuickMenus.commandsModel

            delegate: Rectangle {
                id: paletteCard
                objectName: "quickPaletteCard_" + cmdId
                required property string cmdId
                required property string label
                required property string categoryLabel
                required property string categoryKey
                required property bool used

                width: Math.min(Theme.comboWidthMedium,
                                Math.max(Theme.comboWidthShort,
                                         Math.max(cardLabel.implicitWidth, cardCategory.implicitWidth)
                                         + Theme.space4))
                height: Theme.controlHeight + Theme.space3
                radius: Theme.radiusMd
                color: Theme.bgCard
                border.width: 1
                border.color: paletteHover.hovered || paletteDrag.active
                              ? Theme.accent : Theme.border
                opacity: paletteCard.used ? 0.45 : (paletteDrag.active ? 0.65 : 1.0)

                HoverHandler {
                    id: paletteHover
                }
                TapHandler {
                    id: paletteTap
                    onTapped: page.addPaletteCommand(paletteCard.cmdId)
                }
                DragHandler {
                    id: paletteDrag
                    target: null
                    onActiveChanged: {
                        page.dragActive = active
                        if (active) {
                            page.updateDragHover(centroid.scenePosition.x, centroid.scenePosition.y)
                        } else {
                            page.finishDrag(paletteCard.cmdId)
                        }
                    }
                    onCentroidChanged: {
                        if (active)
                            page.updateDragHover(centroid.scenePosition.x, centroid.scenePosition.y)
                    }
                }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    spacing: 0

                    Text {
                        id: cardLabel
                        Layout.fillWidth: true
                        text: paletteCard.label
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Text {
                        id: cardCategory
                        Layout.fillWidth: true
                        text: paletteCard.categoryLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: page.colorForKey(paletteCard.categoryKey)
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }

    Text {
        Layout.fillWidth: true
        text: SettingsQuickMenus.toggleHint
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
        wrapMode: Text.Wrap
    }

    Flow {
        id: togglePaletteFlow
        objectName: "quickTogglePalette"
        Layout.fillWidth: true
        spacing: Theme.space2

        Repeater {
            model: SettingsQuickMenus.togglesModel

            delegate: Rectangle {
                id: toggleCard
                objectName: "quickToggleCard_" + cmdId
                required property string cmdId
                required property string label
                required property string categoryLabel
                required property string categoryKey
                required property bool used

                width: Math.min(Theme.comboWidthMedium,
                                Math.max(Theme.comboWidthShort,
                                         Math.max(toggleLabel.implicitWidth, toggleCategory.implicitWidth)
                                         + Theme.space4))
                height: Theme.controlHeight + Theme.space3
                radius: Theme.radiusMd
                color: Theme.bgCard
                border.width: 1
                border.color: toggleHover.hovered || toggleDrag.active
                              ? Theme.accent : Theme.border
                opacity: toggleCard.used ? 0.45 : (toggleDrag.active ? 0.65 : 1.0)

                HoverHandler {
                    id: toggleHover
                }
                TapHandler {
                    id: toggleTap
                    onTapped: page.addPaletteCommand(toggleCard.cmdId)
                }
                DragHandler {
                    id: toggleDrag
                    target: null
                    onActiveChanged: {
                        page.dragActive = active
                        if (active) {
                            page.updateDragHover(centroid.scenePosition.x, centroid.scenePosition.y)
                        } else {
                            page.finishDrag(toggleCard.cmdId)
                        }
                    }
                    onCentroidChanged: {
                        if (active)
                            page.updateDragHover(centroid.scenePosition.x, centroid.scenePosition.y)
                    }
                }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    spacing: 0

                    Text {
                        id: toggleLabel
                        Layout.fillWidth: true
                        text: toggleCard.label
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Text {
                        id: toggleCategory
                        Layout.fillWidth: true
                        text: toggleCard.categoryLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: page.colorForKey(toggleCard.categoryKey)
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }

    Text {
        visible: SettingsQuickMenus.statusMessage.length > 0
        Layout.fillWidth: true
        text: SettingsQuickMenus.statusMessage
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
        wrapMode: Text.Wrap
    }
}
