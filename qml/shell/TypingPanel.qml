pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../typing_prototype"

// Formal text-mode right panel: two stacked cards (format + text list) using
// the typing-prototype components, keeping every upstream panel field in the
// fixed control block while long-tail sections open in floating cards.
Item {
    id: root

    objectName: "typingPanel"

    property var hostWindow: null
    property var openSections: []
    readonly property int sidebarInset: Theme.space1 + Theme.spaceHalf
    property alias formatCard: formatGroup
    property alias textListPanel: textList
    property alias controlsPopupOpen: fixedControls.popupOpen
    property alias sectionStrip: sectionStrip

    readonly property Item windowActiveFocusItem: Window.activeFocusItem
    onWindowActiveFocusItemChanged: root.maybeCloseSymbolKeyboard()

    function sectionAnchorItem(key) {
        return sectionStrip ? sectionStrip.buttonItem(key) : null
    }

    function focusInsideSectionPopup(item) {
        var node = item
        while (node) {
            if (String(node.objectName || "").indexOf("sectionPopupContent_") === 0)
                return true
            node = node.parent ? node.parent : null
        }
        return false
    }

    function maybeCloseSymbolKeyboard() {
        if (!MainWindow.softKeyboardEnabled || !root.visible || !root.hostWindow)
            return
        if (!root.hostWindow.isSectionOpen("symbol"))
            return
        var se = textList.sourceEditor
        var te = textList.translationEditor
        if ((se && se.activeFocus) || (te && te.activeFocus))
            return
        if (root.focusInsideSectionPopup(Window.activeFocusItem))
            return
        root.hostWindow.toggleSection("symbol")
    }

    Connections {
        target: MainWindow
        function onSoftKeyboardChanged() {
            if (!MainWindow.softKeyboardEnabled
                    && root.hostWindow
                    && root.hostWindow.isSectionOpen("symbol"))
                root.hostWindow.toggleSection("symbol")
        }
    }

    Item {
        id: sidebarContent
        anchors.fill: parent
        anchors.margins: root.sidebarInset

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
                    openSections: root.openSections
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
