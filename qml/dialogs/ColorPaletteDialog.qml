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
    width: 680
    height: 580
    minimumWidth: 560
    minimumHeight: 480
    title: qsTranslate("GlossaryAgentPanel", "Colors and speakers")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string lastStatus: ""

    function pushStatus() {
        var message = MainWindow.paletteMessage.length > 0
                      ? MainWindow.paletteMessage
                      : MainWindow.colorSampleMessage
        if (message.length === 0 || message === window.lastStatus)
            return
        window.lastStatus = message
        activityBar.push(message)
    }

    onVisibleChanged: {
        if (!visible && MainWindow.colorSampleMode)
            MainWindow.setColorSampleMode(false)
        if (visible) {
            window.lastStatus = ""
            activityBar.clear()
        }
    }

    Connections {
        target: MainWindow
        function onPaletteChanged() {
            window.pushStatus()
        }
        function onColorSampleChanged() {
            window.pushStatus()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space2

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

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgRecessed
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
            clip: true

            Text {
                anchors.centerIn: parent
                width: parent.width - Theme.space6
                visible: MainWindow.fgPalette.length === 0
                horizontalAlignment: Text.AlignHCenter
                text: qsTranslate("FgPalettePage", "No colors yet. Turn on sampling and click text on the canvas.")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textMuted
                wrapMode: Text.WordWrap
            }

            ListView {
                id: paletteList
                objectName: "paletteList"
                anchors.fill: parent
                anchors.margins: Theme.space1
                visible: MainWindow.fgPalette.length > 0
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
                            Layout.preferredWidth: 44
                            Layout.preferredHeight: 18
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
                            Layout.preferredHeight: Theme.controlHeightSm
                            text: qsTranslate("_PaletteRow", "Remove")
                            tip: qsTranslate("_PaletteRow", "Remove this color")
                            onClicked: MainWindow.removePaletteColor(paletteRow.index)
                        }
                    }
                }
            }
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
        }

        // AI role-name suggestions are intentionally disabled in the QML
        // shell: the legacy action calls the AI service, which this fork's
        // QML migration does not wire up.  Keep the entry visible/disabled
        // so the manual palette workflow remains clear.
        AppButton {
            objectName: "paletteSuggestSpeakersButton"
            Layout.fillWidth: true
            enabled: false
            text: qsTranslate("GlossaryAgentPanel", "Suggest speaker names…")
            tip: qsTranslate("GlossaryAgentPanel", "Ask the AI to propose real character names for the palette's placeholder speakers (Speaker A, …), using their lines and the glossary. Suggestions go to the log; edit the palette rows yourself.")
        }

        ActivityLogBar {
            id: activityBar
            Layout.fillWidth: true
            toggleObjectName: "paletteActivityToggle"
        }
    }

    ColorDialog {
        id: colorDialog
        title: qsTranslate("FontFormatPanel", "Text Color")
        selectedColor: "#ffffff"
        onAccepted: {
            var message = MainWindow.addPaletteColor(selectedColor)
            if (message.length > 0) {
                window.lastStatus = message
                activityBar.push(message)
            }
        }
    }
}
