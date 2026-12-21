pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "pathReorderWindow"
    visible: false
    width: 720
    height: 640
    minimumWidth: 560
    minimumHeight: 480
    title: qsTranslate("MainWindow", "Path Reorder")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    function pageX(mouseX) {
        return (mouseX / Math.max(1, pageImage.width)) * Math.max(1, MainWindow.pageWidth)
    }

    function pageY(mouseY) {
        return (mouseY / Math.max(1, pageImage.height)) * Math.max(1, MainWindow.pageHeight)
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        Text {
            Layout.fillWidth: true
            text: MainWindow.currentPageName
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textSecondary
            elide: Text.ElideMiddle
        }

        Rectangle {
            id: viewport
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgRecessed
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
            clip: true

            readonly property real scaleFactor: Math.min(
                width / Math.max(1, MainWindow.pageWidth),
                height / Math.max(1, MainWindow.pageHeight))

            Item {
                id: pageImage
                width: Math.max(1, MainWindow.pageWidth) * viewport.scaleFactor
                height: Math.max(1, MainWindow.pageHeight) * viewport.scaleFactor
                anchors.centerIn: parent

                Image {
                    anchors.fill: parent
                    source: MainWindow.originalImageUrl
                    fillMode: Image.Stretch
                    cache: false
                }

                Repeater {
                    model: MainWindow.pathReorderBlocks
                    delegate: Item {
                        id: blockItem
                        required property var modelData

                        readonly property int orderPos:
                            MainWindow.pathReorderOrder.indexOf(modelData.id)

                        x: modelData.x * viewport.scaleFactor
                        y: modelData.y * viewport.scaleFactor
                        width: Math.max(2, modelData.w * viewport.scaleFactor)
                        height: Math.max(2, modelData.h * viewport.scaleFactor)

                        Rectangle {
                            anchors.fill: parent
                            radius: 2
                            color: Theme.withAlpha(Theme.accent, blockItem.orderPos >= 0 ? 0.24 : 0.08)
                            border.width: blockItem.orderPos >= 0 ? 2 : 1
                            border.color: blockItem.orderPos >= 0 ? Theme.accent : Theme.border
                        }

                        Rectangle {
                            visible: blockItem.orderPos >= 0
                            anchors.left: parent.left
                            anchors.top: parent.top
                            width: 20
                            height: 20
                            radius: Theme.radiusSm
                            color: Theme.accent
                            Text {
                                anchors.centerIn: parent
                                text: blockItem.orderPos >= 0
                                      ? String(blockItem.orderPos + 1) : ""
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: Theme.inverseText
                            }
                        }
                    }
                }

                MouseArea {
                    id: strokeArea
                    objectName: "pathReorderStrokeArea"
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onPressed: function(mouse) {
                        MainWindow.beginPathReorderStroke()
                        MainWindow.extendPathReorderStroke(
                            window.pageX(mouse.x), window.pageY(mouse.y))
                    }
                    onPositionChanged: function(mouse) {
                        if (pressed) {
                            MainWindow.extendPathReorderStroke(
                                window.pageX(mouse.x), window.pageY(mouse.y))
                        }
                    }
                    onReleased: function(mouse) {
                        MainWindow.extendPathReorderStroke(
                            window.pageX(mouse.x), window.pageY(mouse.y))
                        MainWindow.finishPathReorderStroke()
                    }
                }
            }
        }

        Text {
            objectName: "pathReorderMessage"
            Layout.fillWidth: true
            text: MainWindow.pathReorderMessage.length > 0
                  ? MainWindow.pathReorderMessage
                  : (MainWindow.pathReorderOrder.length > 0
                     ? MainWindow.pathReorderOrder.join(", ") : "")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: MainWindow.pathReorderMessage.length > 0
                   ? Theme.textPrimary : Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Item { Layout.fillWidth: true }

            AppButton {
                objectName: "pathReorderApplyButton"
                variant: "primary"
                enabled: MainWindow.pathReorderOrder.length >= 2
                text: qsTranslate("MainWindow", "Apply")
                onClicked: {
                    if (MainWindow.applyPathReorder())
                        window.close()
                }
            }
            AppButton {
                objectName: "pathReorderCancelButton"
                text: qsTranslate("NormalizeBreaksDialog", "Cancel")
                onClicked: window.close()
            }
        }
    }
}
