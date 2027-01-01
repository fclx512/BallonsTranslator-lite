pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0

ApplicationWindow {
    id: window

    objectName: "aboutWindow"
    visible: false
    width: 520
    height: 320
    minimumWidth: 520
    title: qsTranslate("AboutDialog", "About")
    color: Theme.bgCard
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    Shortcut {
        sequence: "Escape"
        onActivated: window.close()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: Theme.space8
        anchors.rightMargin: Theme.space8
        anchors.topMargin: Theme.space6
        anchors.bottomMargin: Theme.space6
        spacing: Theme.space4

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 27
            color: Theme.bgWindow

            Text {
                anchors.centerIn: parent
                text: "BallonsTranslator-lite"
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizePageTitle
                font.weight: Font.Bold
                color: Theme.textPrimary
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 72
            color: Theme.bgWindow

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 24

                    Row {
                        anchors.centerIn: parent
                        Text {
                            text: qsTranslate("AboutDialog", "Version") + ": "
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            color: Theme.textPrimary
                        }
                        Text {
                            objectName: "aboutVersionText"
                            text: MainWindow.appVersion
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            color: Theme.textPrimary
                        }
                    }
                }

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 24

                    Row {
                        anchors.centerIn: parent
                        Text {
                            text: qsTranslate("AboutDialog", "Commit") + ": "
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            color: Theme.textPrimary
                        }
                        Text {
                            objectName: "aboutCommitText"
                            text: MainWindow.appCommit
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            color: Theme.textPrimary
                        }
                    }
                }

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 24

                    Row {
                        anchors.centerIn: parent
                        Text {
                            text: qsTranslate("AboutDialog", "Branch") + ": "
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            color: Theme.textPrimary
                        }
                        Text {
                            objectName: "aboutBranchText"
                            text: MainWindow.appBranch
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            color: Theme.textPrimary
                        }
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 24
            color: Theme.bgWindow

            Text {
                anchors.centerIn: parent
                text: '<a href="https://github.com/fclx512/BallonsTranslator" style="color: #42a5f5; text-decoration: underline;">github.com/fclx512/BallonsTranslator</a>'
                textFormat: Text.RichText
                font.family: Theme.fontFamily
                font.pixelSize: 16
                onLinkActivated: function(link) {
                    Qt.openUrlExternally(link)
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
