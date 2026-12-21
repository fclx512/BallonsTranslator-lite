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

// Drawing panel (legacy DrawingPanel, fixed 360px right panel):
// tool row (hand/inpaint/rect/AI), per-tool config stack (InpaintPanel /
// RectPanel / AIConfigPanel), Qwen padding panel, mask opacity and
// Photoshop actions.
Item {
    id: root

    readonly property int railWidth: Theme.space8 - Theme.space1 // 28px PanelRail
    readonly property int railButton: Theme.controlHeightSm - Theme.spaceHalf // 26px
    readonly property int labelWidth: Theme.space10 * 2 + Theme.space8 - Theme.spaceHalf // 110px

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
                    objectName: "drawingHandButton"
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_hand.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "hand"
                    tip: qsTranslate("_ShortcutRow", "Hand Tool")
                    onClicked: MainWindow.setDrawingTool("hand")
                }
                IconButton {
                    objectName: "drawingInpaintButton"
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_inpaint.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "inpaint"
                    tip: qsTranslate("_ShortcutRow", "Inpaint Tool")
                    onClicked: MainWindow.setDrawingTool("inpaint")
                }
                IconButton {
                    objectName: "drawingRectButton"
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_rect.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "rect"
                    tip: qsTranslate("_ShortcutRow", "Rect Tool")
                    onClicked: MainWindow.setDrawingTool("rect")
                }
                IconButton {
                    objectName: "drawingAiButton"
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_ai.svg")
                    iconSize: Theme.space5
                    checked: MainWindow.drawingTool === "ai"
                    tip: qsTranslate("_ShortcutRow", "AI Inpaint")
                    onClicked: MainWindow.setDrawingTool("ai")
                }
                Item { Layout.fillWidth: true }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            // ── InpaintPanel ────────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                visible: MainWindow.drawingTool === "inpaint"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("InpaintPanel", "Inpainter")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppComboBox {
                        id: inpaintInpainterCombo
                        objectName: "drawingInpainterCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: {
                            MainWindow.inpaintName
                            return MainWindow.moduleOptions("inpainter")
                        }
                        currentIndex: Math.max(
                            0,
                            inpaintInpainterCombo.model.indexOf(MainWindow.inpaintName)
                        )
                        onActivated: function(index) {
                            MainWindow.setModuleChoice("inpainter", inpaintInpainterCombo.model[index])
                        }
                    }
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
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("InpaintPanel", "Thickness")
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
                        to: 1000
                        stepSize: 1
                        value: MainWindow.brushSize
                        onMoved: MainWindow.setBrushSize(Math.round(value))
                    }
                    Shared.AppNumberField {
                        objectName: "brushSizeField"
                        Layout.preferredWidth: Theme.space10 * 2
                        Layout.preferredHeight: Theme.controlHeightSm
                        minimum: 1
                        maximum: 1000
                        fieldValue: Math.round(MainWindow.brushSize)
                        onValueEdited: function(newValue) {
                            MainWindow.setBrushSize(newValue)
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("InpaintPanel", "Shape")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppComboBox {
                        id: brushShapeCombo
                        objectName: "brushShapeCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: [
                            qsTranslate("InpaintPanel", "Circle"),
                            qsTranslate("InpaintPanel", "Rectangle")
                        ]
                        currentIndex: MainWindow.brushShape === "rect" ? 1 : 0
                        onActivated: function(index) {
                            MainWindow.setBrushShape(index === 1 ? "rect" : "circle")
                        }
                    }
                }
            }

            // ── RectPanel ───────────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                visible: MainWindow.drawingTool === "rect"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("RectPanel", "Inpainter")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppComboBox {
                        id: rectInpainterCombo
                        objectName: "drawingInpainterCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: {
                            MainWindow.inpaintName
                            return MainWindow.moduleOptions("inpainter")
                        }
                        currentIndex: Math.max(
                            0,
                            rectInpainterCombo.model.indexOf(MainWindow.inpaintName)
                        )
                        onActivated: function(index) {
                            MainWindow.setModuleChoice("inpainter", rectInpainterCombo.model[index])
                        }
                    }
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
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("RectPanel", "Dilate")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    PaintSlider {
                        objectName: "rectDilateSlider"
                        Layout.fillWidth: true
                        valueWidth: 0
                        from: 0
                        to: 100
                        stepSize: 1
                        value: MainWindow.rectDilate
                        onMoved: MainWindow.setRectDilate(Math.round(value))
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Item {
                        Layout.preferredWidth: root.labelWidth
                        Layout.preferredHeight: Theme.controlHeightSm

                        Shared.AppCheckBox {
                            objectName: "rectAutoCheck"
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            text: qsTranslate("RectPanel", "Auto")
                            tip: qsTranslate("RectPanel", "run inpainting automatically.")
                            checked: MainWindow.rectAutoInpaint
                            onToggled: {
                                if (MainWindow.rectAutoInpaint !== checked)
                                    MainWindow.setRectAutoInpaint(checked)
                            }
                        }
                    }
                    Shared.AppComboBox {
                        id: rectMethodCombo
                        objectName: "rectMethodCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: [
                            qsTranslate("RectPanel", "method 1"),
                            qsTranslate("RectPanel", "method 2"),
                            qsTranslate("RectPanel", "Use Existing Mask")
                        ]
                        currentIndex: MainWindow.rectMethod
                        onActivated: function(index) {
                            MainWindow.setRectMethod(index)
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2
                    visible: !MainWindow.rectAutoInpaint

                    Shared.AppButton {
                        objectName: "inpaintMaskButton"
                        Layout.preferredHeight: Theme.controlHeightSm
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("RectPanel", "Inpaint")
                        tip: qsTranslate("RectPanel", "Space")
                        variant: "secondary"
                        onClicked: MainWindow.inpaintCurrentMask()
                    }
                    Shared.AppButton {
                        objectName: "deleteMaskButton"
                        Layout.preferredHeight: Theme.controlHeightSm
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("RectPanel", "Delete")
                        tip: qsTranslate("RectPanel", "Ctrl+D")
                        variant: "secondary"
                        onClicked: MainWindow.clearMask()
                    }
                    Item { Layout.fillWidth: true }
                }
            }

            // ── AIConfigPanel ───────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                visible: MainWindow.drawingTool === "ai"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("AIConfigPanel", "Profile")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppComboBox {
                        id: aiProfileCombo
                        objectName: "aiProfileCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: {
                            MainWindow.drawingTool
                            return MainWindow.aiProfileNames()
                        }
                        currentIndex: Math.max(0, aiProfileCombo.model.indexOf(MainWindow.aiProfile))
                        onActivated: function(index) {
                            MainWindow.setAiProfile(aiProfileCombo.model[index])
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("AIConfigPanel", "Image Model")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    TextField {
                        id: aiModelField
                        objectName: "aiImageModelField"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        leftPadding: Theme.space2
                        rightPadding: Theme.space2
                        topPadding: 0
                        bottomPadding: 0
                        verticalAlignment: TextInput.AlignVCenter
                        placeholderText: qsTranslate("AIConfigPanel", "Model name")
                        placeholderTextColor: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        selectedTextColor: Theme.inverseText
                        selectionColor: Theme.accent
                        text: MainWindow.aiImageModel
                        background: Rectangle {
                            radius: Theme.radiusMd
                            color: Theme.bgInput
                            border.width: 1
                            border.color: aiModelField.activeFocus ? Theme.accent : Theme.border
                        }
                        onEditingFinished: {
                            if (text !== MainWindow.aiImageModel)
                                MainWindow.setAiImageModel(text)
                        }
                    }
                    Shared.AppButton {
                        objectName: "aiImageModelDropdownButton"
                        Layout.preferredWidth: Theme.space8
                        Layout.preferredHeight: Theme.controlHeightSm
                        leftPadding: 0
                        rightPadding: 0
                        text: "▾"
                        variant: "secondary"
                        onClicked: {
                            var pos = aiModelField.mapToItem(root, 0, aiModelField.height + Theme.space1)
                            modelOptionsPopup.x = pos.x
                            modelOptionsPopup.y = pos.y
                            modelOptionsPopup.open()
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("AIConfigPanel", "Mask")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppComboBox {
                        id: aiMaskCombo
                        objectName: "aiMaskModeCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: [
                            qsTranslate("AIConfigPanel", "Brush"),
                            qsTranslate("AIConfigPanel", "Box")
                        ]
                        currentIndex: MainWindow.aiMaskMode
                        onActivated: function(index) {
                            MainWindow.setAiMaskMode(index)
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2
                    visible: MainWindow.aiMaskMode === 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Text {
                            Layout.preferredWidth: root.labelWidth
                            text: qsTranslate("AIConfigPanel", "Thickness")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                        PaintSlider {
                            objectName: "aiBrushSizeSlider"
                            Layout.fillWidth: true
                            valueWidth: 0
                            from: 1
                            to: 1000
                            stepSize: 1
                            value: MainWindow.brushSize
                            onMoved: MainWindow.setBrushSize(Math.round(value))
                        }
                        Shared.AppNumberField {
                            objectName: "aiBrushSizeField"
                            Layout.preferredWidth: Theme.space10 * 2
                            Layout.preferredHeight: Theme.controlHeightSm
                            minimum: 1
                            maximum: 1000
                            fieldValue: Math.round(MainWindow.brushSize)
                            onValueEdited: function(newValue) {
                                MainWindow.setBrushSize(newValue)
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Text {
                            Layout.preferredWidth: root.labelWidth
                            text: qsTranslate("AIConfigPanel", "Shape")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                            elide: Text.ElideRight
                        }
                        Shared.AppComboBox {
                            id: aiBrushShapeCombo
                            objectName: "aiBrushShapeCombo"
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm
                            model: [
                                qsTranslate("AIConfigPanel", "Circle"),
                                qsTranslate("AIConfigPanel", "Rectangle")
                            ]
                            currentIndex: MainWindow.brushShape === "rect" ? 1 : 0
                            onActivated: function(index) {
                                MainWindow.setBrushShape(index === 1 ? "rect" : "circle")
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2
                    visible: MainWindow.aiMaskMode === 1

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("AIConfigPanel", "Dilate")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    PaintSlider {
                        objectName: "aiDilateSlider"
                        Layout.fillWidth: true
                        valueWidth: 0
                        from: 0
                        to: 100
                        stepSize: 1
                        value: MainWindow.rectDilate
                        onMoved: MainWindow.setRectDilate(Math.round(value))
                    }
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
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("CropControls", "Crop Ratio")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppComboBox {
                        id: aiCropRatioCombo
                        objectName: "aiCropRatioCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"]
                        currentIndex: Math.max(0, model.indexOf(MainWindow.aiCropRatio))
                        onActivated: function(index) {
                            MainWindow.setAiCropRatio(model[index])
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Shared.AppCheckBox {
                        objectName: "aiCropModeCheck"
                        text: qsTranslate("CropControls", "Crop mode")
                        checked: MainWindow.aiCropMode
                        onToggled: {
                            if (MainWindow.aiCropMode !== checked)
                                MainWindow.setAiCropMode(checked)
                        }
                    }
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Shared.AppButton {
                        objectName: "aiInpaintButton"
                        Layout.preferredHeight: Theme.controlHeightSm
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("CropControls", "Inpaint")
                        variant: "secondary"
                        onClicked: MainWindow.inpaintCurrentMask()
                    }
                    Shared.AppButton {
                        objectName: "aiClearMaskButton"
                        Layout.preferredHeight: Theme.controlHeightSm
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("CropControls", "Clear mask")
                        tip: qsTranslate("CropControls", "Erase every mask you have drawn inside the crop.")
                        variant: "secondary"
                        onClicked: MainWindow.clearMask()
                    }
                    Item { Layout.fillWidth: true }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: aspectColumn.implicitHeight + Theme.space2 * 2
                    radius: Theme.radiusSm
                    color: Theme.bgRecessed
                    border.width: 1
                    border.color: Theme.border

                    ColumnLayout {
                        id: aspectColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: Theme.space2
                        spacing: Theme.space1

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                Layout.preferredWidth: Theme.space10 * 3
                                text: qsTranslate("CropControls", "Model")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("CropControls", "Ratios")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                Layout.preferredWidth: Theme.space10 * 3
                                text: "gpt-image-2"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "1:1 · 3:2 · 2:3"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                                wrapMode: Text.Wrap
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                Layout.preferredWidth: Theme.space10 * 3
                                text: "Nano Banana"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "1:1 · 16:9 · 9:16 · 4:3 · 3:4"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                                wrapMode: Text.Wrap
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: qsTranslate("CropControls", "Other models follow the Nano Banana set.")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }

            // ── QwenPaddingPanel (shown for qwen inpainter on brush/rect) ──
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                visible: MainWindow.qwenPaddingVisible

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: Theme.border
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("QwenPaddingPanel", "Area ratio")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    PaintSlider {
                        objectName: "qwenAreaRatioSlider"
                        Layout.fillWidth: true
                        valueWidth: 0
                        from: 10
                        to: 100
                        stepSize: 1
                        value: Math.round(MainWindow.qwenAreaRatio * 10)
                        onMoved: MainWindow.setQwenAreaRatio(value / 10)
                    }
                    Shared.AppNumberField {
                        objectName: "qwenAreaRatioField"
                        Layout.preferredWidth: Theme.space10 * 2
                        Layout.preferredHeight: Theme.controlHeightSm
                        minimum: 1
                        maximum: 10
                        decimals: 1
                        stepSize: 0.1
                        fieldValue: MainWindow.qwenAreaRatio
                        onValueEdited: function(newValue) {
                            MainWindow.setQwenAreaRatio(newValue)
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: root.labelWidth
                        text: qsTranslate("QwenPaddingPanel", "Padding")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Shared.AppNumberField {
                        objectName: "qwenPaddingMinField"
                        Layout.preferredWidth: Theme.space10 * 2
                        Layout.preferredHeight: Theme.controlHeightSm
                        minimum: 0
                        maximum: Math.max(0, MainWindow.qwenPaddingMax)
                        fieldValue: MainWindow.qwenPaddingMin
                        onValueEdited: function(newValue) {
                            MainWindow.setQwenPaddingMin(Math.round(newValue))
                        }
                    }
                    Text {
                        text: "–"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                    }
                    Shared.AppNumberField {
                        objectName: "qwenPaddingMaxField"
                        Layout.preferredWidth: Theme.space10 * 2
                        Layout.preferredHeight: Theme.controlHeightSm
                        minimum: Math.max(0, MainWindow.qwenPaddingMin)
                        maximum: 2048
                        fieldValue: MainWindow.qwenPaddingMax
                        onValueEdited: function(newValue) {
                            MainWindow.setQwenPaddingMax(Math.round(newValue))
                        }
                    }
                    Item { Layout.fillWidth: true }
                }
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

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    Layout.preferredWidth: root.labelWidth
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

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppButton {
                    objectName: "editInPhotoshopButton"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("DrawingPanel", "Edit in Photoshop")
                    variant: "secondary"
                    onClicked: MainWindow.triggerAction("edit_in_photoshop")
                }
                Shared.AppButton {
                    objectName: "refreshFromPhotoshopButton"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("DrawingPanel", "Refresh from Photoshop")
                    variant: "secondary"
                    onClicked: MainWindow.triggerAction("refresh_from_photoshop")
                }
            }

            Item { Layout.fillHeight: true }
        }
    }

    Popup {
        id: modelOptionsPopup
        objectName: "aiImageModelPopup"
        parent: root
        width: Math.max(Theme.space10 * 5, aiModelField.width)
        height: Math.min(
            Math.max(1, MainWindow.aiImageModelOptions().length),
            8
        ) * Theme.controlHeightSm + Theme.space2
        padding: Theme.space1
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }

        contentItem: ListView {
            clip: true
            model: {
                MainWindow.drawingTool
                return MainWindow.aiImageModelOptions()
            }
            boundsBehavior: Flickable.StopAtBounds

            delegate: Rectangle {
                required property string modelData
                width: ListView.view.width
                height: Theme.controlHeightSm
                radius: Theme.radiusSm
                color: optionMouse.containsMouse ? Theme.bgHover : "transparent"

                Text {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    verticalAlignment: Text.AlignVCenter
                    text: parent.modelData
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                MouseArea {
                    id: optionMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: {
                        MainWindow.setAiImageModel(parent.modelData)
                        modelOptionsPopup.close()
                    }
                }
            }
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
