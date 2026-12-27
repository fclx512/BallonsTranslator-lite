pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Undo/redo history popup backed by the controller's unified command stack.
// Clicking an entry jumps the stack to that step (legacy QUndoView setIndex).
Item {
    id: root

    objectName: "historyPanel"
    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: stateInfo.implicitHeight + 2 * Theme.space2
            color: Theme.bgRecessed
            radius: Theme.radiusSm

            ColumnLayout {
                id: stateInfo
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: Theme.space2
                spacing: Theme.space1

                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("TextPanel", "Undo available: ")
                        + (MainWindow.canUndo ? qsTranslate("TextPanel", "yes") : qsTranslate("TextPanel", "no"))
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("TextPanel", "Redo available: ")
                        + (MainWindow.canRedo ? qsTranslate("TextPanel", "yes") : qsTranslate("TextPanel", "no"))
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "historyUndoButton"
                text: qsTranslate("TextPanel", "Undo")
                variant: "secondary"
                enabled: MainWindow.canUndo
                onClicked: MainWindow.undo()
            }
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "historyRedoButton"
                text: qsTranslate("TextPanel", "Redo")
                variant: "secondary"
                enabled: MainWindow.canRedo
                onClicked: MainWindow.redo()
            }
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("FontFormatPanel", "History")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
        }

        Text {
            Layout.fillWidth: true
            visible: historyList.count === 0
            text: qsTranslate("TextPanel", "No history")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }

        ListView {
            id: historyList
            objectName: "historyList"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Theme.controlHeightSm * 9)
            clip: true
            spacing: 1
            model: MainWindow.historyEntries
            boundsBehavior: Flickable.StopAtBounds

            delegate: Rectangle {
                id: historyRow
                required property var modelData
                readonly property bool isHeader: !!modelData.header
                readonly property bool current: !isHeader
                    && modelData.index === MainWindow.currentHistoryIndex

                width: ListView.view ? ListView.view.width : 0
                height: isHeader ? Theme.space6 : Theme.controlHeightSm
                radius: Theme.radiusSm
                color: isHeader ? Theme.bgRecessed
                     : current ? Theme.accentSelected
                     : rowMouse.containsMouse ? Theme.bgHover : "transparent"

                Text {
                    visible: historyRow.isHeader
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    anchors.verticalCenter: parent.verticalCenter
                    text: String(historyRow.modelData.label || "")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall - 1
                    font.weight: Font.DemiBold
                    color: Theme.textSecondary
                    elide: Text.ElideRight
                }

                RowLayout {
                    visible: !historyRow.isHeader
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: Theme.space6
                        text: String(historyRow.modelData.index)
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textMuted
                    }
                    Text {
                        Layout.fillWidth: true
                        text: String(historyRow.modelData.label || "")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.weight: historyRow.current ? Font.DemiBold : Font.Normal
                        color: historyRow.modelData.applied ? Theme.textPrimary : Theme.textMuted
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        objectName: "historySavedDot"
                        visible: !historyRow.isHeader && !!historyRow.modelData.saved
                        Layout.preferredWidth: Theme.space2
                        Layout.preferredHeight: Theme.space2
                        radius: width / 2
                        color: Theme.accent
                    }
                }

                MouseArea {
                    id: rowMouse
                    visible: !historyRow.isHeader
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: MainWindow.jumpHistory(historyRow.modelData.index)
                }
            }
        }
    }
}
