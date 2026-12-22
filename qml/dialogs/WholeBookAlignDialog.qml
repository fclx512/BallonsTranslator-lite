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
        window.axis = nextAxis
        window.edgeMode = nextAxis === "x" ? "left" : "top"
        window.refreshDefault()
    }

    function selectEdgeMode(nextMode) {
        window.edgeMode = nextMode
        window.refreshDefault()
    }

    Component.onCompleted: {
        window.endPage = Math.max(1, MainWindow.pageCount)
        window.refreshDefault()
    }
    onVisibleChanged: {
        if (visible) {
            window.endPage = Math.max(1, MainWindow.pageCount)
            window.refreshDefault()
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
                    window.targetValue = Math.round(newValue)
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
            onToggled: window.allPages = checked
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
