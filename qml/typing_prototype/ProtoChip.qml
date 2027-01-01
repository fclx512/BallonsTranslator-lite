import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

Button {
    id: control
    property bool selected: false
    property string tip: ""
    readonly property string iconSource: icon.source.toString()

    implicitWidth: Theme.space8
    implicitHeight: Theme.space8
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    palette.buttonText: Theme.textPrimary
    icon.width: Theme.space5
    icon.height: Theme.space5
    icon.color: selected ? Theme.inverseText : Theme.textPrimary
    display: icon.source.toString() ? AbstractButton.IconOnly : AbstractButton.TextOnly
    opacity: enabled ? 1 : 0.4
    Accessible.name: tip || text
    Accessible.checked: selected
    ToolTip.text: tip
    ToolTip.delay: 450
    ToolTip.visible: tip.length > 0 && (hovered || visualFocus) && !down

    background: Rectangle {
        radius: Theme.radiusSm
        color: control.selected ? Theme.accent
             : control.down ? Theme.bgPressed
             : control.hovered ? Theme.bgHover : "transparent"
        border.width: control.visualFocus ? Theme.focusRingWidth : 0
        border.color: Theme.accent
    }
}
