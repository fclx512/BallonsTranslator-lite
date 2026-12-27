import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/panels" as Panels
import "."

Item {
    id: root

    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property bool wholeBlock: selectedText.length === 0
    property string statusMessage: ""

    readonly property bool hasSelection: MainWindow.selectedBlockCount > 0
    readonly property bool richScope: !root.wholeBlock && root.selectedText.length > 0
    readonly property bool richStrokePresent: ops.hasDeclarationKind(
        MainWindow.selectedRichText, "stroke"
    )
    readonly property bool richShadowPresent: ops.hasDeclarationKind(
        MainWindow.selectedRichText, "shadow"
    )
    readonly property bool strokeOn: root.richScope
        ? root.richStrokePresent : MainWindow.selectedStrokeEnabled
    readonly property bool shadowOn: root.richScope
        ? root.richShadowPresent : MainWindow.selectedShadowEnabled
    readonly property bool gradientOn: MainWindow.selectedGradientEnabled
    readonly property var stackEffects: {
        var source = MainWindow.selectedEffects
        var out = []
        if (!source)
            return out
        for (var i = 0; i < source.length; ++i) {
            var effect = source[i]
            if (!effect || String(effect.effectType || "") === "hollow")
                continue
            out.push(effect)
        }
        return out
    }

    implicitHeight: content.implicitHeight
    implicitWidth: 480
    width: parent ? parent.width : Theme.space10 * 11

    Panels.TextPanelOps { id: ops }

    onSelectedTextChanged: root.wholeBlock = root.selectedText.length === 0

    function applyRichStyle(styleText) {
        if (MainWindow.selectedBlockCount === 0)
            return false
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var whole = root.wholeBlock || !block.primary
            var start = whole ? 0 : root.selectionStart
            var end = whole ? 0 : root.selectionEnd
            var result = ops.applyStyleSpan(
                block.richText, block.translation, start, end, styleText, whole
            )
            if (!result.ok) {
                root.statusMessage = result.message
                return false
            }
            out.push(result.html)
        }
        return MainWindow.setSelectedRichTextList(out)
    }

    function cssShadowColor(hex, opacity) {
        var text = String(hex || "#000000").trim()
        var match = /^#([0-9a-fA-F]{6})$/.exec(text)
        if (!match)
            return text
        var value = parseInt(match[1], 16)
        var r = (value >> 16) & 255
        var g = (value >> 8) & 255
        var b = value & 255
        var alpha = Math.max(0, Math.min(1, Number(opacity)))
        return "rgba(" + r + ", " + g + ", " + b + ", " + alpha + ")"
    }

    function applyRichStroke() {
        var fontPx = Math.max(1, Number(MainWindow.selectedFontSize))
        var rawWidth = Number(MainWindow.selectedStrokeWidth)
        var width = rawWidth > 0 ? rawWidth * fontPx * 0.5 : 2
        width = Math.round(width * 100) / 100
        var color = String(MainWindow.selectedStrokeColor || "#000000")
        return root.applyRichStyle("-webkit-text-stroke: " + width + "px " + color + ";")
    }

    function applyRichShadow() {
        var fontPx = Math.max(1, Number(MainWindow.selectedFontSize))
        var angle = Number(MainWindow.selectedShadowAngle) * Math.PI / 180
        var rawDist = Number(MainWindow.selectedShadowDistance)
        var dist = rawDist > 0 ? rawDist * fontPx : Math.max(2, fontPx * 0.12)
        var dx = Math.round(Math.cos(angle) * dist * 100) / 100
        var dy = Math.round(Math.sin(angle) * dist * 100) / 100
        var rawBlur = Number(MainWindow.selectedShadowBlur)
        var blur = Math.max(0, Math.round((rawBlur > 0 ? rawBlur * fontPx : 2) * 100) / 100)
        var color = root.cssShadowColor(
            MainWindow.selectedShadowColor, MainWindow.selectedShadowOpacity
        )
        return root.applyRichStyle("text-shadow: " + dx + "px " + dy + "px " + blur + "px " + color + ";")
    }

    function removeRichStyles(which) {
        if (MainWindow.selectedBlockCount === 0)
            return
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
        if (changed)
            MainWindow.setSelectedRichTextList(out)
    }

    Column {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Item {
            width: parent.width
            height: Theme.space6

            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.space1

                Item {
                    id: addButton
                    objectName: "effectAddButton"
                    width: Theme.space10 + Theme.space1
                    height: Theme.space6
                    opacity: root.hasSelection ? 1 : 0.35

                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radiusSm
                        color: addMouse.containsMouse ? Theme.bgHover : Theme.bgInput
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space1
                        anchors.verticalCenter: parent.verticalCenter
                        text: "+"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeBody + 1
                        color: Theme.iconActive
                    }
                    Image {
                        id: addChevron
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.space1
                        anchors.verticalCenter: parent.verticalCenter
                        width: Theme.iconSizeSm
                        height: Theme.iconSizeSm
                        source: "../assets/icons/chevron-down.svg"
                        sourceSize.width: Theme.iconSizeSm
                        sourceSize.height: Theme.iconSizeSm
                        visible: false
                    }
                    MultiEffect {
                        anchors.fill: addChevron
                        source: addChevron
                        colorization: 1.0
                        colorizationColor: Theme.iconActive
                    }
                    MouseArea {
                        id: addMouse
                        anchors.fill: parent
                        enabled: root.hasSelection
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var p = addButton.mapToItem(root, 0, addButton.height + 2)
                            addMenu.x = p.x
                            addMenu.y = p.y
                            if (addMenu.opened)
                                addMenu.close()
                            else
                                addMenu.open()
                        }
                    }
                    ToolTip.visible: addMouse.containsMouse
                    ToolTip.text: qsTranslate("TextEffectPanel", "Add Effect")
                    ToolTip.delay: 450
                }

                IconCell {
                    objectName: "strokeEnabledSwitch"
                    iconSource: "../shell/assets/text-effect-stroke.svg"
                    tip: qsTranslate("TextPanel", "Stroke")
                    selected: root.strokeOn
                    enabled: root.hasSelection
                    onClicked: {
                        if (root.richScope) {
                            if (root.richStrokePresent)
                                root.removeRichStyles("stroke")
                            else
                                root.applyRichStroke()
                        } else {
                            MainWindow.setSelectedStrokeEnabled(
                                !MainWindow.selectedStrokeEnabled
                            )
                        }
                    }
                }

                IconCell {
                    objectName: "shadowEnabledSwitch"
                    iconSource: "../shell/assets/text-effect-shadow.svg"
                    tip: qsTranslate("TextPanel", "Shadow")
                    selected: root.shadowOn
                    enabled: root.hasSelection
                    onClicked: {
                        if (root.richScope) {
                            if (root.richShadowPresent)
                                root.removeRichStyles("shadow")
                            else
                                root.applyRichShadow()
                        } else {
                            MainWindow.setSelectedShadowEnabled(
                                !MainWindow.selectedShadowEnabled
                            )
                        }
                    }
                }

                IconCell {
                    objectName: "gradientEnabledSwitch"
                    iconSource: "../shell/assets/text-effect-gradient.svg"
                    tip: qsTranslate("TextFillEffectCard", "Gradient")
                    selected: root.gradientOn
                    enabled: root.hasSelection
                    onClicked: MainWindow.setSelectedGradientEnabled(
                        !MainWindow.selectedGradientEnabled
                    )
                }

                IconCell {
                    objectName: "hollowToggle"
                    iconSource: "../shell/assets/text-effect-hollow.svg"
                    tip: qsTranslate("TextEffectPanel", "Enable Hollow")
                    selected: MainWindow.selectedHollowEnabled
                    enabled: root.hasSelection
                    onClicked: MainWindow.setSelectedHollowEnabled(
                        !MainWindow.selectedHollowEnabled
                    )
                }

                Row {
                    objectName: "effectScopeSegment"
                    spacing: Theme.space1

                    IconCell {
                        objectName: "effectScopeSelection"
                        iconSource: "diagram_scope_selection.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("TextPanel", "Selection")
                        selected: !root.wholeBlock
                        enabled: root.hasSelection
                        onClicked: root.wholeBlock = false
                    }
                    IconCell {
                        objectName: "effectScopeWholeBlock"
                        iconSource: "diagram_scope_whole.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("TextPanel", "Whole block")
                        selected: root.wholeBlock
                        enabled: root.hasSelection
                        onClicked: root.wholeBlock = true
                    }
                }
            }

            IconCell {
                objectName: "removeAllEffectsButton"
                anchors.right: overallOpacityUnit.left
                anchors.rightMargin: Theme.space1
                anchors.verticalCenter: parent.verticalCenter
                iconSource: "action_remove.svg"
                tip: qsTranslate("TextPanel", "Remove All Effects")
                enabled: root.hasSelection
                onClicked: root.removeRichStyles("all")
            }

            IconNumeric {
                adjustLabel: qsTranslate("FontFormatPanel", "Text Effect")
                id: overallOpacityUnit
                objectName: "overallOpacityUnit"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                iconSource: "param_opacity.svg"
                tip: qsTranslate("TextEffectPanel", "Overall opacity of the text and all effects")
                value: Math.round(MainWindow.selectedOverallOpacity * 100)
                decimals: 0
                dragScale: 0.4
                minimum: 0
                maximum: 100
                suffix: "%"
                enabled: root.hasSelection
                onValueEdited: function(value) { MainWindow.setSelectedOverallOpacity(value / 100) }
            }
        }

        Column {
            id: stackColumn
            objectName: "effectStackBlock"
            visible: root.stackEffects.length > 0
            width: parent.width
            spacing: Theme.space1

            Repeater {
                model: root.stackEffects.length

                delegate: Item {
                    id: cardHost
                    required property int index

                    width: stackColumn.width
                    height: card.height

                    EffectCard {
                        id: card
                        anchors.left: parent.left
                        anchors.right: parent.right
                        effectData: root.stackEffects[cardHost.index] || ({})
                        totalCount: MainWindow.selectedEffects.length
                    }
                }
            }
        }
    }

    Menu {
        id: addMenu
        objectName: "effectAddMenu"
        palette.window: Theme.bgCard
        palette.windowText: Theme.textPrimary
        palette.text: Theme.textPrimary
        palette.button: Theme.bgCard
        palette.buttonText: Theme.textPrimary
        palette.base: Theme.bgCard
        palette.highlight: Theme.accent
        palette.highlightedText: Theme.inverseText

        background: Rectangle {
            implicitWidth: Theme.space10 * 4
            implicitHeight: Theme.space6
            radius: Theme.radiusSm
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
        }

        MenuItem {
            objectName: "effectAddStroke"
            text: qsTranslate("StrokeEffectCard", "Stroke")
            onTriggered: MainWindow.addSelectedEffect("stroke")
        }
        MenuItem {
            objectName: "effectAddShadow"
            text: qsTranslate("ShadowEffectCard", "Shadow")
            onTriggered: MainWindow.addSelectedEffect("shadow")
        }
        MenuItem {
            objectName: "effectAddGlow"
            text: qsTranslate("GlowEffectCard", "Glow")
            onTriggered: MainWindow.addSelectedEffect("glow")
        }
        MenuItem {
            objectName: "effectAddGradient"
            text: qsTranslate("TextFillEffectCard", "Gradient")
            onTriggered: MainWindow.addSelectedEffect("text_fill")
        }
        MenuSeparator {}
        Repeater {
            model: MainWindow.filterDefinitions

            delegate: MenuItem {
                id: filterItem
                required property var modelData
                required property int index

                objectName: "effectAddFilter_" + filterItem.index
                text: String(filterItem.modelData.name || filterItem.modelData.filterId || "")
                onTriggered: MainWindow.addSelectedEffect(filterItem.modelData.filterId)
            }
        }
    }
}
