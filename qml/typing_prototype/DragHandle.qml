import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

Item {
    id: root

    property string iconSource: ""
    property string tip: ""
    property int dragAxis: 0

    signal dragStarted()
    signal dragMoved(real delta)
    signal dragFinished()
    signal dragCancelled()

    implicitWidth: Theme.space6
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.4

    Image {
        id: iconImage
        anchors.centerIn: parent
        width: Theme.space5
        height: Theme.space5
        source: root.iconSource
        sourceSize.width: Theme.space5
        sourceSize.height: Theme.space5
        visible: false
    }

    MultiEffect {
        anchors.fill: iconImage
        source: iconImage
        colorization: 1.0
        colorizationColor: dragMouse.pressed || dragMouse.containsMouse
                          ? Theme.accent : Theme.iconActive
    }

    MouseArea {
        id: dragMouse
        anchors.fill: parent
        hoverEnabled: true
        preventStealing: true
        cursorShape: root.dragAxis === 0 ? Qt.SizeHorCursor : Qt.SizeVerCursor
        property real startX: 0
        property real startY: 0

        onPressed: function(mouse) {
            startX = mouse.x
            startY = mouse.y
            root.dragStarted()
        }
        onPositionChanged: function(mouse) {
            if (!pressed)
                return
            root.dragMoved(root.dragAxis === 0 ? mouse.x - startX : startY - mouse.y)
        }
        onReleased: root.dragFinished()
        onCanceled: root.dragCancelled()
    }

    ToolTip.visible: root.tip.length > 0 && dragMouse.containsMouse && !dragMouse.pressed
    ToolTip.text: root.tip
    ToolTip.delay: 450
}
