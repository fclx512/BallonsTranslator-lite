import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Prototype 1.0

Item {
    id: root

    property real angle: 90
    property string tip: ""
    property string adjustLabel: ""

    signal angleEdited(real angle)

    implicitWidth: Theme.space6
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.4

    readonly property real center: width / 2
    readonly property real radius: width / 2 - Theme.space1
    property bool dragging: false
    property real startAngle: 90

    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: mouse.containsMouse || root.dragging ? Theme.bgHover : Theme.bgInput
        border.width: 1
        border.color: root.dragging || mouse.containsMouse ? Theme.accent : Theme.border
    }

    Rectangle {
        x: root.center
        y: root.center - 0.75
        width: root.radius
        height: 1.5
        color: Theme.accent
        transformOrigin: Item.Left
        rotation: root.angle
    }

    Rectangle {
        x: root.center + Math.cos(root.angle * Math.PI / 180) * root.radius - Theme.space1
        y: root.center + Math.sin(root.angle * Math.PI / 180) * root.radius - Theme.space1
        width: Theme.space2
        height: Theme.space2
        radius: width / 2
        color: Theme.accent
    }

    Rectangle {
        x: root.center - 1.5
        y: root.center - 1.5
        width: 3
        height: 3
        radius: 1.5
        color: Theme.iconActive
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.PointingHandCursor
        onPressed: {
            root.startAngle = Number(root.angle)
            root.dragging = false
        }
        onPositionChanged: function(event) {
            if (!pressed)
                return
            var dx = event.x - root.center
            var dy = event.y - root.center
            if (Math.hypot(dx, dy) < 2)
                return
            if (!root.dragging) {
                root.dragging = true
                Prototype.beginAdjust(root.adjustLabel)
            }
            var next = Math.atan2(dy, dx) * 180 / Math.PI
            if (next < 0)
                next += 360
            root.angleEdited(Math.round(next * 10) / 10)
        }
        onReleased: {
            if (root.dragging) {
                if (Prototype.isAdjusting)
                    Prototype.commitAdjust()
                root.dragging = false
            }
        }
        onCanceled: {
            if (root.dragging && Prototype.isAdjusting)
                Prototype.cancelAdjust()
            root.dragging = false
        }
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !root.dragging
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
