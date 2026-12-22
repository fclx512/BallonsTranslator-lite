import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0

Rectangle {
    id: card
    property string title: ""

    color: Theme.bgCard
    radius: Theme.radiusLg
    border.width: 1
    border.color: Theme.border
    implicitHeight: outerLayout.implicitHeight

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }
    Behavior on border.color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    ColumnLayout {
        id: outerLayout
        width: parent.width
        spacing: 0

        Item {
            visible: card.title.length > 0
            Layout.fillWidth: true
            Layout.preferredHeight: titleLabel.implicitHeight + Theme.space3 + Theme.space1

            Text {
                id: titleLabel
                x: Theme.space4 + 2
                y: Theme.space3
                text: card.title
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeCardTitle
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
        }

        ColumnLayout {
            id: body
            Layout.fillWidth: true
            Layout.leftMargin: 25
            Layout.rightMargin: 25
            Layout.topMargin: card.title.length > 0 ? 0 : Theme.space4
            Layout.bottomMargin: Theme.space3
            spacing: Theme.space1
        }
    }

    default property alias content: body.data
}
