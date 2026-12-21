pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "aboutWindow"
    visible: false
    width: 440
    height: 300
    minimumWidth: 380
    minimumHeight: 260
    title: qsTranslate("TitleBar", "About BallonsTranslator-lite")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space5
        spacing: Theme.space3

        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: "BallonsTranslator-lite"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizePageTitle
            font.weight: Font.DemiBold
            color: Theme.textPrimary
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.border
        }

        GridLayout {
            Layout.fillWidth: true
            columns: 2
            columnSpacing: Theme.space3
            rowSpacing: Theme.space2

            Text {
                text: qsTranslate("AboutDialog", "Version")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            Text {
                objectName: "aboutVersionText"
                Layout.fillWidth: true
                text: MainWindow.appVersion
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                elide: Text.ElideRight
            }

            Text {
                text: qsTranslate("AboutDialog", "Commit")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            Text {
                objectName: "aboutCommitText"
                Layout.fillWidth: true
                text: MainWindow.appCommit
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                elide: Text.ElideRight
            }

            Text {
                text: qsTranslate("AboutDialog", "Branch")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textSecondary
            }
            Text {
                objectName: "aboutBranchText"
                Layout.fillWidth: true
                text: MainWindow.appBranch
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                elide: Text.ElideRight
            }
        }

        Item { Layout.fillHeight: true }

        Text {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: "github.com/fclx512/BallonsTranslator"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.accent
        }

        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            AppButton {
                objectName: "aboutCloseButton"
                variant: "primary"
                text: qsTranslate("ModelCheckDialog", "Close")
                onClicked: window.close()
            }
        }
    }
}
