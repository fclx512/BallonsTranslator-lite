pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

// Editable style parameter form shared by global-library, base-style,
// variant and ungrouped modes of FontStyleManagerDialog.  Values are plain
// field maps from the controller (`global_styles_qml.field_values` shape).
ColumnLayout {
    id: form

    property var fields: ({})
    signal fieldEdited(string key, var value)

    spacing: Theme.space2

    // Color hex field with a swatch that opens the shared ColorPicker.
    component ColorHexField: RowLayout {
        id: colorField
        property string fieldValue: "#000000"
        property string textFieldObjectName: ""
        signal edited(string newValue)

        function hexFromColor(c) {
            function comp(v) {
                var s = Math.max(0, Math.min(255, Math.round(Number(v) * 255))).toString(16)
                return s.length < 2 ? "0" + s : s
            }
            return "#" + comp(c.r) + comp(c.g) + comp(c.b)
        }

        Layout.fillWidth: true
        spacing: Theme.space1

        Rectangle {
            Layout.preferredWidth: Theme.controlHeight
            Layout.preferredHeight: Theme.controlHeight
            radius: Theme.radiusMd
            color: colorField.fieldValue
            border.width: 1
            border.color: Theme.border
            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: colorPickerDialog.open()
            }
        }
        AppTextField {
            objectName: colorField.textFieldObjectName
            Layout.fillWidth: true
            fieldValue: colorField.fieldValue
            onEdited: function(newValue) {
                colorField.edited(newValue)
            }
        }
        ColorPicker {
            id: colorPickerDialog
            currentColor: colorField.fieldValue
            onAccepted: function(color) {
                colorField.edited(colorField.hexFromColor(color))
            }
        }
    }

    Text {
        text: qsTranslate("StyleFormatEditor", "Font Family")
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
    }
    AppComboBox {
        objectName: "fontStyleFamilyField"
        Layout.fillWidth: true
        model: {
            // Re-evaluate when exclusions/simplifications change the font list.
            var revision = MainWindow ? MainWindow.fontFamilyOptionsRevision : 0
            var options = (MainWindow && MainWindow.fontFamilyOptions)
                    ? (MainWindow.fontFamilyOptions() || []) : []
            var current = String(form.fields.fontFamily || "")
            if (current && options.indexOf(current) < 0) {
                var merged = options.slice()
                merged.unshift(current)
                return merged
            }
            return options
        }
        currentIndex: {
            var current = String(form.fields.fontFamily || "")
            var items = model || []
            var index = items.indexOf(current)
            return index >= 0 ? index : 0
        }
        onActivated: function(index) {
            var items = model || []
            var value = String(items[index] || "")
            if (value !== String(form.fields.fontFamily || ""))
                form.fieldEdited("fontFamily", value)
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2

        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Font Size")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "fontStyleSizeField"
                Layout.fillWidth: true
                fieldValue: Number(form.fields.fontSize === undefined ? 24 : form.fields.fontSize)
                minimum: 1
                maximum: 2000
                decimals: 1
                stepSize: 1
                onValueEdited: function(newValue) {
                    form.fieldEdited("fontSize", newValue)
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Font Weight")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "fontStyleWeightField"
                Layout.fillWidth: true
                fieldValue: Number(form.fields.fontWeight || 0)
                minimum: 0
                maximum: 1000
                decimals: 0
                stepSize: 100
                onValueEdited: function(newValue) {
                    form.fieldEdited("fontWeight", newValue)
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2
        AppCheckBox {
            objectName: "fontStyleVerticalCheck"
            text: qsTranslate("StyleFormatEditor", "Vertical")
            checked: !!form.fields.vertical
            onToggled: {
                if (!!form.fields.vertical !== checked)
                    form.fieldEdited("vertical", checked)
            }
        }
        AppCheckBox {
            objectName: "fontStyleItalicCheck"
            text: qsTranslate("StyleFormatEditor", "Italic")
            checked: !!form.fields.italic
            onToggled: {
                if (!!form.fields.italic !== checked)
                    form.fieldEdited("italic", checked)
            }
        }
        AppCheckBox {
            objectName: "fontStyleUnderlineCheck"
            text: qsTranslate("StyleFormatEditor", "Underline")
            checked: !!form.fields.underline
            onToggled: {
                if (!!form.fields.underline !== checked)
                    form.fieldEdited("underline", checked)
            }
        }
        AppCheckBox {
            objectName: "fontStyleStrikeoutCheck"
            text: qsTranslate("StyleFormatEditor", "Strikeout")
            checked: !!form.fields.strikeout
            onToggled: {
                if (!!form.fields.strikeout !== checked)
                    form.fieldEdited("strikeout", checked)
            }
        }
    }

    Text {
        text: qsTranslate("StyleFormatEditor", "Alignment")
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        color: Theme.textSecondary
    }
    AppComboBox {
        objectName: "fontStyleAlignmentCombo"
        Layout.fillWidth: true
        model: [
            qsTranslate("StyleFormatEditor", "Left"),
            qsTranslate("StyleFormatEditor", "Center"),
            qsTranslate("StyleFormatEditor", "Right")
        ]
        currentIndex: Number(form.fields.alignment || 0)
        onActivated: function(index) {
            form.fieldEdited("alignment", index)
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Text Color")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            ColorHexField {
                textFieldObjectName: "fontStyleTextColorField"
                fieldValue: String(form.fields.textColor || "#000000")
                onEdited: function(newValue) {
                    form.fieldEdited("textColor", newValue)
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Stroke Color")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            ColorHexField {
                textFieldObjectName: "fontStyleStrokeColorField"
                fieldValue: String(form.fields.strokeColor || "#000000")
                onEdited: function(newValue) {
                    form.fieldEdited("strokeColor", newValue)
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Stroke Width")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "fontStyleStrokeWidthField"
                Layout.fillWidth: true
                fieldValue: Number(form.fields.strokeWidth || 0)
                minimum: 0
                maximum: 200
                decimals: 1
                stepSize: 0.5
                onValueEdited: function(newValue) {
                    form.fieldEdited("strokeWidth", newValue)
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space2
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Opacity")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "fontStyleOpacityField"
                Layout.fillWidth: true
                fieldValue: Number(form.fields.opacity === undefined ? 1 : form.fields.opacity)
                minimum: 0
                maximum: 1
                decimals: 2
                stepSize: 0.1
                onValueEdited: function(newValue) {
                    form.fieldEdited("opacity", newValue)
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Line Spacing")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "fontStyleLineSpacingField"
                Layout.fillWidth: true
                fieldValue: Number(form.fields.lineSpacing === undefined ? 1.2 : form.fields.lineSpacing)
                minimum: 0.1
                maximum: 10
                decimals: 2
                stepSize: 0.1
                onValueEdited: function(newValue) {
                    form.fieldEdited("lineSpacing", newValue)
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: Theme.spaceHalf
            Text {
                text: qsTranslate("StyleFormatEditor", "Letter Spacing")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
            AppNumberField {
                objectName: "fontStyleLetterSpacingField"
                Layout.fillWidth: true
                fieldValue: Number(form.fields.letterSpacing === undefined ? 1.15 : form.fields.letterSpacing)
                minimum: 0
                maximum: 10
                decimals: 2
                stepSize: 0.05
                onValueEdited: function(newValue) {
                    form.fieldEdited("letterSpacing", newValue)
                }
            }
        }
    }
}
