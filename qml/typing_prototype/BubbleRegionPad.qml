import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Prototype 1.0

Item {
    id: root

    property real blockWidth: 1
    property real blockHeight: 1
    property real regionX: 0
    property real regionY: 0
    property real regionWidth: 1
    property real regionHeight: 1
    property string tip: ""
    property string adjustLabel: ""

    signal regionEdited(real x, real y, real w, real h)

    readonly property real margin: Theme.space1
    readonly property real viewWidth: width - margin * 2
    readonly property real viewHeight: height - margin * 2

    property bool dragging: false
    property bool cornerDrag: false
    property bool bodyArmed: false
    property real startX: 0
    property real startY: 0
    property real startRegionX: 0
    property real startRegionY: 0
    property real startRegionW: 1
    property real startRegionH: 1
    property real frozenScale: 1
    property real frozenOffsetX: 0
    property real frozenOffsetY: 0
    property real frozenBlockW: 1
    property real frozenBlockH: 1

    readonly property real autoLeft: Math.min(0, regionX)
    readonly property real autoTop: Math.min(0, regionY)
    readonly property real autoRight: Math.max(blockWidth, regionX + regionWidth)
    readonly property real autoBottom: Math.max(blockHeight, regionY + regionHeight)
    readonly property real autoScale: {
        var spanW = Math.max(1, autoRight - autoLeft)
        var spanH = Math.max(1, autoBottom - autoTop)
        return Math.min(viewWidth / spanW, viewHeight / spanH)
    }
    readonly property real autoOffsetX: margin + (viewWidth - (autoRight - autoLeft) * autoScale) / 2
        - autoLeft * autoScale
    readonly property real autoOffsetY: margin + (viewHeight - (autoBottom - autoTop) * autoScale) / 2
        - autoTop * autoScale

    readonly property real scale: dragging ? frozenScale : autoScale
    readonly property real offsetX: dragging ? frozenOffsetX : autoOffsetX
    readonly property real offsetY: dragging ? frozenOffsetY : autoOffsetY
    readonly property real blockDrawW: (dragging ? frozenBlockW : blockWidth) * scale
    readonly property real blockDrawH: (dragging ? frozenBlockH : blockHeight) * scale
    readonly property real bubbleDrawX: offsetX + regionX * scale
    readonly property real bubbleDrawY: offsetY + regionY * scale
    readonly property real bubbleDrawW: Math.max(2, regionWidth * scale)
    readonly property real bubbleDrawH: Math.max(2, regionHeight * scale)

    implicitWidth: Theme.space10 * 2 - Theme.space2
    implicitHeight: Theme.space10 * 2 - Theme.space2
    opacity: enabled ? 1 : 0.4

    function updateTransformSnapshot() {
        frozenScale = autoScale
        frozenOffsetX = autoOffsetX
        frozenOffsetY = autoOffsetY
        frozenBlockW = blockWidth
        frozenBlockH = blockHeight
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: Theme.bgInput
        border.width: 1
        border.color: mouse.containsMouse || root.dragging ? Theme.accent : Theme.border
    }

    Rectangle {
        x: root.offsetX
        y: root.offsetY
        width: root.blockDrawW
        height: root.blockDrawH
        color: "transparent"
        border.width: 1
        border.color: Theme.withAlpha(Theme.textMuted, 0.75)
    }

    Rectangle {
        x: root.bubbleDrawX
        y: root.bubbleDrawY
        width: root.bubbleDrawW
        height: root.bubbleDrawH
        radius: Theme.radiusSm / 2
        color: Theme.withAlpha(Theme.accent, 0.16)
        border.width: 1.5
        border.color: Theme.accent
    }

    Rectangle {
        objectName: "bubbleRegionPadCorner"
        x: root.bubbleDrawX + root.bubbleDrawW - Theme.space2
        y: root.bubbleDrawY + root.bubbleDrawH - Theme.space2
        z: 3
        width: Theme.space4
        height: Theme.space4
        color: "transparent"

        Rectangle {
            anchors.centerIn: parent
            width: Theme.space2
            height: Theme.space2
            radius: 2
            color: Theme.accent
            border.width: 1
            border.color: Theme.bgCard
        }

        MouseArea {
            id: cornerMouse
            anchors.fill: parent
            enabled: root.enabled
            hoverEnabled: true
            preventStealing: true
            cursorShape: Qt.SizeFDiagCursor
            onPressed: function(event) {
                root.cornerDrag = true
                root.dragging = false
                root.startX = event.x
                root.startY = event.y
                root.startRegionX = Number(root.regionX)
                root.startRegionY = Number(root.regionY)
                root.startRegionW = Number(root.regionWidth)
                root.startRegionH = Number(root.regionHeight)
                root.updateTransformSnapshot()
                Prototype.beginAdjust(root.adjustLabel)
            }
            onPositionChanged: function(event) {
                if (!cornerMouse.pressed)
                    return
                var dx = (event.x - root.startX) / Math.max(0.0001, root.frozenScale)
                var dy = (event.y - root.startY) / Math.max(0.0001, root.frozenScale)
                root.dragging = true
                root.regionEdited(
                    root.startRegionX,
                    root.startRegionY,
                    Math.max(1, Math.round((root.startRegionW + dx) * 100) / 100),
                    Math.max(1, Math.round((root.startRegionH + dy) * 100) / 100)
                )
            }
            onReleased: {
                if (Prototype.isAdjusting)
                    Prototype.commitAdjust()
                root.dragging = false
                root.cornerDrag = false
            }
            onCanceled: {
                if (Prototype.isAdjusting)
                    Prototype.cancelAdjust()
                root.dragging = false
                root.cornerDrag = false
            }
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.SizeAllCursor
        onPressed: function(event) {
            var bx = root.bubbleDrawX
            var by = root.bubbleDrawY
            var bw = root.bubbleDrawW
            var bh = root.bubbleDrawH
            root.bodyArmed = !(event.x < bx || event.x > bx + bw
                || event.y < by || event.y > by + bh)
            if (!root.bodyArmed)
                return
            root.dragging = false
            root.startX = event.x
            root.startY = event.y
            root.startRegionX = Number(root.regionX)
            root.startRegionY = Number(root.regionY)
            root.startRegionW = Number(root.regionWidth)
            root.startRegionH = Number(root.regionHeight)
            root.updateTransformSnapshot()
        }
        onPositionChanged: function(event) {
            if (!pressed || !root.bodyArmed)
                return
            if (!root.dragging) {
                if (Math.abs(event.x - root.startX) < 2 && Math.abs(event.y - root.startY) < 2)
                    return
                root.dragging = true
                Prototype.beginAdjust(root.adjustLabel)
            }
            var dx = (event.x - root.startX) / Math.max(0.0001, root.frozenScale)
            var dy = (event.y - root.startY) / Math.max(0.0001, root.frozenScale)
            root.regionEdited(
                Math.round((root.startRegionX + dx) * 100) / 100,
                Math.round((root.startRegionY + dy) * 100) / 100,
                root.startRegionW,
                root.startRegionH
            )
        }
        onReleased: {
            if (root.dragging) {
                if (Prototype.isAdjusting)
                    Prototype.commitAdjust()
                root.dragging = false
            }
            root.bodyArmed = false
        }
        onCanceled: {
            if (root.dragging && Prototype.isAdjusting)
                Prototype.cancelAdjust()
            root.dragging = false
            root.bodyArmed = false
        }
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !root.dragging
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
