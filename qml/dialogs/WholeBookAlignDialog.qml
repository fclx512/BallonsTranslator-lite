pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "wholeBookAlignWindow"
    visible: false
    width: 500
    height: 540
    minimumWidth: 440
    minimumHeight: 460
    title: qsTranslate("PointAlignDialog", "Whole-book Alignment")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string axis: "y"
    property string edgeMode: "top"
    property real targetValue: 0
    property int startPage: 1
    property int endPage: Math.max(1, MainWindow.pageCount)
    property bool allPages: true
    property int pickedBlockId: -1
    property bool userSetTarget: false

    Shortcut {
        sequence: "Escape"
        onActivated: window.close()
    }

    function edgeLabel(index) {
        if (window.axis === "x") {
            if (index === 0)
                return qsTranslate("PointAlignDialog", "Left Edges")
            if (index === 1)
                return qsTranslate("PointAlignDialog", "Horizontal Centers")
            return qsTranslate("PointAlignDialog", "Right Edges")
        }
        if (index === 0)
            return qsTranslate("PointAlignDialog", "Top Edges")
        if (index === 1)
            return qsTranslate("PointAlignDialog", "Vertical Centers")
        return qsTranslate("PointAlignDialog", "Bottom Edges")
    }

    function edgeValue(index) {
        if (window.axis === "x")
            return index === 0 ? "left" : index === 1 ? "center" : "right"
        return index === 0 ? "top" : index === 1 ? "center" : "bottom"
    }

    function refreshDefault() {
        window.targetValue = MainWindow.alignDefaultTarget(window.axis, window.edgeMode)
    }

    function computeTarget() {
        if (window.pickedBlockId >= 0
                && MainWindow.alignBlockExists(window.pickedBlockId))
            return Math.round(MainWindow.alignBlockEdge(
                window.pickedBlockId, window.axis, window.edgeMode))
        if (!window.userSetTarget)
            return MainWindow.alignDefaultTarget(window.axis, window.edgeMode)
        return null
    }

    function refreshTarget() {
        var val = window.computeTarget()
        if (val !== null && val !== undefined)
            window.targetValue = val
        MainWindow.setAlignGuide(window.axis, window.targetValue)
        window.updateGhosts()
    }

    function currentPageInRange() {
        if (window.allPages)
            return true
        var count = Math.max(1, MainWindow.pageCount)
        var lo = Math.max(1, Math.min(count, Math.round(window.startPage)))
        var hi = Math.max(1, Math.min(count, Math.round(window.endPage)))
        if (lo > hi) {
            var tmp = lo
            lo = hi
            hi = tmp
        }
        var idx = MainWindow.currentPageIndex + 1
        return idx >= lo && idx <= hi
    }

    function updateGhosts() {
        if (!MainWindow.alignModeActive)
            return
        var rects = []
        if (window.currentPageInRange())
            rects = MainWindow.alignGhostRects(window.axis, window.edgeMode,
                                               window.targetValue)
        MainWindow.setAlignGhosts(rects)
    }

    function setTargetFromUser(value) {
        window.targetValue = Math.round(value)
        window.userSetTarget = true
        MainWindow.setAlignGuide(window.axis, window.targetValue)
        window.updateGhosts()
    }

    function rangeLabel() {
        var count = Math.max(1, MainWindow.pageCount)
        var lo = Math.max(1, Math.min(count, Math.round(window.startPage)))
        var hi = Math.max(1, Math.min(count, Math.round(window.endPage)))
        if (lo > hi) {
            var tmp = lo
            lo = hi
            hi = tmp
        }
        return qsTranslate("PointAlignDialog", "Page %1 ~ Page %2 (%3 pages)")
            .replace("%1", String(lo))
            .replace("%2", String(hi))
            .replace("%3", String(hi - lo + 1))
    }

    function selectAxis(nextAxis) {
        if (window.axis === nextAxis)
            return
        window.axis = nextAxis
        MainWindow.setAlignDialogAxis(nextAxis)
        var settings = MainWindow.alignDialogSettings()
        window.edgeMode = String(settings.edge || (nextAxis === "x" ? "left" : "top"))
        window.refreshTarget()
    }

    function selectEdgeMode(nextMode) {
        if (window.edgeMode === nextMode)
            return
        window.edgeMode = nextMode
        MainWindow.setAlignDialogEdge(window.axis, nextMode)
        window.refreshTarget()
    }

    function onPageRefreshed() {
        window.pickedBlockId = -1
        window.userSetTarget = false
        window.refreshTarget()
    }

    function onCanvasBlockPicked(blockId) {
        window.pickedBlockId = blockId
        window.userSetTarget = true
        var val = window.computeTarget()
        if (val !== null && val !== undefined)
            window.targetValue = val
        MainWindow.setAlignGuide(window.axis, window.targetValue)
        window.updateGhosts()
    }

    function onCanvasGuideChanged() {
        if (!window.visible)
            return
        var value = Math.round(MainWindow.alignTarget)
        if (value !== Math.round(window.targetValue)) {
            window.targetValue = value
            window.userSetTarget = true
        }
        window.updateGhosts()
    }

    Component.onCompleted: {
        window.endPage = Math.max(1, MainWindow.pageCount)
        window.refreshDefault()
    }
    onVisibleChanged: {
        if (visible) {
            window.endPage = Math.max(1, MainWindow.pageCount)
            window.pickedBlockId = -1
            window.userSetTarget = false
            var settings = MainWindow.alignDialogSettings()
            window.axis = String(settings.axis || "y")
            window.edgeMode = String(settings.edge || "top")
            window.allPages = !!settings.allPages
            allPagesCheck.checked = window.allPages
            window.refreshDefault()
            MainWindow.enterAlignMode(window.axis, window.targetValue)
            window.updateGhosts()
        } else {
            MainWindow.leaveAlignMode()
        }
    }
    onClosing: {
        MainWindow.leaveAlignMode()
    }

    Connections {
        target: MainWindow
        function onAlignGuideChanged() {
            window.onCanvasGuideChanged()
        }
        function onAlignBlockPicked(blockId) {
            window.onCanvasBlockPicked(blockId)
        }
        function onAlignPageRefreshed() {
            if (window.visible)
                window.onPageRefreshed()
        }
        function onAlignCancelRequested() {
            if (window.visible)
                window.close()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        Text {
            text: qsTranslate("PointAlignDialog", "Align")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.DemiBold
            color: Theme.textSecondary
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "alignAxisY"
                Layout.fillWidth: true
                selected: window.axis === "y"
                text: qsTranslate("PointAlignDialog", "Vertical (Y)")
                onClicked: window.selectAxis("y")
            }
            AppButton {
                objectName: "alignAxisX"
                Layout.fillWidth: true
                selected: window.axis === "x"
                text: qsTranslate("PointAlignDialog", "Horizontal (X)")
                onClicked: window.selectAxis("x")
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Repeater {
                model: 3
                delegate: AppButton {
                    required property int index
                    Layout.fillWidth: true
                    selected: window.edgeMode === window.edgeValue(index)
                    text: window.edgeLabel(index)
                    onClicked: window.selectEdgeMode(window.edgeValue(index))
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.border
        }

        Text {
            text: qsTranslate("PointAlignDialog", "Target Position")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.DemiBold
            color: Theme.textSecondary
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                text: window.axis === "y" ? "Y:" : "X:"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
            }
            AppNumberField {
                objectName: "alignTargetField"
                Layout.fillWidth: true
                minimum: -99999
                maximum: 99999
                decimals: 0
                fieldValue: window.targetValue
                onValueEdited: function(newValue) {
                    window.setTargetFromUser(newValue)
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("PointAlignDialog", "Drag the guide line on canvas, click a block to take its edge, or type a value")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        Text {
            text: qsTranslate("PointAlignDialog", "Apply To")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.DemiBold
            color: Theme.textSecondary
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppNumberField {
                objectName: "alignStartPage"
                visible: !window.allPages
                Layout.preferredWidth: 96
                minimum: 1
                maximum: Math.max(1, MainWindow.pageCount)
                decimals: 0
                fieldValue: window.startPage
                onValueEdited: function(newValue) {
                    window.startPage = Math.round(newValue)
                    window.updateGhosts()
                }
            }
            Text {
                visible: !window.allPages
                text: "—"
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "alignEndPage"
                visible: !window.allPages
                Layout.preferredWidth: 96
                minimum: 1
                maximum: Math.max(1, MainWindow.pageCount)
                decimals: 0
                fieldValue: window.endPage
                onValueEdited: function(newValue) {
                    window.endPage = Math.round(newValue)
                    window.updateGhosts()
                }
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                text: window.rangeLabel()
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
        }

        AppCheckBox {
            id: allPagesCheck
            objectName: "alignAllPages"
            checked: true
            text: qsTranslate("PointAlignDialog", "All Pages")
            onToggled: {
                window.allPages = checked
                MainWindow.setAlignDialogAllPages(checked)
                window.updateGhosts()
            }
        }

        Item { Layout.fillHeight: true }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Item { Layout.fillWidth: true }

            AppButton {
                objectName: "alignApplyButton"
                variant: "primary"
                text: qsTranslate("PointAlignDialog", "OK")
                onClicked: {
                    var lo = Math.round(window.startPage) - 1
                    var hi = Math.round(window.endPage) - 1
                    MainWindow.applyWholeBookAlign(
                        window.allPages, lo, hi, window.axis, window.edgeMode,
                        window.targetValue)
                    window.close()
                }
            }
            AppButton {
                objectName: "alignCancelButton"
                text: qsTranslate("PointAlignDialog", "Cancel")
                onClicked: window.close()
            }
        }
    }
}
