pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

// Colors and speakers workbench (legacy FgPalettePage): canvas sampling plus
// editable role/speaker labels.  Data lives in the project JSON (fg_palette /
// fg_palette_seq) and is saved immediately on every change.
ApplicationWindow {
    id: window

    objectName: "colorPaletteWindow"
    visible: false
    width: 560
    height: 560
    minimumWidth: 460
    minimumHeight: 420
    title: qsTranslate("TitleBar", "Colors and speakers…")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string statusText: MainWindow.paletteMessage.length > 0
                               ? MainWindow.paletteMessage
                               : MainWindow.colorSampleMessage

    onVisibleChanged: {
        if (!visible && MainWindow.colorSampleMode)
            MainWindow.setColorSampleMode(false)
    }

    Connections {
        target: MainWindow
        function onPaletteChanged() {
            window.statusText = MainWindow.paletteMessage.length > 0
                                ? MainWindow.paletteMessage
                                : MainWindow.colorSampleMessage
        }
        function onColorSampleChanged() {
            window.statusText = MainWindow.paletteMessage.length > 0
                                ? MainWindow.paletteMessage
                                : MainWindow.colorSampleMessage
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        Text {
            Layout.fillWidth: true
            text: qsTranslate("GlossaryAgentPanel", "Colors and speakers")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeCardTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "paletteSampleButton"
                selected: MainWindow.colorSampleMode
                text: MainWindow.colorSampleMode
                      ? qsTranslate("FgPalettePage", "Sampling… (click glyph)")
                      : qsTranslate("FgPalettePage", "Sample on Canvas")
                tip: MainWindow.colorSampleMode
                     ? qsTranslate("FgPalettePage", "Sampling is on: click a text glyph on the canvas (Esc stops it)")
                     : qsTranslate("FgPalettePage", "Toggle sampling, then click text glyphs on the canvas")
                onClicked: MainWindow.setColorSampleMode(!MainWindow.colorSampleMode)
            }
            AppButton {
                objectName: "paletteAddColorButton"
                text: qsTranslate("TextPanel", "Color")
                onClicked: colorDialog.open()
            }
            Item { Layout.fillWidth: true }
        }

        Text {
            Layout.fillWidth: true
            text: qsTranslate("FgPalettePage", "Turn sampling on, then click text on the canvas to pick its color (Esc stops). Colors are saved with the project; rename a color to a character name to send it to the translator as a speaker hint.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        Text {
            Layout.fillWidth: true
            visible: MainWindow.fgPalette.length === 0
            text: qsTranslate("FgPalettePage", "No colors yet. Turn on sampling and click text on the canvas.")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textMuted
            wrapMode: Text.WordWrap
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: MainWindow.fgPalette.length > 0
            color: Theme.bgRecessed
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
            clip: true

            ListView {
                id: paletteList
                objectName: "paletteList"
                anchors.fill: parent
                anchors.margins: Theme.space1
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                spacing: Theme.space1
                model: MainWindow.fgPalette

                delegate: Rectangle {
                    id: paletteRow
                    required property int index
                    required property var modelData

                    width: paletteList.width
                    height: Theme.controlHeight + Theme.space2
                    radius: Theme.radiusSm
                    color: Theme.bgCard
                    border.width: 1
                    border.color: Theme.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space2
                        anchors.rightMargin: Theme.space2
                        spacing: Theme.space2

                        Rectangle {
                            Layout.preferredWidth: Theme.space10
                            Layout.preferredHeight: Theme.space5
                            radius: Theme.radiusSm
                            color: paletteRow.modelData.hex
                            border.width: 1
                            border.color: Theme.border
                        }
                        Text {
                            Layout.preferredWidth: Theme.space10 * 2
                            text: paletteRow.modelData.hex
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            color: Theme.textSecondary
                        }
                        AppTextField {
                            objectName: "paletteRoleField" + paletteRow.index
                            Layout.fillWidth: true
                            Layout.preferredHeight: Theme.controlHeightSm
                            fieldValue: paletteRow.modelData.displayRole
                            onEdited: function(newValue) {
                                MainWindow.setPaletteRole(paletteRow.index, newValue)
                            }
                        }
                        AppButton {
                            objectName: "paletteRemoveButton" + paletteRow.index
                            text: qsTranslate("_PaletteRow", "Remove")
                            tip: qsTranslate("_PaletteRow", "Remove this color")
                            onClicked: MainWindow.removePaletteColor(paletteRow.index)
                        }
                    }
                }
            }
        }

        Text {
            objectName: "paletteMessage"
            Layout.fillWidth: true
            visible: window.statusText.length > 0
            text: window.statusText
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            AppButton {
                objectName: "paletteClearButton"
                enabled: MainWindow.fgPalette.length > 0
                text: qsTranslate("FgPalettePage", "Clear Palette")
                onClicked: MainWindow.clearPalette()
            }
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "paletteCloseButton"
                variant: "primary"
                text: qsTranslate("ModelCheckDialog", "Close")
                onClicked: window.close()
            }
        }
    }

    ColorDialog {
        id: colorDialog
        title: qsTranslate("FontFormatPanel", "Text Color")
        selectedColor: "#ffffff"
        onAccepted: MainWindow.addPaletteColor(selectedColor)
    }
}
