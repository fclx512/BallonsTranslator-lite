import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Effects
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import Ballons.Prototype 1.0
import "../shell/panels" as Panels
import "."

Item {
    id: root

    property alias popupOpen: fontPicker.popupOpen
    property var hostWindow: null
    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""

    implicitHeight: content.implicitHeight

    Panels.TextPanelOps { id: ops }

    function roundValue(value, digits) {
        var factor = Math.pow(10, digits)
        var rounded = Math.round(Number(value) * factor) / factor
        return isFinite(rounded) ? String(rounded) : "0"
    }

    function formatSize(value) {
        return root.roundValue(value, 1)
    }

    function formatSpacing(value) {
        return root.roundValue(value, 2)
    }

    function numberOptions(base, value) {
        var out = base.slice()
        for (var i = 0; i < out.length; ++i) {
            if (Math.abs(parseFloat(out[i]) - Number(value)) < 0.005)
                return out
        }
        out.push(root.roundValue(value, 2))
        out.sort(function(a, b) { return parseFloat(a) - parseFloat(b) })
        return out
    }

    function incrementSize(ratio) {
        var size = Number(MainWindow.selectedFontSize)
        var next = Math.round(size * ratio)
        if (next === size)
            next += ratio > 1 ? 1 : -1
        next = Math.max(1, Math.min(1000, next))
        MainWindow.setSelectedFontSize(next)
    }

    function commitSize(text) {
        var parsed = parseFloat(text)
        if (!isNaN(parsed))
            MainWindow.setSelectedFontSize(Math.max(1, Math.min(1000, parsed)))
    }

    function commitLetterSpacing(text) {
        var parsed = parseFloat(text)
        if (!isNaN(parsed))
            MainWindow.setSelectedLetterSpacing(Math.max(0.1, parsed))
    }

    function commitLineSpacing(text) {
        var parsed = parseFloat(text)
        if (!isNaN(parsed))
            MainWindow.setSelectedLineSpacing(Math.max(0.1, parsed))
    }

    function dragStarted(kind) {
        Prototype.beginEffectAdjust()
        if (kind === "fontSize")
            dragStartValue = Number(MainWindow.selectedFontSize)
        else if (kind === "letterSpacing")
            dragStartValue = Number(MainWindow.selectedLetterSpacing)
        else
            dragStartValue = Number(MainWindow.selectedLineSpacing)
    }

    property real dragStartValue: 0

    function dragMoved(kind, delta) {
        if (!Prototype.isAdjusting)
            return
        if (kind === "fontSize") {
            var exponent = Math.max(-20, Math.min(20, delta / 100))
            Prototype.previewEffect("fontSize", dragStartValue * Math.pow(2, exponent))
        } else if (kind === "letterSpacing") {
            Prototype.previewEffect(
                "letterSpacing",
                Math.max(0.1, dragStartValue + delta * 0.01)
            )
        } else {
            var step = MainWindow.selectedLineSpacingType === 1 ? 0.1 : 0.01
            Prototype.previewEffect(
                "lineSpacing",
                Math.max(0.1, dragStartValue + delta * step)
            )
        }
    }

    function dragFinished(kind) {
        if (!Prototype.isAdjusting)
            return
        if (kind === "fontSize")
            Prototype.previewEffect(
                "fontSize",
                Math.round(Number(MainWindow.selectedFontSize) * 10) / 10
            )
        else if (kind === "letterSpacing")
            Prototype.previewEffect(
                "letterSpacing",
                Math.round(Number(MainWindow.selectedLetterSpacing) * 100) / 100
            )
        else
            Prototype.previewEffect(
                "lineSpacing",
                Math.round(Number(MainWindow.selectedLineSpacing) * 100) / 100
            )
        Prototype.commitEffectAdjust()
    }

    function dragCancelled() {
        if (Prototype.isAdjusting)
            Prototype.cancelEffectAdjust()
    }

    function toggleTcy() {
        if (MainWindow.selectedBlockCount <= 0)
            return
        var enable = !MainWindow.selectedTcyEnabled
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var whole = true
            var start = 0
            var end = 0
            if (block.primary && root.selectedText.length > 0) {
                start = root.selectionStart
                end = root.selectionEnd
                if (end > start && end <= String(block.translation).length)
                    whole = false
            }
            var result = ops.applyTcy(
                block.richText,
                block.translation,
                start,
                end,
                whole,
                enable
            )
            out.push(result.ok ? result.html : block.richText)
        }
        MainWindow.setSelectedRichTextList(out)
    }

    function canonicalWeightLabel(weight) {
        if (weight === 100) return qsTranslate("FontWeightComboBox", "Thin")
        if (weight === 200) return qsTranslate("FontWeightComboBox", "Extra Light")
        if (weight === 300) return qsTranslate("FontWeightComboBox", "Light")
        if (weight === 400) return qsTranslate("FontWeightComboBox", "Normal")
        if (weight === 500) return qsTranslate("FontWeightComboBox", "Medium")
        if (weight === 600) return qsTranslate("FontWeightComboBox", "Demi Bold")
        if (weight === 700) return qsTranslate("FontWeightComboBox", "Bold")
        if (weight === 800) return qsTranslate("FontWeightComboBox", "Extra Bold")
        if (weight === 900) return qsTranslate("FontWeightComboBox", "Black")
        return ""
    }

    function weightOptionLabel(option) {
        if (!option)
            return ""
        var canonical = root.canonicalWeightLabel(Number(option.weight))
        if (canonical.length > 0)
            return canonical
        return String(option.style || option.weight)
    }

    readonly property var weightOptions: {
        var family = MainWindow.selectedFontFamily
        var weight = MainWindow.selectedFontWeight
        var revision = MainWindow.fontFamilyOptionsRevision
        return Prototype.fontWeightOptions()
    }

    readonly property var weightLabels: {
        var options = root.weightOptions
        var labels = []
        for (var i = 0; i < options.length; ++i)
            labels.push(root.weightOptionLabel(options[i]))
        return labels
    }

    readonly property int currentWeightIndex: {
        var options = root.weightOptions
        var current = Number(MainWindow.selectedFontWeight)
        for (var i = 0; i < options.length; ++i) {
            if (Number(options[i].weight) === current)
                return i
        }
        return 0
    }

    readonly property var sizeOptions: root.numberOptions(
        ["5", "5.5", "6.5", "7.5", "8", "9", "10", "10.5", "11", "12", "14",
         "16", "18", "20", "22", "26", "28", "36", "48", "56", "72", "93",
         "123", "163"],
        MainWindow.selectedFontSize
    )
    readonly property var letterOptions: root.numberOptions(
        ["0.0", "0.5", "1.0", "1.5", "2.0"],
        MainWindow.selectedLetterSpacing
    )
    readonly property var lineOptions: root.numberOptions(
        ["1.0", "1.1", "1.2", "1.5", "2.0"],
        MainWindow.selectedLineSpacing
    )

    component FormatIconButton: Item {
        id: button
        property string iconSource: ""
        property string tip: ""
        property bool selected: false
        signal clicked()

        implicitWidth: Theme.space6
        implicitHeight: Theme.space6
        opacity: enabled ? 1 : 0.35

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            color: button.selected ? Theme.accent
                 : buttonMouse.containsMouse ? Theme.bgHover : "transparent"
        }

        Image {
            id: formatIcon
            anchors.centerIn: parent
            width: Theme.iconSize
            height: Theme.iconSize
            source: button.iconSource
            sourceSize.width: Theme.iconSize
            sourceSize.height: Theme.iconSize
            visible: false
        }
        MultiEffect {
            anchors.fill: formatIcon
            source: formatIcon
            colorization: 1.0
            colorizationColor: button.selected ? Theme.inverseText : Theme.iconActive
        }

        MouseArea {
            id: buttonMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: button.clicked()
        }

        ToolTip.visible: button.tip.length > 0 && buttonMouse.containsMouse && !buttonMouse.pressed
        ToolTip.text: button.tip
        ToolTip.delay: 450
    }

    component IncrementButton: Item {
        id: incButton
        property bool up: false
        property string tip: ""
        signal clicked()

        implicitWidth: Theme.space4
        implicitHeight: Theme.space3

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            color: incMouse.containsMouse ? Theme.bgHover : "transparent"
        }
        Image {
            id: incIcon
            anchors.centerIn: parent
            width: Theme.iconSizeSm
            height: Theme.iconSizeSm
            source: "../assets/icons/chevron-down.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            rotation: incButton.up ? 180 : 0
            visible: false
        }
        MultiEffect {
            anchors.fill: incIcon
            source: incIcon
            colorization: 1.0
            colorizationColor: Theme.iconActive
        }
        MouseArea {
            id: incMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: incButton.clicked()
        }
        ToolTip.visible: incButton.tip.length > 0 && incMouse.containsMouse
        ToolTip.text: incButton.tip
        ToolTip.delay: 450
    }

    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            spacing: Theme.space2

            Rectangle {
                id: textColorSwatch
                objectName: "textColorSwatch"
                Layout.preferredWidth: Theme.controlHeightSm
                Layout.preferredHeight: Theme.controlHeightSm
                radius: Theme.radiusMd
                color: MainWindow.selectedTextColor
                border.width: 1
                border.color: Theme.border

                MouseArea {
                    id: colorSwatchMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: colorDialog.open()
                }
                ToolTip.visible: colorSwatchMouse.containsMouse
                ToolTip.text: qsTranslate("FontFormatPanel", "Change font color")
                ToolTip.delay: 450
            }

            Item {
                id: paletteButton
                objectName: "paletteButton"
                Layout.preferredWidth: Theme.space6
                Layout.preferredHeight: Theme.controlHeightSm

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radiusSm
                    color: paletteMouse.containsMouse ? Theme.bgHover : Theme.bgInput
                }
                Text {
                    anchors.centerIn: parent
                    text: "…"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textPrimary
                }
                MouseArea {
                    id: paletteMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: MainWindow.triggerAction("workbench_fg_palette")
                }
                ToolTip.visible: paletteMouse.containsMouse
                ToolTip.text: qsTranslate("FontFormatPanel", "Colors and speakers…")
                ToolTip.delay: 450
            }

            FontFamilyPicker {
                id: fontPicker
                objectName: "fontFamilyPicker"
                hostWindow: root.hostWindow
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                onPicked: function(family) {
                    MainWindow.setSelectedFontFamily(family)
                }
            }

            ProtoCombo {
                id: weightCombo
                objectName: "fontWeightCombo"
                Layout.preferredWidth: Theme.space10 * 2 + Theme.space5
                Layout.preferredHeight: Theme.controlHeightSm
                editable: false
                tip: qsTranslate("StyleFormatEditor", "Font Weight")
                options: root.weightLabels
                selectedIndex: root.currentWeightIndex
                displayText: {
                    var labels = root.weightLabels
                    var index = Math.max(0, root.currentWeightIndex)
                    return index >= 0 && index < labels.length
                        ? String(labels[index]) : ""
                }
                onActivated: function(index) {
                    var option = root.weightOptions[index]
                    if (option !== undefined)
                        MainWindow.setSelectedFontWeight(Number(option.weight))
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            spacing: Theme.space2

            RowLayout {
                spacing: Theme.space1

                DragHandle {
                    objectName: "fontSizeDragLabel"
                    iconSource: "fontsize_drag.svg"
                    tip: qsTranslate("FontSizeDragLabel", "Drag to resize text")
                    dragAxis: 0
                    onDragStarted: root.dragStarted("fontSize")
                    onDragMoved: function(delta) { root.dragMoved("fontSize", delta) }
                    onDragFinished: root.dragFinished("fontSize")
                    onDragCancelled: root.dragCancelled()
                }
                ProtoCombo {
                    id: sizeCombo
                    objectName: "fontSizeCombo"
                    Layout.preferredWidth: Theme.space10 + Theme.space4 + Theme.spaceHalf
                    Layout.preferredHeight: Theme.controlHeightSm
                    tip: qsTranslate("FontFormatPanel", "Change font size")
                    options: root.sizeOptions
                    displayText: root.formatSize(MainWindow.selectedFontSize)
                    selectedIndex: {
                        var current = Number(MainWindow.selectedFontSize)
                        for (var i = 0; i < root.sizeOptions.length; ++i) {
                            if (Math.abs(parseFloat(root.sizeOptions[i]) - current) < 0.005)
                                return i
                        }
                        return -1
                    }
                    onSubmitted: function(text) { root.commitSize(text) }
                    onActivated: function(index) {
                        root.commitSize(root.sizeOptions[index])
                    }
                }
                Column {
                    spacing: Theme.space1

                    IncrementButton {
                        objectName: "fontSizeIncrementUp"
                        up: true
                        tip: qsTranslate("FontFormatPanel", "Increase font size")
                        onClicked: root.incrementSize(1.25)
                    }
                    IncrementButton {
                        objectName: "fontSizeIncrementDown"
                        up: false
                        tip: qsTranslate("FontFormatPanel", "Decrease font size")
                        onClicked: root.incrementSize(0.75)
                    }
                }
            }

            RowLayout {
                spacing: Theme.space1

                DragHandle {
                    objectName: "letterSpacingDragLabel"
                    iconSource: "../shell/assets/fontfmt_letterspacing.svg"
                    tip: qsTranslate("FontFormatPanel", "Change letter spacing")
                    dragAxis: 0
                    onDragStarted: root.dragStarted("letterSpacing")
                    onDragMoved: function(delta) { root.dragMoved("letterSpacing", delta) }
                    onDragFinished: root.dragFinished("letterSpacing")
                    onDragCancelled: root.dragCancelled()
                }
                ProtoCombo {
                    id: letterCombo
                    objectName: "letterSpacingCombo"
                    Layout.preferredWidth: Theme.space10 + Theme.space3 + Theme.spaceHalf
                    Layout.preferredHeight: Theme.controlHeightSm
                    tip: qsTranslate("FontFormatPanel", "Change letter spacing")
                    options: root.letterOptions
                    displayText: root.formatSpacing(MainWindow.selectedLetterSpacing)
                    selectedIndex: {
                        var current = Number(MainWindow.selectedLetterSpacing)
                        for (var i = 0; i < root.letterOptions.length; ++i) {
                            if (Math.abs(parseFloat(root.letterOptions[i]) - current) < 0.005)
                                return i
                        }
                        return -1
                    }
                    onSubmitted: function(text) { root.commitLetterSpacing(text) }
                    onActivated: function(index) {
                        root.commitLetterSpacing(root.letterOptions[index])
                    }
                }
            }

            RowLayout {
                spacing: Theme.space1

                DragHandle {
                    objectName: "lineSpacingDragLabel"
                    iconSource: "../shell/assets/fontfmt_linespacing.svg"
                    tip: qsTranslate("FontFormatPanel", "Change line spacing")
                    dragAxis: 1
                    onDragStarted: root.dragStarted("lineSpacing")
                    onDragMoved: function(delta) { root.dragMoved("lineSpacing", delta) }
                    onDragFinished: root.dragFinished("lineSpacing")
                    onDragCancelled: root.dragCancelled()
                }
                ProtoCombo {
                    id: lineCombo
                    objectName: "lineSpacingCombo"
                    Layout.preferredWidth: Theme.space10 + Theme.space3 + Theme.spaceHalf
                    Layout.preferredHeight: Theme.controlHeightSm
                    tip: qsTranslate("FontFormatPanel", "Change line spacing")
                    options: root.lineOptions
                    displayText: root.formatSpacing(MainWindow.selectedLineSpacing)
                    selectedIndex: {
                        var current = Number(MainWindow.selectedLineSpacing)
                        for (var i = 0; i < root.lineOptions.length; ++i) {
                            if (Math.abs(parseFloat(root.lineOptions[i]) - current) < 0.005)
                                return i
                        }
                        return -1
                    }
                    onSubmitted: function(text) { root.commitLineSpacing(text) }
                    onActivated: function(index) {
                        root.commitLineSpacing(root.lineOptions[index])
                    }
                }
            }

            Item { Layout.fillWidth: true }

            FormatIconButton {
                objectName: "bubbleShapeButton"
                iconSource: "../shell/assets/fontfmt_bubble_shape.svg"
                tip: qsTranslate("FontFormatPanel", "Wrap text along the bubble outline when on; turn off for rectangular wrapping")
                selected: MainWindow.selectedBubbleLayout
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: MainWindow.setSelectedBubbleConstraint(!MainWindow.selectedBubbleLayout)
            }
        }

        Item {
            objectName: "formatRow"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm

            RowLayout {
                anchors.centerIn: parent
                spacing: Theme.space5

                RowLayout {
                    objectName: "alignGroup"
                    spacing: Theme.space1

                    FormatIconButton {
                        objectName: "alignLeftButton"
                        visible: !MainWindow.selectedVertical
                        iconSource: "../shell/assets/fontfmt_alignl.svg"
                        tip: qsTranslate("FontFormatPanel", "Left")
                        selected: MainWindow.selectedAlignment === 0
                        onClicked: MainWindow.setSelectedAlignment(0)
                    }
                    FormatIconButton {
                        objectName: "alignCenterButton"
                        visible: !MainWindow.selectedVertical
                        iconSource: "../shell/assets/fontfmt_alignc.svg"
                        tip: qsTranslate("FontFormatPanel", "Center")
                        selected: MainWindow.selectedAlignment === 1
                        onClicked: MainWindow.setSelectedAlignment(1)
                    }
                    FormatIconButton {
                        objectName: "alignRightButton"
                        visible: !MainWindow.selectedVertical
                        iconSource: "../shell/assets/fontfmt_alignr.svg"
                        tip: qsTranslate("FontFormatPanel", "Right")
                        selected: MainWindow.selectedAlignment === 2
                        onClicked: MainWindow.setSelectedAlignment(2)
                    }
                    FormatIconButton {
                        objectName: "alignTopButton"
                        visible: MainWindow.selectedVertical
                        iconSource: "align_top.svg"
                        tip: qsTranslate("FontFormatPanel", "Top")
                        selected: MainWindow.selectedVerticalAlignment === 0
                        onClicked: MainWindow.setSelectedVerticalAlignment(0)
                    }
                    FormatIconButton {
                        objectName: "alignMiddleButton"
                        visible: MainWindow.selectedVertical
                        iconSource: "align_middle.svg"
                        tip: qsTranslate("FontFormatPanel", "Middle")
                        selected: MainWindow.selectedVerticalAlignment === 1
                        onClicked: MainWindow.setSelectedVerticalAlignment(1)
                    }
                    FormatIconButton {
                        objectName: "alignBottomButton"
                        visible: MainWindow.selectedVertical
                        iconSource: "align_bottom.svg"
                        tip: qsTranslate("FontFormatPanel", "Bottom")
                        selected: MainWindow.selectedVerticalAlignment === 2
                        onClicked: MainWindow.setSelectedVerticalAlignment(2)
                    }
                }

                RowLayout {
                    objectName: "styleGroup"
                    spacing: Theme.space1

                    FormatIconButton {
                        objectName: "boldButton"
                        iconSource: "../shell/assets/fontfmt_bold.svg"
                        tip: qsTranslate("TypingWorkspace", "Bold")
                        selected: MainWindow.selectedBold
                        onClicked: MainWindow.setSelectedBold(!MainWindow.selectedBold)
                    }
                    FormatIconButton {
                        objectName: "italicButton"
                        iconSource: "../shell/assets/fontfmt_italic.svg"
                        tip: qsTranslate("StyleFormatEditor", "Italic")
                        selected: MainWindow.selectedItalic
                        onClicked: MainWindow.setSelectedItalic(!MainWindow.selectedItalic)
                    }
                    FormatIconButton {
                        objectName: "underlineButton"
                        iconSource: "../shell/assets/fontfmt_underline.svg"
                        tip: qsTranslate("StyleFormatEditor", "Underline")
                        selected: MainWindow.selectedUnderline
                        onClicked: MainWindow.setSelectedUnderline(!MainWindow.selectedUnderline)
                    }
                    FormatIconButton {
                        objectName: "strikeoutButton"
                        iconSource: "../shell/assets/fontfmt_strikeout.svg"
                        tip: qsTranslate("FormatGroupBtn", "Strike-through")
                        selected: MainWindow.selectedStrikeout
                        onClicked: MainWindow.setSelectedStrikeout(!MainWindow.selectedStrikeout)
                    }
                    FormatIconButton {
                        objectName: "emphasisButton"
                        iconSource: "../shell/assets/rail_emphasis.svg"
                        tip: qsTranslate("FontFormatPanel", "Emphasis Marks")
                        selected: root.hostWindow && root.hostWindow.isSectionOpen("emphasis")
                        onClicked: {
                            if (root.hostWindow)
                                root.hostWindow.toggleSection("emphasis")
                        }
                    }
                }

                RowLayout {
                    objectName: "verticalGroup"
                    spacing: Theme.space1

                    FormatIconButton {
                        objectName: "verticalButton"
                        iconSource: "../shell/assets/fontfmt_vertical.svg"
                        tip: qsTranslate("StyleFormatEditor", "Vertical")
                        selected: MainWindow.selectedVertical
                        onClicked: MainWindow.setSelectedVertical(!MainWindow.selectedVertical)
                    }
                    FormatIconButton {
                        objectName: "tcyButton"
                        iconSource: "../shell/assets/fontfmt_tate_chu_yoko.svg"
                        tip: qsTranslate("FontFormatPanel", "Combine the selected text into one upright vertical cell")
                        selected: MainWindow.selectedTcyEnabled
                        onClicked: root.toggleTcy()
                    }
                    FormatIconButton {
                        objectName: "romanAlignmentButton"
                        iconSource: "../shell/assets/fontfmt_roman_alignment.svg"
                        tip: qsTranslate("FontFormatPanel", "Standard Vertical Roman Alignment")
                        selected: MainWindow.selectedRomanAlignment
                        onClicked: MainWindow.setSelectedRomanAlignment(!MainWindow.selectedRomanAlignment)
                    }
                }
            }
        }
    }

    ColorDialog {
        id: colorDialog
        objectName: "textColorDialog"
        title: qsTranslate("FontFormatPanel", "Text Color")
        selectedColor: MainWindow.selectedTextColor
        onAccepted: MainWindow.setSelectedTextColor(colorDialog.selectedColor)
    }

    Component.onCompleted: {
        fontPicker.refreshModel()
    }
}
