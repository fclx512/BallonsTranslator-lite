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
        y: 5
        width: parent.width
        height: parent.height
        radius: root.radius
        color: Qt.rgba(0, 0, 0, Theme.isDark ? 0.14 : 0.04)
    }

    Rectangle {
        x: 0
        y: 2
        width: parent.width
        height: parent.height
        radius: root.radius
        color: Qt.rgba(0, 0, 0, Theme.isDark ? 0.24 : 0.07)
    }

    Rectangle {
        id: card
        anchors.fill: parent
        radius: Theme.radiusLg
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.cardBorder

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
