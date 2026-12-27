pragma ComponentBehavior: Bound
import QtQuick
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "components"

// Left page list panel (matches ui/mainwindow.py::PageListView +
// leftStackWidget: width 248, 1px border, radius-md, recessed background).
Rectangle {
    id: root

    objectName: "leftPanel"
    property int contextPageIndex: -1
    color: Theme.bgRecessed
    radius: Theme.radiusMd
    border.width: 1
    border.color: Theme.border
    clip: true

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }
    Behavior on border.color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    ListView {
        id: pageList
        objectName: "pageListView"
        anchors.fill: parent
        anchors.margins: Theme.space1
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: Pages
        spacing: Theme.spaceHalf

        delegate: Item {
            id: pageDelegate
            required property int index
            required property string name
            required property string thumbUrl
            required property bool dirty
            required property bool current

            width: pageList.width
            height: root.thumbSize + Theme.space2

            Rectangle {
                anchors.fill: parent
                radius: Theme.radiusSm
                color: pageDelegate.current
                       ? Theme.accentSelected
                       : pageMouse.containsMouse ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
                Behavior on color {
                    enabled: Theme.animationEnabled
                    ColorAnimation { duration: Theme.motionFast }
                }
            }

            Image {
                id: thumbImage
                x: Theme.space1
                anchors.verticalCenter: parent.verticalCenter
                width: root.thumbSize
                height: root.thumbSize
                source: pageDelegate.thumbUrl
                sourceSize.width: root.thumbSize * 2
                sourceSize.height: root.thumbSize * 2
                asynchronous: true
                cache: false
                fillMode: Image.PreserveAspectFit
            }

            Rectangle {
                visible: pageDelegate.dirty
                anchors.right: thumbImage.right
                anchors.bottom: thumbImage.bottom
                anchors.rightMargin: Theme.spaceHalf
                anchors.bottomMargin: Theme.spaceHalf
                width: Theme.space2
                height: Theme.space2
                radius: width / 2
                color: Theme.warning
                border.width: 1
                border.color: Theme.bgCard
            }

            Text {
                anchors.left: thumbImage.right
                anchors.leftMargin: Theme.space2 + Theme.space1
                anchors.right: parent.right
                anchors.rightMargin: Theme.space2
                anchors.verticalCenter: parent.verticalCenter
                text: pageDelegate.name
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                elide: Text.ElideMiddle
                maximumLineCount: 1
            }

            MouseArea {
                id: pageMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: function(mouse) {
                    if (mouse.button === Qt.RightButton) {
                        root.contextPageIndex = pageDelegate.index
                        pageContextMenu.x = mouse.x
                        pageContextMenu.y = mouse.y
                        pageContextMenu.open()
                        return
                    }
                    MainWindow.selectPage(pageDelegate.index)
                }
                acceptedButtons: Qt.LeftButton | Qt.RightButton
            }
        }
    }

    ShellMenu {
        id: pageContextMenu
        ShellMenuItem {
            text: qsTranslate("PageListView", "Reveal in File Explorer")
            onTriggered: {
                if (root.contextPageIndex >= 0)
                    MainWindow.revealPageFile(root.contextPageIndex)
            }
        }
    }

    Connections {
        target: MainWindow
        function onCurrentPageIndexChanged() {
            if (MainWindow.currentPageIndex >= 0)
                pageList.positionViewAtIndex(MainWindow.currentPageIndex, ListView.Contain)
        }
    }

    Component.onCompleted: {
        if (MainWindow.currentPageIndex >= 0)
            pageList.positionViewAtIndex(MainWindow.currentPageIndex, ListView.Contain)
    }

    // Legacy PAGELIST_THUMBNAIL_SIZE = 48.
    readonly property int thumbSize: Theme.space10 + Theme.space2
}
