pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"

ApplicationWindow {
    id: window

    objectName: "normalizeBreaksWindow"
    visible: false
    width: 460
    height: 540
    minimumWidth: 400
    minimumHeight: 420
    title: qsTranslate("NormalizeBreaksDialog", "Normalize Breaks")
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    property string mode: "space"
    property string resultText: ""
    property bool allPages: true

    function reloadPages() {
        pagesModel.clear()
        var count = MainWindow.pageCount
        for (var i = 0; i < count; i++) {
            pagesModel.append({
                pageIndex: i,
                pageName: MainWindow.pageNameAt(i),
                pageChecked: false
            })
        }
    }

    function setAllChecks(value) {
        for (var i = 0; i < pagesModel.count; i++)
            pagesModel.setProperty(i, "pageChecked", value)
    }

    Component.onCompleted: reloadPages()
    onVisibleChanged: {
        if (visible)
            reloadPages()
    }

    Connections {
        target: MainWindow
        function onActionRequested(actionId) {
            if (actionId === "normalize_breaks")
                window.reloadPages()
        }
    }

    ListModel { id: pagesModel }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        AppCheckBox {
            id: allPagesCheck
            objectName: "normalizeAllPages"
            checked: true
            text: qsTranslate("NormalizeBreaksDialog", "All Pages")
            onToggled: {
                window.allPages = checked
                pageList.enabled = !checked
                if (!checked)
                    window.setAllChecks(false)
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.bgRecessed
            radius: Theme.radiusMd
            border.width: 1
            border.color: Theme.border
            clip: true

            ListView {
                id: pageList
                objectName: "normalizePageList"
                anchors.fill: parent
                anchors.margins: Theme.space1
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                enabled: !allPagesCheck.checked
                model: pagesModel
                spacing: Theme.spaceHalf

                delegate: Item {
                    id: rowDelegate
                    required property int pageIndex
                    required property string pageName
                    required property bool pageChecked

                    width: pageList.width
                    height: Theme.controlHeightSm

                    AppCheckBox {
                        anchors.fill: parent
                        enabled: rowDelegate.pageChecked || pageList.enabled
                        checked: rowDelegate.pageChecked
                        text: qsTranslate("NormalizeBreaksDialog", "Page %1 — %2")
                            .replace("%1", String(rowDelegate.pageIndex))
                            .replace("%2", rowDelegate.pageName)
                        onToggled: pagesModel.setProperty(
                            rowDelegate.pageIndex, "pageChecked", checked)
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            AppButton {
                objectName: "normalizeModeSpace"
                Layout.fillWidth: true
                selected: window.mode === "space"
                text: qsTranslate("NormalizeBreaksDialog", "Replace with space")
                onClicked: window.mode = "space"
            }
            AppButton {
                objectName: "normalizeModeDelete"
                Layout.fillWidth: true
                selected: window.mode === "delete"
                text: qsTranslate("NormalizeBreaksDialog", "Delete directly")
                onClicked: window.mode = "delete"
            }
        }

        AppCheckBox {
            id: squeezeCheck
            objectName: "normalizeSqueeze"
            checked: false
            text: qsTranslate("NormalizeBreaksDialog", "Auto-shrink after completion")
        }

        Text {
            objectName: "normalizeResult"
            Layout.fillWidth: true
            visible: window.resultText.length > 0
            text: window.resultText
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textSecondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2
            Item { Layout.fillWidth: true }

            AppButton {
                objectName: "normalizeApplyButton"
                variant: "primary"
                text: qsTranslate("NormalizeBreaksDialog", "Apply")
                onClicked: {
                    var indices = []
                    if (!window.allPages) {
                        for (var i = 0; i < pagesModel.count; i++) {
                            var row = pagesModel.get(i)
                            if (row.pageChecked)
                                indices.push(row.pageIndex)
                        }
                    }
                    window.resultText = MainWindow.applyNormalizeBreaks(
                        window.allPages, indices, window.mode, squeezeCheck.checked)
                }
            }
            AppButton {
                objectName: "normalizeCancelButton"
                text: qsTranslate("NormalizeBreaksDialog", "Cancel")
                onClicked: window.close()
            }
        }
    }
}
