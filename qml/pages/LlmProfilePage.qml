pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Effects
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "llmProfilePage"
    spacing: Theme.space3
    Layout.fillWidth: true

    property string pendingDeleteName: ""
    property string promptProfile: ""
    property string promptField: "model"

    function deleteMessage() {
        var msg = qsTranslate("LLMProfileListWidget", 'Delete profile "{name}"?').replace("{name}", page.pendingDeleteName)
        if (page.pendingDeleteName === SettingsLlm.activeProfileName)
            msg += "\n\n" + qsTranslate("LLMProfileListWidget", "It is currently the active profile; the default will be cleared.")
        return msg
    }

    ConfirmDialog {
        id: messageDialog
        objectName: "llmMessageDialog"
        dialogTitle: SettingsLlm.messageTitle
        message: SettingsLlm.messageText
        showCancel: false
        confirmText: qsTranslate("ConfigPanel", "OK")
        onConfirmed: SettingsLlm.closeMessage()
    }

    ConfirmDialog {
        id: deleteDialog
        dialogTitle: qsTranslate("LLMProfileListWidget", "Confirm Delete")
        message: page.deleteMessage()
        confirmText: qsTranslate("ConfigPanel", "Yes")
        cancelText: qsTranslate("ConfigPanel", "No")
        onConfirmed: {
            SettingsLlm.deleteProfile(page.pendingDeleteName)
            page.pendingDeleteName = ""
        }
        onCancelled: page.pendingDeleteName = ""
    }

    TextPromptDialog {
        id: addModelDialog
        confirmText: qsTranslate("LLMProfileCardWidget", "OK")
        onAcceptedText: function(text) {
            SettingsLlm.addModelOptions(page.promptProfile, page.promptField, text)
        }
    }

    Item {
        id: dialogHost
        Layout.preferredWidth: 0
        Layout.preferredHeight: 0

        Dialog {
            id: pickerDialog
            objectName: "llmPickerDialog"
            title: SettingsLlm.pickerTitle
            modal: true
            anchors.centerIn: Overlay.overlay
            width: Theme.comboWidthMedium
            height: Theme.controlHeight * 12
            padding: Theme.space4
            closePolicy: Popup.CloseOnEscape

            background: Rectangle {
                color: Theme.bgCard
                border.width: 1
                border.color: Theme.border
                radius: Theme.radiusLg
            }

            contentItem: ColumnLayout {
                spacing: Theme.space2

                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: SettingsLlm.pickerModel
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: AppCheckBox {
                        required property string item
                        required property bool itemChecked
                        width: ListView.view.width
                        text: item
                        checked: itemChecked
                        onClicked: SettingsLlm.setPickerChecked(item, checked)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.spaceInline
                    Item { Layout.fillWidth: true }
                    AppButton {
                        objectName: "llmPickerConfirmButton"
                        variant: "primary"
                        text: qsTranslate("LLMProfileCardWidget", "OK")
                        onClicked: SettingsLlm.confirmPicker()
                    }
                    AppButton {
                        objectName: "llmPickerCancelButton"
                        text: qsTranslate("LLMProfileCardWidget", "Cancel")
                        onClicked: SettingsLlm.cancelPicker()
                    }
                }
            }
        }

        Dialog {
            id: listEditorDialog
            objectName: "llmListEditorDialog"
            title: SettingsLlm.listEditorTitle
            modal: true
            anchors.centerIn: Overlay.overlay
            width: Theme.comboWidthMedium
            height: Theme.controlHeight * 16
            padding: Theme.space4
            closePolicy: Popup.CloseOnEscape

            background: Rectangle {
                color: Theme.bgCard
                border.width: 1
                border.color: Theme.border
                radius: Theme.radiusLg
            }

            contentItem: ColumnLayout {
                spacing: Theme.space2

                AppTextField {
                    objectName: "llmListEditorSearch"
                    Layout.fillWidth: true
                    placeholderText: qsTranslate("LLMProfileCardWidget", "Search...")
                    fieldValue: ""
                    onEdited: function(text) {
                        SettingsLlm.setListEditorSearch(text)
                    }
                }

                ListView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: SettingsLlm.listEditorModel
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: AppCheckBox {
                        required property string item
                        required property bool itemChecked
                        width: ListView.view.width
                        text: item
                        checked: itemChecked
                        onClicked: SettingsLlm.setListEditorChecked(item, checked)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2
                    AppButton {
                        text: qsTranslate("LLMProfileCardWidget", "Check All")
                        onClicked: SettingsLlm.setListEditorAllChecked(true)
                    }
                    AppButton {
                        text: qsTranslate("LLMProfileCardWidget", "Uncheck All")
                        onClicked: SettingsLlm.setListEditorAllChecked(false)
                    }
                    Item { Layout.fillWidth: true }
                }

                AppTextField {
                    id: listEditorAddField
                    Layout.fillWidth: true
                    placeholderText: qsTranslate("LLMProfileCardWidget", "Add models, separate multiple entries with commas or spaces")
                    fieldValue: ""
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.spaceInline
                    Item { Layout.fillWidth: true }
                    AppButton {
                        variant: "primary"
                        text: qsTranslate("LLMProfileCardWidget", "OK")
                        onClicked: SettingsLlm.confirmModelListEditor(
                            listEditorAddField.text.length > 0 ? [listEditorAddField.text] : []
                        )
                    }
                    AppButton {
                        text: qsTranslate("LLMProfileCardWidget", "Cancel")
                        onClicked: SettingsLlm.setListEditorVisible(false)
                    }
                }
            }
        }

    }

    Connections {
        target: SettingsLlm
        function onMessageChanged() {
            if (SettingsLlm.messageText.length > 0)
                messageDialog.open()
            else
                messageDialog.close()
        }
        function onPickerChanged() {
            if (SettingsLlm.pickerVisible)
                pickerDialog.open()
            else
                pickerDialog.close()
        }
        function onListEditorChanged() {
            if (SettingsLlm.listEditorVisible) {
                listEditorAddField.fieldValue = ""
                listEditorAddField.resetBinding()
                listEditorDialog.open()
            } else {
                listEditorDialog.close()
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2

        AppButton {
            objectName: "addProfileButton"
            text: qsTranslate("LLMProfileListWidget", "+ Add")
            onClicked: SettingsLlm.addProfile()
        }
        AppButton {
            objectName: "restoreBuiltinsButton"
            text: qsTranslate("LLMProfileListWidget", "Restore Built-ins")
            onClicked: SettingsLlm.restoreBuiltins()
        }
        Item { Layout.fillWidth: true }
    }

    ListView {
        id: profileList
        objectName: "llmProfileList"
        Layout.fillWidth: true
        Layout.preferredHeight: contentHeight
        interactive: false
        boundsBehavior: Flickable.StopAtBounds
        spacing: Theme.space2
        model: SettingsLlm.profileModel

        delegate: Rectangle {
            id: card
            required property string name
            required property bool builtin
            required property bool visionSupport
            required property bool imageSupport
            required property bool usable
            required property string statusTip
            required property string host
            required property bool hasKey
            required property bool active
            required property bool expanded
            required property bool busy
            required property string statusText
            required property var modelOptionsModel
            required property int modelIndex
            required property var imageModelOptionsModel
            required property int imageModelIndex
            required property string apiHost
            required property string apiKey
            required property string imageBaseUrl
            required property string proxy
            required property string requestsPerMinute
            required property string delay
            required property string temperature
            required property string topP
            required property string maxTokens
            required property int reasoningEffortIndex
            required property bool returnJsonSchema
            required property string systemPrompt
            required property string ocrPrompt
            required property string ocrSystemPrompt
            required property int ocrDetailLevelIndex
            required property string ocrMaxResponseTokens
            required property string imagePrompt

            property bool editingName: false

            width: profileList.width
            height: cardContent.implicitHeight + Theme.space3 * 2
            radius: Theme.radiusLg
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border

            ColumnLayout {
                id: cardContent
                x: Theme.space3
                y: Theme.space3
                width: parent.width - Theme.space3 * 2
                spacing: Theme.space2

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Rectangle {
                        id: statusDot
                        property string tip: card.statusTip
                        Layout.alignment: Qt.AlignVCenter
                        implicitWidth: Theme.space2
                        implicitHeight: Theme.space2
                        radius: Theme.space1
                        color: card.usable ? Theme.success : Theme.textMuted
                        Accessible.name: statusDot.tip

                        ToolTip.visible: statusHover.hovered
                        ToolTip.text: statusDot.tip
                        ToolTip.delay: 400
                        HoverHandler { id: statusHover }
                    }

                    AppTextField {
                        id: nameEdit
                        visible: card.editingName
                        Layout.preferredWidth: Theme.comboWidthMedium
                        fieldValue: card.name
                        onEdited: function(text) {
                            card.editingName = false
                            SettingsLlm.renameProfile(card.name, text)
                        }
                        Keys.onEscapePressed: function(event) {
                            card.editingName = false
                            event.accepted = true
                        }
                    }

                    Text {
                        id: nameText
                        property string tip: qsTranslate("LLMProfileCardWidget", "Double-click to rename")
                        visible: !card.editingName
                        text: card.name
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeBody
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary

                        MouseArea {
                            anchors.fill: parent
                            acceptedButtons: Qt.LeftButton
                            onDoubleClicked: {
                                nameEdit.fieldValue = card.name
                                nameEdit.resetBinding()
                                card.editingName = true
                                nameEdit.forceActiveFocus()
                            }
                        }

                        ToolTip.visible: nameHover.hovered
                        ToolTip.text: nameText.tip
                        ToolTip.delay: 500
                        HoverHandler { id: nameHover }
                    }

                    AppButton {
                        objectName: "llmUseButton_" + card.name
                        selected: card.active
                        text: card.active
                              ? qsTranslate("LLMProfileCardWidget", "In use")
                              : qsTranslate("LLMProfileCardWidget", "Use")
                        tip: qsTranslate("LLMProfileCardWidget", "Make this the default profile for translation, OCR and inpainting.")
                        onClicked: SettingsLlm.useProfile(card.name)
                    }

                    Item { Layout.fillWidth: true }

                    IconButton {
                        objectName: "llmEditButton_" + card.name
                        selected: card.expanded
                        iconSource: "../assets/icons/edit.svg"
                        tip: qsTranslate("LLMProfileCardWidget", "Edit")
                        onClicked: SettingsLlm.toggleExpanded(card.name)
                    }
                    IconButton {
                        objectName: "llmDeleteButton_" + card.name
                        enabled: !card.builtin
                        iconSource: "../assets/icons/close.svg"
                        iconTint: Theme.danger
                        tip: card.builtin
                             ? qsTranslate("LLMProfileCardWidget", "Built-in profiles cannot be deleted.")
                             : qsTranslate("LLMProfileCardWidget", "Delete")
                        onClicked: {
                            page.pendingDeleteName = card.name
                            deleteDialog.open()
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    IconButton {
                        selected: true
                        iconSource: "../assets/icons/text.svg"
                        iconTint: Theme.accentTranslate
                        tip: qsTranslate("LLMProfileCardWidget", "Text support is always available.")
                    }
                    IconButton {
                        objectName: "llmVisionBadge_" + card.name
                        selected: card.visionSupport
                        iconSource: "../assets/icons/eye.svg"
                        iconTint: card.visionSupport ? Theme.accentOCR : Theme.textMuted
                        tip: qsTranslate("LLMProfileCardWidget", "Toggle vision support (this profile then appears in the OCR selector).")
                        onClicked: SettingsLlm.toggleVision(card.name)
                    }
                    IconButton {
                        objectName: "llmImageBadge_" + card.name
                        selected: card.imageSupport
                        iconSource: "../assets/icons/image.svg"
                        iconTint: card.imageSupport ? Theme.accentInpaint : Theme.textMuted
                        tip: qsTranslate("LLMProfileCardWidget", "Toggle image support (this profile then appears in the online inpainter selector).")
                        onClicked: SettingsLlm.toggleImage(card.name)
                    }

                    Text {
                        Layout.fillWidth: true
                        text: card.host
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                    }

                    Item {
                        id: keyStatus
                        property string tip: card.hasKey
                                           ? qsTranslate("LLMProfileCardWidget", "API key set")
                                           : qsTranslate("LLMProfileCardWidget", "No API key")
                        Layout.alignment: Qt.AlignVCenter
                        implicitWidth: Theme.iconSize
                        implicitHeight: Theme.iconSize
                        Accessible.name: keyStatus.tip

                        Image {
                            id: keyImage
                            anchors.centerIn: parent
                            source: "../assets/icons/key_ok.svg"
                            sourceSize.width: Theme.iconSizeSm
                            sourceSize.height: Theme.iconSizeSm
                            visible: false
                        }
                        MultiEffect {
                            anchors.fill: keyImage
                            visible: card.hasKey
                            source: keyImage
                            colorization: 1.0
                            colorizationColor: Theme.success
                        }
                        Item {
                            visible: !card.hasKey
                            anchors.centerIn: parent
                            width: Theme.iconSizeSm
                            height: Theme.iconSize

                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                y: 2
                                width: 3
                                height: 8
                                radius: 1.5
                                color: Theme.danger
                            }
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                y: 12
                                width: 3
                                height: 3
                                radius: 1.5
                                color: Theme.danger
                            }
                        }
                        ToolTip.visible: keyHover.hovered
                        ToolTip.text: keyStatus.tip
                        ToolTip.delay: 400
                        HoverHandler { id: keyHover }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: Theme.configLabelWidth
                        horizontalAlignment: Text.AlignRight
                        text: SettingsLlm.modelLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                    }
                    AppComboBox {
                        objectName: "llmModelCombo_" + card.name
                        searchable: true
                        Layout.preferredWidth: Theme.comboWidthShort
                        model: card.modelOptionsModel
                        currentIndex: card.modelIndex
                        tip: qsTranslate("LLMProfileCardWidget", "Model id used for translation and OCR.")
                        onActivated: function(index) {
                            SettingsLlm.setModelChoice(card.name, "model", index)
                        }
                    }
                    IconButton {
                        iconSource: "../assets/icons/add.svg"
                        tip: qsTranslate("LLMProfileCardWidget", "Add model")
                        onClicked: {
                            page.promptProfile = card.name
                            page.promptField = "model"
                            addModelDialog.openFor("",
                                qsTranslate("LLMProfileCardWidget", "Add model"),
                                qsTranslate("LLMProfileCardWidget", "Model name"))
                        }
                    }
                    IconButton {
                        iconSource: "../assets/icons/close.svg"
                        iconTint: Theme.textSecondary
                        tip: qsTranslate("LLMProfileCardWidget", "Delete current model")
                        onClicked: SettingsLlm.removeCurrentModel(card.name, "model")
                    }
                    IconButton {
                        iconSource: "../assets/icons/model_list.svg"
                        iconTint: Theme.textSecondary
                        tip: qsTranslate("LLMProfileCardWidget", "Edit model list")
                        onClicked: SettingsLlm.openModelListEditor(card.name, "model")
                    }
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: card.imageSupport
                    spacing: Theme.space2

                    Text {
                        Layout.preferredWidth: Theme.configLabelWidth
                        horizontalAlignment: Text.AlignRight
                        text: SettingsLlm.imageModelLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                    }
                    AppComboBox {
                        objectName: "llmImageModelCombo_" + card.name
                        searchable: true
                        Layout.preferredWidth: Theme.comboWidthShort
                        model: card.imageModelOptionsModel
                        currentIndex: card.imageModelIndex
                        tip: qsTranslate("LLMProfileCardWidget", "Model id used for online inpainting.")
                        onActivated: function(index) {
                            SettingsLlm.setModelChoice(card.name, "image_model", index)
                        }
                    }
                    IconButton {
                        iconSource: "../assets/icons/add.svg"
                        tip: qsTranslate("LLMProfileCardWidget", "Add image model")
                        onClicked: {
                            page.promptProfile = card.name
                            page.promptField = "image_model"
                            addModelDialog.openFor("",
                                qsTranslate("LLMProfileCardWidget", "Add image model"),
                                qsTranslate("LLMProfileCardWidget", "Image model name"))
                        }
                    }
                    IconButton {
                        iconSource: "../assets/icons/close.svg"
                        iconTint: Theme.textSecondary
                        tip: qsTranslate("LLMProfileCardWidget", "Delete current image model")
                        onClicked: SettingsLlm.removeCurrentModel(card.name, "image_model")
                    }
                    IconButton {
                        iconSource: "../assets/icons/model_list.svg"
                        iconTint: Theme.textSecondary
                        tip: qsTranslate("LLMProfileCardWidget", "Edit image model list")
                        onClicked: SettingsLlm.openModelListEditor(card.name, "image_model")
                    }
                    Item { Layout.fillWidth: true }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: card.expanded
                    spacing: Theme.space2

                    AppButton {
                        objectName: "llmTestConnectionButton_" + card.name
                        enabled: !card.busy
                        text: qsTranslate("LLMProfileCardWidget", "Test Connection")
                        onClicked: SettingsLlm.testConnection(card.name)
                    }
                    AppButton {
                        objectName: "llmFetchModelsButton_" + card.name
                        enabled: !card.busy
                        text: qsTranslate("LLMProfileCardWidget", "Fetch Models")
                        onClicked: SettingsLlm.fetchModels(card.name)
                    }
                    AppButton {
                        objectName: "llmTestImageButton_" + card.name
                        visible: card.imageSupport
                        enabled: !card.busy
                        text: qsTranslate("LLMProfileCardWidget", "Test Image Endpoint")
                        onClicked: SettingsLlm.testImageConnection(card.name)
                    }
                    AppButton {
                        objectName: "llmFetchImageModelsButton_" + card.name
                        visible: card.imageSupport
                        enabled: !card.busy
                        text: qsTranslate("LLMProfileCardWidget", "Fetch Image Models")
                        onClicked: SettingsLlm.fetchImageModels(card.name)
                    }
                    Item { Layout.fillWidth: true }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    visible: card.expanded
                    spacing: Theme.space2

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: connectionContent.implicitHeight + Theme.space3 * 2
                        radius: Theme.radiusMd
                        color: Theme.bgRecessed
                        border.width: 1
                        border.color: Theme.border

                        ColumnLayout {
                            id: connectionContent
                            x: Theme.space3
                            y: Theme.space2
                            width: parent.width - Theme.space3 * 2
                            spacing: Theme.space2

                            Text {
                                text: SettingsLlm.connectionTitle
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.spaceHalf

                                Text {
                                    text: SettingsLlm.hostLabel
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textSecondary
                                }
                                AppTextField {
                                    objectName: "llmHostField_" + card.name
                                    Layout.fillWidth: true
                                    placeholderText: "https://api.openai.com/v1"
                                    fieldValue: card.apiHost
                                    onEdited: function(text) {
                                        SettingsLlm.setFieldText(card.name, "api_host", text)
                                    }
                                }
                                Text {
                                    text: qsTranslate("LLMProfileCardWidget", "OpenAI-compatible API base URL.")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textMuted
                                    wrapMode: Text.Wrap
                                    Layout.fillWidth: true
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: Theme.spaceHalf

                                Text {
                                    text: SettingsLlm.apiKeyLabel
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textSecondary
                                }
                                AppTextField {
                                    objectName: "llmKeyField_" + card.name
                                    Layout.fillWidth: true
                                    echoMode: TextInput.Password
                                    placeholderText: "sk-..."
                                    fieldValue: card.apiKey
                                    onEdited: function(text) {
                                        SettingsLlm.setFieldText(card.name, "api_key", text)
                                    }
                                }
                                Text {
                                    text: qsTranslate("LLMProfileCardWidget", "API key for this provider. Stored locally.")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textMuted
                                    wrapMode: Text.Wrap
                                    Layout.fillWidth: true
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: card.imageSupport
                                spacing: Theme.spaceHalf

                                Text {
                                    text: SettingsLlm.imageEndpointLabel
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textSecondary
                                }
                                AppTextField {
                                    Layout.fillWidth: true
                                    placeholderText: "https://api.meshy.ai/openapi/v1/image-to-image"
                                    fieldValue: card.imageBaseUrl
                                    onEdited: function(text) {
                                        SettingsLlm.setFieldText(card.name, "image_base_url", text)
                                    }
                                }
                                Text {
                                    text: qsTranslate("LLMProfileCardWidget", "Image editing endpoint. Leave empty to reuse the API host above.")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textMuted
                                    wrapMode: Text.Wrap
                                    Layout.fillWidth: true
                                }
                            }
                        }
                    }

                    Text {
                        text: SettingsLlm.generationTitle
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }

                    LlmFieldRow {
                        label: qsTranslate("LLMProfileCardWidget", "Proxy")
                        fieldKey: "proxy"
                        profileName: card.name
                        fieldValue: card.proxy
                        note: qsTranslate("LLMProfileCardWidget", "Optional HTTP proxy, e.g. http://127.0.0.1:7890.")
                    }
                    LlmFieldRow {
                        label: qsTranslate("LLMProfileCardWidget", "Requests/min")
                        fieldKey: "requests_per_minute"
                        profileName: card.name
                        fieldValue: card.requestsPerMinute
                        note: qsTranslate("LLMProfileCardWidget", "Maximum requests per minute. 0 = unlimited.")
                    }
                    LlmFieldRow {
                        label: qsTranslate("LLMProfileCardWidget", "Delay (s)")
                        fieldKey: "delay"
                        profileName: card.name
                        fieldValue: card.delay
                        note: qsTranslate("LLMProfileCardWidget", "Minimum delay between requests, in seconds.")
                    }
                    LlmFieldRow {
                        label: qsTranslate("LLMProfileCardWidget", "Temperature")
                        fieldKey: "temperature"
                        profileName: card.name
                        fieldValue: card.temperature
                        note: qsTranslate("LLMProfileCardWidget", "Sampling temperature.")
                    }
                    LlmFieldRow {
                        label: qsTranslate("LLMProfileCardWidget", "Top P")
                        fieldKey: "top_p"
                        profileName: card.name
                        fieldValue: card.topP
                        note: qsTranslate("LLMProfileCardWidget", "Top-p sampling.")
                    }
                    LlmFieldRow {
                        label: qsTranslate("LLMProfileCardWidget", "Max Tokens")
                        fieldKey: "max_tokens"
                        profileName: card.name
                        fieldValue: card.maxTokens
                        note: qsTranslate("LLMProfileCardWidget", "Maximum response tokens. Leave empty for no limit.")
                    }

                    SettingRow {
                        label: qsTranslate("LLMProfileCardWidget", "Reasoning Effort")
                        note: qsTranslate("LLMProfileCardWidget", "Override the model's reasoning effort. Default lets the API decide.")

                        AppComboBox {
                            Layout.preferredWidth: Theme.comboWidthMedium
                            model: [
                                SettingsLlm.reasoningDefaultLabel,
                                "none", "low", "medium", "high", "xhigh", "max"
                            ]
                            currentIndex: card.reasoningEffortIndex
                            onActivated: function(index) {
                                SettingsLlm.setReasoningEffortIndex(card.name, index)
                            }
                        }
                    }

                    SettingRow {
                        label: ""
                        note: qsTranslate("LLMProfileCardWidget", "Request responses with the translation JSON schema. Disable if the provider rejects it.")

                        AppCheckBox {
                            text: qsTranslate("LLMProfileCardWidget", "Return JSON Schema")
                            checked: card.returnJsonSchema
                            onClicked: SettingsLlm.setFieldBool(card.name, "return_json_schema", checked)
                        }
                    }

                    Text {
                        text: qsTranslate("LLMProfileCardWidget", "Text")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.weight: Font.DemiBold
                        color: Theme.textPrimary
                    }
                    Text {
                        text: qsTranslate("LLMProfileCardWidget", "Instructions")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textSecondary
                    }
                    AppTextArea {
                        Layout.fillWidth: true
                        preferredLines: 3
                        fieldValue: card.systemPrompt
                        onEdited: function(text) {
                            SettingsLlm.setFieldText(card.name, "system_prompt", text)
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: qsTranslate("LLMProfileCardWidget", "Optional custom instructions appended to the translation system prompt.")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textMuted
                        wrapMode: Text.Wrap
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: card.visionSupport
                        spacing: Theme.space1

                        Text {
                            text: qsTranslate("LLMProfileCardWidget", "Vision (OCR)")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            text: qsTranslate("LLMProfileCardWidget", "OCR Prompt")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        AppTextArea {
                            Layout.fillWidth: true
                            preferredLines: 3
                            fieldValue: card.ocrPrompt
                            onEdited: function(text) {
                                SettingsLlm.setFieldText(card.name, "ocr_prompt", text)
                            }
                        }
                        Text {
                            text: qsTranslate("LLMProfileCardWidget", "OCR System Prompt")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        AppTextArea {
                            Layout.fillWidth: true
                            preferredLines: 3
                            fieldValue: card.ocrSystemPrompt
                            onEdited: function(text) {
                                SettingsLlm.setFieldText(card.name, "ocr_system_prompt", text)
                            }
                        }
                    }

                    SettingRow {
                        visible: card.visionSupport
                        label: qsTranslate("LLMProfileCardWidget", "Detail Level")
                        note: qsTranslate("LLMProfileCardWidget", "Image detail level sent to vision-capable providers.")

                        AppComboBox {
                            Layout.preferredWidth: Theme.comboWidthMedium
                            model: ["auto", "low", "high"]
                            currentIndex: card.ocrDetailLevelIndex
                            onActivated: function(index) {
                                SettingsLlm.setOcrDetailLevelIndex(card.name, index)
                            }
                        }
                    }

                    LlmFieldRow {
                        visible: card.visionSupport
                        label: qsTranslate("LLMProfileCardWidget", "Max Tokens")
                        fieldKey: "ocr_max_response_tokens"
                        profileName: card.name
                        fieldValue: card.ocrMaxResponseTokens
                        note: qsTranslate("LLMProfileCardWidget", "Maximum tokens for the OCR response.")
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: card.imageSupport
                        spacing: Theme.space1

                        Text {
                            text: qsTranslate("LLMProfileCardWidget", "Image (Inpainting)")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.weight: Font.DemiBold
                            color: Theme.textPrimary
                        }
                        Text {
                            text: qsTranslate("LLMProfileCardWidget", "Image Prompt")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        AppTextArea {
                            Layout.fillWidth: true
                            preferredLines: 3
                            fieldValue: card.imagePrompt
                            onEdited: function(text) {
                                SettingsLlm.setFieldText(card.name, "image_prompt", text)
                            }
                        }
                    }
                }

                Text {
                    visible: card.statusText.length > 0
                    Layout.fillWidth: true
                    text: card.statusText
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                    wrapMode: Text.Wrap
                }
            }
        }
    }
}
