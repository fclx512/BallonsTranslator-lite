import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

TextField {
    id: control
    property real fieldValue: 0
    property real minimum: -1000000
    property real maximum: 1000000
    property int decimals: 0
    property real stepSize: 1
    property real stepDecimals: 0
    property string suffix: ""
    signal valueEdited(real newValue)

    function formatValue(value) {
        var text = control.decimals > 0
                ? Number(value).toFixed(control.decimals)
                : String(Math.round(Number(value)))
        return text + control.suffix
    }

    function parseValue(text) {
        var raw = String(text)
        if (control.suffix.length > 0 && raw.endsWith(control.suffix))
            raw = raw.slice(0, raw.length - control.suffix.length)
        raw = raw.trim()
        if (raw.length === 0)
            return NaN
        var parsed = Number(raw)
        return isNaN(parsed) ? NaN : parsed
    }

    function commitValue(value) {
        var clamped = Math.max(control.minimum, Math.min(control.maximum, value))
        if (control.decimals === 0)
            clamped = Math.round(clamped)
        control.valueEdited(clamped)
    }

    implicitHeight: Theme.controlHeight
    implicitWidth: Theme.comboWidthShort
    leftPadding: Theme.space3
    rightPadding: Theme.space3
    topPadding: 0
    bottomPadding: 0
    horizontalAlignment: TextInput.AlignLeft
    verticalAlignment: TextInput.AlignVCenter
    inputMethodHints: Qt.ImhFormattedNumbersOnly
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    color: control.enabled ? Theme.textPrimary : Theme.textDisabled
    selectionColor: Theme.accent
    selectedTextColor: Theme.inverseText
    selectByMouse: true
    text: control.enabled ? control.formatValue(control.fieldValue) : "—"

    background: Rectangle {
        radius: Theme.radiusMd
        color: control.activeFocus ? Theme.bgCard : Theme.bgInput
        border.width: control.activeFocus ? Theme.focusRingWidth : 1
        border.color: control.activeFocus ? Theme.accent : Theme.border
        opacity: control.enabled ? 1.0 : 0.6
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    onEditingFinished: {
        var parsed = control.parseValue(control.text)
        control.text = Qt.binding(function() {
            return control.enabled ? control.formatValue(control.fieldValue) : "—"
        })
        if (!isNaN(parsed))
            control.commitValue(parsed)
    }

    Keys.onUpPressed: function(event) {
        control.commitValue(control.fieldValue + control.stepSize)
        event.accepted = true
    }
    Keys.onDownPressed: function(event) {
        control.commitValue(control.fieldValue - control.stepSize)
        event.accepted = true
    }
}
