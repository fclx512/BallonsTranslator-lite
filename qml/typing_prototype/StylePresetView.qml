import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components" as Shared
import "."

Item {
    id: root

    objectName: "stylePresetArea"

    readonly property int rowHeight: Theme.space6
    readonly property int maxHeight: rowHeight * 3 + Theme.space1 * 2
    property int contextIndex: -1
    property real contextX: 0
    property real contextY: 0
    property int dragFrom: -1
    property int dragTo: -1
    property bool dragging: false
    property bool suppressClick: false

    implicitHeight: Math.min(root.maxHeight, stylePresetFlow.height)
    width: parent ? parent.width : Theme.space10 * 8

    function openChipMenu(index, x, y) {
        root.contextIndex = index
        presetMenu.x = x
        presetMenu.y = y
        presetMenu.open()
    }

    function chipItems() {
        var items = []
        var kids = stylePresetFlow.children
        for (var i = 0; i < kids.length; ++i) {
            var child = kids[i]
            if (child && String(child.objectName || "").indexOf("stylePresetChip_") === 0)
                items.push(child)
        }
        return items
    }

    function dropIndexAt(x, y) {
        var chips = root.chipItems()
        var best = -1
        var bestDist = -1
        for (var i = 0; i < chips.length; ++i) {
            var chip = chips[i]
            var center = chip.mapToItem(root, chip.width / 2, chip.height / 2)
            var dx = x - center.x
            var dy = y - center.y
            var dist = dx * dx + dy * dy * 4
            if (best < 0 || dist < bestDist) {
                best = i
                bestDist = dist
            }
        }
        return best
    }

    Flickable {
        id: presetScroll
        objectName: "stylePresetScroll"
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: stylePresetFlow.height
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height
        flickableDirection: Flickable.VerticalFlick

        Flow {
            id: stylePresetFlow
            objectName: "stylePresetFlow"
            width: presetScroll.width
            height: childrenRect.height
            spacing: Theme.space1

            Repeater {
                model: MainWindow.stylePresets

                Rectangle {
                    id: presetBadge
                    required property var modelData

                    objectName: "stylePresetChip_" + presetBadge.modelData.index
                    readonly property bool strokeVisible: Number(presetBadge.modelData.strokeWidth) > 0
                        && String(presetBadge.modelData.strokeColor || "").length > 0
                    width: presetRow.implicitWidth + Theme.space2
                    height: root.rowHeight
                    radius: Theme.radiusSm
                    opacity: root.dragging && root.dragFrom === presetBadge.presetIndex ? 0.45 : 1
                    color: presetBadge.modelData.active
                           ? Theme.accentSelected
                           : presetMouse.containsMouse ? Theme.bgHover : Theme.bgInput
                    border.width: 1
                    border.color: presetBadge.modelData.active
                                  || (root.dragging && root.dragTo === presetBadge.presetIndex
                                      && root.dragFrom !== presetBadge.presetIndex)
                                  ? Theme.accent : "transparent"

                    property bool naming: false
                    readonly property var presetIndex: presetBadge.modelData.index
                    readonly property string presetName: String(presetBadge.modelData.name)
                    readonly property string presetFamily: {
                        var family = String(presetBadge.modelData.fontFamily || "")
                        return family.length > 0 ? family : Theme.fontFamily
                    }

                    ToolTip.visible: presetMouse.containsMouse && !presetBadge.naming && !root.dragging
                    ToolTip.text: qsTranslate(
                        "TextStyleLabel",
                        "Click to set as Global format. Double click to edit name."
                    )
                    ToolTip.delay: 450

                    Timer {
                        id: clickTimer
                        interval: 180
                        repeat: false
                        onTriggered: MainWindow.activateStylePreset(presetBadge.presetIndex)
                    }

                    function beginNaming() {
                        presetBadge.naming = true
                        nameInput.text = presetBadge.presetName
                        nameInput.forceActiveFocus()
                        nameInput.selectAll()
                    }

                    function finishNaming(commit) {
                        if (!presetBadge.naming)
                            return
                        if (commit && nameInput.text !== presetBadge.presetName)
                            MainWindow.renameStylePreset(presetBadge.presetIndex, nameInput.text)
                        presetBadge.naming = false
                    }

                    RowLayout {
                        id: presetRow
                        anchors.centerIn: parent
                        spacing: Theme.space1

                        Item {
                            Layout.preferredWidth: Theme.space3
                            Layout.preferredHeight: Theme.space3

                            Rectangle {
                                anchors.fill: parent
                                visible: presetBadge.strokeVisible
                                radius: width / 2
                                color: presetBadge.modelData.strokeColor
                            }

                            Rectangle {
                                anchors.centerIn: parent
                                width: presetBadge.strokeVisible
                                       ? Theme.space2 : Theme.space3
                                height: width
                                radius: width / 2
                                color: presetBadge.modelData.color
                                border.width: presetBadge.strokeVisible ? 0 : 1
                                border.color: Theme.border
                            }
                        }

                        Text {
                            visible: !presetBadge.naming
                            text: presetBadge.presetName
                            font.family: presetBadge.presetFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                            maximumLineCount: 1
                        }

                        TextInput {
                            id: nameInput
                            objectName: "stylePresetName"
                            visible: presetBadge.naming
                            Layout.preferredWidth: Math.max(
                                Theme.space10,
                                String(presetBadge.presetName).length
                                    * Theme.fontSizeSmall + Theme.space2
                            )
                            Layout.preferredHeight: Theme.space6 - Theme.space1
                            verticalAlignment: TextInput.AlignVCenter
                            selectByMouse: true
                            clip: true
                            color: Theme.textPrimary
                            selectionColor: Theme.accent
                            selectedTextColor: Theme.inverseText
                            font.family: presetBadge.presetFamily
                            font.pixelSize: Theme.fontSizeSmall
                            onEditingFinished: presetBadge.finishNaming(true)
                            Keys.onReturnPressed: function(event) {
                                presetBadge.finishNaming(true)
                                event.accepted = true
                            }
                            Keys.onEscapePressed: function(event) {
                                presetBadge.finishNaming(false)
                                event.accepted = true
                            }
                        }

                        Rectangle {
                            objectName: "stylePresetDelete_" + presetBadge.presetIndex
                            Layout.preferredWidth: Theme.space3
                            Layout.preferredHeight: Theme.space3
                            radius: Theme.radiusSm
                            opacity: presetMouse.containsMouse && !presetBadge.naming
                                     ? 1 : 0
                            color: deleteMouse.containsMouse ? Theme.bgHover : "transparent"

                            Text {
                                anchors.centerIn: parent
                                text: "×"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }

                            MouseArea {
                                id: deleteMouse
                                anchors.fill: parent
                                enabled: parent.opacity > 0
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: MainWindow.deleteStylePreset(presetBadge.presetIndex)
                            }
                        }
                    }

                    MouseArea {
                        id: presetMouse
                        anchors.fill: parent
                        z: -1
                        enabled: !presetBadge.naming
                        hoverEnabled: true
                        preventStealing: true
                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                        cursorShape: root.dragging && root.dragFrom === presetBadge.presetIndex
                                     ? Qt.ClosedHandCursor : Qt.PointingHandCursor
                        property real pressRootX: 0
                        property real pressRootY: 0
                        onPressed: function(mouse) {
                            if (mouse.button !== Qt.LeftButton)
                                return
                            presetBadge.z = 1
                            var p = presetBadge.mapToItem(root, mouse.x, mouse.y)
                            pressRootX = p.x
                            pressRootY = p.y
                            root.suppressClick = false
                            root.dragging = false
                            root.dragFrom = presetBadge.presetIndex
                            root.dragTo = presetBadge.presetIndex
                        }
                        onPositionChanged: function(mouse) {
                            if (!pressed || root.dragFrom !== presetBadge.presetIndex)
                                return
                            var p = presetBadge.mapToItem(root, mouse.x, mouse.y)
                            if (!root.dragging) {
                                if (Math.abs(p.x - pressRootX) < Theme.space2
                                        && Math.abs(p.y - pressRootY) < Theme.space2)
                                    return
                                root.dragging = true
                                clickTimer.stop()
                            }
                            var target = root.dropIndexAt(p.x, p.y)
                            if (target >= 0)
                                root.dragTo = target
                        }
                        onReleased: function(mouse) {
                            if (root.dragging) {
                                var fromIndex = root.dragFrom
                                var toIndex = root.dragTo
                                root.dragging = false
                                root.dragFrom = -1
                                root.dragTo = -1
                                root.suppressClick = true
                                if (fromIndex >= 0 && toIndex >= 0 && fromIndex !== toIndex)
                                    MainWindow.moveStylePreset(fromIndex, toIndex)
                            } else {
                                root.dragFrom = -1
                                root.dragTo = -1
                            }
                            presetBadge.z = 0
                        }
                        onCanceled: {
                            root.dragging = false
                            root.dragFrom = -1
                            root.dragTo = -1
                            presetBadge.z = 0
                        }
                        onClicked: function(mouse) {
                            if (mouse.button === Qt.RightButton) {
                                root.suppressClick = false
                                var p = presetBadge.mapToItem(
                                    root, mouse.x, mouse.y
                                )
                                root.openChipMenu(presetBadge.presetIndex, p.x, p.y)
                                return
                            }
                            if (root.suppressClick) {
                                root.suppressClick = false
                                return
                            }
                            if (presetBadge.naming)
                                return
                            clickTimer.restart()
                        }
                        onDoubleClicked: function(mouse) {
                            if (mouse.button !== Qt.LeftButton)
                                return
                            clickTimer.stop()
                            presetBadge.beginNaming()
                        }
                    }
                }
            }

            IconCell {
                objectName: "newStyleButton"
                iconSource: "../assets/icons/add.svg"
                tip: qsTranslate("TextStylePresetPanel", "New Text Style")
                onClicked: MainWindow.addStylePreset()
            }
        }
    }

    MouseArea {
        id: areaMouse
        anchors.fill: parent
        z: -1
        acceptedButtons: Qt.RightButton
        onPressed: function(mouse) {
            var p = areaMouse.mapToItem(root, mouse.x, mouse.y)
            root.contextX = p.x
            root.contextY = p.y
            styleContextMenu.x = p.x
            styleContextMenu.y = p.y
            styleContextMenu.open()
        }
    }

    Menu {
        id: presetMenu
        objectName: "stylePresetMenu"
        MenuItem {
            objectName: "applyStylePresetItem"
            text: qsTranslate("TextStyleLabel", "Apply Text Style")
            onTriggered: MainWindow.applyStylePreset(root.contextIndex)
        }
        MenuItem {
            objectName: "updateStylePresetItem"
            text: qsTranslate("TextStyleLabel", "Update from active style")
            onTriggered: MainWindow.updateStylePreset(root.contextIndex)
        }
        MenuItem {
            objectName: "deleteStylePresetItem"
            text: qsTranslate("TextStyleLabel", "Delete Style")
            onTriggered: MainWindow.deleteStylePreset(root.contextIndex)
        }
    }

    Menu {
        id: styleContextMenu
        objectName: "styleContextMenu"
        MenuItem {
            objectName: "resetGlobalFormatButton"
            text: qsTranslate("FontFormatPanel", "Reset the new-block default format")
            onTriggered: MainWindow.resetGlobalFormat()
        }
        MenuItem {
            objectName: "clearStyleButton"
            text: qsTranslate("TextStylePresetPanel", "Remove All")
            onTriggered: clearStylesConfirm.open()
        }
    }

    Shared.ConfirmDialog {
        id: clearStylesConfirm
        objectName: "clearStylesConfirm"
        message: qsTranslate("TextStylePresetPanel", "Remove all styles?")
        onConfirmed: MainWindow.clearStylePresets()
    }
}
