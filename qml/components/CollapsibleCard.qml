pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import Ballons.Theme 1.0

// Accordion card: title header toggles the body. Children declared on the
// card go into the body column.
Rectangle {
    id: root

    property string title: ""
    property string subtitle: ""
    property bool expanded: true
    property bool collapsible: true
    property alias spacing: body.spacing

    default property alias contentData: body.data
    signal toggled(bool expanded)

    color: Theme.bgCard
    radius: Theme.radiusLg
    border.width: 1
    border.color: Theme.cardBorder
    implicitHeight: layout.implicitHeight
    clip: true

    function toggle() {
        if (!root.collapsible)
            return
        root.expanded = !root.expanded
        root.toggled(root.expanded)
    }

    ColumnLayout {
        id: layout
        width: parent.width
        spacing: 0

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: headerRow.implicitHeight + Theme.space2 * 2
            color: root.collapsible && headerMouse.containsMouse ? Theme.bgHover : "transparent"
            radius: Theme.radiusLg

            Behavior on color {
                enabled: Theme.animationEnabled
                ColorAnimation { duration: Theme.motionFast }
            }

            RowLayout {
                id: headerRow
                anchors.fill: parent
                anchors.leftMargin: Theme.space3
                anchors.rightMargin: Theme.space3
                anchors.topMargin: Theme.space2
                anchors.bottomMargin: Theme.space2
                spacing: Theme.space2

                Item {
                    visible: root.collapsible
                    Layout.preferredWidth: Theme.iconSize
                    Layout.preferredHeight: Theme.iconSize
                    rotation: root.expanded ? 90 : 0

                    Behavior on rotation {
                        enabled: Theme.animationEnabled
                        NumberAnimation { duration: Theme.motionFast }
                    }

                    Image {
                        id: chevronImage
                        anchors.centerIn: parent
                        source: "assets/chevron-right.svg"
                        sourceSize.width: Theme.iconSizeSm
                        sourceSize.height: Theme.iconSizeSm
                        visible: false
                    }
                    MultiEffect {
                        anchors.fill: chevronImage
                        source: chevronImage
                        colorization: 1.0
                        colorizationColor: Theme.iconNormal
                    }
                }

                Text {
                    text: root.title
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeCardTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }

                Text {
                    visible: root.subtitle.length > 0
                    Layout.fillWidth: true
                    text: root.subtitle
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                }

                Item {
                    visible: root.subtitle.length === 0
                    Layout.fillWidth: true
                }
            }

            MouseArea {
                id: headerMouse
                anchors.fill: parent
                enabled: root.collapsible
                hoverEnabled: true
                cursorShape: root.collapsible ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: root.toggle()
            }
        }

        Item {
            Layout.fillWidth: true
            visible: root.expanded
            implicitHeight: visible ? body.implicitHeight + Theme.space3 : 0

            ColumnLayout {
                id: body
                x: Theme.space3
                y: 0
                width: parent.width - Theme.space6
                spacing: Theme.space2
            }
        }
    }
}
