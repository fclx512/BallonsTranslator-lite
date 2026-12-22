pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

// Translation materials workbench (legacy GlossaryAgentPanel translation-prep
// page): glossary draft (external json/txt/tsv file) and story context draft
// (project llm_compact_memory + per-page llm_visual_summary).  Nothing is
// applied until "Apply draft…" is clicked; AI drafting is intentionally not
// started from the QML shell (the legacy button stays visible but disabled).
ApplicationWindow {
    id: window

    objectName: "translationPrepWindow"
    visible: false
    width: 680
    height: 580
    minimumWidth: 560
    minimumHeight: 480
    title: qsTranslate("GlossaryAgentPanel", "Prepare for translation")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string tab: "glossary"
    property int selectedGlossary: -1
    property int selectedStory: -1

    function reloadDraft() {
        glossaryModel.clear()
        var rows = MainWindow.glossaryRows
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            glossaryModel.append({
                glSrc: String(row.src || ""),
                glDst: String(row.dst || ""),
                glInfo: String(row.info || ""),
                glOrigin: qsTranslate("GlossaryAgentPanel", "base"),
                glSelected: i === window.selectedGlossary
            })
        }
        if (window.selectedGlossary >= glossaryModel.count)
            window.selectedGlossary = glossaryModel.count - 1
        storyModel.clear()
        var pages = MainWindow.storyPageSummaries
        for (var j = 0; j < pages.length; j++) {
            var page = pages[j]
            var summary = String(page.summary || "")
            storyModel.append({
                pageName: String(page.pageName || ""),
                summary: summary,
                storyOrigin: summary.length > 0
                             ? qsTranslate("GlossaryAgentPanel", "base")
                             : "—",
                storySelected: j === window.selectedStory
            })
        }
        if (window.selectedStory >= storyModel.count)
            window.selectedStory = storyModel.count - 1
        if (synopsisArea.text !== MainWindow.storySynopsis)
            synopsisArea.text = MainWindow.storySynopsis
    }

    function selectGlossaryRow(index) {
        window.selectedGlossary = index
        for (var i = 0; i < glossaryModel.count; i++)
            glossaryModel.setProperty(i, "glSelected", i === index)
    }

    function selectStoryRow(index) {
        window.selectedStory = index
        for (var i = 0; i < storyModel.count; i++)
            storyModel.setProperty(i, "storySelected", i === index)
    }

    function addGlossaryRow() {
        var oldCount = glossaryModel.count
        MainWindow.addGlossaryRow()
        window.reloadDraft()
        if (glossaryModel.count > oldCount) {
            var index = glossaryModel.count - 1
            glossaryModel.setProperty(index, "glOrigin",
                qsTranslate("GlossaryAgentPanel", "you"))
            window.selectGlossaryRow(index)
        }
    }

    function removeSelectedGlossary() {
        var index = window.selectedGlossary
        if (index < 0 || index >= glossaryModel.count)
            return
        MainWindow.removeGlossaryRow(index)
        window.selectedGlossary = -1
        window.reloadDraft()
    }

    function removeSelectedStory() {
        var index = window.selectedStory
        if (index < 0 || index >= storyModel.count)
            return
        var pageName = String(storyModel.get(index).pageName || "")
        if (pageName.length > 0)
            MainWindow.setStoryPageSummary(pageName, "")
        storyModel.setProperty(index, "summary", "")
        storyModel.setProperty(index, "storyOrigin", "—")
        window.reloadDraft()
    }

    function prefillGlossary() {
        MainWindow.prefillGlossaryFromFrequency()
        window.reloadDraft()
        if (MainWindow.prepMessage.length > 0)
            activityBar.push(MainWindow.prepMessage)
    }

    function applyDrafts() {
        var message = MainWindow.applyTranslationPrep()
        window.reloadDraft()
        if (message.length > 0)
            activityBar.push(message)
    }

    function defaultActivityText() {
        return qsTranslate("GlossaryAgentPanel", "No recent activity for this task.")
    }

    Component.onCompleted: reloadDraft()
    onVisibleChanged: {
        if (visible) {
            MainWindow.loadTranslationPrep()
            window.selectedGlossary = -1
            window.selectedStory = -1
            window.reloadDraft()
            activityBar.clear()
            activityBar.latestText = MainWindow.prepMessage.length > 0
                                     ? MainWindow.prepMessage
                                     : window.defaultActivityText()
        }
    }

    Connections {
        target: MainWindow
        function onTranslationPrepChanged() {
            window.reloadDraft()
        }
    }

    ListModel { id: glossaryModel }
    ListModel { id: storyModel }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space2

        Text {
            Layout.fillWidth: true
            text: qsTranslate("GlossaryAgentPanel", "Prepare for translation")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeCardTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("GlossaryAgentPanel", "Translation preparation: glossary entries and story context, each with its own draft. Nothing is saved until you apply the drafts.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "prepGlossaryTabButton"
                Layout.fillWidth: true
                selected: window.tab === "glossary"
                text: qsTranslate("GlossaryAgentPanel", "Glossary")
                onClicked: window.tab = "glossary"
            }
            AppButton {
                objectName: "prepStoryTabButton"
                Layout.fillWidth: true
                selected: window.tab === "story"
                text: qsTranslate("GlossaryAgentPanel", "Story")
                onClicked: window.tab = "story"
            }
        }

        // ── glossary page ──────────────────────────────────────
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: window.tab === "glossary"
            spacing: Theme.space2

            Text {
                objectName: "prepGlossaryPath"
                Layout.fillWidth: true
                visible: MainWindow.glossaryPath.length > 0
                text: MainWindow.glossaryPath
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
                elide: Text.ElideMiddle
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("GlossaryAgentPanel", "Source")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Text {
                    Layout.preferredWidth: 132
                    text: qsTranslate("GlossaryAgentPanel", "Translation")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Text {
                    Layout.preferredWidth: 132
                    text: qsTranslate("GlossaryAgentPanel", "Note")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Text {
                    Layout.preferredWidth: 56
                    text: qsTranslate("GlossaryAgentPanel", "Origin")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.bgRecessed
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border
                clip: true

                ListView {
                    id: glossaryList
                    objectName: "prepGlossaryList"
                    anchors.fill: parent
                    anchors.margins: Theme.space1
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: Theme.space1
                    model: glossaryModel

                    delegate: Rectangle {
                        id: glossaryRow
                        required property int index
                        required property string glSrc
                        required property string glDst
                        required property string glInfo
                        required property string glOrigin
                        required property bool glSelected

                        width: glossaryList.width
                        height: Theme.controlHeightSm + Theme.space2
                        radius: Theme.radiusSm
                        color: glSelected ? Theme.accentSelected : Theme.bgCard
                        border.width: 1
                        border.color: glSelected ? Theme.accent : Theme.border

                        MouseArea {
                            anchors.fill: parent
                            onClicked: window.selectGlossaryRow(glossaryRow.index)
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.space1
                            anchors.rightMargin: Theme.space1
                            spacing: Theme.space2

                            AppTextField {
                                objectName: "prepGlossarySrc" + glossaryRow.index
                                Layout.fillWidth: true
                                Layout.preferredHeight: Theme.controlHeightSm
                                fieldValue: glossaryRow.glSrc
                                onEdited: function(newValue) {
                                    glossaryModel.setProperty(glossaryRow.index, "glSrc", newValue)
                                    MainWindow.setGlossaryRow(
                                        glossaryRow.index,
                                        newValue,
                                        glossaryRow.glDst,
                                        glossaryRow.glInfo
                                    )
                                }
                            }
                            AppTextField {
                                objectName: "prepGlossaryDst" + glossaryRow.index
                                Layout.preferredWidth: 132
                                Layout.preferredHeight: Theme.controlHeightSm
                                fieldValue: glossaryRow.glDst
                                onEdited: function(newValue) {
                                    glossaryModel.setProperty(glossaryRow.index, "glDst", newValue)
                                    MainWindow.setGlossaryRow(
                                        glossaryRow.index,
                                        glossaryRow.glSrc,
                                        newValue,
                                        glossaryRow.glInfo
                                    )
                                }
                            }
                            AppTextField {
                                objectName: "prepGlossaryNote" + glossaryRow.index
                                Layout.preferredWidth: 132
                                Layout.preferredHeight: Theme.controlHeightSm
                                fieldValue: glossaryRow.glInfo
                                onEdited: function(newValue) {
                                    glossaryModel.setProperty(glossaryRow.index, "glInfo", newValue)
                                    MainWindow.setGlossaryRow(
                                        glossaryRow.index,
                                        glossaryRow.glSrc,
                                        glossaryRow.glDst,
                                        newValue
                                    )
                                }
                            }
                            Text {
                                Layout.preferredWidth: 56
                                text: glossaryRow.glOrigin
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                AppButton {
                    objectName: "prepAddRowButton"
                    text: qsTranslate("TextTransformPanel", "Add")
                    onClicked: window.addGlossaryRow()
                }
                AppButton {
                    objectName: "prepPrefillButton"
                    text: qsTranslate("GlossaryAgentPanel", "Extract by frequency")
                    tip: qsTranslate("GlossaryAgentPanel", "Scan all pages' existing translations and merge recurring source→translation pairs into the draft. No AI involved — use \"Prepare for translation…\" to ask the AI for the rest.")
                    onClicked: window.prefillGlossary()
                }
                AppButton {
                    objectName: "prepGlossaryRemoveButton"
                    enabled: window.selectedGlossary >= 0
                    text: qsTranslate("GlossaryAgentPanel", "Remove selected")
                    onClicked: window.removeSelectedGlossary()
                }
                AppButton {
                    objectName: "prepAiButton"
                    enabled: false
                    text: qsTranslate("GlossaryAgentPanel", "Generate drafts…")
                    tip: qsTranslate("GlossaryAgentPanel", "One-click warmup: scan existing translations, then ask the AI to fill in missing glossary entries and page summaries. A confirmation lists the steps (and API cost) first.")
                }
                Item { Layout.fillWidth: true }
            }
        }

        // ── story page ─────────────────────────────────────────
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: window.tab === "story"
            spacing: Theme.space2

            Text {
                text: qsTranslate("GlossaryAgentPanel", "Global synopsis")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textSecondary
            }
            AppTextArea {
                id: synopsisArea
                objectName: "prepSynopsisArea"
                Layout.fillWidth: true
                preferredLines: 3
                fieldValue: MainWindow.storySynopsis
                onEdited: function(newValue) {
                    MainWindow.setStorySynopsis(newValue)
                }
                onTextChanged: {
                    if (text !== MainWindow.storySynopsis)
                        MainWindow.setStorySynopsis(text)
                }
            }

            Text {
                text: qsTranslate("GlossaryAgentPanel", "Page summaries")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textSecondary
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    Layout.preferredWidth: 120
                    text: qsTranslate("GlossaryAgentPanel", "Page")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("GlossaryAgentPanel", "Summary")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Text {
                    Layout.preferredWidth: 56
                    text: qsTranslate("GlossaryAgentPanel", "Origin")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.bgRecessed
                radius: Theme.radiusMd
                border.width: 1
                border.color: Theme.border
                clip: true

                ListView {
                    id: storyList
                    objectName: "prepStoryList"
                    anchors.fill: parent
                    anchors.margins: Theme.space1
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: Theme.space1
                    model: storyModel

                    delegate: Rectangle {
                        id: storyRow
                        required property int index
                        required property string pageName
                        required property string summary
                        required property string storyOrigin
                        required property bool storySelected

                        width: storyList.width
                        height: 62
                        radius: Theme.radiusSm
                        color: storySelected ? Theme.accentSelected : Theme.bgCard
                        border.width: 1
                        border.color: storySelected ? Theme.accent : Theme.border

                        MouseArea {
                            anchors.fill: parent
                            onClicked: window.selectStoryRow(storyRow.index)
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.space1
                            anchors.rightMargin: Theme.space1
                            spacing: Theme.space2

                            Text {
                                Layout.preferredWidth: 120
                                text: storyRow.pageName
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                                elide: Text.ElideMiddle
                            }
                            AppTextArea {
                                objectName: "prepSummaryArea" + storyRow.index
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                preferredLines: 2
                                fieldValue: storyRow.summary
                                onEdited: function(newValue) {
                                    storyModel.setProperty(storyRow.index, "summary", newValue)
                                    MainWindow.setStoryPageSummary(storyRow.pageName, newValue)
                                }
                                onTextChanged: {
                                    if (text !== storyRow.summary) {
                                        storyModel.setProperty(storyRow.index, "summary", text)
                                        MainWindow.setStoryPageSummary(storyRow.pageName, text)
                                    }
                                }
                            }
                            Text {
                                Layout.preferredWidth: 56
                                text: storyRow.storyOrigin
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.textSecondary
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Item { Layout.fillWidth: true }
                AppButton {
                    objectName: "prepStoryRemoveButton"
                    enabled: window.selectedStory >= 0
                    text: qsTranslate("GlossaryAgentPanel", "Remove selected")
                    onClicked: window.removeSelectedStory()
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("GlossaryAgentPanel", "Apply submits both glossary and story drafts. Batch undo does not cover this action.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "prepApplyButton"
                variant: "primary"
                text: qsTranslate("GlossaryAgentPanel", "Apply draft…")
                tip: qsTranslate("GlossaryAgentPanel", "Applies both drafts: the glossary goes to its json file, the story context into the project. This is not part of the batch rollback.")
                onClicked: window.applyDrafts()
            }
        }

        ActivityLogBar {
            id: activityBar
            Layout.fillWidth: true
            toggleObjectName: "prepActivityToggle"
        }
    }
}
