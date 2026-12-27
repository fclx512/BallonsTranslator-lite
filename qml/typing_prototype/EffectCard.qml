import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "."

Item {
    id: root

    property var effectData: ({})
    property int totalCount: 0

    readonly property int index: root.effectData && root.effectData.index !== undefined
        ? Number(root.effectData.index) : -1
    readonly property string effectType: root.effectData && root.effectData.effectType
        ? String(root.effectData.effectType) : ""
    readonly property bool hovered: hover.hovered

    readonly property var blendModeIds: [
        "normal", "darken", "multiply", "color_burn", "linear_burn",
        "darker_color", "lighten", "screen", "color_dodge", "linear_dodge",
        "lighter_color"
    ]
    readonly property var blendModeLabels: [
        qsTranslate("TextEffectPanel", "Normal"),
        qsTranslate("TextEffectPanel", "Darken"),
        qsTranslate("TextEffectPanel", "Multiply"),
        qsTranslate("TextEffectPanel", "Color Burn"),
        qsTranslate("TextEffectPanel", "Linear Burn"),
        qsTranslate("TextEffectPanel", "Darker Color"),
        qsTranslate("TextEffectPanel", "Lighten"),
        qsTranslate("TextEffectPanel", "Screen"),
        qsTranslate("TextEffectPanel", "Color Dodge"),
        qsTranslate("TextEffectPanel", "Linear Dodge (Add)"),
        qsTranslate("TextEffectPanel", "Lighter Color")
    ]
    readonly property var shadowTypeIds: ["drop", "inner", "long"]
    readonly property var shadowTypeLabels: [
        qsTranslate("ShadowEffectCard", "Drop"),
        qsTranslate("ShadowEffectCard", "Inner"),
        qsTranslate("ShadowEffectCard", "Long / Extrude")
    ]
    readonly property var glowTypeIds: ["outer", "inner"]
    readonly property var glowTypeLabels: [
        qsTranslate("GlowEffectCard", "Outer"),
        qsTranslate("GlowEffectCard", "Inner")
    ]

    function param(key, fallback) {
        if (!root.effectData || !root.effectData.params)
            return fallback
        var value = root.effectData.params[key]
        return value === undefined || value === null ? fallback : value
    }

    function blendIndex() {
        var mode = root.effectData && root.effectData.blendMode !== undefined
            ? String(root.effectData.blendMode) : "normal"
        var index = root.blendModeIds.indexOf(mode)
        return index >= 0 ? index : 0
    }

    function filterParamDisplay(spec, value) {
        var resolved = value === undefined ? spec.default : value
        if (spec.kind === "bool")
            return (resolved === true || resolved === 1 || resolved === "1") ? 1 : 0
        var factor = Number(spec.displayFactor || 1)
        var number = Number(resolved) * factor
        if (!isFinite(number))
            number = Number(spec.default) * factor
        return number
    }

    function filterParamScale(spec) {
        var factor = Number(spec.displayFactor || 1)
        var min = spec.minimum !== undefined ? Number(spec.minimum) * factor : -100000
        var max = spec.maximum !== undefined ? Number(spec.maximum) * factor : 100000
        var span = Math.max(1, max - min)
        if (spec.kind === "int")
            return 1
        if (span >= 100)
            return span / 200
        return Math.max(0.01, span / 250)
    }

    function filterParamIcon(key) {
        var icons = {
            "amount": "param_amount.svg",
            "size": "param_size.svg",
            "seed": "param_seed.svg",
            "radius": "param_blur.svg",
            "threshold": "param_threshold.svg",
            "intensity": "param_intensity.svg",
            "shift": "param_shift.svg",
            "block_size": "param_block.svg",
            "activity": "param_opacity.svg",
            "rgb_split": "param_split.svg",
            "start_density": "param_density.svg",
            "end_density": "param_density.svg",
            "angle": "param_angle.svg",
            "streak": "param_streak.svg",
            "streak_angle": "param_angle.svg"
        }
        return icons[key] !== undefined ? icons[key] : "param_value.svg"
    }

    function filterChoiceIndex(spec, value) {
        var choices = spec && spec.choices ? spec.choices : []
        var resolved = value === undefined && spec ? spec.default : value
        for (var i = 0; i < choices.length; ++i) {
            if (choices[i][1] === resolved)
                return i
        }
        return 0
    }

    width: parent ? parent.width : Theme.space10 * 11
    height: cardColumn.implicitHeight

    HoverHandler { id: hover }

    Column {
        id: cardColumn
        width: parent.width
        spacing: Theme.space1

        Item {
            width: parent.width
            height: Theme.space6

            Row {
                anchors.left: parent.left
                anchors.right: trailing.left
                anchors.rightMargin: Theme.space1
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.space1

                Item {
                    width: Theme.space6
                    height: Theme.space6

                    EffectPreview {
                        objectName: "effectPreview_" + root.index
                        anchors.centerIn: parent
                        width: Theme.space6
                        height: Theme.space6
                        kind: root.effectType === "text_fill" ? "gradient" : root.effectType
                        effectColor: root.effectData.color || "#000000"
                        angle: root.effectData.angle !== undefined
                               ? root.effectData.angle : 90
                        distance: root.effectData.distance !== undefined
                                  ? root.effectData.distance : 0.2
                        effectOpacity: root.effectData.opacity !== undefined
                                 ? root.effectData.opacity : 1
                        startColor: root.effectData.startColor || "#000000"
                        endColor: root.effectData.endColor || "#ffffff"
                    }

                    ToolTip.visible: hovered && root.effectType === "filter"
                    ToolTip.text: root.effectType === "filter"
                        ? String(root.effectData.filterName || root.effectData.filterId || "")
                        : ""
                    ToolTip.delay: 450
                }

                IconCell {
                    objectName: "effectEnabled_" + root.index
                    iconSource: root.effectData.enabled
                        ? "../shell/assets/text-effect-visibility-open.svg"
                        : "../shell/assets/text-effect-visibility-closed.svg"
                    tip: qsTranslate("TextEffectPanel", "Visibility")
                    selected: !!root.effectData.enabled
                    onClicked: MainWindow.setSelectedEffectEnabled(
                        root.index, !root.effectData.enabled
                    )
                }

                // Stroke parameters
                Row {
                    visible: root.effectType === "stroke"
                    spacing: Theme.space1

                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                        objectName: "effectParamWidth_" + root.index
                        iconSource: "param_width.svg"
                        tip: qsTranslate("StrokeEffectCard", "Width")
                        value: root.effectData.width !== undefined ? root.effectData.width : 0
                        decimals: 2
                        dragScale: 0.02
                        minimum: 0
                        maximum: 100
                        onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "width", value ) }
                    }
                    Row {
                        spacing: Theme.space1

                        IconCell {
                            objectName: "effectParamPositionInside_" + root.index
                            iconSource: "diagram_stroke_inside.svg"
                            iconSize: Theme.space6
                            tip: qsTranslate("StrokeEffectCard", "Inside")
                            selected: root.effectData.position === "inside"
                            onClicked: MainWindow.setSelectedEffectParam(
                                root.index, "position", "inside"
                            )
                        }
                        IconCell {
                            objectName: "effectParamPositionCenter_" + root.index
                            iconSource: "diagram_stroke_center.svg"
                            iconSize: Theme.space6
                            tip: qsTranslate("StrokeEffectCard", "Center")
                            selected: root.effectData.position === "center"
                            onClicked: MainWindow.setSelectedEffectParam(
                                root.index, "position", "center"
                            )
                        }
                        IconCell {
                            objectName: "effectParamPositionOutside_" + root.index
                            iconSource: "diagram_stroke_outside.svg"
                            iconSize: Theme.space6
                            tip: qsTranslate("StrokeEffectCard", "Outside")
                            selected: !root.effectData.position
                                || root.effectData.position === "outside"
                            onClicked: MainWindow.setSelectedEffectParam(
                                root.index, "position", "outside"
                            )
                        }
                    }
                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                        objectName: root.effectType === "stroke"
                            ? "effectParamOpacity_" + root.index : ""
                        iconSource: "param_opacity.svg"
                        tip: qsTranslate("StrokeEffectCard", "Opacity")
                        value: Math.round((root.effectData.opacity ?? 1) * 100)
                        decimals: 0
                        dragScale: 0.4
                        minimum: 0
                        maximum: 100
                        suffix: "%"
                        onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "opacity", value / 100 ) }
                    }
                }

                // Shadow type
                MiniCombo {
                    visible: root.effectType === "shadow"
                    objectName: "effectParamShadowType_" + root.index
                    width: Theme.space10 * 2 + Theme.space2
                    tip: qsTranslate("ShadowEffectCard", "Shadow Type")
                    options: root.shadowTypeLabels
                    selectedIndex: root.shadowTypeIds.indexOf(
                        String(root.effectData.shadowType || "drop")
                    )
                    onActivated: function(index) {
                        MainWindow.setSelectedEffectParam(
                            root.index, "shadow_type", root.shadowTypeIds[index]
                        )
                    }
                }

                // Glow type
                MiniCombo {
                    visible: root.effectType === "glow"
                    objectName: "effectParamGlowType_" + root.index
                    width: Theme.space10 * 2
                    tip: qsTranslate("GlowEffectCard", "Glow Type")
                    options: root.glowTypeLabels
                    selectedIndex: String(root.effectData.glowType || "outer") === "inner" ? 1 : 0
                    onActivated: function(index) {
                        MainWindow.setSelectedEffectParam(
                            root.index, "glow_type", root.glowTypeIds[index]
                        )
                    }
                }

                // Shadow color and gradient colors
                ColorSwatch {
                    visible: root.effectType === "stroke" || root.effectType === "shadow"
                        || root.effectType === "glow" || root.effectType === "text_fill"
                    objectName: "effectParamColor_" + root.index
                    currentColor: root.effectType === "text_fill"
                        ? (root.effectData.startColor || "#000000")
                        : (root.effectData.color || "#000000")
                    tip: root.effectType === "glow"
                        ? qsTranslate("GlowEffectCard", "Choose Glow Color")
                        : root.effectType === "text_fill"
                          ? qsTranslate("InlineLinearGradientEditor", "Stop Color")
                          : root.effectType === "stroke"
                            ? qsTranslate("StrokeEffectCard", "Choose Stroke Color")
                            : qsTranslate("ShadowEffectCard", "Choose Shadow Color")
                    onColorPicked: function(value) { MainWindow.setSelectedEffectParam( root.index, root.effectType === "text_fill" ? "start_color" : "color", value ) }
                }

                IconCell {
                    visible: root.effectType === "shadow"
                    objectName: "effectParamIncludeStroke_" + root.index
                    iconSource: "../shell/assets/text-effect-stroke.svg"
                    tip: qsTranslate("ShadowEffectCard", "Include stroke")
                    selected: root.effectData.include_stroke === true
                        || root.effectData.includeStroke === true
                    onClicked: MainWindow.setSelectedEffectParam(
                        root.index,
                        "include_stroke",
                        !(root.effectData.include_stroke === true
                          || root.effectData.includeStroke === true)
                    )
                }

                ColorSwatch {
                    visible: root.effectType === "text_fill"
                    objectName: "effectParamEnd_" + root.index
                    currentColor: root.effectData.endColor || "#ffffff"
                    tip: qsTranslate("InlineLinearGradientEditor", "Stop Color")
                    onColorPicked: function(value) { MainWindow.setSelectedEffectParam( root.index, "end_color", value ) }
                }

                GradientBand {
                    visible: root.effectType === "text_fill"
                    objectName: "effectParamBand_" + root.index
                    width: Theme.space10 * 2 + Theme.space2
                    height: Theme.space6
                    startColor: root.effectData.startColor || "#000000"
                    endColor: root.effectData.endColor || "#ffffff"
                    angle: root.effectData.angle || 0
                }

                // Blend mode dropdown
                MiniCombo {
                    visible: root.effectData.blendMode !== undefined
                    objectName: "effectBlendMode_" + root.index
                    width: Theme.space10 * 2 + Theme.space2
                    tip: qsTranslate("TextEffectPanel", "Blend Mode")
                    options: root.blendModeLabels
                    selectedIndex: root.blendIndex()
                    onActivated: function(index) {
                        MainWindow.setSelectedEffectParam(
                            root.index, "blend_mode", root.blendModeIds[index]
                        )
                    }
                }
            }

            Row {
                id: trailing
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 0
                visible: hovered

                IconCell {
                    objectName: "effectMoveUp_" + root.index
                    iconSource: "action_up.svg"
                    tip: qsTranslate("TransformParameterPanel", "Move Up")
                    enabled: root.index > 0
                    onClicked: MainWindow.moveSelectedEffect(root.index, -1)
                }
                IconCell {
                    objectName: "effectMoveDown_" + root.index
                    iconSource: "action_down.svg"
                    tip: qsTranslate("TransformParameterPanel", "Move Down")
                    enabled: root.index < root.totalCount - 1
                    onClicked: MainWindow.moveSelectedEffect(root.index, 1)
                }
                IconCell {
                    objectName: "effectRemove_" + root.index
                    iconSource: "action_remove.svg"
                    tip: qsTranslate("RubyFuriganaGroup", "Remove")
                    onClicked: MainWindow.removeSelectedEffect(root.index)
                }
            }
        }

        // Shadow offset pad row
        Item {
            visible: root.effectType === "shadow"
            width: parent.width
            height: Theme.space10 * 2 - Theme.space2

            ShadowOffsetPad {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                id: shadowPad
                objectName: "effectParamOffsetPad_" + root.index
                width: Theme.space10 * 2 - Theme.space2
                height: Theme.space10 * 2 - Theme.space2
                tip: qsTranslate("ShadowEffectCard", "Drag to set shadow angle")
                angle: root.effectData.angle !== undefined ? root.effectData.angle : 0
                distance: root.effectData.distance !== undefined
                    ? root.effectData.distance : 0
                onAngleDistanceEdited: function(angle, distance) {
                    MainWindow.setSelectedEffectParam(root.index, "angle", angle)
                    MainWindow.setSelectedEffectParam(root.index, "distance", distance)
                }
            }

            Flow {
                anchors.left: shadowPad.right
                anchors.leftMargin: Theme.space2
                anchors.right: parent.right
                anchors.top: parent.top
                spacing: Theme.space1

                IconNumeric {
                    adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                    objectName: root.effectType === "shadow"
                        ? "effectParamAngle_" + root.index : ""
                    iconSource: "param_angle.svg"
                    tip: qsTranslate("ShadowEffectCard", "Angle")
                    value: root.effectData.angle !== undefined ? root.effectData.angle : 0
                    decimals: 0
                    suffix: "°"
                    dragScale: 1
                    wrap360: true
                    onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "angle", value ) }
                }
                IconNumeric {
                    adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                    objectName: "effectParamDistance_" + root.index
                    iconSource: "param_distance.svg"
                    tip: qsTranslate("ShadowEffectCard", "Distance")
                    value: root.effectData.distance !== undefined
                        ? root.effectData.distance : 0
                    decimals: 2
                    dragScale: 0.02
                    minimum: 0
                    maximum: 10
                    onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "distance", value ) }
                }
                IconNumeric {
                    adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                    objectName: "effectParamBlur_" + root.index
                    iconSource: "param_blur.svg"
                    tip: qsTranslate("ShadowEffectCard", "Blur")
                    value: root.effectData.blur !== undefined ? root.effectData.blur : 0
                    decimals: 2
                    dragScale: 0.02
                    minimum: 0
                    maximum: 10
                    onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "blur", value ) }
                }
                IconNumeric {
                    adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                    objectName: root.effectType === "shadow"
                        ? "effectParamSpread_" + root.index : ""
                    iconSource: "param_spread.svg"
                    tip: qsTranslate("ShadowEffectCard", "Spread")
                    value: root.effectData.spread !== undefined ? root.effectData.spread : 0
                    decimals: 2
                    dragScale: 0.02
                    minimum: 0
                    maximum: 10
                    onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "spread", value ) }
                }
                IconNumeric {
                    adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                    objectName: root.effectType === "shadow"
                        ? "effectParamOpacity_" + root.index : ""
                    iconSource: "param_opacity.svg"
                    tip: qsTranslate("ShadowEffectCard", "Opacity")
                    value: Math.round((root.effectData.opacity ?? 1) * 100)
                    decimals: 0
                    dragScale: 0.4
                    minimum: 0
                    maximum: 100
                    suffix: "%"
                    onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "opacity", value / 100 ) }
                }
            }
        }

        // Glow units row
        Flow {
            visible: root.effectType === "glow"
            width: parent.width
            spacing: Theme.space1

            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                objectName: "effectParamSize_" + root.index
                iconSource: "param_size.svg"
                tip: qsTranslate("GlowEffectCard", "Size")
                value: root.effectData.size !== undefined ? root.effectData.size : 0
                decimals: 2
                dragScale: 0.02
                minimum: 0
                maximum: 10
                onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "size", value ) }
            }
            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                objectName: root.effectType === "glow"
                    ? "effectParamSpread_" + root.index : ""
                iconSource: "param_spread.svg"
                tip: qsTranslate("GlowEffectCard", "Spread")
                value: root.effectData.spread !== undefined ? root.effectData.spread : 0
                decimals: 2
                dragScale: 0.02
                minimum: 0
                maximum: 10
                onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "spread", value ) }
            }
            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                objectName: root.effectType === "glow"
                    ? "effectParamOpacity_" + root.index : ""
                iconSource: "param_opacity.svg"
                tip: qsTranslate("GlowEffectCard", "Opacity")
                value: Math.round((root.effectData.opacity ?? 1) * 100)
                decimals: 0
                dragScale: 0.4
                minimum: 0
                maximum: 100
                suffix: "%"
                onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "opacity", value / 100 ) }
            }
        }

        // Gradient units row
        Flow {
            visible: root.effectType === "text_fill"
            width: parent.width
            spacing: Theme.space1

            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                objectName: root.effectType === "text_fill"
                    ? "effectParamAngle_" + root.index : ""
                iconSource: "param_angle.svg"
                tip: qsTranslate("ShadowEffectCard", "Angle")
                value: root.effectData.angle !== undefined ? root.effectData.angle : 0
                decimals: 0
                suffix: "°"
                dragScale: 1
                wrap360: true
                onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "angle", value ) }
            }
            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                objectName: "effectParamScale_" + root.index
                iconSource: "param_scale.svg"
                tip: qsTranslate("InlineLinearGradientEditor", "Scale")
                value: root.effectData.scale !== undefined ? root.effectData.scale : 1
                decimals: 2
                dragScale: 0.02
                minimum: 0.1
                maximum: 4
                onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "scale", value ) }
            }
            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                objectName: root.effectType === "text_fill"
                    ? "effectParamOpacity_" + root.index : ""
                iconSource: "param_opacity.svg"
                tip: qsTranslate("TextFillEffectCard", "Opacity")
                value: Math.round((root.effectData.opacity ?? 1) * 100)
                decimals: 0
                dragScale: 0.4
                minimum: 0
                maximum: 100
                suffix: "%"
                onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, "opacity", value / 100 ) }
            }
        }

        // Filter parameter flow
        Flow {
            visible: root.effectType === "filter"
            width: parent.width
            spacing: Theme.space1

            Repeater {
                model: root.effectData.paramSpecs || []

                delegate: Item {
                    id: paramDelegate
                    required property var modelData

                    width: paramDelegate.modelData.kind === "choice"
                           ? choiceRow.width
                           : unitControl.width
                    height: Theme.space6

                    readonly property var spec: paramDelegate.modelData
                    readonly property var currentValue: root.param(
                        paramDelegate.spec.key, paramDelegate.spec.default
                    )

                    Row {
                        id: choiceRow
                        visible: paramDelegate.spec.kind === "choice"
                        width: childrenRect.width
                        spacing: Theme.space1

                        Row {
                            visible: paramDelegate.spec.key === "mode"
                            spacing: Theme.space1

                            IconCell {
                                objectName: "effectParam_" + paramDelegate.spec.key
                                    + "_" + root.index + "_0"
                                iconSource: "diagram_filter_monochrome.svg"
                                iconSize: Theme.space6
                                tip: paramDelegate.spec.choices.length > 0
                                    ? String(paramDelegate.spec.choices[0][0]) : ""
                                selected: root.filterChoiceIndex(
                                    paramDelegate.spec, paramDelegate.currentValue
                                ) === 0
                                onClicked: MainWindow.setSelectedEffectParam(
                                    root.index,
                                    paramDelegate.spec.key,
                                    paramDelegate.spec.choices[0][1]
                                )
                            }
                            IconCell {
                                objectName: "effectParam_" + paramDelegate.spec.key
                                    + "_" + root.index + "_1"
                                iconSource: "diagram_filter_color.svg"
                                iconSize: Theme.space6
                                tip: paramDelegate.spec.choices.length > 1
                                    ? String(paramDelegate.spec.choices[1][0]) : ""
                                selected: root.filterChoiceIndex(
                                    paramDelegate.spec, paramDelegate.currentValue
                                ) === 1
                                onClicked: MainWindow.setSelectedEffectParam(
                                    root.index,
                                    paramDelegate.spec.key,
                                    paramDelegate.spec.choices[1][1]
                                )
                            }
                        }

                        MiniCombo {
                            visible: paramDelegate.spec.key !== "mode"
                            width: Theme.space10 * 2
                            tip: String(paramDelegate.spec.label || "")
                            options: (paramDelegate.spec.choices || []).map(
                                function(choice) { return String(choice[0]) }
                            )
                            selectedIndex: root.filterChoiceIndex(
                                paramDelegate.spec, paramDelegate.currentValue
                            )
                            onActivated: function(index) {
                                var choices = paramDelegate.spec.choices || []
                                if (index >= 0 && index < choices.length)
                                    MainWindow.setSelectedEffectParam(
                                        root.index,
                                        paramDelegate.spec.key,
                                        choices[index][1]
                                    )
                            }
                        }
                    }

                    IconNumeric {
                        adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                        id: unitControl
                        visible: paramDelegate.spec.kind !== "choice"
                        objectName: "effectParam_" + paramDelegate.spec.key
                            + "_" + root.index
                        iconSource: root.filterParamIcon(paramDelegate.spec.key)
                        tip: String(paramDelegate.spec.label || paramDelegate.spec.key || "")
                        value: root.filterParamDisplay(
                            paramDelegate.spec, paramDelegate.currentValue
                        )
                        decimals: paramDelegate.spec.decimals !== undefined
                            ? Number(paramDelegate.spec.decimals) : 1
                        dragScale: root.filterParamScale(paramDelegate.spec)
                        minimum: paramDelegate.spec.minimum !== undefined
                            ? Number(paramDelegate.spec.minimum)
                                * Number(paramDelegate.spec.displayFactor || 1)
                            : -100000
                        maximum: paramDelegate.spec.maximum !== undefined
                            ? Number(paramDelegate.spec.maximum)
                                * Number(paramDelegate.spec.displayFactor || 1)
                            : 100000
                        suffix: String(paramDelegate.spec.suffix || "")
                        onValueEdited: function(value) { MainWindow.setSelectedEffectParam( root.index, paramDelegate.spec.key, paramDelegate.spec.kind === "int" ? Math.round(value / Number(paramDelegate.spec.displayFactor || 1)) : value / Number(paramDelegate.spec.displayFactor || 1) ) }
                    }
                }
            }
        }
    }
}
