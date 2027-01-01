import QtQuick
import Ballons.Theme 1.0

// Loading placeholder block with a calm opacity pulse (stops when animation
// is disabled or the block is inactive).
Rectangle {
    id: root

    property bool active: true

    visible: active
    radius: Theme.radiusSm
    color: Theme.bgInput

    SequentialAnimation {
        running: root.active && root.visible && Theme.animationEnabled
        loops: Animation.Infinite
        NumberAnimation {
            target: root
            property: "opacity"
            from: 1.0
            to: 0.45
            duration: 780
            easing.type: Easing.InOutQuad
        }
        NumberAnimation {
            target: root
            property: "opacity"
            from: 0.45
            to: 1.0
            duration: 780
            easing.type: Easing.InOutQuad
        }
    }

    onActiveChanged: {
        if (!active)
            opacity = 0.7
    }
}
