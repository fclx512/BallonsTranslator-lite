import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "typesettingPage"
    spacing: Theme.space4
    Layout.fillWidth: true

    FontExcludeDialog {
        id: fontDialog
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Default Font Format")

        GridLayout {
            Layout.fillWidth: true
            columns: 3
            columnSpacing: Theme.space4
            rowSpacing: Theme.space2

            ColumnLayout {
                spacing: Theme.spaceHalf
                Text {
                    text: qsTranslate("ConfigPanel", "Font Size")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                AppComboBox {
                    Layout.preferredWidth: Theme.comboWidthShort
                    model: [
                        qsTranslate("ConfigPanel", "decide by program"),
                        qsTranslate("ConfigPanel", "use global setting")
                    ]
                    currentIndex: SettingsTypesetting.letFntsizeFlag
                    tip: qsTranslate("ConfigPanel", "decide by program: Use OCR-detected font size and enable adaptive resizing to fit text regions.")
                    onActivated: function(index) {
                        SettingsTypesetting.setLetFntsizeFlag(index)
                    }
                }
            }

            ColumnLayout {
                spacing: Theme.spaceHalf
                Text {
                    text: qsTranslate("ConfigPanel", "Stroke Size")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                AppComboBox {
                    Layout.preferredWidth: Theme.comboWidthShort
                    model: [
                        qsTranslate("ConfigPanel", "decide by program"),
                        qsTranslate("ConfigPanel", "use global setting")
                    ]
                    currentIndex: SettingsTypesetting.letFntstrokeFlag
                    tip: qsTranslate("ConfigPanel", "decide by program: Calculate stroke width from OCR-detected text properties.")
                    onActivated: function(index) {
                        SettingsTypesetting.setLetFntstrokeFlag(index)
                    }
                }
            }

            ColumnLayout {
                spacing: Theme.spaceHalf
                Text {
                    text: qsTranslate("ConfigPanel", "Alignment")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                AppComboBox {
                    Layout.preferredWidth: Theme.comboWidthShort
                    model: [
                        qsTranslate("ConfigPanel", "decide by program"),
                        qsTranslate("ConfigPanel", "use global setting")
                    ]
                    currentIndex: SettingsTypesetting.letAlignmentFlag
                    tip: qsTranslate("ConfigPanel", "decide by program: Detect alignment (left/center/right) from the text region shape.")
                    onActivated: function(index) {
                        SettingsTypesetting.setLetAlignmentFlag(index)
                    }
                }
            }

            ColumnLayout {
                spacing: Theme.spaceHalf
                Text {
                    text: qsTranslate("ConfigPanel", "Writing-mode")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                AppComboBox {
                    Layout.preferredWidth: Theme.comboWidthShort
                    model: [
                        qsTranslate("ConfigPanel", "decide by program"),
                        qsTranslate("ConfigPanel", "use global setting")
                    ]
                    currentIndex: SettingsTypesetting.letWritingModeFlag
                    tip: qsTranslate("ConfigPanel", "decide by program: Preserve the detected writing mode (horizontal/vertical) from source text.")
                    onActivated: function(index) {
                        SettingsTypesetting.setLetWritingModeFlag(index)
                    }
                }
            }

            ColumnLayout {
                spacing: Theme.spaceHalf
                Text {
                    text: qsTranslate("ConfigPanel", "Font Family")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                AppComboBox {
                    Layout.preferredWidth: Theme.comboWidthShort
                    model: [
                        qsTranslate("ConfigPanel", "Keep existing"),
                        qsTranslate("ConfigPanel", "Always use global setting")
                    ]
                    currentIndex: SettingsTypesetting.letFamilyFlag
                    tip: qsTranslate("ConfigPanel", "Keep existing: Preserve each block's existing font family (if set). Always use global setting: Override all blocks with the global default font family.")
                    onActivated: function(index) {
                        SettingsTypesetting.setLetFamilyFlag(index)
                    }
                }
            }

            ColumnLayout {
                spacing: Theme.spaceHalf
                Text {
                    text: qsTranslate("ConfigPanel", "Font Color")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.textSecondary
                }
                AppComboBox {
                    Layout.preferredWidth: Theme.comboWidthShort
                    model: [
                        qsTranslate("ConfigPanel", "decide by program"),
                        qsTranslate("ConfigPanel", "use global setting")
                    ]
                    currentIndex: SettingsTypesetting.letFntcolorFlag
                    tip: qsTranslate("ConfigPanel", "decide by program: Use the color auto-extracted from the source image for each block. Stroke color still follows the global setting.")
                    onActivated: function(index) {
                        SettingsTypesetting.setLetFntcolorFlag(index)
                    }
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Fonts")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Font Exclusion")
            note: qsTranslate("ConfigPanel", "<p>Hide selected fonts from all font selection dropdowns. Useful for filtering out <b>unusable or decorative</b> fonts.</p>")

            AppButton {
                objectName: "excludeFontsButton"
                Layout.preferredWidth: Theme.comboWidthShort
                text: qsTranslate("ConfigPanel", "Exclude Fonts...")
                onClicked: {
                    SettingsFonts.prepareDialog()
                    fontDialog.open()
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Max Font Size (px)")
            note: qsTranslate("ConfigPanel", "<p>Maximum allowed font size in pixels. Text that would render larger than this limit is <b>scaled down</b> automatically.</p>")

            AppNumberField {
                objectName: "maxFontSizeField"
                minimum: 10
                maximum: 1000
                fieldValue: SettingsTypesetting.maxFontSize
                onValueEdited: function(newValue) {
                    SettingsTypesetting.setMaxFontSize(newValue)
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Text formatting")

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Convert all translated text to uppercase. Useful for certain <b>typographic styles</b> or all-caps conventions.</p>")

            AppCheckBox {
                objectName: "uppercaseCheck"
                text: qsTranslate("ConfigPanel", "To uppercase")
                checked: SettingsTypesetting.letUppercase
                onClicked: SettingsTypesetting.setLetUppercase(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>After a run, shrink each text block to fit its translated text. Disable to keep the blocks exactly as you placed them — useful when you want to run background cleanup (inpaint) before translating, since empty blocks would otherwise collapse to a tiny sliver.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Shrink text blocks after running")
                checked: SettingsTypesetting.autoSqueezeAfterRun
                onClicked: SettingsTypesetting.setAutoSqueezeAfterRun(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>After a run, refit text in blocks detected by Koharu so the lines follow the bubble outline and the font size shrinks until it fits. Blocks without a bubble outline keep the rectangular behavior.</p>")

            AppCheckBox {
                objectName: "autoLayoutCheck"
                text: qsTranslate("ConfigPanel", "Fit text inside detected bubbles")
                checked: SettingsTypesetting.letAutolayout
                onClicked: SettingsTypesetting.setLetAutolayout(checked)
            }
        }

        SettingRow {
            visible: SettingsTypesetting.letAutolayout
            label: qsTranslate("ConfigPanel", "Auto layout bubble margin")
            note: qsTranslate("ConfigPanel", "<p>Space kept between text ink and the bubble outline, as a fraction of the character size. It also applies to manual bubble wrapping and never drops below 4 pixels.</p>")

            AppNumberField {
                objectName: "bubbleMarginField"
                minimum: 0
                maximum: 1
                decimals: 2
                stepSize: 0.05
                fieldValue: SettingsTypesetting.bubbleMargin
                onValueEdited: function(newValue) {
                    SettingsTypesetting.setBubbleMargin(newValue)
                }
            }
        }

        SettingRow {
            visible: SettingsTypesetting.letAutolayout
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Automatic font sizing balances dialogue around the page or selection median. Short text can grow in roomy bubbles. Similar text in a shared bubble uses one common size.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Consistent dialogue size")
                checked: SettingsTypesetting.consistentDialogueSize
                onClicked: SettingsTypesetting.setConsistentDialogueSize(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When you add a stroke to a text block, its color starts as the <b>inverse</b> of the block's font color (black text gets a white stroke, white text gets a black stroke). After that the stroke color is a manual value and no longer follows later font-color changes. Disable to start new strokes with the default black.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Stroke color follows text color on creation")
                checked: SettingsTypesetting.strokeAutoFollow
                onClicked: SettingsTypesetting.setStrokeAutoFollow(checked)
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Text Format Presets")

        Text {
            Layout.fillWidth: true
            text: qsTranslate("ConfigPanel", "Comma-separated values — used in font format panel dropdowns.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.Wrap
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Font Size:")

            AppTextField {
                objectName: "fontSizePresetsField"
                placeholderText: qsTranslate("ConfigPanel", "comma-separated values")
                fieldValue: SettingsTypesetting.fontSizePresets
                onEdited: function(text) {
                    SettingsTypesetting.setFontSizePresets(text)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Line Spacing:")

            AppTextField {
                objectName: "lineSpacingPresetsField"
                placeholderText: qsTranslate("ConfigPanel", "comma-separated values")
                fieldValue: SettingsTypesetting.lineSpacingPresets
                onEdited: function(text) {
                    SettingsTypesetting.setLineSpacingPresets(text)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Letter Spacing:")

            AppTextField {
                objectName: "letterSpacingPresetsField"
                placeholderText: qsTranslate("ConfigPanel", "comma-separated values")
                fieldValue: SettingsTypesetting.letterSpacingPresets
                onEdited: function(text) {
                    SettingsTypesetting.setLetterSpacingPresets(text)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Opacity:")

            AppTextField {
                objectName: "opacityPresetsField"
                placeholderText: qsTranslate("ConfigPanel", "comma-separated values")
                fieldValue: SettingsTypesetting.opacityPresets
                onEdited: function(text) {
                    SettingsTypesetting.setOpacityPresets(text)
                }
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Quick Symbol Palette")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Quick insert characters")
            note: qsTranslate("ConfigPanel", "<p>Characters offered in the <b>Quick Symbol</b> palette's custom section. Insert them with the quick-symbol shortcut while editing text.</p>")

            AppTextField {
                objectName: "quickCharsField"
                Layout.preferredWidth: Theme.comboWidthLong
                fieldValue: SettingsTypesetting.quickInsertCharacters
                onEdited: function(text) {
                    SettingsTypesetting.setQuickInsertCharacters(text)
                }
            }
        }

        SettingRow {
            label: qsTranslate("ConfigPanel", "Soft keyboard trigger scope")
            note: qsTranslate("ConfigPanel", "<p>When <b>Soft Keyboard</b> is enabled (text panel rail), it pops up on focusing a text box. Checked = source box only; unchecked = both source and translation boxes.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Source box only")
                checked: SettingsTypesetting.symbolKeyboardSourceOnly
                onClicked: SettingsTypesetting.setSymbolKeyboardSourceOnly(checked)
            }
        }
    }

    SectionCard {
        Layout.fillWidth: true
        Layout.leftMargin: Theme.space2
        Layout.rightMargin: Theme.space2
        title: qsTranslate("ConfigPanel", "Vertical Text")

        SettingRow {
            label: qsTranslate("ConfigPanel", "Punctuation Position")
            note: qsTranslate("ConfigPanel", "<p>Choose punctuation alignment:</p><p><b>Centered</b> — traditional CJK style (Traditional Chinese / Japanese)<br/><b>Edge-aligned</b> — modern style (Simplified Chinese)</p>")

            AppComboBox {
                objectName: "punctuationCombo"
                Layout.preferredWidth: Theme.comboWidthLong
                model: [
                    qsTranslate("ConfigPanel", "Centered (Traditional Chinese / Japanese)"),
                    qsTranslate("ConfigPanel", "Edge-aligned (Simplified Chinese)")
                ]
                currentIndex: SettingsTypesetting.punctuationPosition
                onActivated: function(index) {
                    SettingsTypesetting.setPunctuationPosition(index)
                }
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Remove extra spacing around punctuation in <b>vertical</b> text.</p>")

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Compact punctuation spacing")
                checked: SettingsTypesetting.compactPunctuation
                onClicked: SettingsTypesetting.setCompactPunctuation(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>When enabled, 「」『』 <b>corner brackets</b> in <b>vertical</b> text use half-width compact layout, matching narrow half-width punctuation width instead of full-width CJK character width. Use the sub-option below to also apply the effect to <b>horizontal</b> text.</p>")

            AppCheckBox {
                objectName: "halfwidthCheck"
                text: qsTranslate("ConfigPanel", "Compact 「」『』 in vertical text (half-width style)")
                checked: SettingsTypesetting.halfwidthCornerBrackets
                onClicked: SettingsTypesetting.setHalfwidthCornerBrackets(checked)
            }
        }

        SettingRow {
            visible: SettingsTypesetting.halfwidthCornerBrackets
            Layout.leftMargin: Theme.space6
            label: ""

            AppCheckBox {
                text: qsTranslate("ConfigPanel", "Also apply in horizontal text")
                checked: SettingsTypesetting.halfwidthHorizontal
                onClicked: SettingsTypesetting.setHalfwidthHorizontal(checked)
            }
        }

        SettingRow {
            label: ""
            note: qsTranslate("ConfigPanel", "<p>Automatically combine matching character runs into one upright horizontal unit in <b>vertical</b> text. Applied to translated results after each run, or to the whole project via <b>Apply</b>.</p>")

            RowLayout {
                spacing: Theme.spaceInline

                AppCheckBox {
                    objectName: "tcyCheck"
                    text: qsTranslate("ConfigPanel", "Automatic Tate-chu-yoko")
                    checked: SettingsTypesetting.autoTateChuYoko
                    onClicked: SettingsTypesetting.setAutoTateChuYoko(checked)
                }
                AppButton {
                    objectName: "tcyApplyButton"
                    visible: SettingsTypesetting.autoTateChuYoko
                    Layout.preferredWidth: Theme.comboWidthShort
                    text: qsTranslate("ConfigPanel", "Apply")
                    onClicked: SettingsTypesetting.applyAutoTateChuYoko()
                }
            }
        }

        SettingRow {
            visible: SettingsTypesetting.autoTateChuYoko
            Layout.leftMargin: Theme.space6
            label: qsTranslate("ConfigPanel", "Maximum Run Length")

            AppNumberField {
                minimum: 1
                maximum: 99
                fieldValue: SettingsTypesetting.tcyMaxLength
                onValueEdited: function(newValue) {
                    SettingsTypesetting.setTcyMaxLength(newValue)
                }
            }
        }

        SettingRow {
            visible: SettingsTypesetting.autoTateChuYoko
            Layout.leftMargin: Theme.space6
            label: qsTranslate("ConfigPanel", "Character Sets")

            RowLayout {
                spacing: Theme.space4

                AppCheckBox {
                    text: qsTranslate("ConfigPanel", "Numbers")
                    checked: SettingsTypesetting.tcyNumbers
                    onClicked: SettingsTypesetting.setTcyNumbers(checked)
                }
                AppCheckBox {
                    text: qsTranslate("ConfigPanel", "Letters")
                    checked: SettingsTypesetting.tcyLetters
                    onClicked: SettingsTypesetting.setTcyLetters(checked)
                }
            }
        }

        SettingRow {
            visible: SettingsTypesetting.autoTateChuYoko
            Layout.leftMargin: Theme.space6
            label: qsTranslate("ConfigPanel", "Additional Characters")

            AppTextField {
                Layout.preferredWidth: Theme.comboWidthShort
                fieldValue: SettingsTypesetting.tcyAdditionalChars
                onEdited: function(text) {
                    SettingsTypesetting.setTcyAdditionalChars(text)
                }
            }
        }

        Text {
            objectName: "tcyApplyStatusText"
            visible: SettingsTypesetting.applyStatus.length > 0
            Layout.fillWidth: true
            text: SettingsTypesetting.applyStatus
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.warning
            wrapMode: Text.Wrap
        }
    }
}
