import QtQuick
import QtQuick.Effects
import Ballons.Theme 1.0

Item {
    id: root

    property string kind: "stroke"
    property color effectColor: Theme.textPrimary
    property real angle: 90
    property real distance: 0.2
    property real effectOpacity: 1
    property color startColor: "#000000"
    property color endColor: "#ffffff"
    property string glyph: "T"

    implicitWidth: Theme.space6
    implicitHeight: Theme.space6

    function readable(color) {
        var fg = color.r * 0.299 + color.g * 0.587 + color.b * 0.114
        var bg = Theme.bgCard.r * 0.299 + Theme.bgCard.g * 0.587 + Theme.bgCard.b * 0.114
        return Math.abs(fg - bg) < 0.2 ? Theme.textPrimary : color
    }

    function offsetPixels() {
        var d = Math.max(0, Math.min(5, 1.1 + Number(root.distance) * 1.4))
        return d * 0.7
    }

    readonly property real offsetX: Math.cos(root.angle * Math.PI / 180) * offsetPixels()
    readonly property real offsetY: Math.sin(root.angle * Math.PI / 180) * offsetPixels()

    Rectangle {
        visible: root.kind === "gradient"
        anchors.centerIn: parent
        width: Theme.space4
        height: Theme.space3 - 2
        radius: 2
        gradient: Gradient {
            GradientStop {
                position: 0
                color: root.startColor
            }
            GradientStop {
                position: 1
                color: root.endColor
            }
        }
        border.width: 1
        border.color: Theme.withAlpha(Theme.textPrimary, 0.3)
    }

    Text {
        visible: root.kind === "shadow"
        x: root.offsetX + (root.width - implicitWidth) / 2
        y: root.offsetY + (root.height - implicitHeight) / 2
        text: root.glyph
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        font.bold: true
        color: Qt.rgba(
            root.readable(root.effectColor).r,
            root.readable(root.effectColor).g,
            root.readable(root.effectColor).b,
            0.45 * Math.max(0, Math.min(1, root.effectOpacity))
        )
    }

    Text {
        id: glowSource
        visible: false
        text: root.glyph
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        font.bold: true
        color: root.readable(root.effectColor)
    }

    MultiEffect {
        visible: root.kind === "glow"
        anchors.centerIn: parent
        width: glowSource.implicitWidth + Theme.space2
        height: glowSource.implicitHeight + Theme.space2
        anchors.horizontalCenterOffset: 0
        source: glowSource
        blurEnabled: true
        blur: 1.0
        blurMax: 12
        colorization: 1.0
        colorizationColor: root.readable(root.effectColor)
        opacity: Math.max(0.25, root.effectOpacity)
    }

    Text {
        visible: root.kind === "stroke" || root.kind === "hollow"
        anchors.centerIn: parent
        text: root.glyph
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        font.bold: true
        color: Theme.bgCard
        style: Text.Outline
        styleColor: root.readable(root.effectColor)
    }

    Text {
        visible: root.kind === "shadow" || root.kind === "glow"
            || root.kind === "filter" || root.kind === "image"
            || root.kind === "unknown" || (root.kind === "hollow")
        anchors.centerIn: parent
        text: root.glyph
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        font.bold: true
        color: root.kind === "hollow" ? "transparent" : Theme.textPrimary
    }

    Text {
        id: filterText
        visible: false
        text: root.glyph
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        font.bold: true
        color: Theme.textPrimary
    }

    MultiEffect {
        visible: root.kind === "filter"
        anchors.centerIn: parent
        width: filterText.implicitWidth
        height: filterText.implicitHeight
        source: filterText
        blurEnabled: true
        blur: 0.55
        blurMax: 8
    }
}
