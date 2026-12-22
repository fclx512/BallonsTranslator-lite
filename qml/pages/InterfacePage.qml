import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "interfacePage"
    spacing: Theme.space4
    Layout.fillWidth: true

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Appearance")

        SettingRow {
            label: qsTranslate("ConfigPanel", "UI Theme")
            note: qsTranslate("ConfigPanel", "<p>Switch the built-in light/dark color pair. Both pairs stay available and the choice is saved to <b>config.json</b>.</p>")

            AppComboBox {
                objectName: "themeCombo"
                Layout.preferredWidth: Theme.comboWidthShort
                implicitHeight: 34
                font.pixelSize: 14
                model: [
                    qsTranslate("ConfigPanel", "Neutral Gray (Antheia)"),
                    qsTranslate("ConfigPanel", "Classic Blue-Gray (EVA)")
                ]
                currentIndex: Settings.themeFamily
                onActivated: function(index) {
                    Settings.setThemeFamily(index)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Animation")
            note: qsTranslate("ConfigPanel", "<p>Controls UI transition smoothness:</p><p><b>Auto</b> — matches display refresh rate<br/><b>Specific FPS</b> — cap GPU usage<br/><b>Off</b> — disables all animations</p>")

            AppComboBox {
                Layout.preferredWidth: Theme.comboWidthShort
                implicitHeight: 34
                font.pixelSize: 14
                model: [
                    qsTranslate("ConfigPanel", "Auto (match display)"),
                    "60 FPS",
                    "30 FPS",
                    qsTranslate("ConfigPanel", "Off (no animation)")
                ]
                currentIndex: Settings.animationMode
                onActivated: function(index) {
                    Settings.setAnimationMode(index)
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Canvas")

        SettingRow {
            label: ""
            Layout.bottomMargin: Settings.fitWindow ? 0 : Theme.space1
            note: qsTranslate("ConfigPanel", "<p>Automatically scale the image to fit the window when opening a project. Avoids <b>manual zooming</b> on every file open.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Fit image to window when opening")
                checked: Settings.fitWindow
                onClicked: Settings.setFitWindow(checked)
            }
        }

        SettingRow {
            objectName: "fitWindowPageSwitchRow"
            visible: Settings.fitWindow
            Layout.leftMargin: Theme.space6
            label: ""

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Also fit when switching pages")
                checked: Settings.fitWindowOnPageSwitch
                onClicked: Settings.setFitWindowOnPageSwitch(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Displays the block <b>sequence number</b> at the top-left corner of each text block on the canvas. Disable to avoid occlusion when working with small fonts.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Sequence Badge")
                checked: Settings.showSeqBadge
                onClicked: Settings.setShowSeqBadge(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Displays the <b>block tag</b> badge at the top-right corner of each text block on the canvas (e.g. blocks flagged with low OCR confidence).</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Tag Badge")
                checked: Settings.showTagBadge
                onClicked: Settings.setShowTagBadge(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When translation text exceeds the block boundary, <b>clip it</b> instead of enlarging the block. A <b>yellow border</b> indicates clipping. Drag a corner handle to resize and un-clip.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Overflow Clip")
                checked: Settings.clipTextOverflow
                onClicked: Settings.setClipTextOverflow(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When checked, <b>text stroke and shadow</b> remain visible while dragging or resizing a text block. Uncheck for maximum frame rate during resize.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Show decorations while resizing")
                checked: Settings.showDecorationsDuringDrag
                onClicked: Settings.setShowDecorationsDuringDrag(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Undo Steps Limit")
            note: qsTranslate("ConfigPanel", "<p>Maximum number of undo steps kept per page. <b>0</b> means unlimited. Applies to both the text and drawing histories; the oldest steps are dropped first once the limit is reached. Changing the limit applies right away if the history is empty, otherwise after the next page switch.</p>")

            AppNumberField {
                objectName: "undoLimitField"
                minimum: 0
                maximum: 500
                implicitHeight: 42
                font.pixelSize: 15
                fieldValue: Settings.undoStepsLimit
                onValueEdited: function(newValue) {
                    Settings.setUndoStepsLimit(newValue)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Region Re-detect Detector")
            note: qsTranslate("ConfigPanel", "<p>Detector used by the bottom-bar <b>region re-detect</b> tool: drag a box on the canvas and detection + OCR run inside it only. Its point is to run a <b>different</b> detector than the pipeline's, so it is not tied to the bottom-bar selector.</p><p><b>PP-OCRv6</b> is the recommended value: a small crop is fed at native resolution, which makes it noticeably finer at catching text a whole-page pass misses.</p>")

            AppComboBox {
                objectName: "redetectDetectorCombo"
                Layout.preferredWidth: Theme.comboWidthShort
                implicitHeight: 34
                font.pixelSize: 14
                model: Settings.redetectDetectorsModel
                currentIndex: Settings.redetectDetector
                onActivated: function(index) {
                    Settings.setRedetectDetector(index)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Region Re-detect Device")
            note: qsTranslate("ConfigPanel", "<p>Device the region re-detect detector runs on. <b>CPU</b> is the default: this workload is one small crop at a time, and a GPU (CUDA) session costs several hundred MB of memory that cannot be reclaimed afterwards, for only ~20 ms less per gesture.</p><p>Pick <b>GPU</b> only if the CPU feels too slow.</p>")

            AppComboBox {
                objectName: "redetectDeviceCombo"
                Layout.preferredWidth: Theme.comboWidthShort
                implicitHeight: 34
                font.pixelSize: 14
                model: Settings.redetectDevicesModel
                currentIndex: Settings.redetectDevice
                onActivated: function(index) {
                    Settings.setRedetectDevice(index)
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Original Compare")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Original Compare Preset")
            note: qsTranslate("ConfigPanel", "<p>Background opacity level when using the <b>Original Compare</b> shortcut. Lower values show more of the original image beneath the translation.</p>")

            AppNumberField {
                objectName: "originalCompareField"
                minimum: 0
                maximum: 99
                implicitHeight: 42
                font.pixelSize: 15
                fieldValue: Settings.originalTransparencyPreset
                onValueEdited: function(newValue) {
                    Settings.setOriginalTransparencyPreset(newValue)
                }
            }
        }
    }
}
