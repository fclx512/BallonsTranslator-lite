import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0

TextArea {
    id: control
    property string fieldValue: ""
    property int preferredLines: 4
    signal edited(string newValue)

    implicitWidth: Theme.comboWidthLong
    implicitHeight: Theme.controlHeight * control.preferredLines
    leftPadding: Theme.space3
    rightPadding: Theme.space3
    topPadding: Theme.space2
    bottomPadding: Theme.space2
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    color: control.enabled ? Theme.textPrimary : Theme.textDisabled
    placeholderTextColor: Theme.textMuted
    selectionColor: Theme.accent
    selectedTextColor: Theme.inverseText
    wrapMode: TextEdit.Wrap
    text: control.fieldValue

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

    onActiveFocusChanged: {
        if (!control.activeFocus) {
            var value = control.text
            control.text = Qt.binding(function() { return control.fieldValue })
            if (value !== control.fieldValue)
                control.edited(value)
        }
    }
}
