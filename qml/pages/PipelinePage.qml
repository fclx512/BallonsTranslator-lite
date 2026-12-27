pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Dialogs
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "pipelinePage"
    spacing: Theme.space4
    Layout.fillWidth: true

    property int currentTab: 0

    function selectTab(index) {
        page.currentTab = Math.max(0, Math.min(3, Math.floor(Number(index))))
    }

    // Page-local help badge: same visuals as the shared HelpBadge plus a
    // ``tip`` property so tooltip text is visible to accessibility/inventory.
    component PipelineHelpBadge: Item {
        id: badgeRoot
        property string note: ""
        property string tooltipText: note
        property bool exposeTip: true
        property string tip: exposeTip ? tooltipText : ""

        implicitWidth: 20
        implicitHeight: 20

        Rectangle {
            anchors.fill: parent
            radius: 10
            color: hover.hovered ? Theme.bgHover : Theme.withAlpha(Theme.bgHover, 0)
            border.width: 1
            border.color: hover.hovered ? Theme.accent : Theme.textMuted

            Text {
                anchors.centerIn: parent
                text: "?"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.Bold
                color: hover.hovered ? Theme.accent : Theme.textMuted
            }
        }

        HoverHandler {
            id: hover
        }

        ToolTip {
            id: tip
            visible: hover.hovered
            delay: 300
            padding: Theme.space3
            text: badgeRoot.tooltipText

            contentItem: Text {
                width: Math.min(implicitWidth, Theme.comboWidthMedium)
                text: tip.text
                textFormat: Text.RichText
                wrapMode: Text.Wrap
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
            }
            background: Rectangle {
                color: Theme.bgCard
                border.width: 1
                border.color: Theme.border
                radius: Theme.radiusMd
            }
        }
    }

    // Page-local copy of the pipeline stage pane: keeps the legacy
    // "Select Path" wording and surfaces param help text to accessibility
    // tools while staying independent from the shared components folder.
    component PipelineStagePane: ColumnLayout {
        id: pane
        property string stageKey: ""
        property string moduleLabel: ""
        property string stageNote: ""
        property string helpNote: ""
        property var moduleOptions: null
        property var moduleTooltips: []
        property int moduleSeparatorIndex: -1
        property int moduleIndex: 0
        property string intro: ""
        property var paramsModel: null
        property bool hasProfile: false
        property var profileOptions: null
        property int profileIndex: 0
        property bool showManage: false
        property string paramsObjectName: ""
        property bool actionRunning: false

        signal manageRequested()

        property string pendingPathKey: ""

        spacing: Theme.space4
        Layout.fillWidth: true

        FileDialog {
            id: pathDialog
            title: qsTranslate("ConfigPanel", "Select file")
            fileMode: FileDialog.OpenFile
            nameFilters: ["All Files (*)"]
            onAccepted: {
                if (pane.pendingPathKey.length > 0)
                    SettingsPipeline.setParamText(pane.stageKey, pane.pendingPathKey, selectedFile)
                pane.pendingPathKey = ""
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space3

            Text {
                text: pane.moduleLabel
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                font.weight: Font.DemiBold
                color: Theme.textPrimary
            }

            AppComboBox {
                objectName: pane.stageKey + "ModuleCombo"
                Layout.preferredWidth: Theme.comboWidthMedium
                model: pane.moduleOptions
                itemTooltips: pane.moduleTooltips
                separatorIndexes: pane.moduleSeparatorIndex >= 0
                                 ? [pane.moduleSeparatorIndex] : []
                currentIndex: pane.moduleIndex
                tip: pane.helpNote
                onActivated: function(index) {
                    SettingsPipeline.setModule(pane.stageKey, index)
                }
            }

            AppButton {
                objectName: pane.stageKey + "ManageProfilesButton"
                visible: pane.showManage
                text: qsTranslate("TranslatorConfigPanel", "Manage…")
                onClicked: pane.manageRequested()
            }

            PipelineHelpBadge {
                visible: pane.stageNote.length > 0
                note: pane.stageNote
                exposeTip: false
            }
            Item { Layout.fillWidth: true }
        }

        SectionCard {
            Layout.fillWidth: true
            title: qsTranslate("ModuleConfigParseWidget", "Usage")

            Text {
                Layout.fillWidth: true
                text: pane.intro
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
            }
        }

        SectionCard {
            Layout.fillWidth: true
            visible: pane.hasProfile
            title: qsTranslate("TranslatorConfigPanel", "API Profile")

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                AppComboBox {
                    objectName: pane.stageKey + "ProfileCombo"
                    Layout.preferredWidth: Theme.comboWidthLong
                    model: pane.profileOptions
                    currentIndex: pane.profileIndex
                    onActivated: function(index) {
                        SettingsPipeline.setProfile(pane.stageKey, index)
                    }
                }
                AppButton {
                    text: qsTranslate("TranslatorConfigPanel", "Manage…")
                    onClicked: pane.manageRequested()
                }
                Item { Layout.fillWidth: true }
            }
        }

        SectionCard {
            Layout.fillWidth: true
            title: qsTranslate("ModuleConfigParseWidget", "Parameters")

            ListView {
                id: paramList
                objectName: pane.paramsObjectName
                Layout.fillWidth: true
                Layout.preferredHeight: contentHeight
                interactive: false
                boundsBehavior: Flickable.StopAtBounds
                model: pane.paramsModel
                spacing: Theme.space1

                delegate: RowLayout {
                    id: paramRow
                    required property string key
                    required property string label
                    required property string kind
                    required property string description
                    required property bool boolValue
                    required property string textValue
                    required property var optionsModel
                    required property int optionIndex
                    required property var groupItems
                    required property int minValue
                    required property int maxValue
                    required property string pathFilter
                    required property bool hasFlushButton

                    width: paramList.width
                    spacing: Theme.spaceRow

                    Item {
                        Layout.preferredWidth: Theme.configLabelWidth
                        Layout.fillHeight: true
                        Layout.minimumHeight: Theme.controlHeightSm

                        Text {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            width: Theme.configLabelWidth
                            text: paramRow.label
                            horizontalAlignment: Text.AlignRight
                            verticalAlignment: Text.AlignVCenter
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textPrimary
                        }
                    }

                    RowLayout {
                        Layout.alignment: Qt.AlignVCenter
                        spacing: Theme.spaceInline

                        AppCheckBox {
                            objectName: "paramBool_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "bool"
                            checked: paramRow.boolValue
                            onClicked: SettingsPipeline.setParamBool(pane.stageKey, paramRow.key, checked)
                        }

                        AppComboBox {
                            objectName: "paramSelector_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "selector"
                            Layout.preferredWidth: Theme.comboWidthMedium
                            model: paramRow.optionsModel
                            currentIndex: paramRow.optionIndex
                            tip: paramRow.description
                            onActivated: function(index) {
                                SettingsPipeline.setParamOption(pane.stageKey, paramRow.key, index)
                            }
                        }

                        AppButton {
                            objectName: "paramFlush_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "selector" && paramRow.hasFlushButton
                            enabled: !pane.actionRunning
                            text: qsTranslate("ParamComboBox", "Flush")
                            onClicked: SettingsPipeline.flushParam(pane.stageKey, paramRow.key)
                        }

                        RowLayout {
                            visible: paramRow.kind === "path"
                            spacing: Theme.spaceInline

                            AppComboBox {
                                objectName: "paramPathCombo_" + pane.stageKey + "_" + paramRow.key
                                visible: paramRow.optionsModel !== null
                                Layout.preferredWidth: Theme.comboWidthShort + Theme.space6
                                model: paramRow.optionsModel
                                currentIndex: paramRow.optionIndex
                                tip: paramRow.description
                                onActivated: function(index) {
                                    SettingsPipeline.setParamOption(pane.stageKey, paramRow.key, index)
                                }
                            }
                            AppTextField {
                                objectName: "paramPath_" + pane.stageKey + "_" + paramRow.key
                                Layout.preferredWidth: paramRow.optionsModel !== null
                                                       ? Theme.comboWidthShort + Theme.space3
                                                       : Theme.comboWidthMedium
                                fieldValue: paramRow.textValue
                                onEdited: function(text) {
                                    SettingsPipeline.setParamText(pane.stageKey, paramRow.key, text)
                                }
                            }
                            AppButton {
                                objectName: "paramFlushPath_" + pane.stageKey + "_" + paramRow.key
                                visible: paramRow.hasFlushButton
                                enabled: !pane.actionRunning
                                text: qsTranslate("ParamComboBox", "Flush")
                                onClicked: SettingsPipeline.flushParam(pane.stageKey, paramRow.key)
                            }
                            AppButton {
                                objectName: "paramBrowse_" + pane.stageKey + "_" + paramRow.key
                                text: qsTranslate("ParamComboBox", "Select Path")
                                onClicked: {
                                    pane.pendingPathKey = paramRow.key
                                    pathDialog.nameFilters = paramRow.pathFilter.length > 0
                                            ? [paramRow.pathFilter]
                                            : ["All Files (*)"]
                                    pathDialog.open()
                                }
                            }
                        }

                        AppTextField {
                            objectName: "paramLine_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "line"
                            Layout.preferredWidth: Theme.comboWidthMedium
                            fieldValue: paramRow.textValue
                            onEdited: function(text) {
                                SettingsPipeline.setParamText(pane.stageKey, paramRow.key, text)
                            }
                        }

                        AppTextArea {
                            objectName: "paramEditor_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "editor"
                            Layout.preferredWidth: Theme.comboWidthLong
                            preferredLines: 4
                            fieldValue: paramRow.textValue
                            onEdited: function(text) {
                                SettingsPipeline.setParamText(pane.stageKey, paramRow.key, text)
                            }
                        }

                        AppNumberField {
                            objectName: "paramInt_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "int_slider"
                            minimum: paramRow.minValue
                            maximum: paramRow.maxValue
                            fieldValue: Number(paramRow.textValue)
                            onValueEdited: function(newValue) {
                                SettingsPipeline.setParamIntSlider(pane.stageKey, paramRow.key, newValue)
                            }
                        }

                        RowLayout {
                            visible: paramRow.kind === "check_group"
                            spacing: Theme.space4

                            Repeater {
                                model: paramRow.groupItems

                                delegate: AppCheckBox {
                                    required property var modelData
                                    required property int index
                                    objectName: "paramGroup_" + pane.stageKey + "_" + paramRow.key + "_" + modelData.key
                                    text: modelData.key
                                    checked: modelData.checked
                                    onClicked: SettingsPipeline.setParamGroup(
                                        pane.stageKey, paramRow.key, modelData.key, checked
                                    )
                                }
                            }
                        }

                        AppButton {
                            objectName: "paramPush_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.kind === "pushbtn"
                            enabled: !pane.actionRunning
                            text: paramRow.label
                            onClicked: SettingsPipeline.triggerParamButton(pane.stageKey, paramRow.key)
                        }
                    }

                    PipelineHelpBadge {
                        visible: paramRow.description.length > 0
                        note: paramRow.description
                        Layout.alignment: Qt.AlignVCenter
                    }

                    Item { Layout.fillWidth: true }
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2

        AppButton {
            objectName: "pipelineTab0"
            variant: "ghost"
            selected: page.currentTab === 0
            text: qsTranslate("ConfigPanel", "Text Detection")
            onClicked: page.currentTab = 0
        }
        AppButton {
            objectName: "pipelineTab1"
            variant: "ghost"
            selected: page.currentTab === 1
            text: qsTranslate("ConfigPanel", "OCR")
            onClicked: page.currentTab = 1
        }
        AppButton {
            objectName: "pipelineTab2"
            variant: "ghost"
            selected: page.currentTab === 2
            text: qsTranslate("ConfigPanel", "Inpaint")
            onClicked: page.currentTab = 2
        }
        AppButton {
            objectName: "pipelineTab3"
            variant: "ghost"
            selected: page.currentTab === 3
            text: qsTranslate("ConfigPanel", "Translator")
            onClicked: page.currentTab = 3
        }
        Item { Layout.fillWidth: true }
    }

    PipelineStagePane {
        visible: page.currentTab === 0
        stageKey: "textdetector"
        moduleLabel: qsTranslate("ConfigPanel", "Detector")
        stageNote: qsTranslate("ConfigPanel", "<p>Parameters of the active <b>text detection engine</b>. Switch the engine via the dropdown above; some engines may require additional model downloads on first use.</p>")
        helpNote: SettingsPipeline.detectHelpNote
        moduleOptions: SettingsPipeline.detectModuleOptions
        moduleTooltips: SettingsPipeline.detectModuleTooltips
        moduleSeparatorIndex: SettingsPipeline.detectModuleSeparatorIndex
        moduleIndex: SettingsPipeline.detectModuleIndex
        intro: SettingsPipeline.detectIntro
        paramsModel: SettingsPipeline.detectParamsModel
        paramsObjectName: "detectParamsList"
        actionRunning: SettingsPipeline.actionRunning
    }

    PipelineStagePane {
        visible: page.currentTab === 1
        stageKey: "ocr"
        moduleLabel: qsTranslate("ConfigPanel", "OCR")
        stageNote: qsTranslate("ConfigPanel", "<p>Parameters of the active <b>OCR</b> (Optical Character Recognition) engine. This stage extracts text from detected text regions in the image.</p>")
        helpNote: SettingsPipeline.ocrHelpNote
        moduleOptions: SettingsPipeline.ocrModuleOptions
        moduleTooltips: SettingsPipeline.ocrModuleTooltips
        moduleSeparatorIndex: SettingsPipeline.ocrModuleSeparatorIndex
        moduleIndex: SettingsPipeline.ocrModuleIndex
        intro: SettingsPipeline.ocrIntro
        paramsModel: SettingsPipeline.ocrParamsModel
        showManage: SettingsPipeline.ocrManageProfiles
        paramsObjectName: "ocrParamsList"
        actionRunning: SettingsPipeline.actionRunning
        onManageRequested: Window.window.currentPage = "llm_profile"
    }

    PipelineStagePane {
        visible: page.currentTab === 2
        stageKey: "inpainter"
        moduleLabel: qsTranslate("ConfigPanel", "Inpainter")
        stageNote: qsTranslate("ConfigPanel", "<p>Parameters of the active <b>image inpainting engine</b>. After erasing text regions, the inpainter fills the background. Quality varies by image complexity and engine capability.</p>")
        helpNote: SettingsPipeline.inpaintHelpNote
        moduleOptions: SettingsPipeline.inpaintModuleOptions
        moduleTooltips: SettingsPipeline.inpaintModuleTooltips
        moduleSeparatorIndex: SettingsPipeline.inpaintModuleSeparatorIndex
        moduleIndex: SettingsPipeline.inpaintModuleIndex
        intro: SettingsPipeline.inpaintIntro
        paramsModel: SettingsPipeline.inpaintParamsModel
        paramsObjectName: "inpaintParamsList"
        actionRunning: SettingsPipeline.actionRunning
    }

    PipelineStagePane {
        visible: page.currentTab === 3
        stageKey: "translator"
        moduleLabel: qsTranslate("ConfigPanel", "Translator")
        stageNote: qsTranslate("ConfigPanel", "<p>Parameters of the active <b>translation engine</b>. Online translators require an API profile with credentials configured under <b>LLM Profile</b>.</p>")
        helpNote: SettingsPipeline.translatorHelpNote
        moduleOptions: SettingsPipeline.translatorModuleOptions
        moduleTooltips: SettingsPipeline.translatorModuleTooltips
        moduleSeparatorIndex: SettingsPipeline.translatorModuleSeparatorIndex
        moduleIndex: SettingsPipeline.translatorModuleIndex
        intro: SettingsPipeline.translatorIntro
        paramsModel: SettingsPipeline.translatorParamsModel
        hasProfile: SettingsPipeline.translatorHasProfile
        profileOptions: SettingsPipeline.translatorProfileOptions
        profileIndex: SettingsPipeline.translatorProfileIndex
        paramsObjectName: "translatorParamsList"
        actionRunning: SettingsPipeline.actionRunning
        onManageRequested: Window.window.currentPage = "llm_profile"
    }

    Text {
        objectName: "paramStatusText"
        visible: SettingsPipeline.paramStatus.length > 0
        Layout.fillWidth: true
        text: SettingsPipeline.paramStatus
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.warning
        wrapMode: Text.Wrap
    }
}
