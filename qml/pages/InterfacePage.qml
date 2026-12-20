import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    spacing: Theme.space4
    Layout.fillWidth: true

    SectionCard {
        Layout.fillWidth: true
        title: qsTranslate("ConfigPanel", "Appearance")

        SettingRow {
            label: qsTranslate("ConfigPanel", "UI Theme")
            note: qsTranslate("ConfigPanel", "<p>Switch the built-in light/dark color pair. Both pairs stay available and the choice is saved to <b>config.json</b>.</p>")

            AppComboBox {
                objectName: "themeCombo"
                Layout.preferredWidth: Theme.comboWidthMedium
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
            label: ""
            AppCheckBox {
                objectName: "darkModeCheck"
                text: qsTranslate("TitleBar", "Dark Mode")
                checked: Settings.darkMode
                onClicked: Settings.setDarkMode(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Animation")
            note: qsTranslate("ConfigPanel", "<p>Controls UI transition smoothness:</p><p><b>Auto</b> — matches display refresh rate<br/><b>Specific FPS</b> — cap GPU usage<br/><b>Off</b> — disables all animations</p>")

            AppComboBox {
                Layout.preferredWidth: Theme.comboWidthMedium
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
        title: qsTranslate("ConfigPanel", "Canvas")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Fit image to window when opening")
            note: qsTranslate("ConfigPanel", "<p>Automatically scale the image to fit the window when opening a project. Avoids <b>manual zooming</b> on every file open.</p>")

            AppCheckBox {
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
            label: qsTranslate("ConfigPanel", "Sequence Badge")
            note: qsTranslate("ConfigPanel", "<p>Displays the block <b>sequence number</b> at the top-left corner of each text block on the canvas. Disable to avoid occlusion when working with small fonts.</p>")

            AppCheckBox {
                checked: Settings.showSeqBadge
                onClicked: Settings.setShowSeqBadge(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Tag Badge")
            note: qsTranslate("ConfigPanel", "<p>Displays the <b>block tag</b> badge at the top-right corner of each text block on the canvas (e.g. blocks flagged with low OCR confidence).</p>")

            AppCheckBox {
                checked: Settings.showTagBadge
                onClicked: Settings.setShowTagBadge(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Overflow Clip")
            note: qsTranslate("ConfigPanel", "<p>When translation text exceeds the block boundary, <b>clip it</b> instead of enlarging the block. A <b>yellow border</b> indicates clipping. Drag a corner handle to resize and un-clip.</p>")

            AppCheckBox {
                checked: Settings.clipTextOverflow
                onClicked: Settings.setClipTextOverflow(checked)
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Show decorations while resizing")

            AppCheckBox {
                checked: Settings.showDecorationsDuringDrag
                onClicked: Settings.setShowDecorationsDuringDrag(checked)
            }
        }
    }
}
