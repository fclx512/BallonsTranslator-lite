import QtQuick
import Ballons.Theme 1.0

Rectangle {
    id: root

    property color startColor: "#000000"
    property color endColor: "#ffffff"
    property real angle: 0

    radius: Theme.radiusSm
    color: Theme.bgInput
    clip: true
    implicitHeight: Theme.space6
    border.width: 1
    border.color: Theme.border

    Rectangle {
        property real span: Math.max(root.width, root.height) * 1.8
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        width: span
        height: span
        rotation: -root.angle
        gradient: Gradient {
            GradientStop {
                position: 0
                color: root.startColor
            }
            GradientStop {
                position: 1
                color: root.endColor
            }
        }
    }
}
