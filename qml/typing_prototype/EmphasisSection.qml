import QtQuick
import QtQuick.Controls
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
    property int styleIndex: 0
    property int positionIndex: 0
    property bool wholeBlock: selectedText.length === 0

    readonly property var styles: ops.emphasisStyles
    readonly property var positions: ops.emphasisPositions
    readonly property bool hasSelection: MainWindow.selectedBlockCount > 0
    readonly property var styleLabels: [
        qsTranslate("EmphasisFormatGroup", "None"),
        qsTranslate("EmphasisFormatGroup", "Filled Dot"),
        qsTranslate("EmphasisFormatGroup", "Open Dot"),
        qsTranslate("EmphasisFormatGroup", "Filled Circle"),
        qsTranslate("EmphasisFormatGroup", "Open Circle"),
        qsTranslate("EmphasisFormatGroup", "Filled Double Circle"),
        qsTranslate("EmphasisFormatGroup", "Open Double Circle"),
        qsTranslate("EmphasisFormatGroup", "Filled Triangle"),
        qsTranslate("EmphasisFormatGroup", "Open Triangle"),
        qsTranslate("EmphasisFormatGroup", "Filled Sesame"),
        qsTranslate("EmphasisFormatGroup", "Open Sesame")
    ]
    readonly property var positionLabels: [
        qsTranslate("EmphasisFormatGroup", "Over / Right"),
        qsTranslate("EmphasisFormatGroup", "Under / Right"),
        qsTranslate("EmphasisFormatGroup", "Over / Left"),
        qsTranslate("EmphasisFormatGroup", "Under / Left")
    ]

    implicitWidth: 348
    implicitHeight: content.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    Panels.TextPanelOps { id: ops }

    onSelectedTextChanged: root.wholeBlock = root.selectedText.length === 0

    function currentStyle() {
        return root.styleIndex >= 0 && root.styleIndex < root.styles.length
            ? root.styles[root.styleIndex] : "none"
    }

    function currentPosition() {
        return root.positionIndex >= 0 && root.positionIndex < root.positions.length
            ? root.positions[root.positionIndex] : "over right"
    }

    function markGlyph(index) {
        if (index <= 0 || index >= root.styles.length)
            return "∅"
        var style = root.styles[index]
        return ops.emphasisGlyphs[style] !== undefined
            ? ops.emphasisGlyphs[style] : ""
    }

    function applyEmphasis() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var style = root.currentStyle()
        var position = root.currentPosition()
        var out = []
        var firstError = ""
        for (var i = 0; i < blocks.length; ++i) {
            var block = blocks[i]
            var whole = root.wholeBlock || !block.primary
            var start = whole ? 0 : root.selectionStart
            var end = whole ? 0 : root.selectionEnd
            var result = ops.applyEmphasis(
                block.richText,
                block.translation,
                start,
                end,
                style,
                position,
                whole
            )
            if (!result.ok) {
                if (firstError.length === 0)
                    firstError = result.message
                out.push(block.richText)
            } else {
                out.push(result.html)
            }
        }
        if (firstError.length > 0) {
            root.statusMessage = firstError
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = style === "none"
            ? qsTranslate("TextPanel", "Emphasis cleared")
            : qsTranslate("TextPanel", "Emphasis applied")
    }

    function removeEmphasis() {
        if (MainWindow.selectedBlockCount === 0) {
            root.statusMessage = qsTranslate("TextPanel", "Select a text block first")
            return
        }
        var blocks = MainWindow.selectedBlockRichTexts()
        var out = []
        var changed = false
        for (var i = 0; i < blocks.length; ++i) {
            var before = blocks[i].richText
            var after = ops.removeEmphasis(before)
            if (after !== before)
                changed = true
            out.push(after)
        }
        if (!changed) {
            root.statusMessage = qsTranslate("TextPanel", "No emphasis found on this block")
            return
        }
        MainWindow.setSelectedRichTextList(out)
        root.statusMessage = qsTranslate("TextPanel", "Emphasis removed")
    }

    component PositionGlyph: Item {
        id: glyphRoot
        property bool active: false
        property bool below: false
        property bool alignRight: false

        anchors.fill: parent

        Text {
            anchors.centerIn: parent
            text: "文"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: glyphRoot.active ? Theme.inverseText : Theme.iconActive
        }
        Rectangle {
            x: glyphRoot.alignRight ? parent.width - 9 : 3
            y: glyphRoot.below ? parent.height - 5 : 2
            width: 2.6
            height: 2.6
            radius: 1.3
            color: glyphRoot.active ? Theme.inverseText : Theme.accent
        }
        Rectangle {
            x: glyphRoot.alignRight ? parent.width - 5.2 : 6.8
            y: glyphRoot.below ? parent.height - 5 : 2
            width: 2.6
            height: 2.6
            radius: 1.3
            color: glyphRoot.active ? Theme.inverseText : Theme.accent
        }
    }

    Column {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: Theme.space2

        Row {
            objectName: "emphasisStyleSegment"
            spacing: Theme.space1

            Repeater {
                model: 11

                IconCell {
                    id: markCell
                    required property int index
                    objectName: "emphasisMark_" + markCell.index
                    glyph: root.markGlyph(markCell.index)
                    glyphSize: Theme.fontSizeBody
                    tip: root.styleLabels[markCell.index]
                    selected: root.styleIndex === markCell.index
                    enabled: root.hasSelection
                    onClicked: root.styleIndex = markCell.index
                }
            }
        }

        Row {
            spacing: Theme.space2

            Row {
                objectName: "emphasisPositionSegment"
                spacing: Theme.space1

                Repeater {
                    model: 4

                    IconCell {
                        id: positionCell
                        required property int index
                        objectName: "emphasisPosition_" + positionCell.index
                        tip: root.positionLabels[positionCell.index]
                        selected: root.positionIndex === positionCell.index
                        enabled: root.hasSelection
                        onClicked: root.positionIndex = positionCell.index
                        PositionGlyph {
                            active: positionCell.selected
                            below: positionCell.index === 1 || positionCell.index === 3
                            alignRight: positionCell.index === 0 || positionCell.index === 1
                        }
                    }
                }
            }

            Row {
                objectName: "emphasisScopeSegment"
                spacing: Theme.space1

                IconCell {
                    objectName: "emphasisScopeSelection"
                    iconSource: "diagram_scope_selection.svg"
                    iconSize: Theme.space6
                    tip: qsTranslate("TextPanel", "Selection")
                    selected: !root.wholeBlock
                    enabled: root.hasSelection
                    onClicked: root.wholeBlock = false
                }
                IconCell {
                    objectName: "emphasisScopeWholeBlock"
                    iconSource: "diagram_scope_whole.svg"
                    iconSize: Theme.space6
                    tip: qsTranslate("TextPanel", "Whole block")
                    selected: root.wholeBlock
                    enabled: root.hasSelection
                    onClicked: root.wholeBlock = true
                }
            }

            Row {
                spacing: Theme.space1

                IconCell {
                    objectName: "emphasisApplyButton"
                    glyph: "✓"
                    glyphSize: Theme.fontSizeBody + 1
                    tip: qsTranslate("RubyFuriganaGroup", "Apply")
                    enabled: root.hasSelection
                    onClicked: root.applyEmphasis()
                }
                IconCell {
                    objectName: "emphasisRemoveButton"
                    glyph: "✕"
                    glyphSize: Theme.fontSizeBody
                    tip: qsTranslate("RubyFuriganaGroup", "Remove")
                    enabled: root.hasSelection
                    onClicked: root.removeEmphasis()
                }
            }
        }
    }
}
