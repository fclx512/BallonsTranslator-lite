pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: pane
    property string stageKey: ""
    property string moduleLabel: ""
    property string stageNote: ""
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

        HelpBadge {
            visible: pane.stageNote.length > 0
            note: pane.stageNote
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
                            Layout.preferredWidth: Theme.comboWidthShort
                            model: paramRow.optionsModel
                            currentIndex: paramRow.optionIndex
                            onActivated: function(index) {
                                SettingsPipeline.setParamOption(pane.stageKey, paramRow.key, index)
                            }
                        }
                        AppTextField {
                            objectName: "paramPath_" + pane.stageKey + "_" + paramRow.key
                            Layout.preferredWidth: paramRow.optionsModel !== null
                                                   ? Theme.comboWidthShort
                                                   : Theme.comboWidthMedium
                            fieldValue: paramRow.textValue
                            onEdited: function(text) {
                                SettingsPipeline.setParamText(pane.stageKey, paramRow.key, text)
                            }
                        }
                        AppButton {
                            objectName: "paramBrowse_" + pane.stageKey + "_" + paramRow.key
                            text: qsTranslate("ConfigPanel", "Browse…")
                            onClicked: {
                                pane.pendingPathKey = paramRow.key
                                pathDialog.nameFilters = paramRow.pathFilter.length > 0
                                        ? [paramRow.pathFilter]
                                        : ["All Files (*)"]
                                pathDialog.open()
                            }
                        }
                        AppButton {
                            objectName: "paramFlushPath_" + pane.stageKey + "_" + paramRow.key
                            visible: paramRow.hasFlushButton
                            enabled: !pane.actionRunning
                            text: qsTranslate("ParamComboBox", "Flush")
                            onClicked: SettingsPipeline.flushParam(pane.stageKey, paramRow.key)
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

                HelpBadge {
                    visible: paramRow.description.length > 0
                    note: paramRow.description
                    Layout.alignment: Qt.AlignVCenter
                }

                Item { Layout.fillWidth: true }
            }
        }
    }
}
