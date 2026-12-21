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
        var target = page.slotAtScene(sceneX, sceneY)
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

    SectionCard {
        Layout.fillWidth: true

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
                                tip: qsTranslate("PieMenuEditor", "Delete")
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
                text: SettingsQuickMenus.triggerRecording
                      ? "…"
                      : (SettingsQuickMenus.currentTriggerDisplay.length > 0
                         ? SettingsQuickMenus.currentTriggerDisplay
                         : qsTranslate("PieMenuEditor", "None"))
                onClicked: SettingsQuickMenus.startTriggerRecording()
            }
            IconButton {
                visible: SettingsQuickMenus.currentHasTrigger
                iconSource: "../assets/icons/close.svg"
                iconTint: Theme.textSecondary
                tip: qsTranslate("PieMenuEditor", "Clear trigger key")
                onClicked: SettingsQuickMenus.clearTrigger()
            }
            Text {
                visible: SettingsQuickMenus.conflictVisible
                text: SettingsQuickMenus.conflictText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.danger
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

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        color: Theme.border
    }

    // ── Live preview ────────────────────────────────────────
    Text {
        Layout.fillWidth: true
        text: qsTranslate("PieMenuEditor", "Click a sector or panel to choose where new commands are placed.")
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textMuted
        wrapMode: Text.Wrap
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: Theme.controlHeight * 13
        radius: Theme.radiusMd
        color: Theme.bgRecessed
        border.width: 1
        border.color: Theme.border

        Item {
            id: ringArea
            anchors.fill: parent
            visible: !SettingsQuickMenus.currentIsList

            Repeater {
                model: SettingsQuickMenus.previewModel

                delegate: Rectangle {
                    id: ringSlot
                    objectName: "quickRingSlot_" + slotIndex
                    required property int slotIndex
                    required property var commands
                    required property int slotCount

                    property real angle: -Math.PI / 2 + ringSlot.slotIndex * 2 * Math.PI / Math.max(1, ringSlot.slotCount)
                    property real ringRadius: Math.min(ringArea.width * 0.30, ringArea.height * 0.34)

                    width: Theme.controlHeight * 3
                    height: Math.max(Theme.controlHeightSm, ringCommands.implicitHeight + Theme.space1)
                    x: ringArea.width / 2 + ringRadius * Math.cos(angle) - width / 2
                    y: ringArea.height / 2 + ringRadius * Math.sin(angle) - height / 2
                    radius: Theme.radiusMd
                    color: page.dragHoverSlot === ringSlot.slotIndex
                           ? Theme.accentSelected : Theme.bgCard
                    border.width: page.dragHoverSlot === ringSlot.slotIndex ? 2 : 1
                    border.color: (page.selectedSlot === ringSlot.slotIndex
                                   || page.dragHoverSlot === ringSlot.slotIndex)
                                  ? Theme.accent : Theme.border

                    MouseArea {
                        anchors.fill: parent
                        onClicked: page.selectedSlot = ringSlot.slotIndex
                    }

                    ColumnLayout {
                        id: ringCommands
                        anchors.centerIn: parent
                        width: parent.width - Theme.space1
                        spacing: Theme.spaceHalf

                        Text {
                            visible: ringSlot.commands.length === 0
                            Layout.fillWidth: true
                            text: String(ringSlot.slotIndex + 1)
                            horizontalAlignment: Text.AlignHCenter
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textMuted
                        }

                        Repeater {
                            model: ringSlot.commands

                            delegate: Rectangle {
                                id: ringChip
                                required property var modelData
                                required property int index

                                Layout.fillWidth: true
                                implicitHeight: Theme.controlHeightSm - Theme.space1
                                radius: Theme.radiusSm
                                color: Theme.bgRecessed

                                MouseArea {
                                    anchors.fill: parent
                                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                                    onClicked: function(mouse) {
                                        if (mouse.button === Qt.RightButton)
                                            SettingsQuickMenus.removeCommand(ringSlot.slotIndex, ringChip.index)
                                    }
                                }

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: Theme.space1
                                    anchors.rightMargin: Theme.spaceHalf
                                    spacing: Theme.spaceHalf

                                    Text {
                                        Layout.fillWidth: true
                                        text: ringChip.modelData.label
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textPrimary
                                        elide: Text.ElideRight
                                    }
                                    IconButton {
                                        iconSource: "../assets/icons/close.svg"
                                        iconTint: Theme.textSecondary
                                        implicitWidth: Theme.controlHeightSm - Theme.space2
                                        implicitHeight: Theme.controlHeightSm - Theme.space2
                                        tip: qsTranslate("PieMenuEditor", "Remove")
                                        onClicked: SettingsQuickMenus.removeCommand(ringSlot.slotIndex, ringChip.index)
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
                width: Theme.comboWidthMedium
                height: childrenRect.height
                spacing: Theme.space1
                x: SettingsQuickMenus.currentDirectionIndex === 1
                   ? Theme.space2
                   : listArea.width - width - Theme.space2
                y: (listArea.height - height) / 2

                Repeater {
                    model: SettingsQuickMenus.previewModel

                    delegate: Rectangle {
                        id: listPanel
                        objectName: "quickListSlot_" + slotIndex
                        required property int slotIndex
                        required property var commands

                        width: listPanels.width
                        height: Math.max(Theme.controlHeightSm, listPanelCommands.implicitHeight + Theme.space1)
                        radius: Theme.radiusMd
                        color: page.dragHoverSlot === listPanel.slotIndex
                               ? Theme.accentSelected : Theme.bgCard
                        border.width: page.dragHoverSlot === listPanel.slotIndex ? 2 : 1
                        border.color: (page.selectedSlot === listPanel.slotIndex
                                       || page.dragHoverSlot === listPanel.slotIndex)
                                      ? Theme.accent : Theme.border

                        MouseArea {
                            anchors.fill: parent
                            onClicked: page.selectedSlot = listPanel.slotIndex
                        }

                        ColumnLayout {
                            id: listPanelCommands
                            anchors.centerIn: parent
                            width: parent.width - Theme.space1
                            spacing: Theme.spaceHalf

                            Text {
                                visible: listPanel.commands.length === 0
                                Layout.fillWidth: true
                                text: String(listPanel.slotIndex + 1)
                                horizontalAlignment: Text.AlignHCenter
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textMuted
                            }

                            Repeater {
                                model: listPanel.commands

                                delegate: Rectangle {
                                    id: listChip
                                    required property var modelData
                                    required property int index

                                    Layout.fillWidth: true
                                    implicitHeight: Theme.controlHeightSm - Theme.space1
                                    radius: Theme.radiusSm
                                    color: Theme.bgRecessed

                                    MouseArea {
                                        anchors.fill: parent
                                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                                        onClicked: function(mouse) {
                                            if (mouse.button === Qt.RightButton)
                                                SettingsQuickMenus.removeCommand(listPanel.slotIndex, listChip.index)
                                        }
                                    }

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: Theme.space1
                                        anchors.rightMargin: Theme.spaceHalf
                                        spacing: Theme.spaceHalf

                                        Text {
                                            Layout.fillWidth: true
                                            text: listChip.modelData.label
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.textPrimary
                                            elide: Text.ElideRight
                                        }
                                        IconButton {
                                            iconSource: "../assets/icons/close.svg"
                                            iconTint: Theme.textSecondary
                                            implicitWidth: Theme.controlHeightSm - Theme.space2
                                            implicitHeight: Theme.controlHeightSm - Theme.space2
                                            tip: qsTranslate("PieMenuEditor", "Remove")
                                            onClicked: SettingsQuickMenus.removeCommand(listPanel.slotIndex, listChip.index)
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
