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
    minimumHeight: 480
    title: qsTranslate("WorkbenchTasks", "Simple background fill")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property int checkedCount: 0
    property string currentRowKey: ""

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
                rowKey: String(row.key || ""),
                pageName: String(row.pageName || ""),
                simple: Number(row.simple || 0),
                complex: Number(row.complex || 0),
                unknown: Number(row.unknown || 0),
                rowChecked: !!row.checked
            })
        }
        if (window.currentRowKey.length > 0) {
            var found = false
            for (var j = 0; j < rowsModel.count; j++) {
                if (rowsModel.get(j).rowKey === window.currentRowKey) {
                    found = true
                    break
                }
            }
            if (!found)
                window.currentRowKey = ""
        }
        window.updateCheckedCount()
    }

    function currentRow() {
        for (var i = 0; i < rowsModel.count; i++) {
            if (rowsModel.get(i).rowKey === window.currentRowKey)
                return rowsModel.get(i)
        }
        return null
    }

    function findPageIndex(name) {
        var count = MainWindow.pageCount
        for (var i = 0; i < count; i++) {
            if (MainWindow.pageNameAt(i) === name)
                return i
        }
        return -1
    }

    function jumpToSelectedRow() {
        var row = window.currentRow()
        if (row === null)
            return
        var pageIndex = window.findPageIndex(row.pageName)
        if (pageIndex < 0)
            return
        MainWindow.selectPage(pageIndex)
        activityBar.push(row.pageName)
        window.close()
    }

    Component.onCompleted: reloadRows()
    onVisibleChanged: {
        if (visible) {
            MainWindow.planWorkbenchSimpleInpaint()
            window.currentRowKey = ""
            window.reloadRows()
            activityBar.clear()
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
        anchors.margins: Theme.space3
        spacing: Theme.space2

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                Layout.fillWidth: true
                text: qsTranslate("WorkbenchTasks", "Simple background fill")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeCardTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            AppButton {
                id: helpButton
                objectName: "workbenchSimpleInpaintHelpButton"
                checkable: true
                selected: checked
                text: qsTranslate("BatchTaskView", "How this task works")
            }
            RefreshIconButton {
                objectName: "workbenchSimpleInpaintRefreshButton"
                onClicked: {
                    MainWindow.planWorkbenchSimpleInpaint()
                    window.reloadRows()
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: helpButton.checked
            text: qsTranslate("WorkbenchTasks", "Fills near-flat balloon interiors with their background colour; complex backgrounds are left alone (no model is loaded). Writes the inpainted layer only. Click a row to preview the original image above the canvas.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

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
            visible: MainWindow.workbenchSimpleDetail.length > 0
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
                Layout.preferredWidth: 52
                horizontalAlignment: Text.AlignRight
                text: qsTranslate("WorkbenchTasks", "Simple")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                Layout.preferredWidth: 52
                horizontalAlignment: Text.AlignRight
                text: qsTranslate("WorkbenchTasks", "Complex")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textMuted
            }
            Text {
                Layout.preferredWidth: 56
                horizontalAlignment: Text.AlignRight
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

                    readonly property bool selectedRow: window.currentRowKey === rowKey

                    width: inpaintList.width
                    height: 34
                    radius: Theme.radiusSm
                    color: selectedRow ? Theme.accentSelected : Theme.bgCard
                    border.width: 1
                    border.color: selectedRow ? Theme.accent : Theme.border

                    MouseArea {
                        anchors.fill: parent
                        onClicked: window.currentRowKey = inpaintRow.rowKey
                    }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space2
                        anchors.rightMargin: Theme.space2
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
                            Layout.preferredWidth: 52
                            horizontalAlignment: Text.AlignRight
                            text: String(inpaintRow.simple)
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.success
                        }
                        Text {
                            Layout.preferredWidth: 52
                            horizontalAlignment: Text.AlignRight
                            text: String(inpaintRow.complex)
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.textSecondary
                        }
                        Text {
                            Layout.preferredWidth: 56
                            horizontalAlignment: Text.AlignRight
                            text: String(inpaintRow.unknown)
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeBody
                            color: Theme.textMuted
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "workbenchSimpleInpaintJumpButton"
                enabled: window.currentRow() !== null
                text: qsTranslate("BatchTaskView", "Go to canvas")
                tip: qsTranslate("BatchTaskView", "Switch to the row's page and select its block on the canvas.")
                onClicked: window.jumpToSelectedRow()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "workbenchSimpleApplyButton"
                variant: "primary"
                enabled: window.checkedCount > 0
                text: window.checkedCount > 0
                      ? qsTranslate("WorkbenchTasks", "Fill %1 page(s)").replace("%1", String(window.checkedCount))
                      : qsTranslate("WorkbenchTasks", "No candidates")
                onClicked: {
                    var keys = []
                    for (var i = 0; i < rowsModel.count; i++) {
                        var row = rowsModel.get(i)
                        if (row.rowChecked)
                            keys.push(row.rowKey)
                    }
                    var message = MainWindow.applyWorkbenchSimpleInpaint(keys)
                    activityBar.push(message)
                }
            }
        }

        ActivityLogBar {
            id: activityBar
            Layout.fillWidth: true
            toggleObjectName: "workbenchSimpleInpaintActivityToggle"
        }
    }
}
