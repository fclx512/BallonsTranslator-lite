pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "workbenchMergeWindow"
    visible: false
    width: 680
    height: 580
    minimumWidth: 560
    minimumHeight: 440
    title: qsTranslate("TitleBar", "Merge adjacent text blocks…")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property int checkedCount: 0
    property string resultText: ""

    function updateCheckedCount() {
        var count = 0
        for (var i = 0; i < rowsModel.count; i++) {
            if (rowsModel.get(i).rowChecked)
                count += 1
        }
        window.checkedCount = count
    }

    function reloadRows() {
        rowsModel.clear()
        var rows = MainWindow.workbenchMergeRows
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            rowsModel.append({
                rowKey: row.key,
                pageName: row.pageName,
                size: row.size,
                direction: row.direction,
                marks: row.marks,
                rowChecked: row.checked,
                detail: row.detail
            })
        }
        window.updateCheckedCount()
    }

    Component.onCompleted: reloadRows()
    onVisibleChanged: {
        if (visible) {
            MainWindow.planWorkbenchMerge()
            window.reloadRows()
            window.resultText = ""
        }
    }

    Connections {
        target: MainWindow
        function onWorkbenchChanged() {
            window.reloadRows()
        }
    }

    ListModel { id: rowsModel }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        Text {
            Layout.fillWidth: true
            text: MainWindow.workbenchMergeSummary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            font.weight: Font.DemiBold
            color: Theme.textPrimary
            wrapMode: Text.WordWrap
        }

        Text {
            Layout.fillWidth: true
            text: MainWindow.workbenchMergeDetail
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Text {
                Layout.fillWidth: true
                text: qsTranslate("WorkbenchTasks", "Page")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                text: qsTranslate("WorkbenchTasks", "Blocks")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                text: qsTranslate("WorkbenchTasks", "Direction")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                text: qsTranslate("WorkbenchTasks", "Marks")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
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
                id: mergeList
                objectName: "workbenchMergeList"
                anchors.fill: parent
                anchors.margins: Theme.space1
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: rowsModel
                spacing: Theme.space1

                delegate: Rectangle {
                    id: mergeRow
                    required property int index
                    required property string rowKey
                    required property string pageName
                    required property int size
                    required property string direction
                    required property string marks
                    required property bool rowChecked
                    required property string detail

                    width: mergeList.width
                    height: 64
                    radius: Theme.radiusSm
                    color: rowChecked ? Theme.accentSelected : Theme.bgCard
                    border.width: 1
                    border.color: Theme.border

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: Theme.space2
                        spacing: 2

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2

                            AppCheckBox {
                                objectName: "workbenchMergeCheck" + mergeRow.index
                                checked: mergeRow.rowChecked
                                onToggled: {
                                    rowsModel.setProperty(mergeRow.index, "rowChecked", checked)
                                    window.updateCheckedCount()
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: mergeRow.pageName + " · " + mergeRow.direction
                                      + " · " + String(mergeRow.size) + " block(s)"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textPrimary
                                elide: Text.ElideMiddle
                            }
                            Text {
                                text: mergeRow.marks
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: mergeRow.marks === "—" ? Theme.textMuted : Theme.warning
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            Layout.leftMargin: Theme.checkboxSize + Theme.spaceInline
                            text: mergeRow.detail
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }

        AppCheckBox {
            id: flattenCheck
            objectName: "workbenchMergeFlatten"
            checked: true
            text: qsTranslate("WorkbenchTasks", "Flatten each block's lines into one list")
        }

        Text {
            objectName: "workbenchMergeResult"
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
                objectName: "workbenchMergeApplyButton"
                variant: "primary"
                enabled: window.checkedCount > 0
                text: qsTranslate("WorkbenchTasks", "Merge %1 group(s)")
                    .replace("%1", String(window.checkedCount))
                onClicked: {
                    var keys = []
                    for (var i = 0; i < rowsModel.count; i++) {
                        var row = rowsModel.get(i)
                        if (row.rowChecked)
                            keys.push(row.rowKey)
                    }
                    window.resultText = MainWindow.applyWorkbenchMerge(
                        keys, flattenCheck.checked)
                }
            }
            AppButton {
                objectName: "workbenchMergeCloseButton"
                text: qsTranslate("ModelCheckDialog", "Close")
                onClicked: window.close()
            }
        }
    }
}
