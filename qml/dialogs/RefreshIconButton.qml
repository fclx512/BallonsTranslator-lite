import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

// Compact circular-arrow refresh button (legacy BatchTaskView::RefreshButton).
// A tooltip-only control: the visible affordance is the drawn arrow.
Item {
    id: root

    property string tip: qsTranslate("RefreshButton", "Refresh: rescan the list from the current project data.")
    signal clicked()

    implicitWidth: 24
    implicitHeight: 24

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusMd
        color: hover.hovered ? Theme.bgHover : "transparent"
        border.width: hover.hovered ? 1 : 0
        border.color: Theme.border
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Canvas {
        id: arrow
        anchors.fill: parent
        property color strokeColor: root.enabled ? Theme.textSecondary : Theme.textDisabled
        onStrokeColorChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            ctx.strokeStyle = strokeColor
            ctx.fillStyle = strokeColor
            ctx.lineWidth = 1.6
            var cx = width / 2
            var cy = height / 2
            var radius = Math.min(width, height) / 2 - 2.5
            ctx.beginPath()
            ctx.arc(cx, cy, radius, -0.35, 4.05)
            ctx.stroke()
            var endAngle = 4.05
            var ex = cx + radius * Math.cos(endAngle)
            var ey = cy + radius * Math.sin(endAngle)
            var tx = -Math.sin(endAngle)
            var ty = Math.cos(endAngle)
            var nx = Math.cos(endAngle)
            var ny = Math.sin(endAngle)
            ctx.beginPath()
            ctx.moveTo(ex + tx * 3.4, ey + ty * 3.4)
            ctx.lineTo(ex + nx * 2.0, ey + ny * 2.0)
            ctx.lineTo(ex - nx * 2.0, ey - ny * 2.0)
            ctx.closePath()
            ctx.fill()
        }
    }

    HoverHandler { id: hover }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }

    ToolTip.visible: hover.hovered && root.tip.length > 0
    ToolTip.text: root.tip
    ToolTip.delay: 400
}
