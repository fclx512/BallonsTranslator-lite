import QtQuick
import Ballons.Theme 1.0

Item {
    id: root

    default property alias contentData: body.data
    property alias radius: card.radius
    property alias color: card.color
    property alias border: card.border
    readonly property int borderWidth: card.border.width
    readonly property color borderColor: card.border.color

    Rectangle {
        x: 0
        y: 3
        width: parent.width
        height: parent.height
        radius: root.radius
        color: Qt.rgba(0, 0, 0, 0.10)
    }

    Rectangle {
        x: 0
        y: 1.5
        width: parent.width
        height: parent.height
        radius: root.radius
        color: Qt.rgba(0, 0, 0, 0.06)
    }

    Rectangle {
        id: card
        anchors.fill: parent
        radius: Theme.radiusLg
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionNormal }
        }
        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionNormal }
        }

        Item {
            id: body
            anchors.fill: parent
        }
    }
}
