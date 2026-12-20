import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Pipeline 1.0
import "../../components"

// One workbench-style stage row: checkbox + selector for detection/OCR,
// "Engine" label + selector for translation/repair.
Item {
    id: root

    required property int stage
    required property string moduleType
    required property string label
    required property bool isChecked
    required property bool toggleVisible
    required property bool rowVisible
    required property bool selectorEnabled
    required property int moduleIndex
    required property string moduleName
    required property bool missing
    required property string tooltip
    required property var moduleModel

    objectName: "stageRow_" + moduleType
    visible: rowVisible
    implicitHeight: Theme.controlHeightSm + Theme.space2
    Layout.fillWidth: true
    Layout.preferredHeight: rowVisible ? implicitHeight : 0

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.space2
        spacing: Theme.space2

        AppCheckBox {
            visible: root.toggleVisible
            objectName: "stageToggle_" + root.moduleType
            Layout.fillWidth: true
            text: root.label
            checked: root.isChecked
            enabled: root.rowVisible
            onClicked: Pipeline.setStageEnabled(root.stage, checked)
        }

        Text {
            visible: !root.toggleVisible
            Layout.fillWidth: true
            text: qsTranslate("PipelineRunDialog", "Engine")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }

        PipelineComboBox {
            objectName: "stageCombo_" + root.moduleType
            Layout.preferredWidth: Theme.comboWidthShort
            Layout.preferredHeight: Theme.controlHeightSm
            model: root.moduleModel
            enabled: root.selectorEnabled
            currentIndex: root.moduleIndex
            currentMissing: root.missing
            currentTooltip: root.tooltip
            onActivated: function(index) {
                Pipeline.selectModuleByIndex(root.moduleType, index)
            }
        }
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: Theme.border
    }
}
