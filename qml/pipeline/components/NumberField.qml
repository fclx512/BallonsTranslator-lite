import QtQuick

import Ballons.Theme 1.0

// Compact numeric field. With showSteppers the right edge carries a pair of
// chevrons (page range); without them it matches the no-arrow token box.
Rectangle {
    id: root

    property int value: from
    property int from: 1
    property int to: 1
    property int stepSize: 1
    property bool showSteppers: true

    signal valueModified(int newValue)

    implicitWidth: Theme.space10 * 2
    implicitHeight: Theme.controlHeightSm
    radius: Theme.radiusSm
    color: root.enabled ? Theme.bgInput : "transparent"
    border.width: 1
    border.color: input.activeFocus ? Theme.accent : Theme.border

    readonly property int stepperWidth: Theme.space5 * 2 + Theme.spaceHalf

    function clampValue(candidate) {
        var parsed = parseInt(candidate)
        if (isNaN(parsed))
            parsed = root.value
        return Math.max(root.from, Math.min(root.to, parsed))
    }

    function commit(candidate) {
        var next = root.clampValue(candidate)
        root.valueModified(next)
        input.text = String(root.value)
    }

    function resetText() {
        input.text = String(root.value)
    }

    onValueChanged: {
        if (!input.activeFocus)
            input.text = String(root.value)
    }

    Component.onCompleted: input.text = String(root.value)

    TextInput {
        id: input
        anchors.left: parent.left
        anchors.leftMargin: Theme.space2
        anchors.right: parent.right
        anchors.rightMargin: root.showSteppers
                             ? root.stepperWidth + Theme.space1
                             : Theme.space2
        anchors.verticalCenter: parent.verticalCenter
        height: parent.height
        verticalAlignment: TextInput.AlignVCenter
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: root.enabled ? Theme.textPrimary : Theme.textDisabled
        selectionColor: Theme.accent
        selectedTextColor: Theme.inverseText
        inputMethodHints: Qt.ImhDigitsOnly
        validator: IntValidator { bottom: root.from; top: root.to }
        activeFocusOnPress: root.enabled
        readOnly: !root.enabled
        clip: true

        onEditingFinished: {
            root.commit(text)
        }
        Keys.onUpPressed: root.commit(root.value + root.stepSize)
        Keys.onDownPressed: root.commit(root.value - root.stepSize)
    }

    Row {
        id: stepperRow
        visible: root.showSteppers
        anchors.right: parent.right
        anchors.rightMargin: Theme.spaceHalf
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.spaceHalf

        Item {
            width: Theme.space5
            height: Theme.controlHeightSm

            Rectangle {
                anchors.fill: parent
                radius: Theme.radiusSm
                color: upMouse.containsMouse ? Theme.bgHover : "transparent"
            }
            GlyphIcon {
                anchors.centerIn: parent
                iconName: "chevron-up"
                iconSize: Theme.iconSizeSm
                iconColor: !root.enabled
                           ? Theme.textDisabled
                           : upMouse.containsMouse ? Theme.iconActive : Theme.iconNormal
            }
            MouseArea {
                id: upMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: root.enabled
                cursorShape: Qt.PointingHandCursor
                onClicked: root.commit(root.value + root.stepSize)
            }
        }

        Item {
            width: Theme.space5
            height: Theme.controlHeightSm

            Rectangle {
                anchors.fill: parent
                radius: Theme.radiusSm
                color: downMouse.containsMouse ? Theme.bgHover : "transparent"
            }
            GlyphIcon {
                anchors.centerIn: parent
                iconName: "chevron-down"
                iconSize: Theme.iconSizeSm
                iconColor: !root.enabled
                           ? Theme.textDisabled
                           : downMouse.containsMouse ? Theme.iconActive : Theme.iconNormal
            }
            MouseArea {
                id: downMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: root.enabled
                cursorShape: Qt.PointingHandCursor
                onClicked: root.commit(root.value - root.stepSize)
            }
        }
    }
}
