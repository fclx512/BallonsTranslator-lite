import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0

RowLayout {
    id: row
    property string label: ""
    property string fieldKey: ""
    property string profileName: ""
    property string fieldValue: ""
    property string placeholder: ""
    property string note: ""

    spacing: Theme.spaceRow
    Layout.fillWidth: true

    Item {
        Layout.preferredWidth: Theme.configLabelWidth
        Layout.fillHeight: true
        Layout.minimumHeight: Theme.controlHeightSm

        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.configLabelWidth
            text: row.label
            horizontalAlignment: Text.AlignRight
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
        }
    }

    AppTextField {
        Layout.preferredWidth: Theme.comboWidthMedium
        placeholderText: row.placeholder
        fieldValue: row.fieldValue
        onEdited: function(text) {
            SettingsLlm.setFieldText(row.profileName, row.fieldKey, text)
        }
    }

    HelpBadge {
        visible: row.note.length > 0
        note: row.note
    }

    Item { Layout.fillWidth: true }
}
