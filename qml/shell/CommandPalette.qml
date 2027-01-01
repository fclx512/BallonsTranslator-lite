pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

// Ctrl+K command palette: filters the MainWindow-provided command list by
// title / group / shortcut and dispatches the chosen command id.
Popup {
    id: root

    objectName: "commandPalette"
    parent: Overlay.overlay
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    padding: Theme.space2
    width: Math.min(520, parent ? parent.width - Theme.space8 : 520)
    height: Math.min(420, parent ? parent.height - Theme.space8 : 420)
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.round((parent.height - height) * 0.18) : 0

    property var entries: []
    property var filtered: []
    property int currentIndex: -1
    signal commandActivated(string id)

    Overlay.modal: Rectangle {
        color: Theme.overlayScrim
    }

    background: Rectangle {
        color: Theme.bgCard
        radius: Theme.radiusXl
        border.width: 1
        border.color: Theme.cardBorder
    }

    function filterEntries(query) {
        var q = String(query || "").trim().toLowerCase()
        var source = root.entries || []
        var list = []
        for (var i = 0; i < source.length; ++i) {
            var entry = source[i]
            if (!entry || entry.enabled === false)
                continue
            var haystack = (String(entry.title || "") + " "
                + String(entry.group || "") + " "
                + String(entry.keys || "")).toLowerCase()
            if (q.length === 0 || haystack.indexOf(q) >= 0)
                list.push(entry)
        }
        root.filtered = list
        root.currentIndex = list.length > 0 ? 0 : -1
        resultList.positionViewAtBeginning()
    }

    function move(delta) {
        if (root.filtered.length === 0)
            return
        var next = root.currentIndex + delta
        if (next < 0)
            next = root.filtered.length - 1
        if (next >= root.filtered.length)
            next = 0
        root.currentIndex = next
        resultList.positionViewAtIndex(next, ListView.Contain)
    }

    function activate(index) {
        var entry = root.filtered[index]
        if (!entry)
            return
        var id = String(entry.id)
        root.close()
        root.commandActivated(id)
    }

    onOpened: {
        searchField.text = ""
        root.filterEntries("")
        searchField.forceActiveFocus()
    }
    onEntriesChanged: {
        if (root.opened)
            root.filterEntries(searchField.text)
    }
    onClosed: searchField.focus = false

    contentItem: ColumnLayout {
        spacing: Theme.space2

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeight + Theme.space2
            radius: Theme.radiusMd
            color: Theme.bgInput
            border.width: searchField.activeFocus ? Theme.focusRingWidth : 0
            border.color: Theme.accent

            TextField {
                id: searchField
                objectName: "commandPaletteSearch"
                anchors.fill: parent
                anchors.leftMargin: Theme.space3
                anchors.rightMargin: Theme.space3
                leftPadding: 0
                rightPadding: 0
                topPadding: 0
                bottomPadding: 0
                verticalAlignment: TextInput.AlignVCenter
                placeholderText: qsTranslate("CommandPalette", "Type a command...")
                placeholderTextColor: Theme.textMuted
                color: Theme.textPrimary
                selectionColor: Theme.accent
                selectedTextColor: Theme.inverseText
                background: Item {}
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                onTextChanged: root.filterEntries(searchField.text)
                Keys.onDownPressed: function(event) {
                    root.move(1)
                    event.accepted = true
                }
                Keys.onUpPressed: function(event) {
                    root.move(-1)
                    event.accepted = true
                }
                Keys.onReturnPressed: function(event) {
                    root.activate(root.currentIndex)
                    event.accepted = true
                }
                Keys.onEnterPressed: function(event) {
                    root.activate(root.currentIndex)
                    event.accepted = true
                }
                Keys.onEscapePressed: function(event) {
                    root.close()
                    event.accepted = true
                }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            ListView {
                id: resultList
                objectName: "commandPaletteList"
                anchors.fill: parent
                clip: true
                spacing: 2
                model: root.filtered
                boundsBehavior: Flickable.StopAtBounds

                delegate: Rectangle {
                    id: row
                    required property var modelData
                    required property int index
                    objectName: "commandPaletteRow_" + String(row.modelData.id)

                    width: resultList.width
                    height: Theme.controlHeight
                    radius: Theme.radiusSm
                    color: row.index === root.currentIndex
                           ? Theme.accentSelected
                           : rowMouse.containsMouse ? Theme.bgHover : "transparent"

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space2
                        anchors.rightMargin: Theme.space2
                        spacing: Theme.space2

                        Text {
                            Layout.fillWidth: true
                            text: String(row.modelData.title || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            font.weight: row.index === root.currentIndex
                                         ? Font.DemiBold : Font.Normal
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                        Text {
                            visible: String(row.modelData.group || "").length > 0
                            text: String(row.modelData.group || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeMicro
                            color: Theme.textMuted
                        }
                        Text {
                            visible: String(row.modelData.keys || "").length > 0
                            text: String(row.modelData.keys || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeMicro
                            color: Theme.textSecondary
                        }
                    }

                    MouseArea {
                        id: rowMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.activate(row.index)
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: root.filtered.length === 0
                text: qsTranslate("CommandPalette", "No matching commands")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
            }
        }
    }
}
