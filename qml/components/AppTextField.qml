import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

TextField {
    id: control
    property string fieldValue: ""
    signal edited(string newValue)

    implicitHeight: Theme.controlHeight
    implicitWidth: Theme.comboWidthMedium
    leftPadding: Theme.space3
    rightPadding: Theme.space3
    topPadding: 0
    bottomPadding: 0
    verticalAlignment: TextInput.AlignVCenter
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    color: control.enabled ? Theme.textPrimary : Theme.textDisabled
    placeholderTextColor: Theme.textMuted
    selectionColor: Theme.accent
    selectedTextColor: Theme.inverseText
    selectByMouse: true
    text: control.fieldValue

    function resetBinding() {
        control.text = Qt.binding(function() { return control.fieldValue })
    }

    background: Rectangle {
        radius: Theme.radiusMd
        color: control.activeFocus ? Theme.bgCard : Theme.bgInput
        border.width: control.activeFocus ? Theme.focusRingWidth : 1
        border.color: control.activeFocus ? Theme.accent : Theme.border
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
        var value = control.text
        control.text = Qt.binding(function() { return control.fieldValue })
        if (value !== control.fieldValue)
            control.edited(value)
    }
}
