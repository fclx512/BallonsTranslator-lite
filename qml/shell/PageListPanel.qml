pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Effects
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "components"
import "../components" as Shared

// Left page list panel: same raised card surface as the right-panel cards
// (radiusLg, card border, soft elevation) so both side columns read as one
// family. Page rows keep the legacy 4px inset and 48px thumbnails.
Item {
    id: root

    objectName: "leftPanel"
    property alias color: card.color
    property int contextPageIndex: -1
    property string contextPageName: ""

    Rectangle {
        x: card.x
        y: card.y + 5
        width: card.width
        height: card.height
        radius: Theme.radiusLg
        color: Theme.shadowSoft
    }

    Rectangle {
        x: card.x
        y: card.y + 2
        width: card.width
        height: card.height
        radius: Theme.radiusLg
        color: Theme.shadowStrong
    }

    Rectangle {
        id: card
        anchors.fill: parent
        anchors.margins: Theme.space1
        radius: Theme.radiusLg
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.cardBorder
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

                Shared.SkeletonBlock {
                    x: thumbImage.x
                    anchors.verticalCenter: parent.verticalCenter
                    width: root.thumbSize
                    height: root.thumbSize
                    active: pageDelegate.thumbUrl.length > 0
                        && thumbImage.status !== Image.Ready
                        && thumbImage.status !== Image.Error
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
                    anchors.leftMargin: Theme.space2
                    anchors.right: pageKebab.left
                    anchors.rightMargin: Theme.space1
                    anchors.verticalCenter: parent.verticalCenter
                    text: pageDelegate.name
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                    elide: Text.ElideMiddle
                    maximumLineCount: 1
                }

                Item {
                    id: pageKebab
                    visible: pageMouse.containsMouse || kebabMouse.containsMouse
                             || (pageContextMenu.opened && root.contextPageIndex === pageDelegate.index)
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.space1
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.controlHeightSm - Theme.space1
                    height: Theme.controlHeightSm - Theme.space1
                    z: 2

                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radiusSm
                        color: kebabMouse.containsMouse ? Theme.bgHover : "transparent"
                    }
                    Image {
                        id: kebabImage
                        anchors.centerIn: parent
                        source: "../components/assets/kebab.svg"
                        sourceSize.width: Theme.iconSize
                        sourceSize.height: Theme.iconSize
                        visible: false
                    }
                    MultiEffect {
                        anchors.fill: kebabImage
                        source: kebabImage
                        colorization: 1.0
                        colorizationColor: kebabMouse.containsMouse ? Theme.iconHover : Theme.iconNormal
                    }
                    MouseArea {
                        id: kebabMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: function(mouse) {
                            root.contextPageIndex = pageDelegate.index
                            root.contextPageName = pageDelegate.name
                            var pos = kebabMouse.mapToItem(root, kebabMouse.width / 2, kebabMouse.height)
                            pageContextMenu.x = pos.x
                            pageContextMenu.y = pos.y
                            pageContextMenu.open()
                        }
                    }
                }

                MouseArea {
                    id: pageMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: function(mouse) {
                        if (mouse.button === Qt.RightButton) {
                            root.contextPageIndex = pageDelegate.index
                            root.contextPageName = pageDelegate.name
                            var pos = pageMouse.mapToItem(root, mouse.x, mouse.y)
                            pageContextMenu.x = pos.x
                            pageContextMenu.y = pos.y
                            pageContextMenu.open()
                            return
                        }
                        MainWindow.selectPage(pageDelegate.index)
                    }
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                }
            }
        }
    }

    ShellMenu {
        id: pageContextMenu
        ShellMenuItem {
            text: qsTranslate("PageListView", "Go to This Page")
            onTriggered: {
                if (root.contextPageIndex >= 0)
                    MainWindow.selectPage(root.contextPageIndex)
            }
        }
        ShellMenuItem {
            text: qsTranslate("PageListView", "Copy Page Name")
            onTriggered: {
                if (root.contextPageName.length > 0)
                    MainWindow.copyText(root.contextPageName)
            }
        }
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
