import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

Button {
    id: control
    property string variant: "secondary" // "primary" | "secondary" | "ghost"
    property bool selected: false
    property string tip: ""
    property color primaryColor: Theme.accent
    property color primaryTextColor: Theme.inverseText

    focusPolicy: Qt.StrongFocus
    implicitHeight: Theme.controlHeight
    leftPadding: Theme.space4
    rightPadding: Theme.space4
    topPadding: 0
    bottomPadding: 0
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    ToolTip.visible: control.tip.length > 0 && control.hovered
    ToolTip.text: control.tip
    ToolTip.delay: 400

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
                return control.primaryTextColor
            return Theme.textPrimary
        }
    }

    background: Rectangle {
        radius: Theme.radiusMd
        border.width: control.activeFocus ? Theme.focusRingWidth : 1
        border.color: {
            if (control.activeFocus)
                return control.variant === "primary" ? Theme.inverseText : Theme.accent
            if (control.variant === "primary")
                return control.pressed ? Theme.withAlpha(control.primaryColor, 0.82)
                     : control.hovered ? Theme.withAlpha(control.primaryColor, 0.88)
                     : control.primaryColor
            if (control.variant === "ghost")
                return "transparent"
            if (control.selected)
                return Theme.accent
            return Theme.border
        }
        color: {
            if (control.variant === "primary")
                return control.pressed ? Theme.withAlpha(control.primaryColor, 0.82)
                     : control.hovered ? Theme.withAlpha(control.primaryColor, 0.88)
                     : control.primaryColor
            if (control.variant === "ghost")
                return control.selected ? Theme.accentSelected
                     : control.hovered ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
            if (control.selected)
                return control.pressed ? Theme.bgPressed : Theme.accentSelected
            return control.pressed ? Theme.bgPressed
                 : control.hovered ? Theme.bgHover
                 : Theme.bgButton
        }
        opacity: control.enabled ? 1.0 : 0.6
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }
}
