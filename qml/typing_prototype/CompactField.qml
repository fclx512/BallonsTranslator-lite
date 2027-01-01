import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

Rectangle {
    id: root

    property string text: ""
    property string placeholderText: ""
    property string tip: ""
    signal textEdited(string value)

    radius: Theme.radiusSm
    color: input.activeFocus ? Theme.bgCard
         : mouse.containsMouse ? Theme.bgHover : Theme.bgInput
    border.width: input.activeFocus ? Theme.focusRingWidth : 0
    border.color: Theme.accent
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.4

    onTextChanged: {
        if (input.text !== text)
            input.text = text
    }

    Text {
        visible: input.text.length === 0 && !input.activeFocus
            && root.placeholderText.length > 0
        anchors.left: parent.left
        anchors.leftMargin: Theme.space1
        anchors.right: parent.right
        anchors.rightMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        text: root.placeholderText
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textMuted
        elide: Text.ElideRight
    }

    TextInput {
        id: input
        objectName: root.objectName
        anchors.fill: parent
        anchors.leftMargin: Theme.space1
        anchors.rightMargin: Theme.space1
        verticalAlignment: TextInput.AlignVCenter
        text: root.text
        clip: true
        selectByMouse: true
        color: Theme.textPrimary
        selectionColor: Theme.accent
        selectedTextColor: Theme.inverseText
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        onTextEdited: root.textEdited(input.text)
        Keys.onReturnPressed: function(event) {
            focus = false
            event.accepted = true
        }
        Keys.onEscapePressed: function(event) {
            focus = false
            event.accepted = true
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
        cursorShape: Qt.IBeamCursor
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !input.activeFocus
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
