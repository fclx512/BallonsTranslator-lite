import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Prototype 1.0

Item {
    id: root

    property real angle: 90
    property real distance: 0.2
    property string tip: ""
    property string adjustLabel: ""
    property real maximumDistance: 10

    signal angleDistanceEdited(real angle, real distance)

    readonly property real center: width / 2
    readonly property real padRadius: width / 2 - Theme.space2
    readonly property real handleRadius: {
        var ratio = Math.max(0, Math.min(1, Number(root.distance) / root.maximumDistance))
        return root.padRadius * Math.sqrt(ratio)
    }
    readonly property real handleX: root.center + Math.cos(root.angle * Math.PI / 180) * root.handleRadius
    readonly property real handleY: root.center + Math.sin(root.angle * Math.PI / 180) * root.handleRadius

    property bool dragging: false
    property real startAngle: 0
    property real startDistance: 0

    implicitWidth: Theme.space10 * 2 - Theme.space2
    implicitHeight: Theme.space10 * 2 - Theme.space2
    opacity: enabled ? 1 : 0.4

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: Theme.bgInput
        border.width: 1
        border.color: mouse.containsMouse ? Theme.accent : Theme.border
    }

    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.space2
        width: 1
        height: parent.height - Theme.space4
        color: Theme.withAlpha(Theme.textMuted, 0.55)
    }

    Rectangle {
        anchors.verticalCenter: parent.verticalCenter
        x: Theme.space2
        width: parent.width - Theme.space4
        height: 1
        color: Theme.withAlpha(Theme.textMuted, 0.55)
    }

    Rectangle {
        visible: root.handleRadius > 0.5
        x: root.center
        y: root.center - 0.75
        width: root.handleRadius
        height: 1.5
        color: Theme.accent
        transformOrigin: Item.Left
        rotation: root.angle
    }

    Rectangle {
        x: root.center - Theme.space1
        y: root.center - Theme.space1
        width: Theme.space2
        height: Theme.space2
        radius: width / 2
        color: Theme.withAlpha(Theme.textMuted, 0.7)
    }

    Rectangle {
        x: root.handleX - Theme.space1
        y: root.handleY - Theme.space1
        width: Theme.space2
        height: Theme.space2
        radius: width / 2
        color: Theme.accent
        border.width: 1
        border.color: Theme.bgCard
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.SizeAllCursor
        onPressed: function(event) {
            root.startAngle = Number(root.angle)
            root.startDistance = Number(root.distance)
            root.dragging = false
        }
        onPositionChanged: function(event) {
            if (!pressed)
                return
            var dx = event.x - root.center
            var dy = event.y - root.center
            var radius = Math.min(root.padRadius, Math.hypot(dx, dy))
            if (!root.dragging) {
                if (Math.hypot(dx, dy) < 2 && Math.abs(radius - root.handleRadius) < 2)
                    return
                root.dragging = true
                Prototype.beginAdjust(root.adjustLabel)
            }
            var nextAngle = Math.atan2(dy, dx) * 180 / Math.PI
            if (nextAngle < 0)
                nextAngle += 360
            var ratio = radius / root.padRadius
            var nextDistance = root.maximumDistance * ratio * ratio
            root.angleDistanceEdited(
                Math.round(nextAngle * 10) / 10,
                Math.round(nextDistance * 100) / 100
            )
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
