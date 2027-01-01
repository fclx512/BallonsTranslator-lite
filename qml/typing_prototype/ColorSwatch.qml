import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import "../components" as Shared

Item {
    id: root

    property color currentColor: "#000000"
    property bool alphaEnabled: false
    property string tip: ""
    signal colorPicked(string value)

    function componentHex(component) {
        var text = Math.max(0, Math.min(255, Math.round(Number(component) * 255))).toString(16)
        return text.length < 2 ? "0" + text : text
    }

    function colorHex(c) {
        return "#" + componentHex(c.r) + componentHex(c.g) + componentHex(c.b)
    }

    implicitWidth: Theme.space6
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.4

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: root.currentColor
        border.width: 1
        border.color: Theme.border
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: dialog.open()
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !dialog.visible
    ToolTip.text: root.tip
    ToolTip.delay: 450

    Shared.ColorPicker {
        id: dialog
        objectName: root.objectName.length > 0 ? root.objectName + "Dialog" : ""
        alphaEnabled: root.alphaEnabled
        currentColor: root.currentColor
        title: root.tip
        onAccepted: function(color) { root.colorPicked(root.colorHex(color)) }
    }
}
