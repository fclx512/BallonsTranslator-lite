pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Effects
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
    readonly property int labelWidth: 110 // ui/drawingpanel.py::TOOL_LABEL_WIDTH

    // Fixed-width field label column (ui/drawingpanel.py::ToolNameLabel):
    // 13pt label on the QWidget background, shared 110px column.
    component DrawingLabel: Rectangle {
        id: labelRoot
        property alias text: labelText.text
        implicitWidth: root.labelWidth
        implicitHeight: 28
        color: Theme.bgWindow
        Text {
            id: labelText
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            font.family: Theme.fontFamily
            font.pixelSize: 17
            color: Theme.textPrimary
            elide: Text.ElideRight
            wrapMode: Text.NoWrap
        }
    }

    // Legacy SeparatorWidget (sunken 3px frame, 1px line).
    component DrawingSeparator: Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 3
        color: "transparent"
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            height: 1
            color: Theme.border
        }
    }

    // Toolbox checkbox (DrawToolCheckBox): 46px indicator + hit padding.
    component DrawingToolButton: Item {
        id: toolButton
        property string iconSource: ""
        property bool toolChecked: false
        property string tip: ""
        signal clicked()

        implicitWidth: 46
        implicitHeight: 46

        Rectangle {
            id: toolBox
            anchors.left: parent.left
            anchors.top: parent.top
            width: 46
            height: 46
            radius: Theme.radiusMd
            color: toolButton.toolChecked
                   ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.8)
                   : "transparent"
        }
        Image {
            id: toolIcon
            anchors.centerIn: toolBox
            width: 34
            height: 34
            source: toolButton.iconSource
            sourceSize.width: 34
            sourceSize.height: 34
            fillMode: Image.PreserveAspectFit
            visible: false
        }
        MultiEffect {
            anchors.fill: toolIcon
            source: toolIcon
            colorization: 1.0
            colorizationColor: {
                if (toolButton.toolChecked || !toolHover.containsMouse)
                    return Theme.iconActive
                return Theme.iconNormal
            }
        }
        MouseArea {
            id: toolHover
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: toolButton.clicked()
        }
        ToolTip.visible: toolButton.tip.length > 0 && toolHover.containsMouse
        ToolTip.text: toolButton.tip
        ToolTip.delay: 500
    }

    // Thickness row (ui/drawingpanel.py::_create_thickness_control): label +
    // exact 56x22 spinbox share the 110px label cell, slider fills the rest.
    component ThicknessRow: RowLayout {
        id: thicknessRow
        property string sliderObjectName: ""
        property string fieldObjectName: ""
        property string labelText: qsTranslate("InpaintPanel", "Thickness")
        property real fieldValue: Math.round(MainWindow.brushSize)
        property real minimum: 1
        property real maximum: 1000
        signal valueEdited(real newValue)

        Layout.fillWidth: true
        spacing: Theme.space3

        Item {
            Layout.preferredWidth: root.labelWidth
            Layout.preferredHeight: 25

            Rectangle {
                anchors.fill: parent
                color: Theme.bgWindow
            }
            Text {
                anchors.left: parent.left
                anchors.right: spinBox.left
                anchors.rightMargin: Theme.space1
                anchors.verticalCenter: parent.verticalCenter
                text: thicknessRow.labelText
                font.family: Theme.fontFamily
                font.pixelSize: 17
                color: Theme.textPrimary
                elide: Text.ElideRight
            }
            Shared.AppNumberField {
                id: spinBox
                objectName: thicknessRow.fieldObjectName
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                width: 56
                height: 22
                leftPadding: 0
                rightPadding: 0
                horizontalAlignment: TextInput.AlignHCenter
                minimum: thicknessRow.minimum
                maximum: thicknessRow.maximum
                fieldValue: thicknessRow.fieldValue
                onValueEdited: function(newValue) {
                    thicknessRow.valueEdited(newValue)
                }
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
            // Legacy _BrushThicknessSlider: pixel value kept exact, track
            // position spaced logarithmically so small brushes do not crowd.
            value: Math.log(thicknessSlider.pixelValue) / Math.log(1000)
            displayValue: thicknessSlider.pixelValue
            showPercent: false
            onCommitted: MainWindow.flushPendingConfigSave()
            onMoved: thicknessRow.valueEdited(
                Math.round(Math.pow(1000, value))
            )
        }
    }

    // Editable model combobox (legacy ConfigComboBox editable): one field with
    // an integrated dropdown arrow on the right edge.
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
                anchors.topMargin: Theme.space1 + Theme.spaceHalf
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
                    outlineOnHover: true
                    normalIconColor: Theme.textPrimary
                    hoverIconColor: Theme.textPrimary
                    checkedBackground: Theme.accent
                    checkedBorderColor: Theme.accent
                    checkedIconColor: Theme.inverseText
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
                Layout.preferredHeight: 46
                spacing: Theme.space1

                DrawingToolButton {
                    objectName: "drawingHandButton"
                    iconSource: Qt.resolvedUrl("assets/drawingtools_hand.svg")
                    toolChecked: MainWindow.drawingTool === "hand"
                    tip: "H"
                    onClicked: MainWindow.setDrawingTool("hand")
                }
                DrawingToolButton {
                    objectName: "drawingInpaintButton"
                    iconSource: Qt.resolvedUrl("assets/drawingtools_inpaint.svg")
                    toolChecked: MainWindow.drawingTool === "inpaint"
                    tip: "J"
                    onClicked: MainWindow.setDrawingTool("inpaint")
                }
                DrawingToolButton {
                    objectName: "drawingPenButton"
                    iconSource: Qt.resolvedUrl("assets/drawingtools_pen.svg")
                    toolChecked: MainWindow.drawingTool === "pen"
                    tip: "B"
                    onClicked: MainWindow.setDrawingTool("pen")
                }
                DrawingToolButton {
                    objectName: "drawingRectButton"
                    iconSource: Qt.resolvedUrl("assets/drawingtools_rect.svg")
                    toolChecked: MainWindow.drawingTool === "rect"
                    tip: "R"
                    onClicked: MainWindow.setDrawingTool("rect")
                }
                DrawingToolButton {
                    objectName: "drawingShapeButton"
                    iconSource: Qt.resolvedUrl("assets/drawingtools_shape.svg")
                    toolChecked: MainWindow.drawingTool === "shape"
                    tip: qsTranslate("DrawingPanel", "Shape Fill")
                    onClicked: MainWindow.setDrawingTool("shape")
                }
                DrawingToolButton {
                    objectName: "drawingAiButton"
                    iconSource: Qt.resolvedUrl("assets/drawingtools_ai.svg")
                    toolChecked: MainWindow.drawingTool === "ai"
                    onClicked: MainWindow.setDrawingTool("ai")
                }
                Item { Layout.fillWidth: true }
            }

            DrawingSeparator {}

            // ── InpaintPanel ────────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                Layout.topMargin: 9
                Layout.leftMargin: 9
                Layout.rightMargin: 13
                spacing: Theme.space3
                visible: MainWindow.drawingTool === "inpaint"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("InpaintPanel", "Inpainter")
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

                DrawingSeparator {}

                ThicknessRow {
                    visible: MainWindow.brushShape !== "magicwand"
                    sliderObjectName: "brushSizeSlider"
                    fieldObjectName: "brushSizeField"
                    onValueEdited: function(newValue) {
                        MainWindow.setBrushSize(newValue)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("InpaintPanel", "Tool Type")
                    }
                    Shared.AppComboBox {
                        id: brushShapeCombo
                        objectName: "brushShapeCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        model: [
                            qsTranslate("InpaintPanel", "Circle Brush"),
                            qsTranslate("InpaintPanel", "Rectangle Brush"),
                            qsTranslate("InpaintPanel", "Magic Wand")
                        ]
                        currentIndex: MainWindow.brushShape === "magicwand"
                                      ? 2
                                      : (MainWindow.brushShape === "rect" ? 1 : 0)
                        onActivated: function(index) {
                            MainWindow.setBrushShape(
                                index === 2 ? "magicwand"
                                           : (index === 1 ? "rect" : "circle")
                            )
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3
                    visible: MainWindow.brushShape === "magicwand"

                    DrawingLabel {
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
                    spacing: Theme.space3
                    visible: MainWindow.brushShape === "magicwand"

                    DrawingLabel {
                        Layout.preferredHeight: 25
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
                    spacing: Theme.space3
                    visible: MainWindow.brushShape === "magicwand"

                    DrawingLabel {
                        Layout.preferredHeight: 25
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

            // ── PenConfigPanel ──────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                Layout.topMargin: 9
                Layout.leftMargin: 9
                Layout.rightMargin: 13
                spacing: Theme.space3
                visible: MainWindow.drawingTool === "pen"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    DrawingLabel {
                        text: qsTranslate("PenConfigPanel", "Color")
                    }
                    Rectangle {
                        objectName: "penColorSwatch"
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        Layout.alignment: Qt.AlignVCenter
                        radius: Theme.radiusMd
                        color: MainWindow.penColor
                        border.width: 1
                        border.color: Theme.border

                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: penColorDialog.open()
                        }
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
                    fieldValue: Math.round(MainWindow.penSize)
                    onValueEdited: function(newValue) {
                        MainWindow.setPenSize(newValue)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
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

            // ── ShapeFillPanel ──────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                Layout.topMargin: 9
                Layout.leftMargin: 9
                Layout.rightMargin: 13
                spacing: Theme.space3
                visible: MainWindow.drawingTool === "shape"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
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

                    DrawingLabel {
                        text: qsTranslate("ShapeFillPanel", "Color")
                    }
                    Rectangle {
                        objectName: "shapeFillColorSwatch"
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        Layout.alignment: Qt.AlignVCenter
                        radius: Theme.radiusMd
                        color: MainWindow.shapeFillColor
                        border.width: 1
                        border.color: Theme.border

                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: shapeFillColorDialog.open()
                        }
                    }
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    DrawingLabel {
                        text: qsTranslate("ShapeFillPanel", "Alpha")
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

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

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
                    Item { Layout.fillWidth: true }
                }

                ThicknessRow {
                    enabled: MainWindow.shapeBorderEnabled
                    sliderObjectName: "shapeBorderWidthSlider"
                    fieldObjectName: "shapeBorderWidthField"
                    labelText: qsTranslate("ShapeFillPanel", "Border Width")
                    fieldValue: Math.round(MainWindow.shapeBorderWidth)
                    onValueEdited: function(newValue) {
                        MainWindow.setShapeBorderWidth(newValue)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    DrawingLabel {
                        text: qsTranslate("ShapeFillPanel", "Border Color")
                    }
                    Rectangle {
                        objectName: "shapeBorderColorSwatch"
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        Layout.alignment: Qt.AlignVCenter
                        radius: Theme.radiusMd
                        color: MainWindow.shapeBorderColor
                        border.width: 1
                        border.color: Theme.border
                        opacity: MainWindow.shapeBorderEnabled ? 1.0 : 0.45

                        MouseArea {
                            anchors.fill: parent
                            enabled: MainWindow.shapeBorderEnabled
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: shapeBorderColorDialog.open()
                        }
                    }
                    Item { Layout.fillWidth: true }
                }
            }

            // ── RectPanel ───────────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                Layout.topMargin: 9
                Layout.leftMargin: 9
                Layout.rightMargin: 13
                spacing: Theme.space3
                visible: MainWindow.drawingTool === "rect"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("RectPanel", "Inpainter")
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

                DrawingSeparator {}

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        Layout.preferredHeight: 25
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
                    spacing: Theme.space3

                    Item {
                        Layout.preferredWidth: root.labelWidth
                        Layout.preferredHeight: Theme.controlHeightSm

                        Shared.AppCheckBox {
                            objectName: "rectAutoCheck"
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            implicitHeight: 24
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
                    spacing: Theme.space3
                    visible: !MainWindow.rectAutoInpaint

                    Shared.AppButton {
                        objectName: "inpaintMaskButton"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 34
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("RectPanel", "Inpaint")
                        tip: qsTranslate("RectPanel", "Space")
                        variant: "secondary"
                        onClicked: MainWindow.inpaintCurrentMask()
                    }
                    Shared.AppButton {
                        objectName: "deleteMaskButton"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 34
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("RectPanel", "Delete")
                        tip: qsTranslate("RectPanel", "Ctrl+D")
                        variant: "secondary"
                        onClicked: MainWindow.cancelStagedRect()
                    }
                }
            }

            // ── AIConfigPanel ───────────────────────────────
            ColumnLayout {
                Layout.fillWidth: true
                Layout.topMargin: 9
                Layout.leftMargin: 9
                Layout.rightMargin: 13
                spacing: Theme.space3
                visible: MainWindow.drawingTool === "ai"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("AIConfigPanel", "Profile")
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
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("AIConfigPanel", "Image Model")
                    }
                    EditableModelCombo {
                        objectName: "aiImageModelCombo"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.controlHeightSm
                        value: MainWindow.aiImageModel
                        options: {
                            MainWindow.aiProfile
                            MainWindow.drawingTool
                            return MainWindow.aiImageModelOptions()
                        }
                        onCommitted: function(text) {
                            MainWindow.setAiImageModel(text)
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("AIConfigPanel", "Mask")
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
                    spacing: Theme.space3
                    visible: MainWindow.aiMaskMode === 0

                    ThicknessRow {
                        sliderObjectName: "aiBrushSizeSlider"
                        fieldObjectName: "aiBrushSizeField"
                        onValueEdited: function(newValue) {
                            MainWindow.setBrushSize(newValue)
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space3

                        DrawingLabel {
                            text: qsTranslate("AIConfigPanel", "Shape")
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
                    spacing: Theme.space3
                    visible: MainWindow.aiMaskMode === 1

                    DrawingLabel {
                        text: qsTranslate("AIConfigPanel", "Dilate")
                    }
                    PaintSlider {
                        objectName: "aiDilateSlider"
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

                DrawingSeparator {}

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("CropControls", "Crop Ratio")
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
                    spacing: Theme.space3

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
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    Shared.AppButton {
                        objectName: "aiInpaintButton"
                        Layout.preferredHeight: 34
                        leftPadding: 14
                        rightPadding: 14
                        enabled: !MainWindow.inpaintBusy
                        text: qsTranslate("CropControls", "Inpaint")
                        variant: "secondary"
                        onClicked: MainWindow.inpaintCurrentMask()
                    }
                    Shared.AppButton {
                        objectName: "aiClearMaskButton"
                        Layout.preferredHeight: 34
                        leftPadding: 14
                        rightPadding: 14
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
                    Layout.preferredHeight: aspectColumn.implicitHeight + Theme.space4 + Theme.spaceHalf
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
                                Layout.preferredWidth: 70
                                text: qsTranslate("CropControls", "Model")
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                color: Theme.textMuted
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("CropControls", "Ratios")
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                font.weight: Font.Bold
                                color: Theme.textMuted
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                Layout.preferredWidth: 70
                                text: "gpt-image-2"
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "1:1 · 3:2 · 2:3"
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textPrimary
                                wrapMode: Text.Wrap
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                Layout.preferredWidth: 70
                                text: "Nano Banana"
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textPrimary
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "1:1 · 16:9 · 9:16 · 4:3 · 3:4"
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                color: Theme.textPrimary
                                wrapMode: Text.Wrap
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            text: qsTranslate("CropControls", "Other models follow the Nano Banana set.")
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            color: Theme.textMuted
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }

            Item { Layout.fillHeight: true }

            // ── QwenPaddingPanel (shown for qwen inpainter on brush/rect) ──
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme.space3
                visible: MainWindow.qwenPaddingVisible

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 3
                    color: "transparent"
                    Rectangle {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        height: 1
                        color: Theme.border
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    DrawingLabel {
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
                        Layout.preferredWidth: 72
                        Layout.preferredHeight: 22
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
                    spacing: Theme.space3

                    DrawingLabel {
                        text: qsTranslate("QwenPaddingPanel", "Padding")
                    }
                    Shared.AppNumberField {
                        objectName: "qwenPaddingMinField"
                        Layout.preferredWidth: 72
                        Layout.preferredHeight: 22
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
                        Layout.preferredWidth: 72
                        Layout.preferredHeight: 22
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

            DrawingSeparator {}

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                DrawingLabel {
                    Layout.preferredHeight: 25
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

            DrawingSeparator {}

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppButton {
                    objectName: "editInPhotoshopButton"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 34
                    enabled: !MainWindow.inpaintBusy
                    text: qsTranslate("DrawingPanel", "Edit in Photoshop")
                    variant: "secondary"
                    onClicked: MainWindow.triggerAction("edit_in_photoshop")
                }
                Shared.AppButton {
                    objectName: "refreshFromPhotoshopButton"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 34
                    enabled: !MainWindow.inpaintBusy
                    text: qsTranslate("DrawingPanel", "Refresh from Photoshop")
                    variant: "secondary"
                    onClicked: MainWindow.triggerAction("refresh_from_photoshop")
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
