import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../shell/panels" as Panels
import "."

Item {
    id: root

    property var openSections: []
    signal sectionClicked(string key)

    implicitHeight: Theme.space6

    Panels.TextPanelOps { id: ops }

    readonly property bool hasSelection: MainWindow.selectedBlockCount > 0

    function hasEnabledStackEffect() {
        var effects = MainWindow.selectedEffects || []
        for (var i = 0; i < effects.length; ++i) {
            if (effects[i] && effects[i].enabled !== false)
                return true
        }
        return false
    }

    readonly property bool advancedDot: hasSelection && (
        ops.hasDeclarationKind(MainWindow.selectedRichText, "ruby")
        || MainWindow.selectedLigatureCommon !== "default"
        || MainWindow.selectedLigatureDiscretionary !== "enabled"
        || MainWindow.selectedLigatureContextual !== "default"
        || MainWindow.selectedOldstyleNums !== "default"
    )
    readonly property bool emphasisDot: hasSelection
        && ops.hasDeclarationKind(MainWindow.selectedRichText, "emphasis")
    readonly property bool effectsDot: hasSelection && (
        MainWindow.selectedStrokeEnabled
        || MainWindow.selectedShadowEnabled
        || MainWindow.selectedGradientEnabled
        || root.hasEnabledStackEffect()
    )
    readonly property bool transformDot: hasSelection && (
        MainWindow.selectedTransforms.length > 0
        || Math.abs(MainWindow.selectedGlyphSlant) > 1e-6
    )
    readonly property bool bubbleDot: hasSelection && MainWindow.selectedBubbleEnabled
    readonly property bool historyDot: false

    function buttonItem(key) {
        if (key === "advanced")
            return advancedButton
        if (key === "emphasis")
            return emphasisButton
        if (key === "effects")
            return effectsButton
        if (key === "transform")
            return transformButton
        if (key === "bubble")
            return bubbleButton
        if (key === "history")
            return historyButton
        return null
    }

    Row {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.space1

        IconCell {
            id: advancedButton
            objectName: "sectionAdvancedButton"
            iconSource: "../shell/assets/rail_annotation.svg"
            tip: qsTranslate("FontFormatPanel", "Ruby") + " · "
                + qsTranslate("AnnotationFormatGroup", "Ligature")
            selected: root.openSections.indexOf("advanced") >= 0
            dot: root.advancedDot
            onClicked: root.sectionClicked("advanced")
        }

        IconCell {
            id: emphasisButton
            objectName: "sectionEmphasisButton"
            iconSource: "../shell/assets/rail_emphasis.svg"
            tip: qsTranslate("FontFormatPanel", "Emphasis Marks")
            selected: root.openSections.indexOf("emphasis") >= 0
            dot: root.emphasisDot
            onClicked: root.sectionClicked("emphasis")
        }

        IconCell {
            id: effectsButton
            objectName: "sectionEffectsButton"
            iconSource: "../shell/assets/rail_effects.svg"
            tip: qsTranslate("FontFormatPanel", "Text Effect")
            selected: root.openSections.indexOf("effects") >= 0
            dot: root.effectsDot
            onClicked: root.sectionClicked("effects")
        }

        IconCell {
            id: transformButton
            objectName: "sectionTransformButton"
            iconSource: "../shell/assets/rail_transform.svg"
            tip: qsTranslate("FontFormatPanel", "Text Transform")
                + (MainWindow.selectedBlockCount > 0
                    ? " · " + qsTranslate("TextPanel", "Block rotation (read-only): ")
                        + MainWindow.blockAngle(MainWindow.selectedBlockId).toFixed(1) + "°"
                    : "")
            selected: root.openSections.indexOf("transform") >= 0
            dot: root.transformDot
            onClicked: root.sectionClicked("transform")
        }

        IconCell {
            id: bubbleButton
            objectName: "sectionBubbleButton"
            iconSource: "../shell/assets/rail_bubble.svg"
            tip: qsTranslate("FontFormatPanel", "Bubble")
            selected: root.openSections.indexOf("bubble") >= 0
            dot: root.bubbleDot
            onClicked: root.sectionClicked("bubble")
        }
    }

    IconCell {
        id: historyButton
        objectName: "sectionHistoryButton"
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        iconSource: "../shell/assets/rail_history.svg"
        tip: qsTranslate("FontFormatPanel", "History")
        selected: root.openSections.indexOf("history") >= 0
        onClicked: root.sectionClicked("history")
    }
}
