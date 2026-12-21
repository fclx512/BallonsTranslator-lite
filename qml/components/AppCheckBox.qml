import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

CheckBox {
    id: control

    property string tip: ""
    implicitHeight: Theme.controlHeightSm
    spacing: Theme.spaceInline
    hoverEnabled: true
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    indicator: Rectangle {
        id: box
        implicitWidth: Theme.checkboxSize
        implicitHeight: Theme.checkboxSize
        x: control.leftPadding
        y: control.topPadding + (control.availableHeight - height) / 2
        radius: Theme.radiusSm
        color: control.checked ? Theme.accent : Theme.bgInput
        border.width: 1
        border.color: control.checked
                      ? Theme.accent
                      : control.hovered ? Theme.textMuted : Theme.border

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }

        Image {
            id: checkImage
            anchors.centerIn: parent
            source: "../assets/icons/checkbox_checked.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: checkImage
            source: checkImage
            visible: control.checked
            colorization: 1.0
            colorizationColor: Theme.inverseText
        }
    }

    contentItem: Text {
        leftPadding: control.indicator.width + control.spacing
        text: control.text
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textDisabled
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    ToolTip.visible: control.hovered && control.tip.length > 0
    ToolTip.text: control.tip
    ToolTip.delay: 400
}
