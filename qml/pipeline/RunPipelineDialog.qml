pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Ballons.Theme 1.0
import Ballons.Pipeline 1.0
import "../components"
import "components"

// Standalone QML replica of the desktop run entry (PipelineRunDialog), with
// the shared RunPipelineDialog stage options folded under "More options".
ApplicationWindow {
    id: window

    onClosing: function(close) {
        Pipeline.flushPendingConfigSave()
    }

    objectName: "runPipelineWindow"
    visible: true
    width: 480
    height: 580
    minimumWidth: 380
    minimumHeight: 420
    title: qsTranslate("RunPipelineDialog", "Run")
    color: Theme.bgRecessed
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    readonly property string taskLabel: {
        switch (Pipeline.taskMode) {
        case "recognize":
            return qsTranslate("PipelineRunDialog", "Recognize source text")
        case "translate":
            return qsTranslate("PipelineRunDialog", "Translate text")
        case "inpaint":
            return qsTranslate("PipelineRunDialog", "Repair images")
        case "render":
            return qsTranslate("PipelineRunDialog", "Render result images")
        }
        return ""
    }

    readonly property string scopeLabel: {
        if (Pipeline.scope === "current") {
            var pageName = Pipeline.currentPage.length > 0 ? Pipeline.currentPage : "—"
            return qsTranslate("PipelineRunDialog", "Current page: %1").replace("%1", pageName)
        }
        if (Pipeline.scope === "range") {
            return qsTranslate("PipelineRunDialog", "Page range: %1–%2")
                .replace("%1", String(Pipeline.startPage))
                .replace("%2", String(Pipeline.endPage))
        }
        return qsTranslate("PipelineRunDialog", "All pages")
    }

    readonly property string summaryText: {
        var text = qsTranslate("PipelineRunDialog", "%1 · %2 page(s)")
            .replace("%1", taskLabel)
            .replace("%2", String(Pipeline.selectedPageCount))
        text += " · " + scopeLabel
        if (Pipeline.taskMode === "translate") {
            text += " · " + (Pipeline.overwriteExisting
                    ? qsTranslate("PipelineRunDialog", "Replace existing translations")
                    : qsTranslate("PipelineRunDialog", "Only empty translations"))
        }
        if (Pipeline.taskMode !== "render") {
            text += "\n" + (Pipeline.renderAfterPipeline
                    ? qsTranslate("PipelineRunDialog", "Render result images after processing")
                    : qsTranslate("PipelineRunDialog", "Save project data only"))
        }
        return text
    }

    readonly property string startButtonText: {
        switch (Pipeline.taskMode) {
        case "recognize":
            return qsTranslate("PipelineRunDialog", "Start recognition")
        case "translate":
            return qsTranslate("PipelineRunDialog", "Start translation")
        case "inpaint":
            return qsTranslate("PipelineRunDialog", "Start repair")
        case "render":
            return qsTranslate("PipelineRunDialog", "Generate images")
        }
        return qsTranslate("PipelineRunDialog", "Start task")
    }

    readonly property string actionStatusText: {
        if (Pipeline.lastAction === "cancel")
            return qsTranslate("RunPipelineDialog", "Close")
        if (Pipeline.lastAction === "start") {
            var base = qsTranslate("RunPipelineDialog", "Run") + " · " + taskLabel
            if (Pipeline.runState === "failed" && Pipeline.errorMessage.length > 0)
                return base + " · " + Pipeline.errorMessage
            return base
        }
        return ""
    }

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    FileDialog {
        id: glossaryDialog
        title: qsTranslate("RunPipelineDialog", "Select Glossary File")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTranslate("RunPipelineDialog", "Glossary files (*.json *.txt *.tsv);;All files (*)")]
        onAccepted: function() {
            Pipeline.setGlossaryPath(selectedFile.toString())
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        Rectangle {
            id: pageCard
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgWindow

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 33

                    Text {
                        x: 5
                        y: 0
                        width: parent.width - 5
                        text: qsTranslate("PipelineRunDialog", "Translation pipeline")
                        font.family: Theme.fontFamily
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                        wrapMode: Text.WordWrap
                    }
                }

                Text {
                    objectName: "emptyHint"
                    visible: !Pipeline.hasPages
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "Open a project to configure a task.")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                }

                Item {
                    visible: Pipeline.hasPages
                    Layout.fillWidth: true
                    Layout.preferredHeight: 6
                }

                ScrollView {
                    id: formScroll
                    objectName: "formScroll"
                    visible: Pipeline.hasPages
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: availableWidth
                    background: null

                    Item {
                        width: formScroll.availableWidth
                        implicitHeight: formColumn.implicitHeight + Theme.space2
                        height: implicitHeight

                        ColumnLayout {
                            id: formColumn
                            x: 0
                            y: Theme.space2
                            width: parent.width
                            spacing: Theme.space3

                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "Task")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                }

                PipelineComboBox {
                    objectName: "taskCombo"
                    Layout.fillWidth: true
                    model: Pipeline.tasks
                    currentIndex: Pipeline.taskIndex
                    onActivated: function(index) {
                        Pipeline.setTaskIndex(index)
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "Pages")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space1

                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 42

                        SegmentButton {
                            objectName: "scopeCurrentButton"
                            anchors.fill: parent
                            text: qsTranslate("PipelineRunDialog", "Current page")
                            checked: Pipeline.scope === "current"
                            onClicked: Pipeline.setScope("current")
                        }
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 42

                        SegmentButton {
                            objectName: "scopeAllButton"
                            anchors.fill: parent
                            text: qsTranslate("PipelineRunDialog", "All pages")
                            checked: Pipeline.scope === "all"
                            onClicked: Pipeline.setScope("all")
                        }
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 42

                        SegmentButton {
                            objectName: "scopeRangeButton"
                            anchors.fill: parent
                            text: qsTranslate("PipelineRunDialog", "Page range")
                            checked: Pipeline.scope === "range"
                            onClicked: Pipeline.setScope("range")
                        }
                    }
                }

                Text {
                    objectName: "renderOnlyHint"
                    visible: Pipeline.taskMode === "render"
                    Layout.fillWidth: true
                    text: qsTranslate("RunPipelineDialog", "Render all result images from current project data.\nNo pipeline stages will be executed.")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    wrapMode: Text.WordWrap
                }

                ColumnLayout {
                    id: rangeFrame
                    objectName: "pageRangeFrame"
                    visible: Pipeline.scope === "range"
                    Layout.fillWidth: true
                    spacing: Theme.space1

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        NumberField {
                            objectName: "pageStartField"
                            value: Pipeline.startPage
                            from: 1
                            to: Math.max(1, Pipeline.pageCount)
                            stepSize: 1
                            onValueModified: function(newValue) {
                                Pipeline.setStartPage(newValue)
                            }
                        }

                        Text {
                            text: "-"
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                        }

                        NumberField {
                            objectName: "pageEndField"
                            value: Pipeline.endPage
                            from: 1
                            to: Math.max(1, Pipeline.pageCount)
                            stepSize: 1
                            onValueModified: function(newValue) {
                                Pipeline.setEndPage(newValue)
                            }
                        }

                        Item {
                            Layout.fillWidth: true
                        }
                    }

                    PageRangeBar {
                        objectName: "pageRangeBar"
                        Layout.fillWidth: true
                        Layout.preferredHeight: Theme.space10
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spaceHalf

                        Text {
                            text: qsTranslate("PageRangeProgressWidget", "progress")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        Text {
                            objectName: "rangeProgressCount"
                            text: String(Pipeline.finishedCount)
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.accent
                        }
                        Text {
                            text: "/" + String(Pipeline.pageCount)
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        Item {
                            Layout.fillWidth: true
                        }
                    }
                }

                Text {
                    visible: Pipeline.taskMode === "recognize"
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "Stages")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    wrapMode: Text.WordWrap
                }

                ColumnLayout {
                    objectName: "stageList"
                    Layout.fillWidth: true
                    spacing: Theme.space1

                    Repeater {
                        model: Pipeline.stages
                        delegate: StageRow {
                        }
                    }
                }

                RowLayout {
                    objectName: "languageRow"
                    visible: Pipeline.taskMode === "translate"
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    PipelineComboBox {
                        objectName: "sourceLanguageCombo"
                        Layout.fillWidth: true
                        model: Pipeline.sourceLanguages
                        currentIndex: Pipeline.sourceLanguageIndex
                        onActivated: function(index) {
                            Pipeline.setSourceLanguageIndex(index)
                        }
                    }

                    Text {
                        text: "→"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeBody
                        color: Theme.textSecondary
                    }

                    PipelineComboBox {
                        objectName: "targetLanguageCombo"
                        Layout.fillWidth: true
                        model: Pipeline.targetLanguages
                        currentIndex: Pipeline.targetLanguageIndex
                        onActivated: function(index) {
                            Pipeline.setTargetLanguageIndex(index)
                        }
                    }
                }

                AppCheckBox {
                    objectName: "overwriteCheck"
                    visible: Pipeline.taskMode === "translate"
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "Replace existing translations")
                    checked: Pipeline.overwriteExisting
                    onClicked: Pipeline.setOverwriteExisting(checked)
                }

                AppCheckBox {
                    objectName: "renderAfterCheck"
                    visible: Pipeline.taskMode !== "render"
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "Render result images after processing")
                    checked: Pipeline.renderAfterPipeline
                    onClicked: Pipeline.setRenderAfterPipeline(checked)
                }

                FoldButton {
                    objectName: "moreOptionsButton"
                    visible: Pipeline.hasAdvancedOptions
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineRunDialog", "More options")
                    expanded: Pipeline.advancedExpanded
                    onClicked: Pipeline.setAdvancedExpanded(!Pipeline.advancedExpanded)
                }

                ColumnLayout {
                    id: advanced
                    objectName: "advancedOptions"
                    visible: Pipeline.hasAdvancedOptions && Pipeline.advancedExpanded
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    ColumnLayout {
                        objectName: "detectOptions"
                        visible: Pipeline.showDetectOptions
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        AppCheckBox {
                            objectName: "keepLinesCheck"
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Keep Existing Lines")
                            checked: Pipeline.keepExistingLines
                            onClicked: Pipeline.setKeepExistingLines(checked)
                        }
                    }

                    ColumnLayout {
                        objectName: "inpaintOptions"
                        visible: Pipeline.showInpaintOptions
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        AppCheckBox {
                            objectName: "skipSimpleCheck"
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Skip simple cases")
                            checked: Pipeline.checkNeedInpaint
                            onClicked: Pipeline.setCheckNeedInpaint(checked)
                        }
                    }

                    ColumnLayout {
                        objectName: "translateOptions"
                        visible: Pipeline.showTranslateOptions
                        Layout.fillWidth: true
                        spacing: Theme.space2

                        Text {
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Single-Block Translation")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                            wrapMode: Text.WordWrap
                        }

                        PipelineComboBox {
                            objectName: "singleBlockCombo"
                            Layout.preferredWidth: Theme.comboWidthShort
                            Layout.alignment: Qt.AlignLeft
                            model: Pipeline.singleBlockModes
                            currentIndex: Pipeline.singleBlockModeIndex
                            onActivated: function(index) {
                                Pipeline.setSingleBlockModeIndex(index)
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Context")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                            wrapMode: Text.WordWrap
                        }

                        AppCheckBox {
                            objectName: "historyCheck"
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Inject Prior-Page History")
                            checked: Pipeline.llmTranslateContext
                            onClicked: Pipeline.setLlmTranslateContext(checked)
                        }

                        AppCheckBox {
                            objectName: "storyCheck"
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Inject Story Context")
                            checked: Pipeline.llmStoryContext
                            onClicked: Pipeline.setLlmStoryContext(checked)
                        }

                        Text {
                            objectName: "tokenBudgetLabel"
                            visible: Pipeline.llmTranslateContext
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Token Budget")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                            wrapMode: Text.WordWrap
                        }

                        NumberField {
                            objectName: "tokenBudgetField"
                            visible: Pipeline.llmTranslateContext
                            Layout.preferredWidth: Theme.space10 * 2
                            Layout.preferredHeight: visible ? Theme.controlHeightSm : 0
                            Layout.alignment: Qt.AlignLeft
                            value: Pipeline.tokenBudget
                            from: 512
                            to: 16384
                            stepSize: 512
                            showSteppers: false
                            onValueModified: function(newValue) {
                                Pipeline.setTokenBudget(newValue)
                            }
                        }

                        AppCheckBox {
                            objectName: "glossaryCheck"
                            Layout.fillWidth: true
                            text: qsTranslate("RunPipelineDialog", "Enforce Term Consistency (Glossary)")
                            checked: Pipeline.glossaryEnabled
                            onClicked: Pipeline.setGlossaryEnabled(checked)
                        }

                        ColumnLayout {
                            objectName: "glossaryOptions"
                            visible: Pipeline.glossaryEnabled
                            Layout.fillWidth: true
                            spacing: Theme.space2

                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("RunPipelineDialog", "Glossary")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                                wrapMode: Text.WordWrap
                            }

                            Text {
                                objectName: "glossaryStatus"
                                Layout.fillWidth: true
                                text: Pipeline.glossaryPath.length > 0
                                      ? "✓ " + Pipeline.glossaryFileName
                                      : "○"
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Pipeline.glossaryPath.length > 0
                                       ? Theme.success : Theme.textDisabled
                                wrapMode: Text.WrapAnywhere
                            }

                            AppButton {
                                objectName: "glossaryBrowseButton"
                                Layout.alignment: Qt.AlignLeft
                                text: qsTranslate("RunPipelineDialog", "Browse...")
                                onClicked: glossaryDialog.open()
                            }

                            Text {
                                Layout.fillWidth: true
                                text: qsTranslate("RunPipelineDialog", "Mode")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textPrimary
                                wrapMode: Text.WordWrap
                            }

                            PipelineComboBox {
                                objectName: "glossaryModeCombo"
                                Layout.preferredWidth: Theme.comboWidthShort
                                Layout.alignment: Qt.AlignLeft
                                model: Pipeline.glossaryModes
                                currentIndex: Pipeline.glossaryModeIndex
                                onActivated: function(index) {
                                    Pipeline.setGlossaryModeIndex(index)
                                }
                            }
                        }
                    }

                    AppButton {
                        objectName: "materialsButton"
                        visible: Pipeline.taskMode === "translate"
                        Layout.alignment: Qt.AlignLeft
                        text: qsTranslate("PipelineRunDialog", "Manage translation materials…")
                        onClicked: Pipeline.requestMaterials()
                    }
                }
            }
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 45
            color: "transparent"

            Rectangle {
                anchors.top: parent.top
                width: parent.width
                height: 1
                color: Theme.border
            }

            Text {
                objectName: "summaryText"
                x: 3
                y: 10
                width: parent.width - 3
                text: window.summaryText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
                wrapMode: Text.WordWrap
            }
        }

        Text {
            objectName: "statusText"
            visible: Pipeline.lastAction.length > 0
            Layout.fillWidth: true
            text: window.actionStatusText
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        ColumnLayout {
            objectName: "runProgressPanel"
            visible: Pipeline.isRunning || Pipeline.runState === "succeeded"
                     || Pipeline.runState === "failed" || Pipeline.runState === "cancelled"
            Layout.fillWidth: true
            spacing: Theme.space1

            Rectangle {
                objectName: "runProgressTrack"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.space1
                radius: Theme.radiusSm
                color: Theme.bgInput

                Rectangle {
                    objectName: "runProgressFill"
                    height: parent.height
                    width: parent.width * Math.max(0, Math.min(1, Pipeline.progressFraction))
                    radius: parent.radius
                    color: Pipeline.runState === "failed" ? Theme.danger
                         : Pipeline.runState === "cancelled" ? Theme.textMuted
                         : Theme.accent
                }
            }

            Text {
                objectName: "runProgressText"
                visible: Pipeline.progressText.length > 0
                Layout.fillWidth: true
                text: Pipeline.progressText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
                wrapMode: Text.WordWrap
            }

            Text {
                objectName: "runErrorText"
                visible: Pipeline.runState === "failed" && Pipeline.errorMessage.length > 0
                Layout.fillWidth: true
                text: Pipeline.errorMessage
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.danger
                wrapMode: Text.WrapAnywhere
            }

            Text {
                objectName: "runLogText"
                visible: Pipeline.logTail.length > 0 && (Pipeline.isRunning || Pipeline.runState === "failed")
                Layout.fillWidth: true
                text: Pipeline.logTail
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
                wrapMode: Text.WrapAnywhere
                maximumLineCount: 4
                elide: Text.ElideRight
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 42
            spacing: Theme.space3

            Item {
                Layout.fillWidth: true
            }

            AppButton {
                objectName: "startButton"
                variant: "primary"
                implicitHeight: 40
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                primaryColor: Theme.textPrimary
                primaryTextColor: Theme.bgCard
                enabled: Pipeline.canStart
                text: window.startButtonText
                onClicked: Pipeline.start()
            }

            AppButton {
                objectName: "closeButton"
                implicitWidth: 42
                implicitHeight: 42
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                font.pixelSize: Theme.fontSizeSmall
                text: Pipeline.isRunning
                      ? qsTranslate("RunPipelineDialog", "Cancel")
                      : qsTranslate("PipelineRunDialog", "Close")
                onClicked: Pipeline.cancel()
            }
        }
    }

    // Pre-run static warnings (missing model files/packages, clearing previous
    // results).  Mirrors MainWindow.start_pipeline_task's confirmation dialogs.
    Dialog {
        id: preflightDialog
        objectName: "runPreflightDialog"
        property bool resolving: false
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(520, window.width - 2 * Theme.space4)
        padding: Theme.space4
        closePolicy: Popup.CloseOnEscape

        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusLg
        }

        contentItem: ColumnLayout {
            spacing: Theme.space3

            Text {
                Layout.fillWidth: true
                text: Pipeline.preflightTitle
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeCardTitle
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                wrapMode: Text.Wrap
            }

            ScrollView {
                Layout.fillWidth: true
                Layout.maximumHeight: Theme.controlHeightSm * 8
                clip: true
                contentWidth: availableWidth

                Text {
                    objectName: "runPreflightMessage"
                    width: parent ? parent.width : 0
                    text: Pipeline.preflightMessage
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textSecondary
                    wrapMode: Text.Wrap
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spaceInline
                Item { Layout.fillWidth: true }
                AppButton {
                    objectName: "runPreflightConfirm"
                    variant: "primary"
                    text: Pipeline.preflightConfirmText.length > 0
                          ? Pipeline.preflightConfirmText
                          : qsTranslate("ConfigPanel", "OK")
                    onClicked: {
                        preflightDialog.resolving = true
                        Pipeline.confirmPreflight()
                        preflightDialog.close()
                    }
                }
                AppButton {
                    objectName: "runPreflightCancel"
                    text: qsTranslate("ConfigPanel", "Cancel")
                    onClicked: {
                        preflightDialog.resolving = true
                        Pipeline.cancelPreflight()
                        preflightDialog.close()
                    }
                }
            }
        }

        onClosed: {
            if (!resolving && Pipeline.preflightVisible)
                Pipeline.cancelPreflight()
            resolving = false
        }
    }

    Connections {
        target: Pipeline
        function onPreflightVisibleChanged() {
            if (Pipeline.preflightVisible) {
                preflightDialog.resolving = false
                preflightDialog.open()
            } else if (preflightDialog.opened) {
                preflightDialog.close()
            }
        }
    }
}
