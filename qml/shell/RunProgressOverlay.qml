import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Pipeline 1.0
import "../components"

// Pipeline run overlay: scrim over the shell content (below the title bar)
// with a centered progress card.  Mirrors ui/pipeline_progress_overlay.py:
// shown while Pipeline.isRunning, hides again on finish/fail/cancel; Esc is
// deliberately not a stop key, stopping goes through the explicit button.
Item {
    id: root

    objectName: "runProgressOverlay"
    visible: Pipeline.isRunning
    focus: visible
    activeFocusOnTab: false

    readonly property real fraction: Math.max(0, Math.min(1, Pipeline.progressFraction))
    readonly property bool stopping: Pipeline.runState === "cancelling"

    readonly property string stageTitle: {
        if (stopping)
            return qsTranslate("PipelineProgressPanel", "Stopping...")
        switch (Pipeline.currentStage) {
        case "detect":
            return qsTranslate("PipelineRunDialog", "Detect text")
        case "ocr":
            return qsTranslate("PipelineRunDialog", "Recognize text")
        case "translate":
            return qsTranslate("PipelineRunDialog", "Translate text")
        case "inpaint":
            return qsTranslate("PipelineRunDialog", "Repair images")
        case "render":
            return qsTranslate("PipelineRunDialog", "Render result images")
        }
        return qsTranslate("PipelineProgressPanel", "Preparing task")
    }

    readonly property string pageText: {
        var total = Pipeline.runTotalPages
        if (total > 0) {
            var index = Math.min(total, Pipeline.completedPages + 1)
            var text = qsTranslate("PipelineProgressPanel", "Page %1 of %2")
                .replace("%1", String(index))
                .replace("%2", String(total))
            if (Pipeline.activePage.length > 0)
                text += " · " + Pipeline.activePage
            return text
        }
        return Pipeline.activePage
    }

    Keys.onPressed: function(event) {
        event.accepted = true
    }
    Keys.onReleased: function(event) {
        event.accepted = true
    }

    // Scrim: dims the canvas/panels and swallows mouse, wheel and hover input.
    Rectangle {
        anchors.fill: parent
        color: Qt.rgba(0, 0, 0, 0.62)
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        hoverEnabled: true
        preventStealing: true
        cursorShape: Qt.ArrowCursor
        onPressed: function(mouse) {
            mouse.accepted = true
            root.forceActiveFocus()
        }
        onClicked: function(mouse) { mouse.accepted = true }
        onDoubleClicked: function(mouse) { mouse.accepted = true }
        onWheel: function(wheel) { wheel.accepted = true }
    }

    Rectangle {
        id: panel
        objectName: "runProgressPanel"
        anchors.centerIn: parent
        width: Math.min(520, Math.max(280, parent.width - 2 * Theme.space4))
        height: panelColumn.implicitHeight + 2 * Theme.space4
        radius: Theme.radiusMd
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border

        ColumnLayout {
            id: panelColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: Theme.space4
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space3

                Text {
                    objectName: "runProgressStage"
                    Layout.fillWidth: true
                    text: root.stageTitle
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizePageTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }

                Text {
                    objectName: "runProgressPercent"
                    text: Math.round(root.fraction * 100) + "%"
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeBody
                    color: Theme.textSecondary
                    verticalAlignment: Text.AlignVCenter
                }
            }

            Rectangle {
                objectName: "runProgressTrack"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.space1 + Theme.spaceHalf
                radius: Theme.radiusSm
                color: Theme.bgInput

                Rectangle {
                    objectName: "runProgressFill"
                    height: parent.height
                    width: parent.width * root.fraction
                    radius: parent.radius
                    color: root.stopping ? Theme.textMuted : Theme.accent
                    Behavior on width {
                        enabled: Theme.animationEnabled
                        NumberAnimation { duration: Theme.motionFast }
                    }
                }
            }

            Text {
                objectName: "runProgressPage"
                visible: root.pageText.length > 0
                Layout.fillWidth: true
                text: root.pageText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                elide: Text.ElideRight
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

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Theme.space1
                spacing: Theme.space3

                Text {
                    objectName: "runProgressHint"
                    Layout.fillWidth: true
                    text: qsTranslate("PipelineProgressPanel", "Saved pages are kept when stopping.")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textMuted
                    wrapMode: Text.WordWrap
                }

                AppButton {
                    objectName: "runProgressCancelButton"
                    variant: "secondary"
                    text: root.stopping
                          ? qsTranslate("PipelineProgressPanel", "Stopping...")
                          : qsTranslate("PipelineProgressPanel", "Stop task")
                    enabled: Pipeline.isRunning && !root.stopping
                    onClicked: Pipeline.cancel()
                }
            }
        }
    }
}
