import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

// Compact square key used by the symbol/kana soft-keyboard panel.
Item {
    id: root

    property string text: ""
    property string tip: ""

    signal clicked()

    implicitWidth: Theme.controlHeightSm
    implicitHeight: Theme.controlHeightSm
    enabled: true
    opacity: enabled ? 1.0 : 0.5

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: keyMouse.containsMouse ? Theme.bgHover : Theme.bgInput
        border.width: 1
        border.color: keyMouse.containsMouse ? Theme.accent : Theme.border

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Text {
        anchors.centerIn: parent
        text: root.text
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        color: Theme.textPrimary
    }

    MouseArea {
        id: keyMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }

    ToolTip.visible: root.tip.length > 0 && keyMouse.containsMouse
    ToolTip.delay: 500
    ToolTip.text: root.tip
}
