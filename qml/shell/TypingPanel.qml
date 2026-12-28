import QtQuick
import Ballons.Theme 1.0
import "../typing_prototype"

// Formal main-window right panel body using the confirmed typing prototype:
// a fixed global-format card on top and the page text-list card below.
Item {
    id: root

    objectName: "textPanelSkeleton"

    property var hostWindow: null

    readonly property var formatGroupItem: formatGroup
    readonly property var textListPanel: textList
    readonly property bool fixedControlsPopupOpen: fixedControls.popupOpen

    Item {
        id: sidebarContent
        anchors.fill: parent
        anchors.margins: Theme.space1

        ProtoCard {
            id: formatGroup
            objectName: "formatGroup"
            x: 0
            y: 0
            width: parent.width
            height: formatColumn.childrenRect.height + Theme.space2

            Column {
                id: formatColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.leftMargin: Theme.space1
                anchors.rightMargin: Theme.space1
                anchors.topMargin: Theme.space1
                spacing: Theme.space2

                StylePresetView {
                    id: stylePresetView
                    width: parent.width
                }

                FixedControls {
                    id: fixedControls
                    objectName: "fixedControls"
                    hostWindow: root.hostWindow
                    width: parent.width
                    selectionStart: textList.selectionStart
                    selectionEnd: textList.selectionEnd
                    selectedText: textList.selectedText
                }

                SectionStrip {
                    id: sectionStrip
                    objectName: "sectionStrip"
                    width: parent.width
                    openSections: root.hostWindow ? root.hostWindow.openSections : []
                    onSectionClicked: function(key) {
                        if (root.hostWindow)
                            root.hostWindow.toggleSection(key)
                    }
                }
            }
        }

        ProtoCard {
            id: textListGroup
            objectName: "textListGroup"
            x: 0
            y: formatGroup.height + Theme.space2
            width: parent.width
            height: parent.height - y

            TextListPanel {
                id: textList
                objectName: "textListPanel"
                anchors.fill: parent
                anchors.margins: Theme.space1
                hostWindow: root.hostWindow
            }
        }
    }
}
