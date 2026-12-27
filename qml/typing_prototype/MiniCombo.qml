import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

Item {
    id: root

    property var options: []
    property int selectedIndex: -1
    property string tip: ""
    property alias popupOpen: popup.opened

    signal activated(int index)

    implicitWidth: Theme.space10 * 2
    implicitHeight: Theme.space6
    opacity: enabled ? 1 : 0.4

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusSm
        color: popup.opened ? Theme.bgCard
             : mouse.containsMouse ? Theme.bgHover : Theme.bgInput
        border.width: popup.opened ? 1 : 0
        border.color: Theme.accent
    }

    Text {
        anchors.left: parent.left
        anchors.leftMargin: Theme.space1
        anchors.right: arrow.left
        anchors.rightMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        text: root.selectedIndex >= 0 && root.selectedIndex < root.options.length
              ? String(root.options[root.selectedIndex]) : ""
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textPrimary
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Item {
        id: arrow
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Theme.iconSizeSm + Theme.space1

        Image {
            id: arrowImage
            anchors.centerIn: parent
            width: Theme.iconSizeSm
            height: Theme.iconSizeSm
            source: "../assets/icons/chevron-down.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: arrowImage
            source: arrowImage
            colorization: 1.0
            colorizationColor: Theme.iconNormal
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            if (popup.opened)
                popup.close()
            else
                popup.open()
        }
    }

    ToolTip.visible: root.tip.length > 0 && mouse.containsMouse && !popup.opened
    ToolTip.text: root.tip
    ToolTip.delay: 450

    Popup {
        id: popup
        objectName: root.objectName + "Popup"
        parent: root
        y: root.height + Theme.spaceHalf
        width: Math.max(root.width, Theme.space10 * 2)
        padding: Theme.space1
        modal: false
        focus: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        implicitHeight: Math.min(Math.max(1, root.options.length), 8)
            * Theme.space6 + topPadding + bottomPadding

        background: Rectangle {
            radius: Theme.radiusSm
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.withAlpha(Theme.border, 0.75)
        }

        contentItem: ListView {
            id: optionList
            clip: true
            model: root.options
            boundsBehavior: Flickable.StopAtBounds
            delegate: Rectangle {
                id: optionRow
                required property int index
                required property var modelData

                objectName: root.objectName + "Option_" + optionRow.index
                width: ListView.view ? ListView.view.width : 0
                height: Theme.space6
                radius: Theme.radiusSm
                color: optionMouse.containsMouse
                       ? Theme.bgHover
                       : optionRow.index === root.selectedIndex
                         ? Theme.accentSelected : "transparent"

                Text {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    anchors.verticalCenter: parent.verticalCenter
                    text: String(optionRow.modelData)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                    maximumLineCount: 1
                }

                MouseArea {
                    id: optionMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        popup.close()
                        root.activated(optionRow.index)
                    }
                }
            }
        }
    }
}
