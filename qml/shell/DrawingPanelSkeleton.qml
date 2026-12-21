pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components" as Shared
import "components"
import "panels"

// Drawing panel: tool selection, brush color/size/shape, mask opacity and
// clear-mask action are wired to MainWindowController; canvas strokes paint
// the project's mask/<stem>.png through CanvasView.
Item {
    id: root

    readonly property int railWidth: Theme.space8 - Theme.space1 // 28px PanelRail
    readonly property int railButton: Theme.controlHeightSm - Theme.spaceHalf // 26px

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // Left panel rail (ui/panel_rail.py::PanelRail): top-aligned 26px buttons.
        Item {
            Layout.preferredWidth: root.railWidth
            Layout.fillHeight: true

            ColumnLayout {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.topMargin: Theme.space1
                spacing: Theme.space1

                IconButton {
                    objectName: "drawingHistoryRailButton"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_history.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.inpaintHistoryVisible
                    checkable: false
                    tip: qsTranslate("DrawingPanel", "Inpaint History")
                    onClicked: MainWindow.triggerAction("inpaint_history")
                }
                Item { Layout.fillHeight: true }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.space1
            Layout.bottomMargin: Theme.space1
            Layout.leftMargin: Theme.space1
            Layout.rightMargin: Theme.space1
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space1

                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_hand.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "hand"
                    tip: qsTranslate("_ShortcutRow", "Hand Tool")
                    onClicked: MainWindow.setDrawingTool("hand")
                }
                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_inpaint.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "inpaint"
                    tip: qsTranslate("_ShortcutRow", "Inpaint Tool")
                    onClicked: MainWindow.setDrawingTool("inpaint")
                }
                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_rect.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "rect"
                    tip: qsTranslate("_ShortcutRow", "Rect Tool")
                    onClicked: MainWindow.setDrawingTool("rect")
                }
                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_ai.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "ai"
                    tip: qsTranslate("_ShortcutRow", "AI Inpaint")
                    onClicked: MainWindow.setDrawingTool("ai")
                }
                Shared.AppButton {
                    objectName: "eraserToolButton"
                    Layout.preferredHeight: Theme.space8
                    text: qsTranslate("DrawingPanel", "Eraser")
                    variant: "secondary"
                    selected: MainWindow.drawingTool === "eraser"
                    onClicked: MainWindow.setDrawingTool("eraser")
                }
                Item { Layout.fillWidth: true }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    Layout.preferredWidth: Theme.space10 * 2
                    text: qsTranslate("DrawingPanel", "Color")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                Rectangle {
                    objectName: "maskColorSwatch"
                    Layout.preferredWidth: Theme.space6
                    Layout.preferredHeight: Theme.space6
                    radius: Theme.radiusSm
                    color: MainWindow.maskColor
                    border.width: 1
                    border.color: Theme.border
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: maskColorDialog.open()
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: MainWindow.maskColor
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    Layout.preferredWidth: Theme.space10 * 2
                    text: qsTranslate("DrawingPanel", "Thickness")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                PaintSlider {
                    objectName: "brushSizeSlider"
                    Layout.fillWidth: true
                    valueWidth: 0
                    from: 1
                    to: 200
                    stepSize: 1
                    value: MainWindow.brushSize
                    onMoved: MainWindow.setBrushSize(Math.round(value))
                }
                Text {
                    Layout.preferredWidth: Theme.space6
                    horizontalAlignment: Text.AlignRight
                    text: Math.round(MainWindow.brushSize)
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    Layout.preferredWidth: Theme.space10 * 2
                    text: qsTranslate("DrawingPanel", "Shape")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                Shared.AppButton {
                    objectName: "brushCircleButton"
                    Layout.fillWidth: true
                    text: qsTranslate("DrawingPanel", "Circle")
                    variant: "secondary"
                    selected: MainWindow.brushShape === "circle"
                    onClicked: MainWindow.setBrushShape("circle")
                }
                Shared.AppButton {
                    objectName: "brushRectButton"
                    Layout.fillWidth: true
                    text: qsTranslate("DrawingPanel", "Rectangle")
                    variant: "secondary"
                    selected: MainWindow.brushShape === "rect"
                    onClicked: MainWindow.setBrushShape("rect")
                }
            }

            Shared.AppCheckBox {
                objectName: "rectAutoCheck"
                Layout.fillWidth: true
                visible: MainWindow.drawingTool === "rect"
                text: qsTranslate("RectPanel", "Auto")
                checked: MainWindow.rectAutoInpaint
                onToggled: {
                    if (MainWindow.rectAutoInpaint !== checked)
                        MainWindow.setRectAutoInpaint(checked)
                }
            }

            Shared.AppButton {
                objectName: "inpaintMaskButton"
                Layout.fillWidth: true
                visible: MainWindow.drawingTool === "rect" || MainWindow.drawingTool === "ai"
                enabled: !MainWindow.inpaintBusy
                text: qsTranslate("RectPanel", "Inpaint")
                variant: "secondary"
                onClicked: MainWindow.inpaintCurrentMask()
            }

            Text {
                objectName: "inpaintBusyLabel"
                Layout.fillWidth: true
                visible: MainWindow.inpaintBusy
                text: qsTranslate("DrawingPanel", "Inpainting...")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    Layout.preferredWidth: Theme.space10 * 2
                    text: qsTranslate("DrawingPanel", "Mask Opacity")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                PaintSlider {
                    objectName: "maskOpacitySlider"
                    Layout.fillWidth: true
                    valueWidth: 0
                    value: MainWindow.maskOpacity
                    onMoved: MainWindow.setMaskOpacity(Math.round(value))
                }
            }

            Shared.AppButton {
                objectName: "clearMaskButton"
                Layout.fillWidth: true
                text: qsTranslate("DrawingPanel", "Clear Mask")
                variant: "secondary"
                onClicked: MainWindow.clearMask()
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            Shared.AppButton {
                Layout.fillWidth: true
                text: qsTranslate("DrawingPanel", "Edit in Photoshop")
                variant: "secondary"
                onClicked: MainWindow.triggerAction("edit_in_photoshop")
            }
            Shared.AppButton {
                Layout.fillWidth: true
                text: qsTranslate("DrawingPanel", "Refresh from Photoshop")
                variant: "secondary"
                onClicked: MainWindow.triggerAction("refresh_from_photoshop")
            }

            Item { Layout.fillHeight: true }
        }
    }

    ColorDialog {
        id: maskColorDialog
        title: qsTranslate("DrawingPanel", "Mask Color")
        selectedColor: MainWindow.maskColor
        onAccepted: MainWindow.setMaskColor(selectedColor)
    }

    Popup {
        id: historyPopup
        objectName: "inpaintHistoryPopup"
        property string panelKey: "history"
        width: Theme.space10 * 9 + Theme.space4
        height: Math.min(Math.max(260, root.height - 2 * Theme.space2), 430)
        x: -root.width - Theme.space1
        y: Theme.space1
        padding: 0
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onClosed: {
            if (MainWindow.inpaintHistoryVisible)
                MainWindow.setInpaintHistoryVisible(false)
        }

        background: Rectangle {
            color: Theme.bgCard
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.margins: Theme.space2
                spacing: Theme.space2

                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("DrawingPanel", "Inpaint History")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                IconButton {
                    objectName: "inpaintHistoryCloseButton"
                    Layout.preferredWidth: Theme.space6
                    Layout.preferredHeight: Theme.space6
                    iconSource: Qt.resolvedUrl("assets/titlebar_close.svg")
                    iconSize: Theme.iconSizeSm
                    checkable: false
                    tip: qsTranslate("RailDockPanel", "Close")
                    onClicked: historyPopup.close()
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            HistoryPanel {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: Theme.space2
            }
        }
    }

    Connections {
        target: MainWindow
        function onInpaintHistoryChanged() {
            if (MainWindow.inpaintHistoryVisible)
                historyPopup.open()
            else if (historyPopup.opened)
                historyPopup.close()
        }
    }
}
