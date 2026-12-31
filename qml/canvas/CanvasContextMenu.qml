pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0

// Right-click canvas menu rendered as separate category cards near the
// cursor.  Each panel keeps one functional category (edit / layout / arrange /
// align / pipeline) from CanvasView.contextMenuGroups(); orders inside a panel
// follow pcfg.context_menu_order so customization stays in the controller.
Popup {
    id: menu

    objectName: "canvasContextMenu"
    parent: Overlay.overlay
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    modal: false
    padding: 0

    property var groups: []
    property int columns: 3
    signal commandTriggered(string cmdId)

    readonly property int panelWidth: 208
    readonly property int panelPadding: Theme.space1 + Theme.spaceHalf
    readonly property int headerHeight: Theme.space6
    readonly property int rowHeight: Theme.space8 - Theme.space1
    readonly property int panelGap: Theme.space2
    readonly property int margin: Theme.space2

    function panelHeightFor(count) {
        const rows = Math.max(0, Number(count || 0))
        return panelPadding * 2 + headerHeight + rows * rowHeight
                + (rows > 0 ? rows * 2 : 0) + 2
    }

    function openNear(anchorX, anchorY, boundsWidth, boundsHeight) {
        const count = Math.max(1, groups.length)
        if (groups.length === 0)
            return
        const maxColumns = Math.max(1, Math.min(3, count))
        let cols = 1
        for (let c = maxColumns; c >= 1; --c) {
            const width = c * panelWidth + (c - 1) * panelGap + 2 * margin
            if (width <= boundsWidth) {
                cols = c
                break
            }
        }
        menu.columns = cols
        const heights = []
        for (let i = 0; i < groups.length; ++i)
            heights.push(menu.panelHeightFor((groups[i].items || []).length))
        const rowCount = Math.ceil(count / cols)
        let totalHeight = 2 * margin
        for (let r = 0; r < rowCount; ++r) {
            let rowHeightMax = 0
            for (let c = 0; c < cols; ++c) {
                const index = r * cols + c
                if (index < heights.length)
                    rowHeightMax = Math.max(rowHeightMax, heights[index])
            }
            totalHeight += rowHeightMax
            if (r < rowCount - 1)
                totalHeight += panelGap
        }
        const totalWidth = cols * panelWidth + (cols - 1) * panelGap + 2 * margin
        menu.width = totalWidth
        menu.height = totalHeight
        let px = anchorX
        let py = anchorY
        if (px + totalWidth > boundsWidth - margin)
            px = boundsWidth - margin - totalWidth
        if (py + totalHeight > boundsHeight - margin)
            py = boundsHeight - margin - totalHeight
        menu.x = Math.max(margin, px)
        menu.y = Math.max(margin, py)
        menu.open()
    }

    background: Rectangle {
        color: Theme.bgCard
        border.width: 1
        border.color: Theme.border
        radius: Theme.radiusMd
    }

    contentItem: Item {
        Grid {
            x: menu.margin
            y: menu.margin
            columns: menu.columns
            columnSpacing: menu.panelGap
            rowSpacing: menu.panelGap

            Repeater {
                model: menu.groups

                delegate: Rectangle {
                    id: panel
                    required property var modelData

                    readonly property var items: modelData.items || []

                    width: menu.panelWidth
                    height: menu.panelHeightFor(panel.items.length)
                    color: Theme.bgRecessed
                    radius: Theme.radiusSm
                    border.width: 1
                    border.color: Theme.border

                    Column {
                        x: menu.panelPadding
                        y: menu.panelPadding
                        width: panel.width - 2 * menu.panelPadding
                        spacing: 2

                        Text {
                            width: parent.width
                            height: menu.headerHeight
                            text: String(panel.modelData.title || "")
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.weight: Font.DemiBold
                            color: Theme.textSecondary
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }

                        Repeater {
                            model: panel.items

                            delegate: Rectangle {
                                id: row
                                required property var modelData

                                width: panel.width - 2 * menu.panelPadding
                                height: menu.rowHeight
                                radius: Theme.radiusSm
                                color: rowMouse.containsMouse && row.modelData.enabled
                                       ? Theme.accentSelected : "transparent"
                                opacity: row.modelData.enabled ? 1.0 : 0.55

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: Theme.space1
                                    anchors.rightMargin: Theme.space1
                                    spacing: Theme.space1

                                    Rectangle {
                                        visible: !!row.modelData.checkable
                                        Layout.preferredWidth: 12
                                        Layout.preferredHeight: 12
                                        Layout.alignment: Qt.AlignVCenter
                                        radius: 3
                                        color: row.modelData.checked
                                               ? (rowMouse.containsMouse && row.modelData.enabled
                                                  ? Theme.inverseText : Theme.accent)
                                               : "transparent"
                                        border.width: row.modelData.checked ? 0 : 1
                                        border.color: rowMouse.containsMouse && row.modelData.enabled
                                                      ? Theme.accent : Theme.textMuted

                                        Text {
                                            anchors.centerIn: parent
                                            visible: !!row.modelData.checked
                                            text: "✓"
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.inverseText
                                        }
                                    }

                                    Text {
                                        Layout.fillWidth: true
                                        text: String(row.modelData.label || "")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeBody
                                        color: row.modelData.enabled
                                               ? Theme.textPrimary : Theme.textDisabled
                                        elide: Text.ElideRight
                                        verticalAlignment: Text.AlignVCenter
                                    }

                                    Text {
                                        visible: String(row.modelData.shortcut || "").length > 0
                                        text: String(row.modelData.shortcut || "")
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: row.modelData.enabled
                                               ? Theme.textSecondary : Theme.textDisabled
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                }

                                MouseArea {
                                    id: rowMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    enabled: !!row.modelData.enabled
                                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                    onClicked: {
                                        const cmdId = String(row.modelData.cmdId || "")
                                        menu.close()
                                        if (cmdId.length > 0)
                                            menu.commandTriggered(cmdId)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
