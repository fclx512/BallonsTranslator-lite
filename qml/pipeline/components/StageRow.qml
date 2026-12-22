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
    implicitHeight: 38
    Layout.fillWidth: true
    Layout.preferredHeight: rowVisible ? implicitHeight : 0

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.topMargin: Theme.space1
        anchors.bottomMargin: Theme.space1
        spacing: 6

        AppCheckBox {
            visible: root.toggleVisible
            objectName: "stageToggle_" + root.moduleType
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            text: root.label
            checked: root.isChecked
            enabled: root.rowVisible
            onClicked: Pipeline.setStageEnabled(root.stage, checked)
        }

        Text {
            visible: !root.toggleVisible
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            text: qsTranslate("PipelineRunDialog", "Engine")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }

        PipelineComboBox {
            objectName: "stageCombo_" + root.moduleType
            Layout.preferredWidth: 160
            Layout.preferredHeight: Theme.controlHeightSm + 2
            Layout.alignment: Qt.AlignVCenter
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
