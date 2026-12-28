import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "components"

// Bottom toolbar (32px) matching ui/mainwindowbars.py::BottomBar:
// four module selectors | spacer | text-layer & original-compare sliders |
// paint / text-edit / text-block / region-redetect toggles.
Rectangle {
    id: root

    objectName: "bottomBar"
    Layout.fillWidth: true
    Layout.preferredHeight: Theme.space8
    color: Theme.bgCard

    Behavior on color {
        enabled: Theme.animationEnabled
        ColorAnimation { duration: Theme.motionNormal }
    }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 1
        color: Theme.border
    }

    RowLayout {
        anchors.fill: parent
        // Legacy QHBoxLayout margins: (60, 0, 10, 2).
        anchors.leftMargin: Theme.space10 + Theme.space5
        anchors.rightMargin: Theme.space2 + Theme.spaceHalf
        anchors.bottomMargin: Theme.spaceHalf
        spacing: Theme.space1

        ModuleSelector {
            objectName: "detectorSelector"
            kind: "textdetector"
            fallbackLabel: qsTranslate("BottomBar", "Text Detector")
            tip: qsTranslate("BottomBar", "Text Detector")
            iconSource: Qt.resolvedUrl("assets/textdetect.svg")
            currentValue: MainWindow.detectorName
        }

        ModuleSelector {
            objectName: "ocrSelector"
            kind: "ocr"
            fallbackLabel: qsTranslate("BottomBar", "OCR")
            tip: qsTranslate("BottomBar", "OCR")
            iconSource: Qt.resolvedUrl("assets/small_ocr.svg")
            currentValue: MainWindow.ocrName
        }

        ModuleSelector {
            objectName: "inpaintSelector"
            kind: "inpainter"
            fallbackLabel: qsTranslate("BottomBar", "Inpaint")
            tip: qsTranslate("BottomBar", "Inpaint")
            iconSource: Qt.resolvedUrl("assets/drawingtools_inpaint.svg")
            currentValue: MainWindow.inpaintName
        }

        Item {
            Layout.preferredWidth: Theme.space2
            Layout.fillHeight: true
            Rectangle {
                anchors.centerIn: parent
                width: 1
                height: Theme.iconSize
                color: Theme.border
            }
        }

        ModuleSelector {
            objectName: "translatorSelector"
            kind: "translator"
            fallbackLabel: qsTranslate("BottomBar", "Translator")
            tip: qsTranslate("BottomBar", "Translator")
            iconSource: Qt.resolvedUrl("assets/bottombar_translate.svg")
            currentValue: MainWindow.translatorName
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        }

        PaintSlider {
            id: textLayerSlider
            objectName: "textLayerSlider"
            caption: qsTranslate("BottomBar", "Editing layer opacity")
            value: MainWindow.textLayerOpacity
            onCommitted: MainWindow.flushPendingConfigSave()
            onMoved: MainWindow.setTextLayerOpacity(Math.round(value))
        }

        PaintSlider {
            id: originalSlider
            objectName: "originalSlider"
            caption: qsTranslate("BottomBar", "Original Compare")
            value: MainWindow.originalCompare
            onCommitted: MainWindow.flushPendingConfigSave()
            onMoved: MainWindow.setOriginalCompare(Math.round(value))
        }

        Item {
            Layout.preferredWidth: Theme.space2
            Layout.fillHeight: true
            Rectangle {
                anchors.centerIn: parent
                width: 1
                height: Theme.iconSize
                color: Theme.border
            }
        }

        IconButton {
            id: paintButton
            objectName: "paintModeButton"
            Layout.preferredWidth: Theme.space10 + Theme.spaceHalf
            Layout.preferredHeight: Theme.controlHeightSm + Theme.spaceHalf
            iconSource: Qt.resolvedUrl("assets/bottombar_paintmode.svg")
            iconSize: Theme.controlHeightSm - Theme.spaceHalf
            checked: MainWindow.paintMode
            tip: qsTranslate("BottomBar", "Enable/disable paint mode")
            onClicked: MainWindow.setPaintMode(!MainWindow.paintMode)
        }

        IconButton {
            id: textEditButton
            objectName: "textEditModeButton"
            Layout.preferredWidth: Theme.space10 + Theme.spaceHalf
            Layout.preferredHeight: Theme.controlHeightSm + Theme.spaceHalf
            iconSource: Qt.resolvedUrl("assets/bottombar_textedit.svg")
            iconSize: Theme.controlHeightSm - Theme.spaceHalf
            checked: MainWindow.textEditMode
            tip: qsTranslate("BottomBar", "Enable/disable text edit mode")
            onClicked: MainWindow.setTextEditMode(!MainWindow.textEditMode)
        }

        IconButton {
            id: textBlockButton
            objectName: "textBlockModeButton"
            visible: MainWindow.textEditMode
            Layout.preferredWidth: Theme.space10 + Theme.spaceHalf
            Layout.preferredHeight: Theme.controlHeightSm + Theme.spaceHalf
            iconSource: Qt.resolvedUrl("assets/bottombar_textblock.svg")
            iconSize: Theme.controlHeightSm - Theme.spaceHalf
            checked: MainWindow.textBlockMode
            onClicked: MainWindow.setTextBlockMode(!MainWindow.textBlockMode)
        }

        IconButton {
            id: redetectButton
            objectName: "redetectModeButton"
            visible: MainWindow.textEditMode
            Layout.preferredWidth: Theme.space10 + Theme.spaceHalf
            Layout.preferredHeight: Theme.controlHeightSm + Theme.spaceHalf
            iconSource: Qt.resolvedUrl("assets/bottombar_redetect.svg")
            iconSize: Theme.controlHeightSm - Theme.spaceHalf
            checked: MainWindow.redetectMode
            tip: qsTranslate("BottomBar", "Region re-detect: drag a box on the canvas to re-run text detection (and OCR) inside it")
            onClicked: MainWindow.setRedetectMode(!MainWindow.redetectMode)
        }
    }
}
