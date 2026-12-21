pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Block bubble popup.  Edits TextBlock.bubble (BubbleStyle + optional region)
// and the optional upstream bubble_shape constraint payload; the canvas
// renderer paints the bubble behind the text image.
Item {
    id: root

    objectName: "bubblePanel"
    property bool loading: false
    property bool bubbleEnabled: false
    property string shape: "rect"
    property real corner: 0
    property string fill: "#ffffff"
    property real alphaPercent: 100
    property bool border: false
    property real borderWidth: 4
    property string borderColor: "#000000"
    property bool tailEnabled: false
    property real tailAngle: 90
    property real tailLength: 0.35
    property real tailWidth: 0.32
    property bool customArea: false
    property real regionX: 0
    property real regionY: 0
    property real regionW: 0
    property real regionH: 0
    property bool hasShape: false
    property bool bubbleLayout: false
    property string statusMessage: ""

    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    function num(value, fallback) {
        var parsed = parseFloat(String(value))
        return isFinite(parsed) ? parsed : fallback
    }

    function fmt(value, fallback) {
        var parsed = Number(value)
        if (!isFinite(parsed))
            parsed = Number(fallback)
        return String(Math.round(parsed * 1000) / 1000)
    }

    function loadFromSelection() {
        root.loading = true
        root.bubbleEnabled = MainWindow.selectedBubbleEnabled
        root.shape = MainWindow.selectedBubbleShape
        root.corner = MainWindow.selectedBubbleCorner
        root.fill = MainWindow.selectedBubbleFill
        root.alphaPercent = Math.round(MainWindow.selectedBubbleAlpha * 100 / 255)
        root.border = MainWindow.selectedBubbleBorder
        root.borderWidth = MainWindow.selectedBubbleBorderWidth
        root.borderColor = MainWindow.selectedBubbleBorderColor
        root.tailEnabled = MainWindow.selectedBubbleTailEnabled
        root.tailAngle = MainWindow.selectedBubbleTailAngle
        root.tailLength = MainWindow.selectedBubbleTailLength
        root.tailWidth = MainWindow.selectedBubbleTailWidth
        root.customArea = MainWindow.selectedBubbleRegionCustom
        root.regionX = MainWindow.selectedBubbleRegionX
        root.regionY = MainWindow.selectedBubbleRegionY
        root.regionW = MainWindow.selectedBubbleRegionW
        root.regionH = MainWindow.selectedBubbleRegionH
        root.hasShape = MainWindow.selectedBubbleHasShape
        root.bubbleLayout = MainWindow.selectedBubbleLayout
        root.loading = false
    }

    function commitParam(name, value) {
        if (MainWindow.selectedBlockCount === 0)
            return
        MainWindow.setSelectedBubbleParam(name, value)
        root.loadFromSelection()
    }

    function commitRegion(custom) {
        if (MainWindow.selectedBlockCount === 0)
            return
        MainWindow.setSelectedBubbleRegion(
            custom, root.regionX, root.regionY, root.regionW, root.regionH
        )
        root.loadFromSelection()
    }

    Component.onCompleted: loadFromSelection()

    Connections {
        target: MainWindow
        function onTextPanelChanged() { root.loadFromSelection() }
        function onSelectionChanged() { root.loadFromSelection() }
    }

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Text {
            Layout.fillWidth: true
            visible: MainWindow.selectedBlockCount === 0
            text: qsTranslate("TextPanel", "Select a text block first")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }

        Shared.AppCheckBox {
            objectName: "bubbleEnabledCheck"
            Layout.fillWidth: true
            text: qsTranslate("BlockBubblePanel", "Bubble")
            checked: root.bubbleEnabled
            enabled: MainWindow.selectedBlockCount > 0
            onToggled: {
                if (root.loading)
                    return
                root.bubbleEnabled = checked
                MainWindow.setSelectedBubbleEnabled(checked)
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: root.bubbleEnabled
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    text: qsTranslate("BlockBubblePanel", "Area")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppComboBox {
                    id: areaCombo
                    objectName: "bubbleAreaCombo"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    model: [
                        qsTranslate("BlockBubblePanel", "Follow text block"),
                        qsTranslate("BlockBubblePanel", "Custom area")
                    ]
                    currentIndex: root.customArea ? 1 : 0
                    onActivated: function(index) {
                        if (root.loading)
                            return
                        root.customArea = index === 1
                        root.commitRegion(root.customArea)
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                visible: root.customArea
                columns: 2
                rowSpacing: Theme.space1
                columnSpacing: Theme.space1

                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleRegionXField"
                    placeholderText: qsTranslate("BlockBubblePanel", "Offset X from the block's top-left")
                    fieldValue: root.fmt(root.regionX)
                    onEdited: function(value) {
                        root.regionX = root.num(value, root.regionX)
                        root.commitRegion(true)
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleRegionYField"
                    placeholderText: qsTranslate("BlockBubblePanel", "Offset Y from the block's top-left")
                    fieldValue: root.fmt(root.regionY)
                    onEdited: function(value) {
                        root.regionY = root.num(value, root.regionY)
                        root.commitRegion(true)
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleRegionWField"
                    placeholderText: qsTranslate("BlockBubblePanel", "Width")
                    fieldValue: root.fmt(root.regionW)
                    onEdited: function(value) {
                        root.regionW = root.num(value, root.regionW)
                        root.commitRegion(true)
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleRegionHField"
                    placeholderText: qsTranslate("BlockBubblePanel", "Height")
                    fieldValue: root.fmt(root.regionH)
                    onEdited: function(value) {
                        root.regionH = root.num(value, root.regionH)
                        root.commitRegion(true)
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppComboBox {
                    id: shapeCombo
                    objectName: "bubbleShapeCombo"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    model: [
                        qsTranslate("BlockBubblePanel", "Rectangle"),
                        qsTranslate("BlockBubblePanel", "Ellipse")
                    ]
                    currentIndex: root.shape === "ellipse" ? 1 : 0
                    onActivated: function(index) {
                        if (root.loading)
                            return
                        root.shape = index === 1 ? "ellipse" : "rect"
                        root.commitParam("shape", root.shape)
                    }
                }
                Text {
                    text: qsTranslate("BlockBubblePanel", "Corner")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.preferredWidth: Theme.space10 * 2
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleCornerField"
                    fieldValue: root.fmt(root.corner)
                    enabled: root.shape !== "ellipse"
                    onEdited: function(value) {
                        root.corner = Math.max(0, root.num(value, root.corner))
                        root.commitParam("corner", root.corner)
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    text: qsTranslate("BlockBubblePanel", "Fill")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleFillField"
                    fieldValue: root.fill
                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                    onEdited: function(value) {
                        root.fill = value
                        root.commitParam("fill", value)
                    }
                }
                Text {
                    text: qsTranslate("BlockBubblePanel", "Fill opacity")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.preferredWidth: Theme.space10 * 2
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleAlphaField"
                    fieldValue: String(Math.round(root.alphaPercent))
                    onEdited: function(value) {
                        var percent = Math.max(0, Math.min(100, root.num(value, root.alphaPercent)))
                        root.alphaPercent = percent
                        root.commitParam("alpha", Math.round(percent * 255 / 100))
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Shared.AppCheckBox {
                    objectName: "bubbleBorderCheck"
                    Layout.preferredWidth: Theme.space10 * 3
                    text: qsTranslate("BlockBubblePanel", "Border")
                    checked: root.border
                    onToggled: {
                        if (root.loading)
                            return
                        root.border = checked
                        root.commitParam("border", checked)
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleBorderWidthField"
                    fieldValue: root.fmt(root.borderWidth, 4)
                    enabled: root.border
                    onEdited: function(value) {
                        root.borderWidth = Math.max(0, root.num(value, root.borderWidth))
                        root.commitParam("border_width", root.borderWidth)
                    }
                }
                Shared.AppTextField {
                    Layout.preferredWidth: Theme.space10 * 3
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleBorderColorField"
                    fieldValue: root.borderColor
                    enabled: root.border
                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                    onEdited: function(value) {
                        root.borderColor = value
                        root.commitParam("border_color", value)
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Shared.AppCheckBox {
                    objectName: "bubbleTailCheck"
                    Layout.preferredWidth: Theme.space10 * 3
                    text: qsTranslate("BlockBubblePanel", "Tail")
                    checked: root.tailEnabled
                    onToggled: {
                        if (root.loading)
                            return
                        root.tailEnabled = checked
                        root.commitParam("tail_enabled", checked)
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleTailAngleField"
                    placeholderText: qsTranslate("BlockBubblePanel", "Direction (0 = right, clockwise)")
                    fieldValue: root.fmt(root.tailAngle, 90)
                    enabled: root.tailEnabled
                    onEdited: function(value) {
                        root.tailAngle = ((root.num(value, root.tailAngle) % 360) + 360) % 360
                        root.commitParam("tail_angle", root.tailAngle)
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                visible: root.tailEnabled
                spacing: Theme.space2
                Text {
                    text: qsTranslate("BlockBubblePanel", "Length")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleTailLengthField"
                    fieldValue: root.fmt(root.tailLength, 0.35)
                    onEdited: function(value) {
                        root.tailLength = Math.max(0, Math.min(2, root.num(value, root.tailLength)))
                        root.commitParam("tail_length", root.tailLength)
                    }
                }
                Text {
                    text: qsTranslate("BlockBubblePanel", "Width")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "bubbleTailWidthField"
                    fieldValue: root.fmt(root.tailWidth, 0.32)
                    onEdited: function(value) {
                        root.tailWidth = Math.max(0.02, Math.min(1, root.num(value, root.tailWidth)))
                        root.commitParam("tail_width", root.tailWidth)
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            visible: root.hasShape
            color: Theme.border
        }

        RowLayout {
            Layout.fillWidth: true
            visible: root.hasShape
            spacing: Theme.space2

            Shared.AppCheckBox {
                objectName: "bubbleLayoutCheck"
                Layout.fillWidth: true
                text: qsTranslate("FontFormatPanel", "Bubble constraint")
                checked: root.bubbleLayout
                onToggled: {
                    if (root.loading)
                        return
                    root.bubbleLayout = checked
                    MainWindow.setSelectedBubbleLayout(checked)
                    root.loadFromSelection()
                }
            }
            Shared.AppButton {
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "bubbleClearShapeButton"
                text: qsTranslate("RubyFuriganaGroup", "Remove")
                variant: "secondary"
                onClicked: {
                    MainWindow.clearSelectedBubbleShape()
                    root.loadFromSelection()
                }
            }
        }
    }
}
