import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "."

Item {
    id: root

    readonly property bool hasSelection: MainWindow.selectedBlockCount > 0

    readonly property int desiredWidth: {
        var transforms = MainWindow.selectedTransforms || []
        var maxCard = 0
        for (var i = 0; i < transforms.length; ++i) {
            var kind = String(transforms[i].transformType || "")
            var units = 1
            var combos = 0
            if (kind === "projective")
                units = 8
            else if (kind === "sine")
                units = 6
            else if (kind === "grid") {
                units = 2
                combos = 1
            }
            var controls = units + combos
            var flowWidth = units * (Theme.space10 + Theme.space3)
                + combos * (Theme.space10 * 2)
                + Math.max(0, controls - 1) * Theme.space1
            var cardWidth = Theme.space6 + Theme.space1 + flowWidth
                + Theme.space1 + Theme.space6 * 3
            maxCard = Math.max(maxCard, cardWidth)
        }
        var topWidth = Theme.space6 * 5 + Theme.space1 * 3 + Theme.space2
        return Math.max(348, Math.min(480, Math.max(topWidth, maxCard) + Theme.space3 * 2))
    }

    implicitWidth: desiredWidth
    implicitHeight: content.implicitHeight
    width: parent ? parent.width : Theme.space10 * 11

    function transformTitle(kind) {
        if (kind === "projective")
            return qsTranslate("TextTransformPanel", "Scale / Slant / 3D")
        if (kind === "bend")
            return qsTranslate("TextTransformPanel", "Bend")
        if (kind === "sine")
            return qsTranslate("TextTransformPanel", "Sine Wave")
        if (kind === "grid")
            return qsTranslate("TextTransformPanel", "Grid")
        return String(kind || "")
    }

    function transformIcon(kind) {
        if (kind === "bend")
            return "../shell/assets/text_transform_bend.svg"
        if (kind === "sine")
            return "../shell/assets/text_transform_sine.svg"
        if (kind === "grid")
            return "../shell/assets/text_transform_grid.svg"
        return "../shell/assets/text_transform_projective.svg"
    }

    Column {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Row {
            spacing: Theme.space2

            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                objectName: "glyphSlantUnit"
                iconSource: "param_slant.svg"
                tip: qsTranslate("TextTransformPanel", "Glyph Slant")
                value: MainWindow.selectedGlyphSlant
                decimals: 1
                dragScale: 0.2
                minimum: -90
                maximum: 90
                enabled: root.hasSelection
                onValueEdited: function(value) { MainWindow.setSelectedGlyphSlant(value) }
            }

            Row {
                spacing: Theme.space1

                IconCell {
                    objectName: "addProjectiveTransformButton"
                    iconSource: "../shell/assets/text_transform_projective.svg"
                    tip: qsTranslate("TextTransformPanel", "Scale / Slant / 3D")
                    enabled: root.hasSelection
                    onClicked: MainWindow.addSelectedTransform("projective")
                }
                IconCell {
                    objectName: "addBendTransformButton"
                    iconSource: "../shell/assets/text_transform_bend.svg"
                    tip: qsTranslate("TextTransformPanel", "Bend")
                    enabled: root.hasSelection
                    onClicked: MainWindow.addSelectedTransform("bend")
                }
                IconCell {
                    objectName: "addSineTransformButton"
                    iconSource: "../shell/assets/text_transform_sine.svg"
                    tip: qsTranslate("TextTransformPanel", "Sine Wave")
                    enabled: root.hasSelection
                    onClicked: MainWindow.addSelectedTransform("sine")
                }
                IconCell {
                    objectName: "addGridTransformButton"
                    iconSource: "../shell/assets/text_transform_grid.svg"
                    tip: qsTranslate("TextTransformPanel", "Grid")
                    enabled: root.hasSelection
                    onClicked: MainWindow.addSelectedTransform("grid")
                }
            }
        }

        Repeater {
            model: MainWindow.selectedTransforms

            delegate: Rectangle {
                id: transformCard
                required property var modelData

                readonly property int index: modelData.index !== undefined
                    ? Number(modelData.index) : 0
                readonly property string transformType: String(modelData.transformType || "")
                readonly property bool selected: MainWindow.selectedTransformIndex === index

                objectName: "transformCard_" + transformCard.index
                width: content.width
                height: Math.max(Theme.space6, transformFlow.height)
                radius: Theme.radiusSm
                color: transformCard.selected ? Theme.accentSelected
                     : cardMouse.containsMouse ? Theme.bgHover : "transparent"

                HoverHandler { id: transformHover }

                MouseArea {
                    id: cardMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.LeftButton
                    onClicked: MainWindow.selectTransform(transformCard.index)
                }

                IconCell {
                    id: typeIcon
                    objectName: "transformTypeIcon_" + transformCard.index
                    anchors.left: parent.left
                    anchors.top: parent.top
                    iconSource: root.transformIcon(transformCard.transformType)
                    tip: root.transformTitle(transformCard.transformType)
                    checkable: false
                    selected: transformCard.selected
                }

                Flow {
                    id: transformFlow
                    anchors.left: typeIcon.right
                    anchors.leftMargin: Theme.space1
                    anchors.right: trailingRow.left
                    anchors.rightMargin: Theme.space1
                    anchors.top: parent.top
                    spacing: Theme.space1

                    // Projective
                    Row {
                        visible: transformCard.transformType === "projective"
                        spacing: Theme.space1

                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_scaleX_" + transformCard.index
                            iconSource: "param_scale.svg"
                            tip: qsTranslate("TextTransformPanel", "Scale") + " · "
                                + qsTranslate("TextTransformPanel", "Horizontal")
                            value: transformCard.modelData.horizontal_scale !== undefined
                                ? transformCard.modelData.horizontal_scale : 1
                            decimals: 2
                            dragScale: 0.005
                            minimum: 0.05
                            maximum: 10
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "horizontal_scale", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_scaleY_" + transformCard.index
                            iconSource: "param_scale.svg"
                            tip: qsTranslate("TextTransformPanel", "Scale") + " · "
                                + qsTranslate("TextTransformPanel", "Vertical")
                            value: transformCard.modelData.vertical_scale !== undefined
                                ? transformCard.modelData.vertical_scale : 1
                            decimals: 2
                            dragScale: 0.005
                            minimum: 0.05
                            maximum: 10
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "vertical_scale", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_slantX_" + transformCard.index
                            iconSource: "param_slant.svg"
                            tip: qsTranslate("TextTransformPanel", "Slant") + " · "
                                + qsTranslate("TextTransformPanel", "Horizontal")
                            value: transformCard.modelData.horizontal_slant !== undefined
                                ? transformCard.modelData.horizontal_slant : 0
                            decimals: 1
                            dragScale: 0.2
                            minimum: -90
                            maximum: 90
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "horizontal_slant", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_slantY_" + transformCard.index
                            iconSource: "param_slant.svg"
                            tip: qsTranslate("TextTransformPanel", "Slant") + " · "
                                + qsTranslate("TextTransformPanel", "Vertical")
                            value: transformCard.modelData.vertical_slant !== undefined
                                ? transformCard.modelData.vertical_slant : 0
                            decimals: 1
                            dragScale: 0.2
                            minimum: -90
                            maximum: 90
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "vertical_slant", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_rotateX_" + transformCard.index
                            iconSource: "param_rotate.svg"
                            tip: qsTranslate("TextTransformPanel", "Rotation") + " · "
                                + qsTranslate("TextTransformPanel", "X")
                            value: transformCard.modelData.rotation_x !== undefined
                                ? transformCard.modelData.rotation_x : 0
                            decimals: 0
                            suffix: "°"
                            dragScale: 0.5
                            minimum: -360
                            maximum: 360
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "rotation_x", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_rotateY_" + transformCard.index
                            iconSource: "param_rotate.svg"
                            tip: qsTranslate("TextTransformPanel", "Rotation") + " · "
                                + qsTranslate("TextTransformPanel", "Y")
                            value: transformCard.modelData.rotation_y !== undefined
                                ? transformCard.modelData.rotation_y : 0
                            decimals: 0
                            suffix: "°"
                            dragScale: 0.5
                            minimum: -360
                            maximum: 360
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "rotation_y", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_rotateZ_" + transformCard.index
                            iconSource: "param_rotate.svg"
                            tip: qsTranslate("TextTransformPanel", "Rotation") + " · "
                                + qsTranslate("TextTransformPanel", "Z")
                            value: transformCard.modelData.rotation_z !== undefined
                                ? transformCard.modelData.rotation_z : 0
                            decimals: 0
                            suffix: "°"
                            dragScale: 0.5
                            minimum: -360
                            maximum: 360
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "rotation_z", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_perspective_" + transformCard.index
                            iconSource: "param_perspective.svg"
                            tip: qsTranslate("TextTransformPanel", "Perspective")
                            value: transformCard.modelData.perspective !== undefined
                                ? transformCard.modelData.perspective : 0
                            decimals: 2
                            dragScale: 0.005
                            minimum: 0
                            maximum: 10
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "perspective", value ) }
                        }
                    }

                    // Bend
                    Row {
                        visible: transformCard.transformType === "bend"
                        spacing: Theme.space1

                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_bend_" + transformCard.index
                            iconSource: "param_bend.svg"
                            tip: qsTranslate("TextTransformPanel", "Amount")
                            value: transformCard.modelData.bend !== undefined
                                ? transformCard.modelData.bend : 0
                            decimals: 2
                            dragScale: 0.005
                            minimum: -10
                            maximum: 10
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "bend", value ) }
                        }
                    }

                    // Sine wave
                    Row {
                        visible: transformCard.transformType === "sine"
                        spacing: Theme.space1

                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_phaseX_" + transformCard.index
                            iconSource: "param_phase.svg"
                            tip: qsTranslate("TextTransformPanel", "Shift") + " · "
                                + qsTranslate("TextTransformPanel", "Horizontal")
                            value: transformCard.modelData.phase_x !== undefined
                                ? transformCard.modelData.phase_x : 0
                            decimals: 1
                            dragScale: 0.2
                            minimum: -360
                            maximum: 360
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "phase_x", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_phaseY_" + transformCard.index
                            iconSource: "param_phase.svg"
                            tip: qsTranslate("TextTransformPanel", "Shift") + " · "
                                + qsTranslate("TextTransformPanel", "Vertical")
                            value: transformCard.modelData.phase_y !== undefined
                                ? transformCard.modelData.phase_y : 0
                            decimals: 1
                            dragScale: 0.2
                            minimum: -360
                            maximum: 360
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "phase_y", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_amplitudeX_" + transformCard.index
                            iconSource: "param_amplitude.svg"
                            tip: qsTranslate("TextTransformPanel", "Amount") + " · "
                                + qsTranslate("TextTransformPanel", "Horizontal")
                            value: transformCard.modelData.amplitude_x !== undefined
                                ? transformCard.modelData.amplitude_x : 0
                            decimals: 2
                            dragScale: 0.005
                            minimum: 0
                            maximum: 10
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "amplitude_x", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_amplitudeY_" + transformCard.index
                            iconSource: "param_amplitude.svg"
                            tip: qsTranslate("TextTransformPanel", "Amount") + " · "
                                + qsTranslate("TextTransformPanel", "Vertical")
                            value: transformCard.modelData.amplitude_y !== undefined
                                ? transformCard.modelData.amplitude_y : 0
                            decimals: 2
                            dragScale: 0.005
                            minimum: 0
                            maximum: 10
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "amplitude_y", value ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_freqX_" + transformCard.index
                            iconSource: "param_frequency.svg"
                            tip: qsTranslate("TextTransformPanel", "Divisions") + " · "
                                + qsTranslate("TextTransformPanel", "Horizontal")
                            value: transformCard.modelData.frequency_x !== undefined
                                ? transformCard.modelData.frequency_x : 2
                            decimals: 0
                            dragScale: 0.05
                            minimum: 0
                            maximum: 64
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "frequency_x", Math.round(value) ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_freqY_" + transformCard.index
                            iconSource: "param_frequency.svg"
                            tip: qsTranslate("TextTransformPanel", "Divisions") + " · "
                                + qsTranslate("TextTransformPanel", "Vertical")
                            value: transformCard.modelData.frequency_y !== undefined
                                ? transformCard.modelData.frequency_y : 0
                            decimals: 0
                            dragScale: 0.05
                            minimum: 0
                            maximum: 64
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "frequency_y", Math.round(value) ) }
                        }
                    }

                    // Grid
                    Row {
                        visible: transformCard.transformType === "grid"
                        spacing: Theme.space1

                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_divX_" + transformCard.index
                            iconSource: "param_frequency.svg"
                            tip: qsTranslate("TextTransformPanel", "Divisions") + " · "
                                + qsTranslate("TextTransformPanel", "Horizontal")
                            value: transformCard.modelData.horizontal_divisions !== undefined
                                ? transformCard.modelData.horizontal_divisions : 1
                            decimals: 0
                            dragScale: 0.05
                            minimum: 1
                            maximum: 64
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "horizontal_divisions", Math.round(value) ) }
                        }
                        IconNumeric {
                            adjustLabel: qsTranslate("FontFormatPanel", "Text Transform")
                            objectName: "transformParam_divY_" + transformCard.index
                            iconSource: "param_frequency.svg"
                            tip: qsTranslate("TextTransformPanel", "Divisions") + " · "
                                + qsTranslate("TextTransformPanel", "Vertical")
                            value: transformCard.modelData.vertical_divisions !== undefined
                                ? transformCard.modelData.vertical_divisions : 1
                            decimals: 0
                            dragScale: 0.05
                            minimum: 1
                            maximum: 64
                            onValueEdited: function(value) { MainWindow.setSelectedTransformParam( transformCard.index, "vertical_divisions", Math.round(value) ) }
                        }
                        MiniCombo {
                            objectName: "transformParam_interp_" + transformCard.index
                            width: Theme.space10 * 2
                            tip: qsTranslate("TextTransformPanel", "Interpolation") + " · "
                                + qsTranslate("TextTransformPanel", "Drag the control points on the canvas to edit the grid.")
                            options: [
                                qsTranslate("TextTransformPanel", "Straight"),
                                qsTranslate("TextTransformPanel", "Smooth")
                            ]
                            selectedIndex: transformCard.modelData.interpolation === "catmull_rom"
                                ? 1 : 0
                            onActivated: function(index) {
                                MainWindow.setSelectedTransformParam(
                                    transformCard.index,
                                    "interpolation",
                                    index === 1 ? "catmull_rom" : "bilinear"
                                )
                            }
                        }
                    }
                }

                Row {
                    id: trailingRow
                    anchors.right: parent.right
                    anchors.top: parent.top
                    width: Theme.space6 * 3
                    visible: transformHover.hovered || transformCard.selected
                    spacing: 0
                    z: 2

                    IconCell {
                        objectName: "transformMoveUp_" + transformCard.index
                        iconSource: "action_up.svg"
                        tip: qsTranslate("TransformParameterPanel", "Move Up")
                        enabled: transformCard.index > 0
                        onClicked: MainWindow.moveSelectedTransform(transformCard.index, -1)
                    }
                    IconCell {
                        objectName: "transformMoveDown_" + transformCard.index
                        iconSource: "action_down.svg"
                        tip: qsTranslate("TransformParameterPanel", "Move Down")
                        enabled: transformCard.index < MainWindow.selectedTransforms.length - 1
                        onClicked: MainWindow.moveSelectedTransform(transformCard.index, 1)
                    }
                    IconCell {
                        objectName: "transformRemove_" + transformCard.index
                        iconSource: "action_remove.svg"
                        tip: qsTranslate("TransformParameterPanel", "Delete Transform")
                        onClicked: MainWindow.removeSelectedTransform(transformCard.index)
                    }
                }
            }
        }
    }
}
