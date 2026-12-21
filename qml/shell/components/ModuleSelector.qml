pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Bottom-bar module selector (ModuleSelectionWidget equivalent): icon + label
// with a dropdown menu.  Menu choices are placeholder module names for the POC
// (real module enumeration stays in the legacy module manager).
Item {
    id: root

    property string kind: "textdetector"
    property string fallbackLabel: ""
    property string iconSource: ""
    property string currentValue: ""
    property string tip: ""

    readonly property int _iconPx: Theme.iconSize + Theme.spaceHalf

    implicitWidth: moduleRow.implicitWidth + 2 * Theme.space2
    implicitHeight: Theme.space8

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: (moduleMenu.opened || hoverArea.containsMouse) ? Theme.accentSelected : Theme.withAlpha(Theme.accentSelected, 0)
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Row {
        id: moduleRow
        anchors.verticalCenter: parent.verticalCenter
        x: Theme.space2
        spacing: Theme.space1

        Item {
            width: root._iconPx
            height: root._iconPx

            Image {
                id: moduleIcon
                anchors.fill: parent
                source: root.iconSource
                sourceSize.width: root._iconPx
                sourceSize.height: root._iconPx
                fillMode: Image.PreserveAspectFit
                visible: false
            }
            MultiEffect {
                anchors.fill: moduleIcon
                source: moduleIcon
                colorization: 1.0
                colorizationColor: Theme.iconActive
            }
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: root.currentValue.length > 0 ? root.currentValue : root.fallbackLabel
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            elide: Text.ElideRight
            maximumLineCount: 1
        }
        Item {
            width: Theme.iconSize
            height: Theme.iconSize
            anchors.verticalCenter: parent.verticalCenter

            Image {
                id: chevronImage
                anchors.centerIn: parent
                source: "../../assets/icons/chevron-down.svg"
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
    }

    MouseArea {
        id: hoverArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            moduleMenu.x = 0
            moduleMenu.y = root.height
            moduleMenu.open()
        }
    }

    ToolTip {
        id: tipPopup
        visible: root.tip.length > 0 && hoverArea.containsMouse && !moduleMenu.opened
        delay: 500
        text: root.tip
        contentItem: Text {
            text: tipPopup.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusSm
        }
    }

    Menu {
        id: moduleMenu
        width: Math.max(root.width, Theme.comboWidthMedium)
        padding: Theme.space1
        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }

        Repeater {
            model: MainWindow.moduleOptions(root.kind)

            ItemDelegate {
                id: optionDelegate
                required property string modelData

                width: moduleMenu.availableWidth
                implicitHeight: Theme.controlHeightSm
                padding: 0

                contentItem: Text {
                    leftPadding: Theme.space2
                    rightPadding: Theme.space2
                    text: optionDelegate.modelData
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: optionDelegate.highlighted ? Theme.bgHover : "transparent"
                }
                onClicked: {
                    MainWindow.setModuleChoice(root.kind, optionDelegate.modelData)
                    moduleMenu.close()
                }
            }
        }
    }
}
