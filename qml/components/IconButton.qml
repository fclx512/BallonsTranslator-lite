import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

Button {
    id: control
    property string iconSource: ""
    property color iconTint: Theme.textPrimary
    property string tip: ""
    property bool selected: false

    implicitWidth: Theme.controlHeightSm
    implicitHeight: Theme.controlHeightSm
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus

    background: Rectangle {
        radius: Theme.radiusSm
        color: control.pressed ? Theme.bgPressed
             : control.selected ? Theme.accentSelected
             : control.hovered ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
        border.width: control.activeFocus ? Theme.focusRingWidth : (control.selected ? 1 : 0)
        border.color: Theme.accent
    }

    contentItem: Item {
        Image {
            id: iconImage
            anchors.centerIn: parent
            source: control.iconSource
            sourceSize.width: Theme.iconSize
            sourceSize.height: Theme.iconSize
            visible: false
        }
        MultiEffect {
            anchors.fill: iconImage
            source: iconImage
            colorization: 1.0
            colorizationColor: control.enabled ? control.iconTint : Theme.textDisabled
        }
    }

    ToolTip.visible: control.tip.length > 0 && control.hovered
    ToolTip.text: control.tip
    ToolTip.delay: 400
}
