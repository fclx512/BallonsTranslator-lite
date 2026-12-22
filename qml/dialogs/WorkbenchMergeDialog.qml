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
    minimumHeight: 480
    title: qsTranslate("WorkbenchTasks", "Merge adjacent text blocks")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property int checkedCount: 0
    property string currentRowKey: ""
    property string planHint: ""
    property var reversedKeys: ({})
    property string blockedReason: ""

    function checkedRowCount() {
        var count = 0
        for (var i = 0; i < rowsModel.count; i++) {
            if (rowsModel.get(i).rowChecked)
                count += 1
        }
        return count
    }

    function updateCheckedCount() {
        window.checkedCount = window.checkedRowCount()
    }

    function updatePlanHint() {
        var falseGroups = 0
        var suspectGroups = 0
        var falseToken = qsTranslate("WorkbenchTasks", "False grouping")
        var suspectToken = qsTranslate("WorkbenchTasks", "Order suspect")
        for (var i = 0; i < rowsModel.count; i++) {
            var marks = String(rowsModel.get(i).marks || "")
            if (marks.indexOf(falseToken) >= 0)
                falseGroups += 1
            if (marks.indexOf(suspectToken) >= 0)
                suspectGroups += 1
        }
        window.planHint = qsTranslate("WorkbenchTasks", "%1 suspected false grouping(s), %2 group(s) with suspect order.")
            .replace("%1", String(falseGroups))
            .replace("%2", String(suspectGroups))
    }

    function oppositeDirection(direction) {
        if (direction === qsTranslate("WorkbenchTasks", "Vertical"))
            return qsTranslate("WorkbenchTasks", "Horizontal")
        return qsTranslate("WorkbenchTasks", "Vertical")
    }

    function reloadRows() {
        rowsModel.clear()
        var rows = MainWindow.workbenchMergeRows
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            var key = String(row.key || "")
            var reversed = !!window.reversedKeys[key]
            var direction = String(row.direction || "")
            if (reversed)
                direction = window.oppositeDirection(direction)
            rowsModel.append({
                rowKey: key,
                pageName: String(row.pageName || ""),
                firstIndex: row.indices && row.indices.length > 0 ? Number(row.indices[0]) : -1,
                size: Number(row.size || 0),
                direction: direction,
                rowReversed: reversed,
                marks: String(row.marks || "—"),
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
        window.updatePlanHint()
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

    function blockIdForIndex(index) {
        var obj = blockIds.objectAt(index)
        if (obj !== null && String(obj.objectName).length > 0)
            return Number(obj.objectName)
        return index
    }

    function jumpToSelectedRow() {
        var row = window.currentRow()
        if (row === null)
            return
        var pageIndex = window.findPageIndex(row.pageName)
        if (pageIndex < 0)
            return
        MainWindow.selectPage(pageIndex)
        if (row.firstIndex >= 0)
            MainWindow.selectBlockOnly(window.blockIdForIndex(row.firstIndex))
        activityBar.push(qsTranslate("WorkbenchTasks", "%1 · block %2")
            .replace("%1", row.pageName)
            .replace("%2", String(row.firstIndex)))
        window.close()
    }

    function reverseSelected() {
        var rows = []
        for (var i = 0; i < rowsModel.count; i++) {
            if (rowsModel.get(i).rowChecked)
                rows.push(i)
        }
        if (rows.length !== 1) {
            for (var j = 0; j < rowsModel.count; j++) {
                if (rowsModel.get(j).rowKey === window.currentRowKey) {
                    rows = [j]
                    break
                }
            }
        }
        if (rows.length !== 1)
            return
        var index = rows[0]
        var row = rowsModel.get(index)
        var nextReversed = !row.rowReversed
        var nextMap = {}
        for (var key in window.reversedKeys) {
            if (window.reversedKeys[key])
                nextMap[key] = true
        }
        if (nextReversed)
            nextMap[row.rowKey] = true
        else
            delete nextMap[row.rowKey]
        window.reversedKeys = nextMap
        rowsModel.setProperty(index, "rowReversed", nextReversed)
        rowsModel.setProperty(index, "direction",
            window.oppositeDirection(row.direction))
        activityBar.push(qsTranslate("WorkbenchTasks", "Direction flipped for this group; it takes effect when you merge."))
    }

    Component.onCompleted: reloadRows()
    onVisibleChanged: {
        if (visible) {
            MainWindow.planWorkbenchMerge()
            window.currentRowKey = ""
            window.reversedKeys = ({})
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

    Instantiator {
        id: blockIds
        model: Blocks
        delegate: QtObject {
            required property int blockId
            required property int index
            objectName: String(blockId)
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
                text: qsTranslate("WorkbenchTasks", "Merge adjacent text blocks")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeCardTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }
            AppButton {
                id: helpButton
                objectName: "workbenchMergeHelpButton"
                checkable: true
                selected: checked
                text: qsTranslate("BatchTaskView", "How this task works")
            }
            RefreshIconButton {
                objectName: "workbenchMergeRefreshButton"
                onClicked: {
                    MainWindow.planWorkbenchMerge()
                    window.reloadRows()
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: helpButton.checked
            text: qsTranslate("WorkbenchTasks", "One row per candidate group. Suspected false groupings start unchecked. Click a row to preview the original image above the canvas.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        Text {
            id: summaryLabel
            Layout.fillWidth: true
            text: MainWindow.workbenchMergeSummary
            property string tip: window.planHint
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            font.weight: Font.DemiBold
            color: Theme.textPrimary
            wrapMode: Text.WordWrap

            HoverHandler { id: summaryHover }
            ToolTip {
                visible: summaryHover.hovered && summaryLabel.tip.length > 0
                text: summaryLabel.tip
                delay: 400
            }
        }

        Text {
            Layout.fillWidth: true
            visible: MainWindow.workbenchMergeDetail.length > 0
            text: MainWindow.workbenchMergeDetail
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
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
                    required property int firstIndex
                    required property int size
                    required property string direction
                    required property bool rowReversed
                    required property string marks
                    required property bool rowChecked

                    readonly property bool selectedRow: window.currentRowKey === rowKey

                    width: mergeList.width
                    height: 48
                    radius: Theme.radiusSm
                    color: selectedRow ? Theme.accentSelected : Theme.bgCard
                    border.width: 1
                    border.color: selectedRow ? Theme.accent : Theme.border

                    MouseArea {
                        anchors.fill: parent
                        onClicked: window.currentRowKey = mergeRow.rowKey
                    }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space2
                        anchors.rightMargin: Theme.space2
                        spacing: Theme.space2

                        AppCheckBox {
                            objectName: "workbenchMergeCheck" + mergeRow.index
                            checked: mergeRow.rowChecked
                            onToggled: {
                                rowsModel.setProperty(mergeRow.index, "rowChecked", checked)
                                window.updateCheckedCount()
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("WorkbenchTasks", "%1 · %2 block(s)")
                                    .replace("%1", mergeRow.direction)
                                    .replace("%2", String(mergeRow.size))
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                text: mergeRow.pageName
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                                elide: Text.ElideMiddle
                            }
                        }
                        Rectangle {
                            visible: mergeRow.marks.length > 0 && mergeRow.marks !== "—"
                            Layout.preferredHeight: Theme.controlHeightSm
                            Layout.preferredWidth: markText.implicitWidth + Theme.space3
                            radius: Theme.radiusSm
                            color: "transparent"
                            border.width: 1
                            border.color: Theme.warning

                            Text {
                                id: markText
                                anchors.centerIn: parent
                                text: mergeRow.marks
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.warning
                            }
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

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "workbenchMergeReverseButton"
                enabled: window.checkedCount > 0
                text: qsTranslate("WorkbenchTasks", "Reverse direction of selected group")
                onClicked: window.reverseSelected()
            }
            AppButton {
                objectName: "workbenchMergeJumpButton"
                enabled: window.currentRow() !== null
                text: qsTranslate("BatchTaskView", "Go to canvas")
                tip: qsTranslate("BatchTaskView", "Switch to the row's page and select its block on the canvas.")
                onClicked: window.jumpToSelectedRow()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "workbenchMergeApplyButton"
                variant: "primary"
                enabled: window.checkedCount > 0
                text: window.checkedCount > 0
                      ? qsTranslate("WorkbenchTasks", "Merge %1 group(s)").replace("%1", String(window.checkedCount))
                      : qsTranslate("WorkbenchTasks", "No candidates")
                onClicked: {
                    var keys = []
                    for (var i = 0; i < rowsModel.count; i++) {
                        var row = rowsModel.get(i)
                        if (row.rowChecked)
                            keys.push(row.rowKey)
                    }
                    var reversed = []
                    for (var k in window.reversedKeys) {
                        if (window.reversedKeys[k])
                            reversed.push(k)
                    }
                    var message = MainWindow.applyWorkbenchMerge(keys, flattenCheck.checked, reversed)
                    activityBar.push(message)
                }
            }
        }

        ActivityLogBar {
            id: activityBar
            Layout.fillWidth: true
            toggleObjectName: "workbenchMergeActivityToggle"
        }
    }
}
