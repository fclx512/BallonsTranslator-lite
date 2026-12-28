pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Effects
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components" as Shared
import "../typing_prototype"
import "components"
import "panels"

// Unified repair workspace: selection (brush / rect / wand) + model + one
// explicit Start action, with drawing and external editing kept in a
// separate card.  Replaces the split Inpaint / Rect / AI tool panels.
Item {
    id: root

    objectName: "repairPanel"

    readonly property var repairModelChoices: {
        MainWindow.repairModel
        return MainWindow.repairModelOptions()
    }
    readonly property bool editing: !MainWindow.inpaintBusy
                                   && !MainWindow.inpaintConfirmPending
    readonly property bool isRepairSelection: MainWindow.repairSelectionMode !== ""
    readonly property bool llmModel: MainWindow.repairModel === "LLMInpaint"

    function stageText(stage) {
        if (stage === "preparing")
            return qsTranslate("DrawingPanel", "Preparing")
        if (stage === "loading_model")
            return qsTranslate("DrawingPanel", "Loading model")
        if (stage === "inferring")
            return qsTranslate("DrawingPanel", "Inferring")
        if (stage === "writing_result")
            return qsTranslate("DrawingPanel", "Writing result")
        return qsTranslate("DrawingPanel", "Repairing...")
    }

    component RepairLabel: Text {
        Layout.preferredWidth: 74
        Layout.preferredHeight: 25
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textPrimary
    }

    component RepairSeparator: Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        color: Theme.border
    }

    component RepairCardTitle: Text {
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeBody
        font.weight: Font.DemiBold
        color: Theme.textPrimary
        elide: Text.ElideRight
    }

    component SegmentButton: Rectangle {
        id: segment

        property string label: ""
        property bool selected: false
        property string tip: ""
        signal clicked()

        Layout.fillWidth: true
        Layout.preferredHeight: Theme.controlHeightSm
        radius: Theme.radiusSm
        color: segment.selected ? Theme.accent
             : segmentMouse.containsMouse ? Theme.bgHover : Theme.bgInput
        border.width: 1
        border.color: segment.selected ? Theme.accent : Theme.border
        opacity: enabled ? 1.0 : 0.45

        Text {
            anchors.centerIn: parent
            text: segment.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: segment.selected ? Theme.inverseText : Theme.textPrimary
            elide: Text.ElideRight
        }
        MouseArea {
            id: segmentMouse
            anchors.fill: parent
            enabled: segment.enabled
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: segment.clicked()
        }
        ToolTip.visible: segmentMouse.containsMouse && segment.tip.length > 0
        ToolTip.text: segment.tip
        ToolTip.delay: 450
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    component ThicknessRow: RowLayout {
        id: thicknessRow
        property string sliderObjectName: ""
        property string fieldObjectName: ""
        property string labelText: qsTranslate("InpaintPanel", "Thickness")
        property real fieldValue: 30
        property real minimum: 1
        property real maximum: 1000
        signal valueEdited(real newValue)

        Layout.fillWidth: true
        spacing: Theme.space2

        RepairLabel {
            text: thicknessRow.labelText
        }
        Shared.AppNumberField {
            objectName: thicknessRow.fieldObjectName
            Layout.preferredWidth: 62
            Layout.preferredHeight: Theme.controlHeightSm
            minimum: thicknessRow.minimum
            maximum: thicknessRow.maximum
            fieldValue: thicknessRow.fieldValue
            onValueEdited: function(newValue) {
                thicknessRow.valueEdited(newValue)
            }
        }
        PaintSlider {
            id: thicknessSlider
            objectName: thicknessRow.sliderObjectName
            readonly property real pixelValue: Math.max(
                thicknessRow.minimum,
                Math.min(thicknessRow.maximum, thicknessRow.fieldValue)
            )
            Layout.fillWidth: true
            Layout.preferredHeight: 22
            Layout.alignment: Qt.AlignVCenter
            valueWidth: 0
            from: 0
            to: 1
            value: Math.log(thicknessSlider.pixelValue) / Math.log(1000)
            displayValue: thicknessSlider.pixelValue
            showPercent: false
            onCommitted: MainWindow.flushPendingConfigSave()
            onMoved: thicknessRow.valueEdited(
                Math.round(Math.pow(1000, value))
            )
        }
    }

    component EditableModelCombo: Item {
        id: modelCombo
        property var options: []
        property string value: ""
        signal committed(string text)

        implicitHeight: Theme.controlHeightSm
        implicitWidth: Theme.space10 * 3

        Binding {
            target: modelEdit
            property: "text"
            value: modelCombo.value
            when: !modelEdit.activeFocus
            restoreMode: Binding.RestoreNone
        }
        Rectangle {
            id: modelBackground
            anchors.fill: parent
            radius: Theme.radiusMd
            color: Theme.bgInput
            border.width: 1
            border.color: modelEdit.activeFocus || modelPopup.opened
                          ? Theme.accent : Theme.border
        }
        Text {
            anchors.left: modelEdit.left
            anchors.verticalCenter: parent.verticalCenter
            visible: modelEdit.text.length === 0
            text: qsTranslate("AIConfigPanel", "Model name")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }
        TextInput {
            id: modelEdit
            objectName: "aiImageModelField"
            anchors.left: parent.left
            anchors.right: arrowArea.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.leftMargin: Theme.space2
            verticalAlignment: TextInput.AlignVCenter
            clip: true
            selectByMouse: true
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
            selectedTextColor: Theme.inverseText
            selectionColor: Theme.accent
            onEditingFinished: {
                if (text !== modelCombo.value)
                    modelCombo.committed(text)
            }
            Keys.onReturnPressed: function(event) {
                if (text !== modelCombo.value)
                    modelCombo.committed(text)
                event.accepted = true
            }
        }
        Item {
            id: arrowArea
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: 28
            Image {
                id: arrowImage
                anchors.centerIn: parent
                source: "../assets/icons/chevron-down.svg"
                sourceSize.width: Theme.iconSizeSm
                sourceSize.height: Theme.iconSizeSm
                visible: false
            }
            MultiEffect {
                anchors.fill: arrowImage
                source: arrowImage
                colorization: 1.0
                colorizationColor: Theme.iconNormal
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    if (modelPopup.opened)
                        modelPopup.close()
                    else
                        modelPopup.open()
                }
            }
        }
        Popup {
            id: modelPopup
            objectName: "aiImageModelPopup"
            parent: modelCombo
            y: modelCombo.height + Theme.space1
            width: modelCombo.width
            height: Math.min(Math.max(1, modelCombo.options.length), 8)
                    * Theme.controlHeightSm + Theme.space2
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
                model: modelCombo.options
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
                            modelCombo.committed(parent.modelData)
                            modelPopup.close()
                        }
                    }
                }
            }
        }
    }

    component ColorSwatch: Rectangle {
        id: swatch
        property string colorValue: "#ffffff"
        signal clicked()
        Layout.preferredWidth: 28
        Layout.preferredHeight: 28
        Layout.alignment: Qt.AlignVCenter
        radius: Theme.radiusMd
        color: swatch.colorValue
        border.width: 1
        border.color: Theme.border
        opacity: enabled ? 1.0 : 0.45
        MouseArea {
            anchors.fill: parent
            enabled: swatch.enabled
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: swatch.clicked()
        }
    }

    Flickable {
        id: panelScroll
        anchors.fill: parent
        anchors.margins: Theme.space1
        clip: true
        contentWidth: width
        contentHeight: contentColumn.height
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height
        flickableDirection: Flickable.VerticalFlick

        Column {
            id: contentColumn
            width: panelScroll.width
            spacing: Theme.space2

            // ── Repair card ────────────────────────────────
            ProtoCard {
                id: repairCard
                width: parent.width
                height: repairColumn.height + Theme.space2

                ColumnLayout {
                    id: repairColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.space1
                    spacing: Theme.space2

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space1

                        RepairCardTitle {
                            Layout.fillWidth: true
                            text: qsTranslate("DrawingPanel", "Repair")
                        }
                        IconButton {
                            objectName: "drawingHistoryRailButton"
                            Layout.preferredWidth: Theme.controlHeightSm
                            Layout.preferredHeight: Theme.controlHeightSm
                            iconSource: Qt.resolvedUrl("assets/rail_history.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.inpaintHistoryVisible
                            checkable: false
                            tip: qsTranslate("DrawingPanel", "Inpaint History")
                            onClicked: MainWindow.triggerAction("inpaint_history")
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2
                        enabled: root.editing

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space1

                            SegmentButton {
                                objectName: "drawingHandButton"
                                label: qsTranslate("DrawingPanel", "Hand")
                                tip: "H"
                                selected: MainWindow.drawingTool === "hand"
                                onClicked: MainWindow.setDrawingTool("hand")
                            }
                            SegmentButton {
                                objectName: "drawingInpaintButton"
                                label: qsTranslate("DrawingPanel", "Brush")
                                selected: MainWindow.repairSelectionMode === "brush"
                                onClicked: MainWindow.setRepairSelection("brush")
                            }
                            SegmentButton {
                                objectName: "drawingRectButton"
                                label: qsTranslate("DrawingPanel", "Rect")
                                selected: MainWindow.repairSelectionMode === "rect"
                                onClicked: MainWindow.setRepairSelection("rect")
                            }
                            SegmentButton {
                                objectName: "drawingWandButton"
                                label: qsTranslate("DrawingPanel", "Wand")
                                selected: MainWindow.repairSelectionMode === "wand"
                                onClicked: MainWindow.setRepairSelection("wand")
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2

                            RepairLabel {
                                text: qsTranslate("DrawingPanel", "Model")
                            }
                            Shared.AppComboBox {
                                id: repairModelCombo
                                objectName: "repairModelCombo"
                                Layout.fillWidth: true
                                Layout.preferredHeight: Theme.controlHeightSm
                                model: root.repairModelChoices
                                currentIndex: Math.max(
                                    0,
                                    root.repairModelChoices.indexOf(MainWindow.repairModel)
                                )
                                onActivated: function(index) {
                                    if (index >= 0 && index < root.repairModelChoices.length)
                                        MainWindow.setRepairModel(root.repairModelChoices[index])
                                }
                            }
                        }

                        // Brush selection parameters.
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            visible: MainWindow.repairSelectionMode === "brush"

                            ThicknessRow {
                                sliderObjectName: "brushSizeSlider"
                                fieldObjectName: "brushSizeField"
                                fieldValue: MainWindow.brushSize
                                onValueEdited: function(newValue) {
                                    MainWindow.setBrushSize(newValue)
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("InpaintPanel", "Tool Type")
                                }
                                Shared.AppComboBox {
                                    id: brushShapeCombo
                                    objectName: "brushShapeCombo"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: [
                                        qsTranslate("InpaintPanel", "Circle Brush"),
                                        qsTranslate("InpaintPanel", "Rectangle Brush")
                                    ]
                                    currentIndex: MainWindow.brushShape === "rect" ? 1 : 0
                                    onActivated: function(index) {
                                        MainWindow.setBrushShape(index === 1 ? "rect" : "circle")
                                    }
                                }
                            }
                        }

                        // Magic wand parameters.
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            visible: MainWindow.repairSelectionMode === "wand"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("InpaintPanel", "Selection Mode")
                                }
                                Shared.AppComboBox {
                                    id: wandFillModeCombo
                                    objectName: "wandFillModeCombo"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: [
                                        qsTranslate("InpaintPanel", "Selection"),
                                        qsTranslate("InpaintPanel", "Selection Interior"),
                                        qsTranslate("InpaintPanel", "Selection + Interior")
                                    ]
                                    currentIndex: MainWindow.wandFillMode
                                    onActivated: function(index) {
                                        MainWindow.setWandFillMode(index)
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("InpaintPanel", "Tolerance")
                                }
                                PaintSlider {
                                    objectName: "wandToleranceSlider"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 22
                                    Layout.alignment: Qt.AlignVCenter
                                    valueWidth: 0
                                    from: 0
                                    to: 255
                                    stepSize: 1
                                    value: MainWindow.wandTolerance
                                    onCommitted: MainWindow.flushPendingConfigSave()
                                    onMoved: MainWindow.setWandTolerance(Math.round(value))
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("InpaintPanel", "Range")
                                }
                                PaintSlider {
                                    objectName: "wandRangeSlider"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 22
                                    Layout.alignment: Qt.AlignVCenter
                                    valueWidth: 0
                                    from: -50
                                    to: 50
                                    stepSize: 1
                                    value: MainWindow.wandRange
                                    onCommitted: MainWindow.flushPendingConfigSave()
                                    onMoved: MainWindow.setWandRange(Math.round(value))
                                }
                            }
                        }

                        // Rectangle selection parameters.
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            visible: MainWindow.repairSelectionMode === "rect"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("RectPanel", "Dilate")
                                }
                                PaintSlider {
                                    objectName: "rectDilateSlider"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 22
                                    Layout.alignment: Qt.AlignVCenter
                                    valueWidth: 0
                                    from: 0
                                    to: 100
                                    stepSize: 1
                                    value: MainWindow.rectDilate
                                    onCommitted: MainWindow.flushPendingConfigSave()
                                    onMoved: MainWindow.setRectDilate(Math.round(value))
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("RectPanel", "Method")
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
                        }

                        // Qwen padding parameters.
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            visible: MainWindow.qwenPaddingVisible

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("QwenPaddingPanel", "Area ratio")
                                }
                                PaintSlider {
                                    objectName: "qwenAreaRatioSlider"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 22
                                    Layout.alignment: Qt.AlignVCenter
                                    valueWidth: 0
                                    from: 10
                                    to: 100
                                    stepSize: 1
                                    value: Math.round(MainWindow.qwenAreaRatio * 10)
                                    onCommitted: MainWindow.flushPendingConfigSave()
                                    onMoved: MainWindow.setQwenAreaRatio(value / 10)
                                }
                                Shared.AppNumberField {
                                    objectName: "qwenAreaRatioField"
                                    Layout.preferredWidth: 62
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
                                RepairLabel {
                                    text: qsTranslate("QwenPaddingPanel", "Padding")
                                }
                                Shared.AppNumberField {
                                    objectName: "qwenPaddingMinField"
                                    Layout.preferredWidth: 62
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
                                    Layout.preferredWidth: 62
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    minimum: Math.max(0, MainWindow.qwenPaddingMin)
                                    maximum: 2048
                                    fieldValue: MainWindow.qwenPaddingMax
                                    onValueEdited: function(newValue) {
                                        MainWindow.setQwenPaddingMax(Math.round(newValue))
                                    }
                                }
                            }
                        }

                        // Cloud LLM repair parameters.
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            visible: root.llmModel

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("AIConfigPanel", "Profile")
                                }
                                Shared.AppComboBox {
                                    id: aiProfileCombo
                                    objectName: "aiProfileCombo"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: {
                                        MainWindow.repairModel
                                        return MainWindow.aiProfileNames()
                                    }
                                    currentIndex: Math.max(
                                        0,
                                        aiProfileCombo.model.indexOf(MainWindow.aiProfile)
                                    )
                                    onActivated: function(index) {
                                        MainWindow.setAiProfile(aiProfileCombo.model[index])
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("AIConfigPanel", "Image Model")
                                }
                                EditableModelCombo {
                                    objectName: "aiImageModelCombo"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    value: MainWindow.aiImageModel
                                    options: {
                                        MainWindow.repairModel
                                        MainWindow.aiProfile
                                        return MainWindow.aiImageModelOptions()
                                    }
                                    onCommitted: function(text) {
                                        MainWindow.setAiImageModel(text)
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                RepairLabel {
                                    text: qsTranslate("CropControls", "Crop Ratio")
                                }
                                Shared.AppComboBox {
                                    id: aiCropRatioCombo
                                    objectName: "aiCropRatioCombo"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"]
                                    currentIndex: Math.max(
                                        0,
                                        model.indexOf(MainWindow.aiCropRatio)
                                    )
                                    onActivated: function(index) {
                                        MainWindow.setAiCropRatio(model[index])
                                    }
                                }
                            }
                            Shared.AppCheckBox {
                                objectName: "aiCropModeCheck"
                                implicitHeight: 24
                                text: qsTranslate("CropControls", "Crop mode")
                                checked: MainWindow.aiCropMode
                                onToggled: {
                                    if (MainWindow.aiCropMode !== checked)
                                        MainWindow.setAiCropMode(checked)
                                }
                            }
                        }

                        // Auto repair is a remembered option for low-cost models only.
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            visible: MainWindow.repairAutoAvailable

                            Shared.AppCheckBox {
                                objectName: "repairAutoCheck"
                                implicitHeight: 24
                                text: qsTranslate("DrawingPanel", "Auto repair")
                                tip: qsTranslate(
                                    "DrawingPanel",
                                    "Remembered for this low-cost model. Turn off to paint several selections and start manually."
                                )
                                checked: MainWindow.repairAutoEnabled
                                onToggled: {
                                    if (MainWindow.repairAutoEnabled !== checked)
                                        MainWindow.setRepairAutoEnabled(checked)
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2

                            RepairLabel {
                                text: qsTranslate("DrawingPanel", "Mask Opacity")
                            }
                            PaintSlider {
                                objectName: "maskOpacitySlider"
                                Layout.fillWidth: true
                                Layout.preferredHeight: 22
                                Layout.alignment: Qt.AlignVCenter
                                valueWidth: 0
                                value: MainWindow.maskOpacity
                                onCommitted: MainWindow.flushPendingConfigSave()
                                onMoved: MainWindow.setMaskOpacity(Math.round(value))
                            }
                        }
                    }

                    // Confirmation for costly models / large selections.
                    Rectangle {
                        objectName: "inpaintConfirmBox"
                        Layout.fillWidth: true
                        Layout.preferredHeight: confirmLayout.implicitHeight + Theme.space2 * 2
                        visible: MainWindow.inpaintConfirmPending
                        radius: Theme.radiusSm
                        color: Theme.bgRecessed
                        border.width: 1
                        border.color: Theme.accent

                        ColumnLayout {
                            id: confirmLayout
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: Theme.space2
                            spacing: Theme.space1

                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("DrawingPanel", "Confirm repair")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: MainWindow.inpaintConfirmReason === "model"
                                         || MainWindow.inpaintConfirmReason === "both"
                                wrapMode: Text.Wrap
                                text: qsTranslate(
                                    "DrawingPanel",
                                    "This model may be slow or use cloud resources."
                                )
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: MainWindow.inpaintConfirmReason === "area"
                                         || MainWindow.inpaintConfirmReason === "both"
                                wrapMode: Text.Wrap
                                text: qsTranslate(
                                    "DrawingPanel",
                                    "The selection is large and may take longer."
                                )
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("DrawingPanel", "Model")
                                    + ": " + MainWindow.inpaintConfirmModel
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("DrawingPanel", "Selection area")
                                    + ": " + MainWindow.inpaintConfirmAreaPercent.toFixed(1) + "%"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: MainWindow.inpaintConfirmEstimateSeconds > 0
                                text: qsTranslate("DrawingPanel", "Estimated time")
                                    + ": ~" + MainWindow.inpaintConfirmEstimateSeconds + "s"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: MainWindow.inpaintConfirmEstimateSeconds <= 0
                                wrapMode: Text.Wrap
                                text: qsTranslate(
                                    "DrawingPanel",
                                    "First run may need to load the model"
                                )
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space2
                                Shared.AppButton {
                                    objectName: "confirmRepairButton"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    variant: "primary"
                                    // The confirmation box disappears on click;
                                    // avoid trapping active focus on a hidden item.
                                    focusPolicy: Qt.NoFocus
                                    text: qsTranslate("DrawingPanel", "Confirm repair")
                                    onClicked: MainWindow.confirmInpaint()
                                }
                                Shared.AppButton {
                                    objectName: "cancelConfirmRepairButton"
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    focusPolicy: Qt.NoFocus
                                    text: qsTranslate("DrawingPanel", "Cancel")
                                    onClicked: MainWindow.cancelInpaintConfirm()
                                }
                            }
                        }
                    }

                    // Waiting state with stage, elapsed time and cancel.
                    Rectangle {
                        objectName: "inpaintStatusBox"
                        Layout.fillWidth: true
                        Layout.preferredHeight: statusLayout.implicitHeight + Theme.space2 * 2
                        visible: MainWindow.inpaintBusy
                        radius: Theme.radiusSm
                        color: Theme.bgRecessed
                        border.width: 1
                        border.color: Theme.border

                        RowLayout {
                            id: statusLayout
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: Theme.space2
                            spacing: Theme.space2

                            Text {
                                objectName: "inpaintBusyLabel"
                                Layout.fillWidth: true
                                text: root.stageText(MainWindow.inpaintStage)
                                    + " · " + MainWindow.inpaintElapsedSeconds + "s"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            Shared.AppButton {
                                objectName: "cancelRepairButton"
                                Layout.preferredHeight: Theme.controlHeightSm
                                leftPadding: Theme.space2
                                rightPadding: Theme.space2
                                focusPolicy: Qt.NoFocus
                                text: qsTranslate("DrawingPanel", "Cancel repair")
                                onClicked: MainWindow.cancelInpaint()
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Shared.AppButton {
                            objectName: "startRepairButton"
                            Layout.fillWidth: true
                            Layout.preferredHeight: 34
                            variant: "primary"
                            enabled: !MainWindow.inpaintBusy
                                     && !MainWindow.inpaintConfirmPending
                                     && MainWindow.repairHasSelection
                            text: MainWindow.inpaintBusy
                                  ? qsTranslate("DrawingPanel", "Repairing...")
                                  : qsTranslate("DrawingPanel", "Start repair")
                            tip: qsTranslate("RectPanel", "Space")
                            onClicked: MainWindow.inpaintCurrentMask()
                        }
                        Shared.AppButton {
                            objectName: "clearRepairButton"
                            Layout.preferredHeight: 34
                            leftPadding: Theme.space3
                            rightPadding: Theme.space3
                            enabled: !MainWindow.inpaintBusy
                                     && !MainWindow.inpaintConfirmPending
                                     && MainWindow.repairHasSelection
                            text: qsTranslate("DrawingPanel", "Clear selection")
                            onClicked: MainWindow.clearRepairSelection()
                        }
                    }
                }
            }

            // ── Drawing & external card ─────────────────────
            ProtoCard {
                id: drawingCard
                width: parent.width
                height: drawingColumn.height + Theme.space2

                ColumnLayout {
                    id: drawingColumn
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.space1
                    spacing: Theme.space2
                    enabled: root.editing

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space1

                        RepairCardTitle {
                            Layout.fillWidth: true
                            text: qsTranslate("DrawingPanel", "Drawing & external")
                        }
                        IconButton {
                            objectName: "drawingPenButton"
                            Layout.preferredWidth: Theme.controlHeightSm
                            Layout.preferredHeight: Theme.controlHeightSm
                            iconSource: Qt.resolvedUrl("assets/drawingtools_pen.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.drawingTool === "pen"
                            checkable: false
                            tip: qsTranslate("DrawingPanel", "Pen")
                            onClicked: MainWindow.setDrawingTool("pen")
                        }
                        IconButton {
                            objectName: "drawingShapeButton"
                            Layout.preferredWidth: Theme.controlHeightSm
                            Layout.preferredHeight: Theme.controlHeightSm
                            iconSource: Qt.resolvedUrl("assets/drawingtools_shape.svg")
                            iconSize: Theme.iconSize
                            checked: MainWindow.drawingTool === "shape"
                            checkable: false
                            tip: qsTranslate("DrawingPanel", "Shape Fill")
                            onClicked: MainWindow.setDrawingTool("shape")
                        }
                    }

                    // Pen config.
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2
                        visible: MainWindow.drawingTool === "pen"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            RepairLabel {
                                text: qsTranslate("PenConfigPanel", "Color")
                            }
                            ColorSwatch {
                                objectName: "penColorSwatch"
                                colorValue: MainWindow.penColor
                                onClicked: penColorDialog.open()
                            }
                            Text {
                                text: qsTranslate("PenConfigPanel", "Alpha")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                            }
                            PaintSlider {
                                objectName: "penAlphaSlider"
                                Layout.fillWidth: true
                                Layout.preferredHeight: 22
                                Layout.alignment: Qt.AlignVCenter
                                valueWidth: 0
                                from: 0
                                to: 255
                                stepSize: 1
                                value: MainWindow.penAlpha
                                onCommitted: MainWindow.flushPendingConfigSave()
                                onMoved: MainWindow.setPenAlpha(Math.round(value))
                            }
                        }
                        ThicknessRow {
                            sliderObjectName: "penSizeSlider"
                            fieldObjectName: "penSizeField"
                            fieldValue: MainWindow.penSize
                            onValueEdited: function(newValue) {
                                MainWindow.setPenSize(newValue)
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            RepairLabel {
                                text: qsTranslate("PenConfigPanel", "Shape")
                            }
                            Shared.AppComboBox {
                                id: penShapeCombo
                                objectName: "penShapeCombo"
                                Layout.fillWidth: true
                                Layout.preferredHeight: Theme.controlHeightSm
                                model: [
                                    qsTranslate("PenConfigPanel", "Circle"),
                                    qsTranslate("PenConfigPanel", "Rectangle")
                                ]
                                currentIndex: MainWindow.penShape === "rect" ? 1 : 0
                                onActivated: function(index) {
                                    MainWindow.setPenShape(index === 1 ? "rect" : "circle")
                                }
                            }
                        }
                    }

                    // Shape fill config.
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2
                        visible: MainWindow.drawingTool === "shape"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            RepairLabel {
                                text: qsTranslate("ShapeFillPanel", "Shape")
                            }
                            Shared.AppComboBox {
                                id: shapeFillShapeCombo
                                objectName: "shapeFillShapeCombo"
                                Layout.fillWidth: true
                                Layout.preferredHeight: Theme.controlHeightSm
                                model: [
                                    qsTranslate("ShapeFillPanel", "Rectangle"),
                                    qsTranslate("ShapeFillPanel", "Ellipse")
                                ]
                                currentIndex: MainWindow.shapeFillShape === "ellipse" ? 1 : 0
                                onActivated: function(index) {
                                    MainWindow.setShapeFillShape(
                                        index === 1 ? "ellipse" : "rectangle"
                                    )
                                }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            RepairLabel {
                                text: qsTranslate("ShapeFillPanel", "Color")
                            }
                            ColorSwatch {
                                objectName: "shapeFillColorSwatch"
                                colorValue: MainWindow.shapeFillColor
                                onClicked: shapeFillColorDialog.open()
                            }
                            Text {
                                text: qsTranslate("ShapeFillPanel", "Alpha")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                            }
                            PaintSlider {
                                objectName: "shapeFillAlphaSlider"
                                Layout.fillWidth: true
                                Layout.preferredHeight: 22
                                Layout.alignment: Qt.AlignVCenter
                                valueWidth: 0
                                from: 0
                                to: 255
                                stepSize: 1
                                value: MainWindow.shapeFillAlpha
                                onCommitted: MainWindow.flushPendingConfigSave()
                                onMoved: MainWindow.setShapeFillAlpha(Math.round(value))
                            }
                        }
                        Shared.AppCheckBox {
                            objectName: "shapeBorderCheck"
                            implicitHeight: 24
                            text: qsTranslate("ShapeFillPanel", "Border")
                            tip: qsTranslate("ShapeFillPanel", "Draw shape with border")
                            checked: MainWindow.shapeBorderEnabled
                            onToggled: {
                                if (MainWindow.shapeBorderEnabled !== checked)
                                    MainWindow.setShapeBorderEnabled(checked)
                            }
                        }
                        ThicknessRow {
                            enabled: MainWindow.shapeBorderEnabled
                            sliderObjectName: "shapeBorderWidthSlider"
                            fieldObjectName: "shapeBorderWidthField"
                            labelText: qsTranslate("ShapeFillPanel", "Border Width")
                            fieldValue: MainWindow.shapeBorderWidth
                            onValueEdited: function(newValue) {
                                MainWindow.setShapeBorderWidth(newValue)
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            RepairLabel {
                                text: qsTranslate("ShapeFillPanel", "Border Color")
                            }
                            ColorSwatch {
                                objectName: "shapeBorderColorSwatch"
                                colorValue: MainWindow.shapeBorderColor
                                enabled: MainWindow.shapeBorderEnabled
                                onClicked: shapeBorderColorDialog.open()
                            }
                            Item { Layout.fillWidth: true }
                        }
                    }

                    RepairSeparator {}

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2
                        Shared.AppButton {
                            objectName: "editInPhotoshopButton"
                            Layout.fillWidth: true
                            Layout.preferredHeight: 32
                            text: qsTranslate("DrawingPanel", "Edit in Photoshop")
                            variant: "secondary"
                            onClicked: MainWindow.triggerAction("edit_in_photoshop")
                        }
                        Shared.AppButton {
                            objectName: "refreshFromPhotoshopButton"
                            Layout.fillWidth: true
                            Layout.preferredHeight: 32
                            text: qsTranslate("DrawingPanel", "Refresh from Photoshop")
                            variant: "secondary"
                            onClicked: MainWindow.triggerAction("refresh_from_photoshop")
                        }
                    }
                }
            }
        }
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

    ColorDialog {
        id: penColorDialog
        title: qsTranslate("PenConfigPanel", "Color")
        selectedColor: MainWindow.penColor
        onAccepted: MainWindow.setPenColor(selectedColor)
    }
    ColorDialog {
        id: shapeFillColorDialog
        title: qsTranslate("ShapeFillPanel", "Fill Color")
        selectedColor: MainWindow.shapeFillColor
        onAccepted: MainWindow.setShapeFillColor(selectedColor)
    }
    ColorDialog {
        id: shapeBorderColorDialog
        title: qsTranslate("ShapeFillPanel", "Border Color")
        selectedColor: MainWindow.shapeBorderColor
        onAccepted: MainWindow.setShapeBorderColor(selectedColor)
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
