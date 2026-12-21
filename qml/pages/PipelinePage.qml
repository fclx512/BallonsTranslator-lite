import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "pipelinePage"
    spacing: Theme.space4
    Layout.fillWidth: true

    property int currentTab: 0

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
        moduleOptions: SettingsPipeline.detectModuleOptions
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
        moduleOptions: SettingsPipeline.ocrModuleOptions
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
        moduleOptions: SettingsPipeline.inpaintModuleOptions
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
        moduleOptions: SettingsPipeline.translatorModuleOptions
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
