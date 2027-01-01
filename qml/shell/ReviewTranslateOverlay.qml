pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../typing_prototype"
import "../components" as Shared

// Independent floating column for Translate Page.  Uses the same card shape
// and layering rules as the typing section cards: sits inside the canvas area,
// never over the right edit panel, and keeps staged candidates until Apply.
Item {
    id: root

    objectName: "reviewTranslateOverlay"
    visible: MainWindow.pageTranslateVisible
    z: 71

    property var canvasItem: null
    property var panelItem: null
    property real dragDX: 0
    property real dragDY: 0
    property var expandedRows: ({})
    property bool dragging: false
    property real dragStartX: 0
    property real dragStartY: 0
    property real dragOriginX: 0
    property real dragOriginY: 0

    readonly property int margin: Theme.space2
    readonly property int columnWidth: Math.min(440, Math.max(320, root.width - 2 * root.margin))
    readonly property rect canvasRect: {
        if (!root.canvasItem)
            return Qt.rect(0, 0, root.width, root.height)
        var p = root.canvasItem.mapToItem(root, 0, 0)
        return Qt.rect(p.x, p.y, root.canvasItem.width, root.canvasItem.height)
    }
    readonly property real rightLimit: {
        if (root.panelItem && MainWindow.rightPanelVisible) {
            var p = root.panelItem.mapToItem(root, 0, 0)
            if (p.x > root.canvasRect.x)
                return p.x - Theme.space2
        }
        return root.width - root.margin
    }
    readonly property real minX: root.canvasRect.x + root.margin
    readonly property real maxX: Math.max(root.minX, root.rightLimit - root.columnWidth)
    readonly property real minY: root.canvasRect.y + root.margin
    readonly property real maxY: Math.max(root.minY, root.canvasRect.y + root.canvasRect.height - root.margin - root.cardHeight)
    readonly property real baseX: root.maxX
    readonly property real baseY: root.minY
    readonly property real cardX: Math.max(root.minX, Math.min(root.maxX, root.baseX + root.dragDX))
    readonly property real cardY: Math.max(root.minY, Math.min(root.maxY, root.baseY + root.dragDY))
    readonly property real cardHeight: Math.max(260, Math.min(620, root.canvasRect.height - 2 * root.margin))

    function requestClose() {
        if (MainWindow.pageTranslatePendingCount > 0) {
            closeConfirm.open()
            return
        }
        MainWindow.closeTranslatePage()
    }

    onVisibleChanged: {
        if (visible) {
            root.dragDX = 0
            root.dragDY = 0
            root.expandedRows = ({})
        } else {
            closeConfirm.close()
        }
    }

    onCardXChanged: {
        // Keep expanded/dragging state consistent when the window resizes.
        if (!root.dragging && root.visible) {
            // no-op: bindings recompute automatically
        }
    }

    Connections {
        target: MainWindow
        function onSelectionChanged() {
            if (!root.visible || MainWindow.selectedBlockId < 0)
                return
            var row = MainWindow.currentBlockRow(MainWindow.selectedBlockId)
            if (row >= 0)
                rowList.positionViewAtIndex(row, ListView.Contain)
        }
    }

    component MiniButton: Rectangle {
        id: button
        property string label: ""
        property bool primary: false
        property bool available: true
        signal clicked()
        width: labelText.implicitWidth + Theme.space3
        height: Theme.controlHeightSm
        radius: Theme.radiusSm
        color: !available ? "transparent"
             : primary ? (buttonMouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.88) : Theme.accent)
             : buttonMouse.containsMouse ? Theme.bgHover : Theme.bgButton
        border.width: primary ? 0 : 1
        border.color: Theme.border
        opacity: available ? 1.0 : 0.45

        Text {
            id: labelText
            anchors.centerIn: parent
            text: button.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            font.weight: button.primary ? Font.DemiBold : Font.Normal
            color: button.primary ? Theme.inverseText : Theme.textPrimary
        }
        MouseArea {
            id: buttonMouse
            anchors.fill: parent
            hoverEnabled: true
            enabled: button.available
            cursorShape: button.available ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: button.clicked()
        }
    }

    ProtoCard {
        id: card
        objectName: "reviewTranslateCard"
        x: root.cardX
        y: root.cardY
        width: root.columnWidth
        height: root.cardHeight

        Item {
            id: header
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: Theme.space3
            anchors.rightMargin: Theme.space2
            anchors.topMargin: Theme.space1
            height: Theme.space6

            Text {
                anchors.left: parent.left
                anchors.right: headerButtons.left
                anchors.rightMargin: Theme.space2
                anchors.verticalCenter: parent.verticalCenter
                text: qsTranslate("ReviewTranslate", "Translate Page")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
                color: Theme.textSecondary
                elide: Text.ElideRight
            }

            Row {
                id: headerButtons
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.spaceHalf

                MiniButton {
                    objectName: "reviewTranslateCancel"
                    visible: MainWindow.pageTranslateBusy
                    label: qsTranslate("ReviewTranslate", "Cancel")
                    onClicked: MainWindow.cancelTranslatePage()
                }
                MiniButton {
                    objectName: "reviewTranslateClose"
                    label: qsTranslate("ReviewTranslate", "Close")
                    onClicked: root.requestClose()
                }
            }

            MouseArea {
                anchors.left: parent.left
                anchors.right: headerButtons.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.rightMargin: Theme.space2
                hoverEnabled: true
                cursorShape: Qt.SizeAllCursor
                onPressed: function(mouse) {
                    root.dragging = true
                    root.dragStartX = mouse.x
                    root.dragStartY = mouse.y
                    root.dragOriginX = root.cardX
                    root.dragOriginY = root.cardY
                    mouse.accepted = true
                }
                onPositionChanged: function(mouse) {
                    if (!root.dragging)
                        return
                    var p = mapToItem(root, mouse.x, mouse.y)
                    var startP = mapToItem(root, root.dragStartX, root.dragStartY)
                    root.dragDX = root.dragOriginX - root.baseX + (p.x - startP.x)
                    root.dragDY = root.dragOriginY - root.baseY + (p.y - startP.y)
                }
                onReleased: root.dragging = false
                onCanceled: root.dragging = false
            }
        }

        Item {
            id: subHeader
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: header.bottom
            anchors.leftMargin: Theme.space3
            anchors.rightMargin: Theme.space3
            height: Theme.space5 + Theme.space1

            Text {
                objectName: "reviewTranslatePageInfo"
                anchors.left: parent.left
                anchors.right: progressText.left
                anchors.rightMargin: Theme.space2
                anchors.verticalCenter: parent.verticalCenter
                text: qsTranslate("ReviewTranslate", "Page %1").arg(MainWindow.pageTranslatePageNumber)
                      + " · " + String(MainWindow.pageTranslatePageName || "")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
                elide: Text.ElideRight
            }
            Text {
                id: progressText
                objectName: "reviewTranslateProgress"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: MainWindow.pageTranslateProgressText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
            }
        }

        Rectangle {
            id: errorBanner
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: subHeader.bottom
            anchors.topMargin: Theme.space1
            anchors.leftMargin: Theme.space3
            anchors.rightMargin: Theme.space3
            visible: String(MainWindow.pageTranslateError || "").length > 0
            implicitHeight: errorText.implicitHeight + Theme.space2 * 2
            radius: Theme.radiusSm
            color: Theme.dangerSoft
            border.width: 1
            border.color: Theme.withAlpha(Theme.danger, 0.35)

            Text {
                id: errorText
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: Theme.space2
                text: String(MainWindow.pageTranslateError || "")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.dangerInk
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
            }
        }

        ListView {
            id: rowList
            objectName: "reviewTranslateList"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: errorBanner.visible ? errorBanner.bottom : subHeader.bottom
            anchors.topMargin: Theme.space1
            anchors.bottom: footer.top
            anchors.bottomMargin: Theme.space1
            anchors.leftMargin: Theme.space2
            anchors.rightMargin: Theme.space2
            clip: true
            spacing: Theme.spaceHalf
            boundsBehavior: Flickable.StopAtBounds
            model: MainWindow.pageTranslateRows

            delegate: Rectangle {
                id: rowCard
                required property var modelData
                required property int index
                readonly property int blockId: Number(rowCard.modelData.id)
                readonly property int order: Number(rowCard.modelData.order)
                readonly property bool expanded: root.expandedRows[String(rowCard.blockId)] === true
                readonly property bool selectedOnCanvas: MainWindow.selectedBlockId === rowCard.blockId
                readonly property var candidates: rowCard.modelData.candidates || []
                readonly property int selectedIndex: Number(rowCard.modelData.selected)

                objectName: "reviewTranslateRow_" + rowCard.blockId
                width: rowList.width - 2
                height: rowInner.implicitHeight + Theme.space2
                radius: Theme.radiusSm
                color: selectedOnCanvas ? Theme.accentSelected : Theme.bgRecessed
                border.width: 1
                border.color: selectedOnCanvas ? Theme.accent : Theme.border

                Column {
                    id: rowInner
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.leftMargin: Theme.space1
                    anchors.rightMargin: Theme.space1
                    anchors.topMargin: Theme.spaceHalf
                    spacing: Theme.spaceHalf

                    Item {
                        id: compactBlock
                        width: rowInner.width
                        height: compactColumn.implicitHeight

                        Column {
                            id: compactColumn
                            x: 0
                            y: 0
                            width: compactBlock.width
                            spacing: Theme.spaceHalf

                            Row {
                                id: compactRow
                                width: compactColumn.width
                                spacing: Theme.space1
                                Text {
                                    text: "#" + String(rowCard.order)
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    font.weight: Font.DemiBold
                                    color: Theme.textSecondary
                                    width: Theme.space5
                                }
                                Text {
                                    width: compactRow.width - Theme.space5 - Theme.space2
                                    text: String(rowCard.modelData.source || "")
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    color: Theme.textPrimary
                                    elide: Text.ElideRight
                                    maximumLineCount: 1
                                }
                            }

                            Text {
                                width: compactColumn.width
                                text: String(rowCard.modelData.current || "").length > 0
                                      ? String(rowCard.modelData.current)
                                      : qsTranslate("ReviewTranslate", "No translation yet")
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                color: String(rowCard.modelData.current || "").length > 0
                                       ? Theme.textSecondary : Theme.textMuted
                                elide: Text.ElideRight
                                maximumLineCount: rowCard.expanded ? 4 : 1
                                wrapMode: rowCard.expanded ? Text.Wrap : Text.NoWrap
                            }
                        }

                        MouseArea {
                            objectName: "reviewTranslateRowToggle_" + rowCard.blockId
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                MainWindow.clickBlock(rowCard.blockId, false)
                                var next = {}
                                for (var key in root.expandedRows)
                                    next[key] = root.expandedRows[key]
                                next[String(rowCard.blockId)] = !rowCard.expanded
                                root.expandedRows = next
                            }
                        }
                    }

                    Text {
                        visible: rowCard.expanded
                        width: rowInner.width
                        text: rowCard.modelData.state === "loading"
                              ? qsTranslate("ReviewTranslate", "Generating candidates…")
                              : rowCard.modelData.state === "error"
                                ? String(rowCard.modelData.error || qsTranslate("ReviewTranslate", "Translation failed."))
                                : ""
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: rowCard.modelData.state === "error" ? Theme.danger : Theme.textSecondary
                        wrapMode: Text.Wrap
                    }

                    Row {
                        visible: rowCard.expanded && rowCard.modelData.state === "error"
                        spacing: Theme.space1
                        MiniButton {
                            objectName: "reviewTranslateRetry_" + rowCard.blockId
                            label: qsTranslate("ReviewTranslate", "Retry")
                            available: !MainWindow.pageTranslateBusy
                            onClicked: MainWindow.retryTranslatePageRow(rowCard.blockId)
                        }
                    }

                    Column {
                        visible: rowCard.expanded
                        width: rowInner.width
                        spacing: Theme.spaceHalf

                        Repeater {
                            model: rowCard.candidates

                            delegate: Rectangle {
                                id: candidateCard
                                required property var modelData
                                required property int index
                                readonly property bool picked: rowCard.selectedIndex === candidateCard.index
                                width: rowInner.width
                                height: candidateInner.implicitHeight + Theme.space1
                                radius: Theme.radiusSm
                                color: picked ? Theme.accentSelected : Theme.bgCard
                                border.width: 1
                                border.color: picked ? Theme.accent : Theme.border

                                Column {
                                    id: candidateInner
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.leftMargin: Theme.space1
                                    anchors.rightMargin: Theme.space1
                                    anchors.topMargin: Theme.spaceHalf
                                    spacing: Theme.spaceHalf

                                    Text {
                                        width: candidateInner.width
                                        text: String(candidateCard.modelData.text || "")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeBody
                                        color: Theme.textPrimary
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        visible: String(candidateCard.modelData.reason || "").length > 0
                                        width: candidateInner.width
                                        text: String(candidateCard.modelData.reason || "")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textSecondary
                                        wrapMode: Text.Wrap
                                    }
                                }

                                MouseArea {
                                    objectName: "reviewTranslateCandidate_" + rowCard.blockId + "_" + candidateCard.index
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: MainWindow.selectPageCandidate(rowCard.blockId, candidateCard.index)
                                }
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            id: footer
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: Theme.space3
            anchors.rightMargin: Theme.space3
            anchors.bottomMargin: Theme.space2
            height: Theme.controlHeight + Theme.space1

            Text {
                id: pendingText
                anchors.left: parent.left
                anchors.right: footerButtons.left
                anchors.rightMargin: Theme.space2
                anchors.verticalCenter: parent.verticalCenter
                text: MainWindow.pageTranslatePendingCount > 0
                      ? qsTranslate("ReviewTranslate", "%1 pending").arg(MainWindow.pageTranslatePendingCount)
                      : qsTranslate("ReviewTranslate", "Select candidates, then Apply")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textSecondary
                elide: Text.ElideRight
            }

            Row {
                id: footerButtons
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.space1

                MiniButton {
                    objectName: "reviewTranslateApply"
                    label: MainWindow.pageTranslatePendingCount > 0
                           ? qsTranslate("ReviewTranslate", "Apply (%1)").arg(MainWindow.pageTranslatePendingCount)
                           : qsTranslate("ReviewTranslate", "Apply")
                    primary: true
                    available: MainWindow.pageTranslatePendingCount > 0 && !MainWindow.pageTranslateBusy
                    onClicked: MainWindow.applyPageCandidates()
                }
            }
        }
    }

    Shared.ConfirmDialog {
        id: closeConfirm
        objectName: "reviewTranslateConfirmClose"
        dialogTitle: qsTranslate("ReviewTranslate", "Close Translate Page")
        message: qsTranslate("ReviewTranslate", "There are unapplied candidate changes. Closing will discard them.")
        confirmText: qsTranslate("ReviewTranslate", "Discard and Close")
        cancelText: qsTranslate("ReviewTranslate", "Keep Editing")
        onConfirmed: MainWindow.closeTranslatePage()
    }
}
