import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

CheckBox {
    id: control

    property string tip: ""
    implicitHeight: Theme.space6
    spacing: Theme.space2
    leftPadding: 0
    rightPadding: 0
    topPadding: 0
    bottomPadding: 0
    hoverEnabled: true
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeLeading

    indicator: Rectangle {
        id: box
        implicitWidth: Theme.checkboxSize
        implicitHeight: Theme.checkboxSize
        x: control.leftPadding
        y: control.topPadding + (control.availableHeight - height) / 2
        radius: Theme.radiusSm
        color: control.enabled ? Theme.bgInput : Theme.bgRecessed
        border.width: control.activeFocus ? Theme.focusRingWidth : 1
        border.color: !control.enabled
                      ? Theme.border
                      : control.activeFocus || control.checked || control.hovered
                        ? Theme.accent
                        : Theme.textMuted

        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }

        Image {
            id: checkImage
            anchors.centerIn: parent
            source: "../assets/icons/checkbox_checked.svg"
            sourceSize.width: 13
            sourceSize.height: 13
            visible: false
        }
        MultiEffect {
            anchors.fill: checkImage
            source: checkImage
            visible: control.checked
            colorization: 1.0
            colorizationColor: control.enabled ? Theme.accent : Theme.textDisabled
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
