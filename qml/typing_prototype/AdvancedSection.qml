import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/panels" as Panels
import "."

Item {
    id: root

    property int selectionStart: 0
    property int selectionEnd: 0
    property string selectedText: ""
    property string statusMessage: ""
    property int rubyTypeIndex: 0
    property int rubyPositionIndex: 0
    property string baseText: ""
    property string readingText: ""

    readonly property bool hasSelection: MainWindow.selectedBlockCount > 0
    readonly property var typographyStates: ["default", "enabled", "disabled"]

    implicitWidth: 348
    implicitHeight: content.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    Panels.TextPanelOps { id: ops }

    onSelectedTextChanged: root.syncBaseText()

    function syncBaseText() {
        if (root.selectedText.length > 0)
            root.baseText = root.selectedText
        else
            root.baseText = MainWindow.selectedTranslationText
    }

    function typographyValue(axis) {
        if (axis === "ligature_common")
            return MainWindow.selectedLigatureCommon
        if (axis === "ligature_discretionary")
            return MainWindow.selectedLigatureDiscretionary
        if (axis === "ligature_contextual")
            return MainWindow.selectedLigatureContextual
        if (axis === "oldstyle_nums")
            return MainWindow.selectedOldstyleNums
        return "default"
    }

    function setTypographyValue(axis, value) {
        if (axis === "ligature_common")
            MainWindow.setSelectedLigatureCommon(value)
        else if (axis === "ligature_discretionary")
            MainWindow.setSelectedLigatureDiscretionary(value)
        else if (axis === "ligature_contextual")
            MainWindow.setSelectedLigatureContextual(value)
        else if (axis === "oldstyle_nums")
            MainWindow.setSelectedOldstyleNums(value)
    }

    function applyRuby() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var rubyType = root.rubyTypeIndex === 1 ? "mono" : "group"
        var position = root.rubyPositionIndex === 1 ? "under" : "over"
        var reading = String(root.readingText)
        var primaryTranslation = blocks.length > 0 ? blocks[0].translation : ""
        var selectionMode = root.selectedText.length > 0
            && (root.baseText.length === 0 || root.baseText === root.selectedText)
        var wholeDefault = root.baseText.length === 0
            || root.baseText === primaryTranslation
        var out = []
        var applied = 0
        var firstError = ""
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var start = 0
            var end = 0
            var base = block.translation
            if (block.primary && selectionMode) {
                start = root.selectionStart
                end = root.selectionEnd
                base = root.baseText.length > 0
                    ? root.baseText : block.translation.slice(start, end)
            } else if (!wholeDefault) {
                base = root.baseText
            }
            var result = ops.applyRuby(
                block.richText,
                block.translation,
                start,
                end,
                base,
                reading,
                rubyType,
                position
            )
            if (result.ok) {
                out.push(result.html)
                applied += 1
            } else {
                out.push(block.richText)
                if (firstError.length === 0)
                    firstError = result.message
            }
        }
        if (applied === 0) {
            root.statusMessage = firstError.length > 0
                ? firstError : qsTranslate("TextPanel", "No Ruby found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Ruby applied")
    }

    function removeRuby() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        var changed = false
        for (var i = 0; i < blocks.length; ++i) {
            var before = blocks[i].richText
            var after = ops.removeRuby(before)
            if (after !== before)
                changed = true
            out.push(after)
        }
        if (!changed) {
            root.statusMessage = qsTranslate("TextPanel", "No Ruby found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Ruby removed")
    }

    Component.onCompleted: root.syncBaseText()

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
                objectName: "lineSpacingTypeSegment"
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.space1

                IconCell {
                    objectName: "lineSpacingTypeProportional"
                    iconSource: "diagram_line_ratio.svg"
                    iconSize: Theme.space6
                    tip: qsTranslate("FontFormatPanel", "Proportional")
                    selected: MainWindow.selectedLineSpacingType === 0
                    enabled: root.hasSelection
                    onClicked: MainWindow.setSelectedLineSpacingType(0)
                }
                IconCell {
                    objectName: "lineSpacingTypeDistance"
                    iconSource: "diagram_line_distance.svg"
                    iconSize: Theme.space6
                    tip: qsTranslate("FontFormatPanel", "Distance")
                    selected: MainWindow.selectedLineSpacingType === 1
                    enabled: root.hasSelection
                    onClicked: MainWindow.setSelectedLineSpacingType(1)
                }
            }
        }

        Item {
            width: parent.width
            height: Theme.space6

            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.space2

                Row {
                    objectName: "rubyTypeSegment"
                    spacing: Theme.space1

                    IconCell {
                        objectName: "rubyTypeGroup"
                        iconSource: "diagram_ruby_group.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("AnnotationFormatGroup", "Group")
                        selected: root.rubyTypeIndex === 0
                        enabled: root.hasSelection
                        onClicked: root.rubyTypeIndex = 0
                    }
                    IconCell {
                        objectName: "rubyTypeMono"
                        iconSource: "diagram_ruby_mono.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("AnnotationFormatGroup", "Mono")
                        selected: root.rubyTypeIndex === 1
                        enabled: root.hasSelection
                        onClicked: root.rubyTypeIndex = 1
                    }
                }

                Row {
                    objectName: "rubyPositionSegment"
                    spacing: Theme.space1

                    IconCell {
                        objectName: "rubyPositionOver"
                        iconSource: "diagram_ruby_over.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("AnnotationFormatGroup", "Over / Right")
                        selected: root.rubyPositionIndex === 0
                        enabled: root.hasSelection
                        onClicked: root.rubyPositionIndex = 0
                    }
                    IconCell {
                        objectName: "rubyPositionUnder"
                        iconSource: "diagram_ruby_under.svg"
                        iconSize: Theme.space6
                        tip: qsTranslate("AnnotationFormatGroup", "Under / Left")
                        selected: root.rubyPositionIndex === 1
                        enabled: root.hasSelection
                        onClicked: root.rubyPositionIndex = 1
                    }
                }
            }
        }

        RowLayout {
            width: parent.width
            visible: root.selectedText.length > 0
            spacing: Theme.space1

            CompactField {
                objectName: "rubyBaseField"
                Layout.fillWidth: true
                text: root.baseText
                placeholderText: qsTranslate("TextPanel", "Base text")
                tip: qsTranslate("TextPanel", "Base")
                enabled: root.hasSelection
                onTextEdited: function(value) { root.baseText = value }
            }
            IconCell {
                objectName: "rubyUseSelectionButton"
                iconSource: "diagram_scope_selection.svg"
                iconSize: Theme.space6
                tip: qsTranslate("TextPanel", "Use Selection")
                enabled: root.hasSelection && root.selectedText.length > 0
                onClicked: root.baseText = root.selectedText
            }
            IconCell {
                objectName: "rubyUseWholeBlockButton"
                iconSource: "diagram_scope_whole.svg"
                iconSize: Theme.space6
                tip: qsTranslate("TextPanel", "Use Whole Block")
                enabled: root.hasSelection
                onClicked: root.baseText = MainWindow.selectedTranslationText
            }
        }

        RowLayout {
            width: parent.width
            spacing: Theme.space1

            CompactField {
                objectName: "rubyReadingField"
                Layout.fillWidth: true
                text: root.readingText
                placeholderText: qsTranslate("AnnotationFormatGroup", "Ruby text")
                tip: qsTranslate("AnnotationFormatGroup", "Reading")
                enabled: root.hasSelection
                onTextEdited: function(value) { root.readingText = value }
            }
            IconCell {
                objectName: "rubyApplyButton"
                glyph: "✓"
                glyphSize: Theme.fontSizeBody + 1
                tip: qsTranslate("AnnotationFormatGroup", "Apply")
                enabled: root.hasSelection
                onClicked: root.applyRuby()
            }
            IconCell {
                objectName: "rubyRemoveButton"
                glyph: "✕"
                glyphSize: Theme.fontSizeBody
                tip: qsTranslate("AnnotationFormatGroup", "Remove")
                enabled: root.hasSelection
                onClicked: root.removeRuby()
            }
        }

        Item {
            width: parent.width
            height: Theme.space2
        }

        Repeater {
            model: [
                {
                    axis: "ligature_common",
                    label: qsTranslate("AnnotationFormatGroup", "Common"),
                    tip: qsTranslate("AnnotationFormatGroup", "Set common ligatures for the selected text")
                },
                {
                    axis: "ligature_discretionary",
                    label: qsTranslate("AnnotationFormatGroup", "Discretionary"),
                    tip: qsTranslate("AnnotationFormatGroup", "Set font-specific optional ligatures for the selected text")
                },
                {
                    axis: "ligature_contextual",
                    label: qsTranslate("AnnotationFormatGroup", "Contextual"),
                    tip: qsTranslate("AnnotationFormatGroup", "Set contextual alternate glyphs for the selected text")
                },
                {
                    axis: "oldstyle_nums",
                    label: qsTranslate("AnnotationFormatGroup", "Oldstyle"),
                    tip: qsTranslate("AnnotationFormatGroup", "Set oldstyle numerals for the selected text")
                }
            ]

            delegate: Item {
                id: axisRow
                required property var modelData
                required property int index
                objectName: axisRow.objectPrefix + "Segment"
                width: content.width
                height: Theme.space6

                readonly property string objectPrefix: axisRow.modelData.axis === "ligature_common"
                    ? "ligatureCommon"
                    : axisRow.modelData.axis === "ligature_discretionary"
                      ? "ligatureDiscretionary"
                      : axisRow.modelData.axis === "ligature_contextual"
                        ? "ligatureContextual" : "oldstyleNums"
                readonly property string state: root.typographyValue(axisRow.modelData.axis)

                Text {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.space10 * 2
                    text: axisRow.modelData.label
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }

                Row {
                    anchors.left: parent.left
                    anchors.leftMargin: Theme.space10 * 2 + Theme.space1
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.space1

                    IconCell {
                        objectName: axisRow.objectPrefix + "Default"
                        glyph: "–"
                        tip: qsTranslate("AnnotationFormatGroup", "Default")
                        selected: axisRow.state === "default"
                        enabled: root.hasSelection
                        onClicked: root.setTypographyValue(axisRow.modelData.axis, "default")
                    }
                    IconCell {
                        objectName: axisRow.objectPrefix + "On"
                        glyph: "✓"
                        tip: qsTranslate("AnnotationFormatGroup", "On")
                        selected: axisRow.state === "enabled"
                        enabled: root.hasSelection
                        onClicked: root.setTypographyValue(axisRow.modelData.axis, "enabled")
                    }
                    IconCell {
                        objectName: axisRow.objectPrefix + "Off"
                        glyph: "✕"
                        tip: qsTranslate("AnnotationFormatGroup", "Off")
                        selected: axisRow.state === "disabled"
                        enabled: root.hasSelection
                        onClicked: root.setTypographyValue(axisRow.modelData.axis, "disabled")
                    }
                }
            }
        }
    }
}
