import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

Item {
    id: root

    property string iconSource: ""
    property string glyph: ""
    property string tip: ""
    property bool selected: false
    property bool dot: false
    property int iconSize: Theme.iconSize
    property int glyphSize: Theme.fontSizeBody
    property bool checkable: true
    default property alias contentData: overlay.data

    signal clicked()
    signal rightClicked(real localX, real localY)

    implicitWidth: Theme.space6
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.35

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: root.selected ? Theme.accent
             : mouse.pressed ? Theme.bgPressed
             : mouse.containsMouse ? Theme.bgHover : "transparent"
    }

    Image {
        id: icon
        anchors.centerIn: parent
        width: root.iconSize
        height: root.iconSize
        source: root.iconSource
        sourceSize.width: root.iconSize
        sourceSize.height: root.iconSize
        visible: false
    }

    MultiEffect {
        anchors.fill: icon
        visible: root.iconSource.length > 0
        source: icon
        colorization: 1.0
        colorizationColor: root.selected ? Theme.inverseText : Theme.iconActive
    }

    Text {
        anchors.centerIn: parent
        visible: root.iconSource.length === 0 && root.glyph.length > 0
        text: root.glyph
        font.family: Theme.fontFamily
        font.pixelSize: root.glyphSize
        color: root.selected ? Theme.inverseText : Theme.iconActive
    }

    Item {
        id: overlay
        anchors.fill: parent
        z: 1
    }

    Rectangle {
        visible: root.dot && !root.selected
        width: Theme.space1 + 1
        height: Theme.space1 + 1
        radius: width / 2
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 1
        anchors.bottomMargin: 1
        color: Theme.accent
        z: 2
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        cursorShape: Qt.PointingHandCursor
        onClicked: function(event) {
            if (event.button === Qt.RightButton) {
                root.rightClicked(event.x, event.y)
                return
            }
            if (root.checkable)
                root.clicked()
        }
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !mouse.pressed
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
