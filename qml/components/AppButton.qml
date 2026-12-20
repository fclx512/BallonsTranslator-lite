import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

Button {
    id: control
    property string variant: "secondary" // "primary" | "secondary" | "ghost"

    focusPolicy: Qt.StrongFocus
    implicitHeight: Theme.controlHeight
    leftPadding: Theme.space4
    rightPadding: Theme.space4
    topPadding: 0
    bottomPadding: 0
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    contentItem: Text {
        text: control.text
        font: control.font
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        color: {
            if (!control.enabled)
                return Theme.textDisabled
            if (control.variant === "primary")
                return Theme.inverseText
            return Theme.textPrimary
        }
    }

    background: Rectangle {
        radius: Theme.radiusMd
        border.width: 1
        border.color: {
            if (control.variant === "primary")
                return Theme.accent
            if (control.variant === "ghost")
                return "transparent"
            return control.activeFocus ? Theme.accent : Theme.border
        }
        color: {
            if (control.variant === "primary")
                return Theme.accent
            if (control.variant === "ghost")
                return control.hovered ? Theme.bgHover : "transparent"
            return control.pressed ? Theme.bgPressed
                 : control.hovered ? Theme.bgHover
                 : Theme.bgButton
        }
        opacity: control.enabled ? (control.pressed ? 0.82 : control.hovered ? 0.94 : 1.0) : 0.6
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }
}
