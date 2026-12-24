pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../../components" as Shared

// Text appearance popup (legacy rail_transform / Text Appearance dock with
// Effects and Transforms tabs).
//
// Effects tab keeps the existing per-run rich_text stroke/shadow writers and
// adds a real editor for the block-level FontFormat text_effects stack
// (stroke / shadow / glow / gradient fill / hollow / overall opacity).
// Transforms tab edits blk.text_transform (projective/bend/sine/grid) and
// glyph_slant_angle, both rendered by ui_qml/block_text_renderer.py.
Item {
    id: root

    objectName: "appearancePanel"
    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property bool wholeBlock: selectedText.length === 0
    property int initialPage: 0 // 0 = Effects, 1 = Transforms
    property int currentPage: initialPage
    property string statusMessage: ""

    property string strokeWidth: "2"
    property string strokeColor: "#000000"
    property string shadowDx: "2"
    property string shadowDy: "2"
    property string shadowBlur: "2"
    property string shadowColor: "#000000"

    implicitHeight: contentColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    TextPanelOps {
        id: ops
    }

    function numberFieldValue(text, fallback) {
        var value = parseFloat(String(text))
        return isFinite(value) ? value : fallback
    }

    function fmtNumber(value, fallback) {
        var n = Number(value)
        if (!isFinite(n))
            n = isFinite(fallback) ? Number(fallback) : 0
        return String(Math.round(n * 1000) / 1000)
    }

    function validCssColor(value) {
        var text = String(value || "").trim()
        if (text.length === 0) return false
        if (/^#[0-9a-fA-F]{3}$/.test(text) || /^#[0-9a-fA-F]{4}$/.test(text)
                || /^#[0-9a-fA-F]{6}$/.test(text) || /^#[0-9a-fA-F]{8}$/.test(text))
            return true
        if (/^rgba?\([^)]*\)$/i.test(text)) return true
        return /^[a-zA-Z]+$/.test(text)
    }

    function effectTitle(effectType) {
        if (effectType === "stroke")
            return qsTranslate("StrokeEffectCard", "Stroke")
        if (effectType === "shadow")
            return qsTranslate("ShadowEffectCard", "Shadow")
        if (effectType === "glow")
            return qsTranslate("GlowEffectCard", "Glow")
        if (effectType === "text_fill")
            return qsTranslate("TextFillEffectCard", "Gradient")
        return String(effectType || "")
    }

    function transformTitle(transformType) {
        if (transformType === "projective")
            return qsTranslate("TextTransformPanel", "Scale / Slant / 3D")
        if (transformType === "bend")
            return qsTranslate("TextTransformPanel", "Bend")
        if (transformType === "sine")
            return qsTranslate("TextTransformPanel", "Sine Wave")
        if (transformType === "grid")
            return qsTranslate("TextTransformPanel", "Grid")
        return String(transformType || "")
    }

    readonly property var blendModeIds: [
        "normal", "darken", "multiply", "color_burn", "linear_burn",
        "darker_color", "lighten", "screen", "color_dodge", "linear_dodge",
        "lighter_color"
    ]
    readonly property var blendModeLabels: [
        "Normal", "Darken", "Multiply", "Color Burn", "Linear Burn",
        "Darker Color", "Lighten", "Screen", "Color Dodge", "Linear Dodge",
        "Lighter Color"
    ]

    function filterParamText(spec, value) {
        if (!spec)
            return ""
        var resolved = value === undefined ? spec.default : value
        if (spec.kind === "bool")
            return (resolved === true || resolved === 1 || resolved === "1") ? "1" : "0"
        var factor = Number(spec.displayFactor || 1)
        return root.fmtNumber(Number(resolved) * factor, spec.default)
    }

    function filterParamValue(spec, text) {
        if (!spec)
            return 0
        var factor = Number(spec.displayFactor || 1)
        var value = root.numberFieldValue(text, spec.default) / (factor || 1)
        if (spec.kind === "int")
            value = Math.round(value)
        return value
    }

    function filterChoiceIndex(spec, value) {
        var choices = (spec && spec.choices) ? spec.choices : []
        var resolved = value === undefined && spec ? spec.default : value
        for (var i = 0; i < choices.length; ++i) {
            if (choices[i][1] === resolved)
                return i
        }
        return 0
    }

    function applyRichStyle(styleText, wholeBlock) {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return false
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var whole = wholeBlock || !block.primary
            var start = whole ? 0 : root.selectionStart
            var end = whole ? 0 : root.selectionEnd
            var result = ops.applyStyleSpan(
                block.richText,
                block.translation,
                start,
                end,
                styleText,
                whole
            )
            if (!result.ok) {
                root.statusMessage = result.message
                return false
            }
            out.push(result.html)
        }
        return MainWindow.setSelectedRichTextList(out)
    }

    function applyStroke() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var width = root.numberFieldValue(root.strokeWidth, -1)
        if (width <= 0) {
            root.statusMessage = qsTranslate("TextPanel", "Enter a positive stroke width")
            return
        }
        if (!root.validCssColor(root.strokeColor)) {
            root.statusMessage = qsTranslate("TextPanel", "Enter a valid CSS color (e.g. #000000)")
            return
        }
        var style = "-webkit-text-stroke: " + width + "px " + root.strokeColor.trim() + ";"
        if (root.applyRichStyle(style, root.wholeBlock))
            root.statusMessage = qsTranslate("TextPanel", "Stroke applied")
    }

    function applyShadow() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var dx = root.numberFieldValue(root.shadowDx, 0)
        var dy = root.numberFieldValue(root.shadowDy, 0)
        var blur = root.numberFieldValue(root.shadowBlur, 0)
        if (blur < 0) {
            root.statusMessage = qsTranslate("TextPanel", "Shadow blur cannot be negative")
            return
        }
        if (!root.validCssColor(root.shadowColor)) {
            root.statusMessage = qsTranslate("TextPanel", "Enter a valid CSS color (e.g. #000000)")
            return
        }
        var style = "text-shadow: " + dx + "px " + dy + "px " + blur + "px "
            + root.shadowColor.trim() + ";"
        if (root.applyRichStyle(style, root.wholeBlock))
            root.statusMessage = qsTranslate("TextPanel", "Shadow applied")
    }

    function removeEffect(which) {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        var changed = false
        for (var i = 0; i < blocks.length; ++i) {
            var before = blocks[i].richText
            var after = ops.removeEffectStyles(before, which)
            if (after !== before)
                changed = true
            out.push(after)
        }
        if (!changed) {
            root.statusMessage = qsTranslate("TextPanel", "No matching effect found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Effect removed")
    }

    function setEffectNumber(index, param, text, fallback) {
        var value = root.numberFieldValue(text, fallback)
        MainWindow.setSelectedEffectParam(index, param, value)
    }

    function setEffectPercent(index, text) {
        var percent = root.numberFieldValue(text, 100)
        MainWindow.setSelectedEffectParam(index, "opacity", Math.max(0, Math.min(100, percent)) / 100)
    }

    function setTransformNumber(index, param, text, fallback, isInt) {
        var value = root.numberFieldValue(text, fallback)
        if (isInt)
            value = Math.round(value)
        MainWindow.setSelectedTransformParam(index, param, value)
    }

    ColumnLayout {
        id: contentColumn
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space1

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "appearanceEffectsTab"
                text: qsTranslate("FontFormatPanel", "Text Effects")
                variant: "ghost"
                selected: root.currentPage === 0
                onClicked: root.currentPage = 0
            }
            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "appearanceTransformTab"
                text: qsTranslate("TextTransformPanel", "Scale / Slant / 3D")
                variant: "ghost"
                selected: root.currentPage === 1
                onClicked: root.currentPage = 1
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.border
        }

        // ── Effects tab ────────────────────────────────────────────────
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.currentPage === 0
            spacing: Theme.space2

            Text {
                Layout.fillWidth: true
                visible: MainWindow.selectedBlockCount === 0
                text: qsTranslate("TextPanel", "Select a text block first")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    text: qsTranslate("TextPanel", "Scope")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppComboBox {
                    id: scopeCombo
                    objectName: "appearanceScopeCombo"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    model: [
                        qsTranslate("TextPanel", "Selection"),
                        qsTranslate("TextPanel", "Whole block")
                    ]
                    currentIndex: root.wholeBlock ? 1 : 0
                    onActivated: function(index) {
                        root.wholeBlock = index === 1
                    }
                }
            }

            // Per-run rich_text stroke / shadow (kept compatible with older popup).
            Text {
                text: qsTranslate("TextPanel", "Stroke")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    text: qsTranslate("TextPanel", "Width")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.preferredWidth: Theme.space10 * 2
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "strokeWidthField"
                    fieldValue: root.strokeWidth
                    onEdited: function(newValue) {
                        root.strokeWidth = newValue
                    }
                }
                Text {
                    text: qsTranslate("TextPanel", "Color")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "strokeColorField"
                    fieldValue: root.strokeColor
                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                    onEdited: function(newValue) {
                        root.strokeColor = newValue
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "applyStrokeButton"
                    text: qsTranslate("TextPanel", "Apply Stroke")
                    variant: "primary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: root.applyStroke()
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "removeStrokeButton"
                    text: qsTranslate("TextPanel", "Remove Stroke")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: root.removeEffect("stroke")
                }
            }

            Text {
                text: qsTranslate("TextPanel", "Shadow")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space1

                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "shadowDxField"
                    fieldValue: root.shadowDx
                    placeholderText: qsTranslate("TextPanel", "X")
                    onEdited: function(newValue) {
                        root.shadowDx = newValue
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "shadowDyField"
                    fieldValue: root.shadowDy
                    placeholderText: qsTranslate("TextPanel", "Y")
                    onEdited: function(newValue) {
                        root.shadowDy = newValue
                    }
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "shadowBlurField"
                    fieldValue: root.shadowBlur
                    placeholderText: qsTranslate("TextPanel", "Blur")
                    onEdited: function(newValue) {
                        root.shadowBlur = newValue
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    text: qsTranslate("TextPanel", "Color")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "shadowColorField"
                    fieldValue: root.shadowColor
                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                    onEdited: function(newValue) {
                        root.shadowColor = newValue
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "applyShadowButton"
                    text: qsTranslate("TextPanel", "Apply Shadow")
                    variant: "primary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: root.applyShadow()
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "removeShadowButton"
                    text: qsTranslate("TextPanel", "Remove Shadow")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: root.removeEffect("shadow")
                }
            }

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "removeAllEffectsButton"
                text: qsTranslate("TextPanel", "Remove All Effects")
                variant: "secondary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: root.removeEffect("all")
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            // Block-level text_effects stack.
            Text {
                Layout.fillWidth: true
                text: qsTranslate("FontFormatPanel", "Text Effects")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    text: qsTranslate("TextEffectPanel", "Opacity")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "overallOpacityField"
                    fieldValue: String(Math.round(MainWindow.selectedOverallOpacity * 100))
                    onEdited: function(newValue) {
                        var percent = root.numberFieldValue(newValue, 100)
                        MainWindow.setSelectedOverallOpacity(Math.max(0, Math.min(100, percent)) / 100)
                    }
                }
                Text {
                    text: "%"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textMuted
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                rowSpacing: Theme.space1
                columnSpacing: Theme.space1

                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addStrokeEffectButton"
                    text: qsTranslate("StrokeEffectCard", "Stroke")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedEffect("stroke")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addShadowEffectButton"
                    text: qsTranslate("ShadowEffectCard", "Shadow")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedEffect("shadow")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addGlowEffectButton"
                    text: qsTranslate("GlowEffectCard", "Glow")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedEffect("glow")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addGradientEffectButton"
                    text: qsTranslate("TextFillEffectCard", "Gradient")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedEffect("text_fill")
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Shared.AppComboBox {
                    id: addFilterCombo
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addFilterCombo"
                    model: MainWindow.filterDefinitions.map(function(item) { return item.name })
                    currentIndex: 0
                }
                Shared.AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addFilterEffectButton"
                    text: qsTranslate("TextEffectPanel", "Add Filter")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                        && MainWindow.filterDefinitions.length > 0
                    onClicked: {
                        var definitions = MainWindow.filterDefinitions
                        var index = Math.max(0, Math.min(definitions.length - 1, addFilterCombo.currentIndex))
                        if (definitions.length > 0)
                            MainWindow.addSelectedEffect(definitions[index].filterId)
                    }
                }
            }

            Shared.AppButton {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                objectName: "toggleHollowEffectButton"
                text: MainWindow.selectedHollowEnabled
                    ? qsTranslate("TextEffectPanel", "Disable Hollow")
                    : qsTranslate("TextEffectPanel", "Enable Hollow")
                variant: "secondary"
                enabled: MainWindow.selectedBlockCount > 0
                onClicked: MainWindow.setSelectedHollowEnabled(!MainWindow.selectedHollowEnabled)
            }

            Repeater {
                model: MainWindow.selectedEffects

                Rectangle {
                    id: effectCard
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: effectColumn.implicitHeight + 2 * Theme.space2
                    Component.onCompleted: syncCombos()
                    onModelDataChanged: syncCombos()
                    function syncCombos() {
                        if (modelData.effectType === "stroke")
                            strokePositionCombo.syncFromModel()
                        else if (modelData.effectType === "shadow")
                            shadowTypeCombo.syncFromModel()
                        else if (modelData.effectType === "glow")
                            glowTypeCombo.syncFromModel()
                        if (modelData.blendMode !== undefined)
                            blendModeCombo.syncFromModel()
                    }
                    color: Theme.bgRecessed
                    radius: Theme.radiusSm

                    ColumnLayout {
                        id: effectColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: Theme.space2
                        spacing: Theme.space1

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space1

                            Text {
                                Layout.fillWidth: true
                                text: effectCard.modelData.effectType === "filter"
                                    ? String(effectCard.modelData.filterName || effectCard.modelData.filterId || "")
                                    : (effectCard.modelData.effectType === "image"
                                        ? qsTranslate("TextPanel", "Image")
                                        : root.effectTitle(effectCard.modelData.effectType))
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            Shared.AppCheckBox {
                                objectName: "effectEnabled_" + effectCard.modelData.index
                                checked: !!effectCard.modelData.enabled
                                onToggled: MainWindow.setSelectedEffectEnabled(effectCard.modelData.index, checked)
                            }
                            Shared.AppButton {
                                Layout.preferredWidth: Theme.controlHeightSm
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: "^"
                                tip: qsTranslate("TransformParameterPanel", "Move Up")
                                variant: "ghost"
                                enabled: effectCard.modelData.index > 0
                                onClicked: MainWindow.moveSelectedEffect(effectCard.modelData.index, -1)
                            }
                            Shared.AppButton {
                                Layout.preferredWidth: Theme.controlHeightSm
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: "v"
                                tip: qsTranslate("TransformParameterPanel", "Move Down")
                                variant: "ghost"
                                enabled: effectCard.modelData.index < MainWindow.selectedEffects.length - 1
                                onClicked: MainWindow.moveSelectedEffect(effectCard.modelData.index, 1)
                            }
                            Shared.AppButton {
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: qsTranslate("RubyFuriganaGroup", "Remove")
                                variant: "secondary"
                                onClicked: MainWindow.removeSelectedEffect(effectCard.modelData.index)
                            }
                        }

                        // Shared blend-mode selector (stroke/shadow/glow/text_fill).
                        RowLayout {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.blendMode !== undefined
                            spacing: Theme.space1

                            Text {
                                text: qsTranslate("TextEffectPanel", "Blend Mode")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                            }
                            Shared.AppComboBox {
                                id: blendModeCombo
                                Layout.fillWidth: true
                                Layout.preferredHeight: Theme.controlHeightSm
                                objectName: "effectBlendMode_" + effectCard.modelData.index
                                model: root.blendModeLabels
                                function syncFromModel() {
                                    var mode = String(effectCard.modelData.blendMode || "normal")
                                    var index = root.blendModeIds.indexOf(mode)
                                    currentIndex = index >= 0 ? index : 0
                                }
                                Component.onCompleted: syncFromModel()
                                onActivated: function(index) {
                                    if (index >= 0 && index < root.blendModeIds.length)
                                        MainWindow.setSelectedEffectParam(
                                            effectCard.modelData.index,
                                            "blend_mode",
                                            root.blendModeIds[index]
                                        )
                                }
                            }
                        }

                        // Stroke card
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.effectType === "stroke"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text {
                                    text: qsTranslate("StrokeEffectCard", "Width")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textSecondary
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    objectName: "effectParamWidth_" + effectCard.modelData.index
                                    fieldValue: root.fmtNumber(effectCard.modelData.width)
                                    onEdited: function(newValue) {
                                        root.setEffectNumber(effectCard.modelData.index, "width", newValue, 0)
                                    }
                                }
                                Text {
                                    text: qsTranslate("StrokeEffectCard", "Opacity")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textSecondary
                                }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 2
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    objectName: "effectParamOpacity_" + effectCard.modelData.index
                                    fieldValue: String(Math.round((effectCard.modelData.opacity ?? 1) * 100))
                                    onEdited: function(newValue) {
                                        root.setEffectPercent(effectCard.modelData.index, newValue)
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Shared.AppComboBox {
                                    id: strokePositionCombo
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: [
                                        qsTranslate("StrokeEffectCard", "Inside"),
                                        qsTranslate("StrokeEffectCard", "Center"),
                                        qsTranslate("StrokeEffectCard", "Outside")
                                    ]
                                    function syncFromModel() {
                                        var p = effectCard.modelData.position
                                        currentIndex = p === "inside" ? 0 : (p === "center" ? 1 : 2)
                                    }
                                    Component.onCompleted: syncFromModel()
                                    onActivated: function(index) {
                                        MainWindow.setSelectedEffectParam(
                                            effectCard.modelData.index,
                                            "position",
                                            index === 0 ? "inside" : (index === 1 ? "center" : "outside")
                                        )
                                    }
                                }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 3
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    objectName: "effectParamColor_" + effectCard.modelData.index
                                    fieldValue: effectCard.modelData.color ?? ""
                                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                                    onEdited: function(newValue) {
                                        MainWindow.setSelectedEffectParam(effectCard.modelData.index, "color", newValue)
                                    }
                                }
                            }
                        }

                        // Shadow card
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.effectType === "shadow"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text {
                                    text: qsTranslate("ShadowEffectCard", "Shadow Type")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textSecondary
                                }
                                Shared.AppComboBox {
                                    id: shadowTypeCombo
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: [
                                        qsTranslate("ShadowEffectCard", "Drop"),
                                        qsTranslate("ShadowEffectCard", "Inner"),
                                        qsTranslate("ShadowEffectCard", "Long / Extrude")
                                    ]
                                    function syncFromModel() {
                                        var t = effectCard.modelData.shadowType
                                        currentIndex = t === "inner" ? 1 : (t === "long" ? 2 : 0)
                                    }
                                    Component.onCompleted: syncFromModel()
                                    onActivated: function(index) {
                                        MainWindow.setSelectedEffectParam(
                                            effectCard.modelData.index,
                                            "shadow_type",
                                            index === 1 ? "inner" : (index === 2 ? "long" : "drop")
                                        )
                                    }
                                }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 3
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    objectName: "effectParamColor_" + effectCard.modelData.index
                                    fieldValue: effectCard.modelData.color ?? ""
                                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                                    onEdited: function(newValue) {
                                        MainWindow.setSelectedEffectParam(effectCard.modelData.index, "color", newValue)
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("ShadowEffectCard", "Angle"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.angle)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "angle", v, 0) }
                                }
                                Text { text: qsTranslate("ShadowEffectCard", "Distance"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.distance)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "distance", v, 0) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("ShadowEffectCard", "Blur"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.blur)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "blur", v, 0) }
                                }
                                Text { text: qsTranslate("ShadowEffectCard", "Spread"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.spread)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "spread", v, 0) }
                                }
                                Text { text: qsTranslate("ShadowEffectCard", "Opacity"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 2; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: String(Math.round((effectCard.modelData.opacity ?? 1) * 100))
                                    onEdited: function(v) { root.setEffectPercent(effectCard.modelData.index, v) }
                                }
                            }
                        }

                        // Glow card
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.effectType === "glow"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("GlowEffectCard", "Glow Type"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppComboBox {
                                    id: glowTypeCombo
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: [
                                        qsTranslate("GlowEffectCard", "Outer"),
                                        qsTranslate("GlowEffectCard", "Inner")
                                    ]
                                    function syncFromModel() {
                                        currentIndex = effectCard.modelData.glowType === "inner" ? 1 : 0
                                    }
                                    Component.onCompleted: syncFromModel()
                                    onActivated: function(index) {
                                        MainWindow.setSelectedEffectParam(
                                            effectCard.modelData.index,
                                            "glow_type",
                                            index === 1 ? "inner" : "outer"
                                        )
                                    }
                                }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 3; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: effectCard.modelData.color ?? ""
                                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                                    onEdited: function(v) { MainWindow.setSelectedEffectParam(effectCard.modelData.index, "color", v) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("GlowEffectCard", "Size"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.size)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "size", v, 0) }
                                }
                                Text { text: qsTranslate("GlowEffectCard", "Spread"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.spread)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "spread", v, 0) }
                                }
                                Text { text: qsTranslate("GlowEffectCard", "Opacity"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 2; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: String(Math.round((effectCard.modelData.opacity ?? 1) * 100))
                                    onEdited: function(v) { root.setEffectPercent(effectCard.modelData.index, v) }
                                }
                            }
                        }

                        // Gradient fill card
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.effectType === "text_fill"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: "A"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: effectCard.modelData.startColor ?? ""
                                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                                    onEdited: function(v) { MainWindow.setSelectedEffectParam(effectCard.modelData.index, "start_color", v) }
                                }
                                Text { text: "B"; font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: effectCard.modelData.endColor ?? ""
                                    placeholderText: qsTranslate("TextPanel", "#RRGGBB")
                                    onEdited: function(v) { MainWindow.setSelectedEffectParam(effectCard.modelData.index, "end_color", v) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("ShadowEffectCard", "Angle"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.angle)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "angle", v, 0) }
                                }
                                Text { text: qsTranslate("InlineLinearGradientEditor", "Scale"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(effectCard.modelData.scale, 1)
                                    onEdited: function(v) { root.setEffectNumber(effectCard.modelData.index, "scale", v, 1) }
                                }
                                Text { text: qsTranslate("TextFillEffectCard", "Opacity"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.preferredWidth: Theme.space10 * 2; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: String(Math.round((effectCard.modelData.opacity ?? 1) * 100))
                                    onEdited: function(v) { root.setEffectPercent(effectCard.modelData.index, v) }
                                }
                            }
                        }

                        // Filter card
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.effectType === "filter"
                            spacing: Theme.space1

                            Repeater {
                                model: effectCard.modelData.paramSpecs || []

                                delegate: RowLayout {
                                    id: filterParamRow
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: Theme.space1

                                    Text {
                                        Layout.preferredWidth: Theme.space10 * 2
                                        text: String(filterParamRow.modelData.label || filterParamRow.modelData.key || "")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textSecondary
                                        elide: Text.ElideRight
                                    }
                                    Shared.AppComboBox {
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: Theme.controlHeightSm
                                        visible: filterParamRow.modelData.kind === "choice"
                                        model: (filterParamRow.modelData.choices || []).map(function(choice) { return choice[0] })
                                        currentIndex: root.filterChoiceIndex(
                                            filterParamRow.modelData,
                                            effectCard.modelData.params
                                                ? effectCard.modelData.params[filterParamRow.modelData.key]
                                                : undefined
                                        )
                                        onActivated: function(index) {
                                            var choices = filterParamRow.modelData.choices || []
                                            if (index >= 0 && index < choices.length)
                                                MainWindow.setSelectedEffectParam(
                                                    effectCard.modelData.index,
                                                    filterParamRow.modelData.key,
                                                    choices[index][1]
                                                )
                                        }
                                    }
                                    Shared.AppTextField {
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: Theme.controlHeightSm
                                        visible: filterParamRow.modelData.kind !== "choice"
                                        fieldValue: root.filterParamText(
                                            filterParamRow.modelData,
                                            effectCard.modelData.params
                                                ? effectCard.modelData.params[filterParamRow.modelData.key]
                                                : undefined
                                        )
                                        onEdited: function(newValue) {
                                            MainWindow.setSelectedEffectParam(
                                                effectCard.modelData.index,
                                                filterParamRow.modelData.key,
                                                root.filterParamValue(filterParamRow.modelData, newValue)
                                            )
                                        }
                                    }
                                    Text {
                                        visible: filterParamRow.modelData.suffix !== undefined
                                            && String(filterParamRow.modelData.suffix || "").length > 0
                                        text: String(filterParamRow.modelData.suffix || "")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textMuted
                                    }
                                }
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            visible: effectCard.modelData.effectType !== "stroke"
                                && effectCard.modelData.effectType !== "shadow"
                                && effectCard.modelData.effectType !== "glow"
                                && effectCard.modelData.effectType !== "text_fill"
                                && effectCard.modelData.effectType !== "hollow"
                                && effectCard.modelData.effectType !== "filter"
                            text: effectCard.modelData.effectType === "image"
                                ? (effectCard.modelData.asset
                                    ? String(effectCard.modelData.mode || "foreground")
                                    : qsTranslate("TextPanel", "Unsupported"))
                                : qsTranslate("TextPanel", "Unsupported")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textMuted
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                text: qsTranslate("TextPanel", "Stroke: ")
                    + (ops.hasDeclarationKind(MainWindow.selectedRichText, "stroke")
                       ? qsTranslate("TextPanel", "present") : qsTranslate("TextPanel", "none"))
                    + qsTranslate("TextPanel", " · Shadow: ")
                    + (ops.hasDeclarationKind(MainWindow.selectedRichText, "shadow")
                       ? qsTranslate("TextPanel", "present") : qsTranslate("TextPanel", "none"))
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
            }
        }

        // ── Transforms tab ─────────────────────────────────────────────
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.currentPage === 1
            spacing: Theme.space2

            Text {
                Layout.fillWidth: true
                visible: MainWindow.selectedBlockCount === 0
                text: qsTranslate("TextPanel", "Select a text block first")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
            }

            Text {
                Layout.fillWidth: true
                visible: MainWindow.selectedBlockCount > 0
                text: qsTranslate("TextPanel", "Block rotation (read-only): ")
                    + MainWindow.blockAngle(MainWindow.selectedBlockId).toFixed(1) + "°"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    text: qsTranslate("TextTransformPanel", "Glyph Slant")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                Shared.AppTextField {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "glyphSlantField"
                    fieldValue: root.fmtNumber(MainWindow.selectedGlyphSlant)
                    onEdited: function(v) {
                        MainWindow.setSelectedGlyphSlant(root.numberFieldValue(v, 0))
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                rowSpacing: Theme.space1
                columnSpacing: Theme.space1

                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addProjectiveTransformButton"
                    text: qsTranslate("TextTransformPanel", "Scale / Slant / 3D")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedTransform("projective")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addBendTransformButton"
                    text: qsTranslate("TextTransformPanel", "Bend")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedTransform("bend")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addSineTransformButton"
                    text: qsTranslate("TextTransformPanel", "Sine Wave")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedTransform("sine")
                }
                Shared.AppButton {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    objectName: "addGridTransformButton"
                    text: qsTranslate("TextTransformPanel", "Grid")
                    variant: "secondary"
                    enabled: MainWindow.selectedBlockCount > 0
                    onClicked: MainWindow.addSelectedTransform("grid")
                }
            }

            Repeater {
                model: MainWindow.selectedTransforms

                Rectangle {
                    id: transformCard
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: transformColumn.implicitHeight + 2 * Theme.space2
                    onModelDataChanged: gridInterpCombo.syncFromModel()
                    color: Theme.bgRecessed
                    radius: Theme.radiusSm
                    border.width: MainWindow.selectedTransformIndex === transformCard.modelData.index ? 1 : 0
                    border.color: Theme.accent

                    MouseArea {
                        anchors.fill: parent
                        acceptedButtons: Qt.LeftButton
                        onClicked: MainWindow.selectTransform(transformCard.modelData.index)
                    }

                    ColumnLayout {
                        id: transformColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: Theme.space2
                        spacing: Theme.space1

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space1

                            Text {
                                Layout.fillWidth: true
                                text: root.transformTitle(transformCard.modelData.transformType)
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }
                            Shared.AppButton {
                                Layout.preferredWidth: Theme.controlHeightSm
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: "^"
                                tip: qsTranslate("TransformParameterPanel", "Move Up")
                                variant: "ghost"
                                enabled: transformCard.modelData.index > 0
                                onClicked: MainWindow.moveSelectedTransform(transformCard.modelData.index, -1)
                            }
                            Shared.AppButton {
                                Layout.preferredWidth: Theme.controlHeightSm
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: "v"
                                tip: qsTranslate("TransformParameterPanel", "Move Down")
                                variant: "ghost"
                                enabled: transformCard.modelData.index < MainWindow.selectedTransforms.length - 1
                                onClicked: MainWindow.moveSelectedTransform(transformCard.modelData.index, 1)
                            }
                            Shared.AppButton {
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: qsTranslate("RubyFuriganaGroup", "Remove")
                                variant: "secondary"
                                onClicked: MainWindow.removeSelectedTransform(transformCard.modelData.index)
                            }
                        }

                        // Projective: scale / slant / planar rotation / perspective.
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: transformCard.modelData.transformType === "projective"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { Layout.preferredWidth: Theme.space10 * 2; text: qsTranslate("TextTransformPanel", "Scale"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Horizontal")
                                    fieldValue: root.fmtNumber(transformCard.modelData.horizontal_scale, 1)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "horizontal_scale", v, 1) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Vertical")
                                    fieldValue: root.fmtNumber(transformCard.modelData.vertical_scale, 1)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "vertical_scale", v, 1) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { Layout.preferredWidth: Theme.space10 * 2; text: qsTranslate("TextTransformPanel", "Slant"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Horizontal")
                                    fieldValue: root.fmtNumber(transformCard.modelData.horizontal_slant)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "horizontal_slant", v, 0) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Vertical")
                                    fieldValue: root.fmtNumber(transformCard.modelData.vertical_slant)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "vertical_slant", v, 0) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { Layout.preferredWidth: Theme.space10 * 2; text: qsTranslate("TextTransformPanel", "Rotation"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "X")
                                    fieldValue: root.fmtNumber(transformCard.modelData.rotation_x)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "rotation_x", v, 0) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Y")
                                    fieldValue: root.fmtNumber(transformCard.modelData.rotation_y)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "rotation_y", v, 0) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Z")
                                    fieldValue: root.fmtNumber(transformCard.modelData.rotation_z)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "rotation_z", v, 0) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("TextTransformPanel", "Perspective"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    fieldValue: root.fmtNumber(transformCard.modelData.perspective)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "perspective", v, 0) }
                                }
                            }
                        }

                        // Bend
                        RowLayout {
                            Layout.fillWidth: true
                            visible: transformCard.modelData.transformType === "bend"
                            spacing: Theme.space1
                            Text { text: qsTranslate("TextTransformPanel", "Amount"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                            Shared.AppTextField {
                                Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                fieldValue: root.fmtNumber(transformCard.modelData.bend)
                                onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "bend", v, 0) }
                            }
                        }

                        // Sine wave
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: transformCard.modelData.transformType === "sine"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { Layout.preferredWidth: Theme.space10 * 2; text: qsTranslate("TextTransformPanel", "Shift"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Horizontal")
                                    fieldValue: root.fmtNumber(transformCard.modelData.phase_x)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "phase_x", v, 0) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Vertical")
                                    fieldValue: root.fmtNumber(transformCard.modelData.phase_y)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "phase_y", v, 0) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { Layout.preferredWidth: Theme.space10 * 2; text: qsTranslate("TextTransformPanel", "Amount"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Horizontal")
                                    fieldValue: root.fmtNumber(transformCard.modelData.amplitude_x)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "amplitude_x", v, 0) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Vertical")
                                    fieldValue: root.fmtNumber(transformCard.modelData.amplitude_y)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "amplitude_y", v, 0) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { Layout.preferredWidth: Theme.space10 * 2; text: qsTranslate("TextTransformPanel", "Divisions"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Horizontal")
                                    fieldValue: root.fmtNumber(transformCard.modelData.frequency_x)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "frequency_x", v, 0, true) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Vertical")
                                    fieldValue: root.fmtNumber(transformCard.modelData.frequency_y)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "frequency_y", v, 0, true) }
                                }
                            }
                        }

                        // Grid
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: transformCard.modelData.transformType === "grid"
                            spacing: Theme.space1
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("TextTransformPanel", "Divisions"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Horizontal")
                                    fieldValue: root.fmtNumber(transformCard.modelData.horizontal_divisions, 1)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "horizontal_divisions", v, 1, true) }
                                }
                                Shared.AppTextField {
                                    Layout.fillWidth: true; Layout.preferredHeight: Theme.controlHeightSm
                                    placeholderText: qsTranslate("TextTransformPanel", "Vertical")
                                    fieldValue: root.fmtNumber(transformCard.modelData.vertical_divisions, 1)
                                    onEdited: function(v) { root.setTransformNumber(transformCard.modelData.index, "vertical_divisions", v, 1, true) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.space1
                                Text { text: qsTranslate("TextTransformPanel", "Interpolation"); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeSmall; color: Theme.textSecondary }
                                Shared.AppComboBox {
                                    id: gridInterpCombo
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    model: [
                                        qsTranslate("TextTransformPanel", "Straight"),
                                        qsTranslate("TextTransformPanel", "Smooth")
                                    ]
                                    function syncFromModel() {
                                        currentIndex = transformCard.modelData.interpolation === "catmull_rom" ? 1 : 0
                                    }
                                    Component.onCompleted: syncFromModel()
                                    onActivated: function(index) {
                                        MainWindow.setSelectedTransformParam(
                                            transformCard.modelData.index,
                                            "interpolation",
                                            index === 1 ? "catmull_rom" : "bilinear"
                                        )
                                    }
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("TextTransformPanel", "Drag the control points on the canvas to edit the grid.")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textMuted
                                wrapMode: Text.Wrap
                            }
                        }

                        // Unknown future transform type
                        Text {
                            Layout.fillWidth: true
                            visible: transformCard.modelData.transformType !== "projective"
                                && transformCard.modelData.transformType !== "bend"
                                && transformCard.modelData.transformType !== "sine"
                                && transformCard.modelData.transformType !== "grid"
                            text: qsTranslate("TextPanel", "Unsupported")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textMuted
                        }
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: root.statusMessage.length > 0
            text: root.statusMessage
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }
    }
}
