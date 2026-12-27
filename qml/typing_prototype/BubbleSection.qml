import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "."

Item {
    id: root

    readonly property bool hasSelection: MainWindow.selectedBlockCount > 0
    readonly property bool bubbleEnabled: MainWindow.selectedBubbleEnabled
    readonly property bool parametersEnabled: hasSelection && bubbleEnabled
    readonly property bool customArea: MainWindow.selectedBubbleRegionCustom
    readonly property bool tailEnabled: MainWindow.selectedBubbleTailEnabled
    readonly property bool borderEnabled: MainWindow.selectedBubbleBorder
    readonly property bool isEllipse: MainWindow.selectedBubbleShape === "ellipse"
    readonly property bool hasShape: MainWindow.selectedBubbleHasShape
    readonly property var selectedRect: MainWindow.blockRect(MainWindow.selectedBlockId)

    implicitWidth: 480
    implicitHeight: content.implicitHeight
    width: parent ? parent.width : Theme.space10 * 11

    function commitRegion(custom, x, y, w, h) {
        if (MainWindow.selectedBlockCount === 0)
            return
        MainWindow.setSelectedBubbleRegion(custom, x, y, w, h)
    }

    Column {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space1

        Item {
            width: parent.width
            height: Theme.space6

            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.space2

                IconCell {
                    objectName: "bubbleEnabledToggle"
                    iconSource: "../shell/assets/rail_bubble.svg"
                    tip: qsTranslate("BlockBubblePanel", "Bubble")
                    selected: root.bubbleEnabled
                    enabled: root.hasSelection
                    onClicked: MainWindow.setSelectedBubbleEnabled(!root.bubbleEnabled)
                }

                Row {
                    objectName: "bubbleAreaSegment"
                    spacing: Theme.space1

                    IconCell {
                        objectName: "bubbleAreaFollow"
                        iconSource: "diagram_bubble_follow.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("BlockBubblePanel", "Follow text block")
                        selected: !root.customArea
                        enabled: root.parametersEnabled
                        onClicked: root.commitRegion(
                            false,
                            MainWindow.selectedBubbleRegionX,
                            MainWindow.selectedBubbleRegionY,
                            MainWindow.selectedBubbleRegionW,
                            MainWindow.selectedBubbleRegionH
                        )
                    }
                    IconCell {
                        objectName: "bubbleAreaCustom"
                        iconSource: "diagram_bubble_custom.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("BlockBubblePanel", "Custom area")
                        selected: root.customArea
                        enabled: root.parametersEnabled
                        onClicked: root.commitRegion(
                            true,
                            MainWindow.selectedBubbleRegionX,
                            MainWindow.selectedBubbleRegionY,
                            MainWindow.selectedBubbleRegionW,
                            MainWindow.selectedBubbleRegionH
                        )
                    }
                }

                Row {
                    objectName: "bubbleShapeSegment"
                    spacing: Theme.space1

                    IconCell {
                        objectName: "bubbleShapeRect"
                        iconSource: "diagram_bubble_rect.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("BlockBubblePanel", "Rectangle")
                        selected: !root.isEllipse
                        enabled: root.parametersEnabled
                        onClicked: MainWindow.setSelectedBubbleParam("shape", "rect")
                    }
                    IconCell {
                        objectName: "bubbleShapeEllipse"
                        iconSource: "diagram_bubble_ellipse.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("BlockBubblePanel", "Ellipse")
                        selected: root.isEllipse
                        enabled: root.parametersEnabled
                        onClicked: MainWindow.setSelectedBubbleParam("shape", "ellipse")
                    }
                }

                IconCell {
                    objectName: "bubbleTailToggle"
                    iconSource: "diagram_bubble_tail.svg"
                    iconSize: Theme.space6
                    tip: qsTranslate("BlockBubblePanel", "Tail")
                    selected: root.tailEnabled
                    enabled: root.parametersEnabled
                    onClicked: MainWindow.setSelectedBubbleParam(
                        "tail_enabled", !root.tailEnabled
                    )
                }

                IconNumeric {
                    adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                    objectName: "bubbleCornerUnit"
                    iconSource: "param_radius.svg"
                    tip: qsTranslate("BlockBubblePanel", "Corner")
                    value: MainWindow.selectedBubbleCorner
                    decimals: 0
                    dragScale: 0.5
                    minimum: 0
                    maximum: 1000
                    enabled: root.parametersEnabled && !root.isEllipse
                    onValueEdited: function(value) { MainWindow.setSelectedBubbleParam("corner", value) }
                }

                TailAngleDial {
                    adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                    objectName: "bubbleTailAngleDial"
                    tip: qsTranslate("BlockBubblePanel", "Direction (0 = right, clockwise)")
                    angle: MainWindow.selectedBubbleTailAngle
                    enabled: root.parametersEnabled && root.tailEnabled
                    onAngleEdited: function(angle) { MainWindow.setSelectedBubbleParam("tail_angle", angle) }
                }
            }
        }

        Item {
            width: parent.width
            height: Theme.space10 * 2 - Theme.space2

            BubbleRegionPad {
                adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                id: regionPad
                objectName: "bubbleRegionPad"
                width: Theme.space10 * 2 - Theme.space2
                height: Theme.space10 * 2 - Theme.space2
                tip: qsTranslate("BlockBubblePanel", "Follow the text block outline, or cover a custom area")
                blockWidth: root.selectedRect && root.selectedRect.length === 4
                    ? Math.max(1, root.selectedRect[2]) : 120
                blockHeight: root.selectedRect && root.selectedRect.length === 4
                    ? Math.max(1, root.selectedRect[3]) : 60
                regionX: MainWindow.selectedBubbleRegionX
                regionY: MainWindow.selectedBubbleRegionY
                regionWidth: MainWindow.selectedBubbleRegionW
                regionHeight: MainWindow.selectedBubbleRegionH
                enabled: root.parametersEnabled
                onRegionEdited: function(x, y, w, h) {
                    root.commitRegion(true, x, y, w, h)
                }
            }

            Column {
                anchors.left: regionPad.right
                anchors.leftMargin: Theme.space2
                anchors.right: parent.right
                anchors.top: parent.top
                spacing: Theme.space1

                Flow {
                    width: parent.width
                    spacing: Theme.space1

                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleOffsetXUnit"
                        iconSource: "param_x.svg"
                        tip: qsTranslate("BlockBubblePanel", "Offset X from the block's top-left")
                        value: MainWindow.selectedBubbleRegionX
                        decimals: 0
                        dragScale: 0.5
                        enabled: root.parametersEnabled && root.customArea
                        onValueEdited: function(value) { root.commitRegion( true, value, MainWindow.selectedBubbleRegionY, MainWindow.selectedBubbleRegionW, MainWindow.selectedBubbleRegionH ) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleOffsetYUnit"
                        iconSource: "param_y.svg"
                        tip: qsTranslate("BlockBubblePanel", "Offset Y from the block's top-left")
                        value: MainWindow.selectedBubbleRegionY
                        decimals: 0
                        dragScale: 0.5
                        enabled: root.parametersEnabled && root.customArea
                        onValueEdited: function(value) { root.commitRegion( true, MainWindow.selectedBubbleRegionX, value, MainWindow.selectedBubbleRegionW, MainWindow.selectedBubbleRegionH ) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleWidthUnit"
                        iconSource: "param_width.svg"
                        tip: qsTranslate("BlockBubblePanel", "Width")
                        value: MainWindow.selectedBubbleRegionW
                        decimals: 0
                        dragScale: 0.5
                        minimum: 1
                        enabled: root.parametersEnabled && root.customArea
                        onValueEdited: function(value) { root.commitRegion( true, MainWindow.selectedBubbleRegionX, MainWindow.selectedBubbleRegionY, value, MainWindow.selectedBubbleRegionH ) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleHeightUnit"
                        iconSource: "param_y.svg"
                        tip: qsTranslate("BlockBubblePanel", "Height")
                        value: MainWindow.selectedBubbleRegionH
                        decimals: 0
                        dragScale: 0.5
                        minimum: 1
                        enabled: root.parametersEnabled && root.customArea
                        onValueEdited: function(value) { root.commitRegion( true, MainWindow.selectedBubbleRegionX, MainWindow.selectedBubbleRegionY, MainWindow.selectedBubbleRegionW, value ) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleTailAngleUnit"
                        iconSource: "param_angle.svg"
                        tip: qsTranslate("BlockBubblePanel", "Direction (0 = right, clockwise)")
                        value: MainWindow.selectedBubbleTailAngle
                        decimals: 0
                        suffix: "°"
                        dragScale: 1
                        wrap360: true
                        enabled: root.parametersEnabled && root.tailEnabled
                        onValueEdited: function(value) { MainWindow.setSelectedBubbleParam("tail_angle", value) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleTailLengthUnit"
                        iconSource: "param_distance.svg"
                        tip: qsTranslate("BlockBubblePanel", "Length")
                        value: MainWindow.selectedBubbleTailLength
                        decimals: 2
                        dragScale: 0.005
                        minimum: 0
                        maximum: 2
                        enabled: root.parametersEnabled && root.tailEnabled
                        onValueEdited: function(value) { MainWindow.setSelectedBubbleParam("tail_length", value) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleTailWidthUnit"
                        iconSource: "param_spread.svg"
                        tip: qsTranslate("BlockBubblePanel", "Width")
                        value: MainWindow.selectedBubbleTailWidth
                        decimals: 2
                        dragScale: 0.005
                        minimum: 0.02
                        maximum: 1
                        enabled: root.parametersEnabled && root.tailEnabled
                        onValueEdited: function(value) { MainWindow.setSelectedBubbleParam("tail_width", value) }
                    }
                }

                Flow {
                    width: parent.width
                    spacing: Theme.space1

                    ColorSwatch {
                        objectName: "bubbleFillSwatch"
                        currentColor: MainWindow.selectedBubbleFill
                        tip: qsTranslate("BlockBubblePanel", "Fill")
                        enabled: root.parametersEnabled
                        onColorPicked: function(value) { MainWindow.setSelectedBubbleParam("fill", value) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleFillOpacityUnit"
                        iconSource: "param_opacity.svg"
                        tip: qsTranslate("BlockBubblePanel", "Fill opacity")
                        value: Math.round(MainWindow.selectedBubbleAlpha * 100 / 255)
                        decimals: 0
                        dragScale: 0.4
                        minimum: 0
                        maximum: 100
                        suffix: "%"
                        enabled: root.parametersEnabled
                        onValueEdited: function(value) { MainWindow.setSelectedBubbleParam( "alpha", Math.round(value * 255 / 100) ) }
                    }
                    IconCell {
                        objectName: "bubbleBorderToggle"
                        iconSource: "diagram_bubble_border.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("BlockBubblePanel", "Border")
                        selected: root.borderEnabled
                        enabled: root.parametersEnabled
                        onClicked: MainWindow.setSelectedBubbleParam(
                            "border", !root.borderEnabled
                        )
                    }
                    ColorSwatch {
                        objectName: "bubbleBorderColorSwatch"
                        currentColor: MainWindow.selectedBubbleBorderColor
                        tip: qsTranslate("BlockBubblePanel", "Border")
                        enabled: root.parametersEnabled && root.borderEnabled
                        onColorPicked: function(value) { MainWindow.setSelectedBubbleParam( "border_color", value ) }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Bubble")
                        objectName: "bubbleBorderWidthUnit"
                        iconSource: "param_width.svg"
                        tip: qsTranslate("BlockBubblePanel", "Border")
                        value: MainWindow.selectedBubbleBorderWidth
                        decimals: 0
                        dragScale: 0.2
                        minimum: 0
                        enabled: root.parametersEnabled && root.borderEnabled
                        onValueEdited: function(value) { MainWindow.setSelectedBubbleParam( "border_width", value ) }
                    }
                    IconCell {
                        objectName: "bubbleLayoutToggle"
                        iconSource: "../shell/assets/fontfmt_bubble_shape.svg"
                        tip: qsTranslate("FontFormatPanel", "Bubble constraint")
                        selected: MainWindow.selectedBubbleLayout
                        enabled: root.parametersEnabled && root.hasShape
                        onClicked: MainWindow.setSelectedBubbleLayout(
                            !MainWindow.selectedBubbleLayout
                        )
                    }
                    IconCell {
                        objectName: "bubbleClearShapeButton"
                        iconSource: "action_remove.svg"
                        tip: qsTranslate("RubyFuriganaGroup", "Remove")
                        enabled: root.hasSelection && root.hasShape
                        onClicked: MainWindow.clearSelectedBubbleShape()
                    }
                }
            }
        }
    }
}
