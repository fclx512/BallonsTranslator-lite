import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

// Equal-width checkable segment (Current / All / Range).
Button {
    id: control

    checkable: true
    focusPolicy: Qt.StrongFocus
    implicitHeight: 42
    leftPadding: Theme.space2
    rightPadding: Theme.space2
    topPadding: 0
    bottomPadding: 0
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeSmall

    contentItem: Text {
        text: control.text
        font: control.font
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        color: control.enabled ? Theme.textPrimary : Theme.textDisabled
    }

    background: Rectangle {
        radius: Theme.radiusMd
        border.width: 1
        border.color: control.pressed && !control.checked ? Theme.accent : Theme.border
        color: control.checked ? Theme.accentSoft
             : control.pressed ? Theme.bgPressed
             : control.hovered ? Theme.bgHover
             : Theme.bgButton
        opacity: control.enabled ? 1.0 : 0.6

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }
}
