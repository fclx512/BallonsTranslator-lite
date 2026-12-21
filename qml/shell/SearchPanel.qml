pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Global search panel (legacy width 300): searches source/translation across
// all pages through MainWindowController and jumps to a selected result.
Rectangle {
    id: root

    objectName: "searchPanel"
    color: Theme.bgRecessed
    radius: Theme.radiusMd
    border.width: 1
    border.color: Theme.border
    clip: true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space2

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            radius: Theme.radiusMd
            color: Theme.bgInput
            border.width: 1
            border.color: searchInput.activeFocus ? Theme.accent : Theme.border

            TextInput {
                id: searchInput
                objectName: "searchInput"
                anchors.fill: parent
                anchors.leftMargin: Theme.space2
                anchors.rightMargin: Theme.space2
                verticalAlignment: TextInput.AlignVCenter
                clip: true
                selectByMouse: true
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                selectedTextColor: Theme.inverseText
                selectionColor: Theme.accent
                text: MainWindow.searchQuery
                onTextChanged: {
                    if (text !== MainWindow.searchQuery)
                        MainWindow.setSearchQuery(text)
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: MainWindow.searchQuery.length === 0
                  ? (MainWindow.searchScope === "page"
                     ? qsTranslate("_ShortcutRow", "Page Search")
                     : qsTranslate("TitleBar", "Global Search"))
                  : qsTranslate("SearchPanel", "%1 result(s)").arg(MainWindow.searchResultCount)
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
            wrapMode: Text.Wrap
        }

        ListView {
            id: resultList
            objectName: "searchResultList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            spacing: Theme.space1
            model: {
                MainWindow.searchRevision
                return MainWindow.searchResults()
            }

            delegate: Rectangle {
                id: resultCard
                required property int index
                required property var modelData

                width: resultList.width
                height: resultColumn.implicitHeight + Theme.space2
                radius: Theme.radiusSm
                color: resultMouse.containsMouse ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
                border.width: 1
                border.color: resultMouse.containsMouse ? Theme.accent : Theme.border

                ColumnLayout {
                    id: resultColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    anchors.topMargin: Theme.space1
                    spacing: Theme.spaceHalf

                    Text {
                        Layout.fillWidth: true
                        text: resultCard.modelData.pageName + "  #" + String(resultCard.modelData.order)
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }
                    Text {
                        Layout.fillWidth: true
                        text: resultCard.modelData.translation.length > 0
                              ? resultCard.modelData.translation
                              : resultCard.modelData.source
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                }

                MouseArea {
                    id: resultMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: MainWindow.openSearchResult(
                        resultCard.modelData.pageIndex,
                        resultCard.modelData.blockId
                    )
                }
            }
        }

        Text {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: MainWindow.searchQuery.length > 0 && MainWindow.searchResultCount === 0
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: qsTranslate("SearchPanel", "No matches")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
            wrapMode: Text.Wrap
        }
    }

    Connections {
        target: MainWindow
        function onSearchChanged() {
            if (searchInput.text !== MainWindow.searchQuery)
                searchInput.text = MainWindow.searchQuery
        }
        function onSearchFocusChanged() {
            searchInput.forceActiveFocus()
            searchInput.selectAll()
        }
    }
}
