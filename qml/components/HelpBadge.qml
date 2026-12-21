import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

Item {
    id: root
    property string note: ""

    implicitWidth: Theme.iconSize
    implicitHeight: Theme.iconSize

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusLg
        color: hover.hovered ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
        border.width: 1
        border.color: hover.hovered ? Theme.iconNormal : Theme.textMuted
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
        Text {
            anchors.centerIn: parent
            text: "?"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.DemiBold
            color: hover.hovered ? Theme.textPrimary : Theme.textMuted
        }
    }

    HoverHandler {
        id: hover
    }

    ToolTip {
        id: tip
        visible: hover.hovered
        delay: 300
        padding: Theme.space3
        text: root.note

        contentItem: Text {
            width: Math.min(implicitWidth, Theme.comboWidthMedium)
            text: tip.text
            textFormat: Text.RichText
            wrapMode: Text.Wrap
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }
    }
}
