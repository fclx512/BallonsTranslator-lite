import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components" as Shared
import "components"

// Skeleton for ui/drawingpanel.py::DrawingPanel.  Visual structure only:
// tool selection / mask-opacity slider are local QML state; module params and
// inpaint execution stay in the legacy DrawingPanel until its controller is
// split out.
Item {
    id: root

    readonly property int railWidth: Theme.space8 - Theme.space1 // 28px PanelRail
    readonly property int railButton: Theme.controlHeightSm - Theme.spaceHalf // 26px
    property string activeTool: "hand"
    property int maskOpacity: 0

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // Left panel rail (ui/panel_rail.py::PanelRail): top-aligned 26px buttons.
        Item {
            Layout.preferredWidth: root.railWidth
            Layout.fillHeight: true

            ColumnLayout {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.topMargin: Theme.space1
                spacing: Theme.space1

                IconButton {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: root.railButton
                    Layout.preferredHeight: root.railButton
                    iconSource: Qt.resolvedUrl("assets/rail_history.svg")
                    iconSize: Theme.space5
                    checkable: false
                    onClicked: MainWindow.triggerAction("inpaint_history")
                }
                Item { Layout.fillHeight: true }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: Theme.space1
            Layout.bottomMargin: Theme.space1
            Layout.leftMargin: Theme.space1
            Layout.rightMargin: Theme.space1
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space1

                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_hand.svg")
                    iconSize: Theme.space5
                    checked: root.activeTool === "hand"
                    tip: qsTranslate("_ShortcutRow", "Hand Tool")
                    onClicked: root.activeTool = "hand"
                }
                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_inpaint.svg")
                    iconSize: Theme.space5
                    checked: root.activeTool === "inpaint"
                    tip: qsTranslate("_ShortcutRow", "Inpaint Tool")
                    onClicked: root.activeTool = "inpaint"
                }
                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_rect.svg")
                    iconSize: Theme.space5
                    checked: root.activeTool === "rect"
                    tip: qsTranslate("_ShortcutRow", "Rect Tool")
                    onClicked: root.activeTool = "rect"
                }
                IconButton {
                    Layout.preferredWidth: Theme.space8
                    Layout.preferredHeight: Theme.space8
                    iconSource: Qt.resolvedUrl("assets/drawingtools_ai.svg")
                    iconSize: Theme.space5
                    checked: root.activeTool === "ai"
                    tip: qsTranslate("_ShortcutRow", "AI Inpaint")
                    onClicked: root.activeTool = "ai"
                }
                Item { Layout.fillWidth: true }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2

                Text {
                    Layout.preferredWidth: Theme.space10 * 2
                    text: qsTranslate("DrawingPanel", "Mask Opacity")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                PaintSlider {
                    Layout.fillWidth: true
                    valueWidth: 0
                    value: root.maskOpacity
                    onMoved: root.maskOpacity = Math.round(value)
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Theme.border
            }

            Shared.AppButton {
                Layout.fillWidth: true
                text: qsTranslate("DrawingPanel", "Edit in Photoshop")
                variant: "secondary"
                onClicked: MainWindow.triggerAction("edit_in_photoshop")
            }
            Shared.AppButton {
                Layout.fillWidth: true
                text: qsTranslate("DrawingPanel", "Refresh from Photoshop")
                variant: "secondary"
                onClicked: MainWindow.triggerAction("refresh_from_photoshop")
            }

            Item { Layout.fillHeight: true }
        }
    }
}
