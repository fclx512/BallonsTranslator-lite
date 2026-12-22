pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import "../components"

ColumnLayout {
    id: page
    objectName: "shortcutsPage"
    spacing: Theme.space4
    Layout.fillWidth: true

    Item {
        id: keyCatcher
        Layout.preferredWidth: 0
        Layout.preferredHeight: 0
        focus: SettingsShortcuts.recordingAction.length > 0
        Keys.onPressed: function(event) {
            if (SettingsShortcuts.recordingAction.length > 0) {
                if (!event.isAutoRepeat)
                    SettingsShortcuts.commitRecording(event.key, event.modifiers)
                event.accepted = true
            }
        }
    }

    Connections {
        target: SettingsShortcuts
        function onRecordingActionChanged() {
            if (SettingsShortcuts.recordingAction.length > 0)
                keyCatcher.forceActiveFocus()
        }
    }

    Repeater {
        model: SettingsShortcuts.groupsModel

        delegate: SectionCard {
            id: groupCard
            required property string groupTitle
            required property var actions
            required property int index

            Layout.fillWidth: true
            title: groupCard.groupTitle

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Repeater {
                    model: groupCard.actions

                    delegate: Item {
                        id: actionRow
                        required property var modelData
                        required property int index

                        Layout.fillWidth: true
                        implicitHeight: actionContent.implicitHeight

                        Rectangle {
                            visible: actionRow.index > 0
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            height: 1
                            color: Theme.border
                        }

                        RowLayout {
                            id: actionContent
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Theme.spaceRow

                            Text {
                                Layout.preferredWidth: Theme.configLabelWidth + Theme.space5
                                Layout.alignment: Qt.AlignVCenter
                                text: actionRow.modelData.name
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeBody
                                color: Theme.textPrimary
                                wrapMode: Text.Wrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                            }

                            Item {
                                Layout.fillWidth: true
                                Layout.preferredHeight: Theme.controlHeightSm

                                Row {
                                    id: keysRow
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.space1

                                    Repeater {
                                        model: actionRow.modelData.keys

                                        delegate: Rectangle {
                                            id: keyPill
                                            required property var modelData

                                            width: keyRow.implicitWidth + Theme.space2
                                            height: Theme.controlHeightSm
                                            radius: Theme.radiusSm
                                            color: keyPill.modelData.conflict ? Theme.danger : Theme.bgRecessed
                                            border.width: 1
                                            border.color: keyPill.modelData.conflict ? Theme.danger : Theme.border

                                            RowLayout {
                                                id: keyRow
                                                anchors.verticalCenter: parent.verticalCenter
                                                anchors.left: parent.left
                                                anchors.leftMargin: Theme.space2
                                                spacing: Theme.space1

                                                Text {
                                                    text: keyPill.modelData.display
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: Theme.fontSizeSmall
                                                    color: keyPill.modelData.conflict ? Theme.inverseText : Theme.textPrimary
                                                }
                                                IconButton {
                                                    iconSource: "../assets/icons/close.svg"
                                                    iconTint: keyPill.modelData.conflict ? Theme.inverseText : Theme.textSecondary
                                                    implicitWidth: Theme.controlHeightSm - Theme.space2
                                                    implicitHeight: Theme.controlHeightSm - Theme.space2
                                                    tip: qsTranslate("_ShortcutRow", "Remove")
                                                    onClicked: SettingsShortcuts.removeKey(actionRow.modelData.actionId, keyPill.modelData.seq)
                                                }
                                            }
                                        }
                                    }

                                    Text {
                                        visible: actionRow.modelData.keys.length === 0
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: SettingsShortcuts.noneText
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeBody
                                        font.italic: true
                                        color: Theme.textMuted
                                    }

                                    Text {
                                        visible: SettingsShortcuts.recordingAction === actionRow.modelData.actionId
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "…"
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeBody
                                        font.weight: Font.DemiBold
                                        color: Theme.accent
                                    }
                                }
                            }

                            RowLayout {
                                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                spacing: 2

                                AppButton {
                                    objectName: "shortcutAddButton_" + actionRow.modelData.actionId
                                    variant: "ghost"
                                    selected: SettingsShortcuts.recordingAction === actionRow.modelData.actionId
                                    leftPadding: 0
                                    rightPadding: 0
                                    implicitHeight: Theme.controlHeightSm
                                    Layout.preferredWidth: Theme.controlHeightSm
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    text: "+"
                                    tip: qsTranslate("_ShortcutRow", "Add shortcut")
                                    onClicked: {
                                        if (SettingsShortcuts.recordingAction === actionRow.modelData.actionId)
                                            SettingsShortcuts.cancelRecording()
                                        else
                                            SettingsShortcuts.startRecording(actionRow.modelData.actionId)
                                    }
                                }
                                AppButton {
                                    objectName: "shortcutClearButton_" + actionRow.modelData.actionId
                                    variant: "ghost"
                                    leftPadding: 0
                                    rightPadding: 0
                                    implicitHeight: Theme.controlHeightSm
                                    Layout.preferredWidth: Theme.controlHeightSm + Theme.space1
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    text: SettingsShortcuts.clearText
                                    onClicked: SettingsShortcuts.clearAction(actionRow.modelData.actionId)
                                }
                                AppButton {
                                    objectName: "shortcutResetButton_" + actionRow.modelData.actionId
                                    variant: "ghost"
                                    leftPadding: 0
                                    rightPadding: 0
                                    implicitHeight: Theme.controlHeightSm
                                    Layout.preferredWidth: Theme.controlHeightSm + Theme.space1
                                    Layout.preferredHeight: Theme.controlHeightSm
                                    text: SettingsShortcuts.resetText
                                    onClicked: SettingsShortcuts.resetAction(actionRow.modelData.actionId)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
