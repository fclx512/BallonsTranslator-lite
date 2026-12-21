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
    width: 760
    height: 640
    minimumWidth: 620
    minimumHeight: 520
    title: qsTranslate("TitleBar", "Translation materials…")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string tab: "glossary"
    property string resultText: ""

    function reloadDraft() {
        glossaryModel.clear()
        var rows = MainWindow.glossaryRows
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            glossaryModel.append({
                glSrc: String(row.src || ""),
                glDst: String(row.dst || ""),
                glInfo: String(row.info || "")
            })
        }
        storyModel.clear()
        var pages = MainWindow.storyPageSummaries
        for (var j = 0; j < pages.length; j++) {
            var page = pages[j]
            storyModel.append({
                pageName: String(page.pageName || ""),
                summary: String(page.summary || "")
            })
        }
        if (synopsisArea.text !== MainWindow.storySynopsis)
            synopsisArea.text = MainWindow.storySynopsis
    }

    Component.onCompleted: reloadDraft()
    onVisibleChanged: {
        if (visible) {
            MainWindow.loadTranslationPrep()
            window.reloadDraft()
            window.resultText = ""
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
        anchors.margins: Theme.space4
        spacing: Theme.space3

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
                    Layout.preferredWidth: Theme.space10 * 10
                    text: qsTranslate("GlossaryAgentPanel", "Translation")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Text {
                    Layout.preferredWidth: Theme.space10 * 7
                    text: qsTranslate("GlossaryAgentPanel", "Note")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.weight: Font.DemiBold
                    color: Theme.textMuted
                }
                Item { Layout.preferredWidth: Theme.space10 * 3 }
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

                        width: glossaryList.width
                        height: Theme.controlHeightSm + Theme.space2
                        radius: Theme.radiusSm
                        color: Theme.bgCard
                        border.width: 1
                        border.color: Theme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.space1
                            anchors.rightMargin: Theme.space1
                            spacing: Theme.space1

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
                                Layout.preferredWidth: Theme.space10 * 10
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
                                Layout.preferredWidth: Theme.space10 * 7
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
                            AppButton {
                                objectName: "prepGlossaryRemove" + glossaryRow.index
                                Layout.preferredHeight: Theme.controlHeightSm
                                text: qsTranslate("_PaletteRow", "Remove")
                                onClicked: MainWindow.removeGlossaryRow(glossaryRow.index)
                            }
                        }
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                visible: glossaryModel.count === 0
                text: qsTranslate("GlossaryAgentPanel", "Glossary")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textMuted
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                AppButton {
                    objectName: "prepAddRowButton"
                    text: qsTranslate("TextTransformPanel", "Add")
                    onClicked: MainWindow.addGlossaryRow()
                }
                AppButton {
                    objectName: "prepPrefillButton"
                    text: qsTranslate("GlossaryAgentPanel", "Extract by frequency")
                    tip: qsTranslate("GlossaryAgentPanel", "Scan all pages' existing translations and merge recurring source→translation pairs into the draft. No AI involved — use \"Prepare for translation…\" to ask the AI for the rest.")
                    onClicked: MainWindow.prefillGlossaryFromFrequency()
                }
                AppButton {
                    objectName: "prepAiButton"
                    enabled: false
                    text: qsTranslate("GlossaryAgentPanel", "Prepare for translation…")
                    tip: qsTranslate("GlossaryAgentPanel", "One-click warmup: scan existing translations, then ask the AI to fill in missing glossary entries and page summaries. A confirmation lists the steps (and API cost) first.")
                }
                Text {
                    text: qsTranslate("GlossaryAgentPanel", "AI")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textMuted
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
                preferredLines: 4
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

                        width: storyList.width
                        height: 84
                        radius: Theme.radiusSm
                        color: Theme.bgCard
                        border.width: 1
                        border.color: Theme.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: Theme.space1
                            spacing: Theme.spaceHalf

                            Text {
                                Layout.fillWidth: true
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
                        }
                    }
                }
            }
        }

        Text {
            objectName: "prepMessage"
            Layout.fillWidth: true
            visible: window.resultText.length > 0 || MainWindow.prepMessage.length > 0
            text: window.resultText.length > 0 ? window.resultText : MainWindow.prepMessage
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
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
                onClicked: window.resultText = MainWindow.applyTranslationPrep()
            }
            AppButton {
                objectName: "prepCloseButton"
                text: qsTranslate("ModelCheckDialog", "Close")
                onClicked: window.close()
            }
        }
    }
}
