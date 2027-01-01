import QtQuick
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Frameless full-virtual-desktop overlay for the color picker's screen
// eyedropper.  Python captures the desktop once (`MainWindow.beginScreenColorPick`)
// and exposes a frozen PNG plus `sampleScreenColor(gx, gy)`; this overlay
// draws the frozen frame with a magnifier and returns the sampled color.
// Left click picks, right click / Esc cancels.
Window {
    id: root

    visible: false
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
    color: "#000000"
    title: ""

    property var frame: ({})
    property real cursorX: -1
    property real cursorY: -1
    property color hoverColor: "transparent"

    readonly property int magnifierSize: 112

    signal picked(color value)
    signal cancelled()

    function cancelPick() {
        if (!root.visible)
            return
        root.visible = false
        root.cancelled()
    }

    function start(frameData) {
        if (!frameData || !frameData.ok || !frameData.file)
            return false
        root.frame = frameData
        root.cursorX = -1
        root.cursorY = -1
        root.hoverColor = "transparent"
        root.x = Number(frameData.x)
        root.y = Number(frameData.y)
        root.width = Number(frameData.width)
        root.height = Number(frameData.height)
        root.show()
        root.raise()
        root.requestActivate()
        return true
    }

    function hexOf(colorValue) {
        function comp(v) {
            var s = Math.max(0, Math.min(255, Math.round(Number(v) * 255))).toString(16).toUpperCase()
            return s.length < 2 ? "0" + s : s
        }
        if (!colorValue || colorValue.r === undefined)
            return "#000000"
        return "#" + comp(colorValue.r) + comp(colorValue.g) + comp(colorValue.b)
    }

    onClosing: function(close) {
        close.accepted = false
        root.cancelPick()
    }

    Shortcut {
        sequence: "Esc"
        onActivated: root.cancelPick()
    }

    Image {
        id: shotSource
        anchors.fill: parent
        source: root.frame.file || ""
        fillMode: Image.Stretch
        smooth: true
        cache: false
    }

    MouseArea {
        id: hoverArea
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        cursorShape: Qt.CrossCursor

        function updateCursor(x, y) {
            root.cursorX = x
            root.cursorY = y
            var point = hoverArea.mapToGlobal(x, y)
            root.hoverColor = MainWindow.sampleScreenColor(point.x, point.y)
            magnifier.requestPaint()
        }
        onPressed: function(mouse) {
            updateCursor(mouse.x, mouse.y)
        }
        onPositionChanged: function(mouse) {
            updateCursor(mouse.x, mouse.y)
        }
        onExited: {
            root.cursorX = -1
            root.cursorY = -1
            magnifier.requestPaint()
        }
        onClicked: function(mouse) {
            if (mouse.button === Qt.RightButton) {
                root.cancelPick()
                return
            }
            var point = hoverArea.mapToGlobal(mouse.x, mouse.y)
            var pickedColor = MainWindow.sampleScreenColor(point.x, point.y)
            root.visible = false
            root.picked(pickedColor)
        }
    }

    Rectangle {
        id: magnifierFrame
        visible: root.cursorX >= 0 && shotSource.status === Image.Ready
        width: root.magnifierSize
        height: root.magnifierSize
        radius: Theme.radiusLg
        color: "#000000"
        border.width: 2
        border.color: "#ffffff"
        x: Math.max(8, Math.min(root.width - width - 8, root.cursorX - width / 2))
        y: Math.max(8, Math.min(root.height - height - 8, root.cursorY - height / 2))

        Canvas {
            id: magnifier
            anchors.fill: parent
            anchors.margins: 2

            onPaint: {
                var ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                if (shotSource.status !== Image.Ready || shotSource.implicitWidth <= 0
                        || root.cursorX < 0 || root.width <= 0 || root.height <= 0)
                    return
                var scaleX = shotSource.implicitWidth / root.width
                var scaleY = shotSource.implicitHeight / root.height
                var px = root.cursorX * scaleX
                var py = root.cursorY * scaleY
                var halfW = 7 * scaleX
                var halfH = 7 * scaleY
                ctx.imageSmoothingEnabled = false
                ctx.drawImage(
                    shotSource,
                    px - halfW, py - halfH, halfW * 2, halfH * 2,
                    0, 0, width, height
                )
                // Crosshair with a gap over the sampled pixel.
                ctx.strokeStyle = "rgba(255, 255, 255, 0.92)"
                ctx.lineWidth = 1
                var cx = width / 2
                var cy = height / 2
                ctx.beginPath()
                ctx.moveTo(0, cy)
                ctx.lineTo(cx - 6, cy)
                ctx.moveTo(cx + 6, cy)
                ctx.lineTo(width, cy)
                ctx.moveTo(cx, 0)
                ctx.lineTo(cx, cy - 6)
                ctx.moveTo(cx, cy + 6)
                ctx.lineTo(cx, height)
                ctx.stroke()
            }
        }
    }

    Rectangle {
        id: readout
        visible: root.cursorX >= 0 && root.hoverColor.a > 0
        radius: Theme.radiusSm
        color: "#cc000000"
        border.width: 1
        border.color: "#40ffffff"
        width: readoutText.implicitWidth + Theme.space3 * 2
        height: readoutText.implicitHeight + Theme.space1 * 2
        x: Math.max(8, Math.min(root.width - width - 8, root.cursorX - width / 2))
        y: {
            var above = root.cursorY - root.magnifierSize / 2 - height - 12
            var below = root.cursorY + root.magnifierSize / 2 + 12
            var preferred = above > 8 ? above : below
            return Math.max(8, Math.min(root.height - height - 8, preferred))
        }

        Text {
            id: readoutText
            anchors.centerIn: parent
            text: root.hexOf(root.hoverColor)
                  + "   R" + Math.round(root.hoverColor.r * 255)
                  + " G" + Math.round(root.hoverColor.g * 255)
                  + " B" + Math.round(root.hoverColor.b * 255)
            color: "#ffffff"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
        }
    }
}
