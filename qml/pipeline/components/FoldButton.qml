import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

// Left-aligned disclosure header (More options / stage folds).
Button {
    id: control

    property bool expanded: false

    hoverEnabled: true
    implicitHeight: Theme.controlHeightSm
    leftPadding: Theme.space1
    rightPadding: Theme.space1
    topPadding: 0
    bottomPadding: 0

    contentItem: RowLayout {
        spacing: Theme.spaceIconText

        GlyphIcon {
            iconName: control.expanded ? "chevron-down" : "chevron-right"
            iconSize: Theme.iconSizeSm
            iconColor: control.hovered ? Theme.iconActive : Theme.iconNormal
        }

        Text {
            Layout.fillWidth: true
            text: control.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.Medium
            color: control.enabled ? Theme.textPrimary : Theme.textDisabled
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }

    background: Rectangle {
        radius: Theme.radiusSm
        color: control.hovered ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
        opacity: control.enabled ? 1.0 : 0.6

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }
}
