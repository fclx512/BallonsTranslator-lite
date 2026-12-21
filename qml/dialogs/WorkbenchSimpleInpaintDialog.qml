pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "workbenchSimpleInpaintWindow"
    visible: false
    width: 680
    height: 580
    minimumWidth: 560
    minimumHeight: 440
    title: qsTranslate("TitleBar", "Fill simple backgrounds…")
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
        var rows = MainWindow.workbenchSimpleRows
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            rowsModel.append({
                rowKey: row.key,
                pageName: row.pageName,
                simple: row.simple,
                complex: row.complex,
                unknown: row.unknown,
                rowChecked: row.checked,
                detail: row.detail
            })
        }
        window.updateCheckedCount()
    }

    Component.onCompleted: reloadRows()
    onVisibleChanged: {
        if (visible) {
            MainWindow.planWorkbenchSimpleInpaint()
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
            text: MainWindow.workbenchSimpleSummary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            font.weight: Font.DemiBold
            color: Theme.textPrimary
            wrapMode: Text.WordWrap
        }

        Text {
            Layout.fillWidth: true
            text: MainWindow.workbenchSimpleDetail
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
                text: qsTranslate("WorkbenchTasks", "Simple")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                text: qsTranslate("WorkbenchTasks", "Complex")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                text: qsTranslate("WorkbenchTasks", "Unknown")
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
                id: inpaintList
                objectName: "workbenchSimpleInpaintList"
                anchors.fill: parent
                anchors.margins: Theme.space1
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: rowsModel
                spacing: Theme.space1

                delegate: Rectangle {
                    id: inpaintRow
                    required property int index
                    required property string rowKey
                    required property string pageName
                    required property int simple
                    required property int complex
                    required property int unknown
                    required property bool rowChecked
                    required property string detail

                    width: inpaintList.width
                    height: 58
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
                                objectName: "workbenchSimpleCheck" + inpaintRow.index
                                checked: inpaintRow.rowChecked
                                onToggled: {
                                    rowsModel.setProperty(inpaintRow.index, "rowChecked", checked)
                                    window.updateCheckedCount()
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: inpaintRow.pageName
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textPrimary
                                elide: Text.ElideMiddle
                            }
                            Text {
                                text: String(inpaintRow.simple)
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.success
                            }
                            Text {
                                text: String(inpaintRow.complex)
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textSecondary
                            }
                            Text {
                                text: String(inpaintRow.unknown)
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textMuted
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            Layout.leftMargin: Theme.checkboxSize + Theme.spaceInline
                            text: inpaintRow.detail
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }

        Text {
            objectName: "workbenchSimpleResult"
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
                objectName: "workbenchSimpleApplyButton"
                variant: "primary"
                enabled: window.checkedCount > 0
                text: qsTranslate("WorkbenchTasks", "Fill %1 page(s)")
                    .replace("%1", String(window.checkedCount))
                onClicked: {
                    var keys = []
                    for (var i = 0; i < rowsModel.count; i++) {
                        var row = rowsModel.get(i)
                        if (row.rowChecked)
                            keys.push(row.rowKey)
                    }
                    window.resultText = MainWindow.applyWorkbenchSimpleInpaint(keys)
                }
            }
            AppButton {
                objectName: "workbenchSimpleCloseButton"
                text: qsTranslate("ModelCheckDialog", "Close")
                onClicked: window.close()
            }
        }
    }
}
