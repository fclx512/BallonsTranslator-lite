pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "pairNoTextWindow"
    visible: false
    width: 640
    height: 520
    minimumWidth: 520
    minimumHeight: 420
    title: qsTranslate("TitleBar", "Pair No-text Images…")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string resultText: ""

    function reloadPairs() {
        pairsModel.clear()
        var rows = MainWindow.noTextPairs
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            pairsModel.append({
                pairIndex: row.pairIndex,
                pageName: row.pageName,
                candidateName: row.candidateName,
                confidence: row.confidence,
                rowChecked: true
            })
        }
    }

    Component.onCompleted: reloadPairs()
    onVisibleChanged: {
        if (visible)
            reloadPairs()
    }

    Connections {
        target: MainWindow
        function onNoTextChanged() {
            window.reloadPairs()
        }
        function onActionRequested(actionId) {
            if (actionId === "pair_no_text")
                window.reloadPairs()
        }
    }

    FolderDialog {
        id: folderDialog
        title: qsTranslate("LeftBar", "Open Folder ...")
        onAccepted: {
            window.resultText = ""
            MainWindow.scanNoTextFolder(selectedFolder.toString())
        }
    }

    ListModel { id: pairsModel }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "pairOpenFolderButton"
                variant: "primary"
                text: qsTranslate("LeftBar", "Open Folder ...")
                onClicked: folderDialog.open()
            }
            AppButton {
                objectName: "pairRefreshButton"
                enabled: MainWindow.noTextFolder.length > 0
                text: qsTranslate("DependencyPanel", "Refresh")
                onClicked: {
                    window.resultText = ""
                    MainWindow.scanNoTextFolder(MainWindow.noTextFolder)
                }
            }
            Text {
                Layout.fillWidth: true
                text: MainWindow.noTextFolder
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
                elide: Text.ElideMiddle
            }
        }

        Text {
            Layout.fillWidth: true
            text: MainWindow.noTextMessage
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgRecessed
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
            clip: true

            ListView {
                id: pairList
                objectName: "pairNoTextList"
                anchors.fill: parent
                anchors.margins: Theme.space1
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: pairsModel
                spacing: Theme.spaceHalf

                delegate: Item {
                    id: pairRow
                    required property int pairIndex
                    required property string pageName
                    required property string candidateName
                    required property int confidence
                    required property bool rowChecked

                    width: pairList.width
                    height: Theme.controlHeightSm

                    AppCheckBox {
                        anchors.fill: parent
                        checked: pairRow.rowChecked
                        text: pairRow.pageName + "  →  " + pairRow.candidateName
                              + "  (" + String(pairRow.confidence) + "%)"
                        onToggled: pairsModel.setProperty(
                            pairRow.pairIndex, "rowChecked", checked)
                    }
                }
            }
        }

        Text {
            objectName: "pairResultText"
            Layout.fillWidth: true
            visible: window.resultText.length > 0
            text: window.resultText
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Item { Layout.fillWidth: true }

            AppButton {
                objectName: "pairApplyButton"
                variant: "primary"
                enabled: pairsModel.count > 0
                text: qsTranslate("MainWindow", "Apply")
                onClicked: {
                    var indices = []
                    for (var i = 0; i < pairsModel.count; i++) {
                        var row = pairsModel.get(i)
                        if (row.rowChecked)
                            indices.push(row.pairIndex)
                    }
                    window.resultText = MainWindow.applyNoTextPairs(indices)
                }
            }
            AppButton {
                objectName: "pairCancelButton"
                text: qsTranslate("NormalizeBreaksDialog", "Cancel")
                onClicked: window.close()
            }
        }
    }
}
