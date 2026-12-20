import QtQuick
import Ballons.Theme 1.0

// Title-bar menu button (Edit / View / Tools / Help).  Legacy QSS uses
// 15px text; keep the derivation local until Theme exposes that token.
Item {
    id: root

    property string label: ""
    property bool menuOpen: false
    signal clicked()

    readonly property int _labelFontSize: Theme.fontSizePageTitle - 1

    implicitWidth: labelText.implicitWidth + 2 * Theme.space1
    implicitHeight: Theme.space8

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: root.menuOpen ? Theme.accent : (mouse.containsMouse ? Theme.accent : "transparent")
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Text {
        id: labelText
        anchors.centerIn: parent
        text: root.label
        font.family: Theme.fontFamily
        font.pixelSize: root._labelFontSize
        color: (root.menuOpen || mouse.containsMouse) ? Theme.inverseText : Theme.textPrimary
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}
