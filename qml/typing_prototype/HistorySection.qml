import QtQuick
import QtQuick.Controls
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "."

Item {
    id: root

    readonly property var entries: {
        var source = MainWindow.historyEntries
        var out = []
        if (!source)
            return out
        for (var i = 0; i < source.length; ++i) {
            var entry = source[i]
            if (entry && !entry.header)
                out.push(entry)
        }
        return out
    }
    readonly property int count: entries.length

    implicitWidth: 348
    implicitHeight: historyColumn.implicitHeight
    width: parent ? parent.width : Theme.space10 * 9

    function iconForKind(kind) {
        var k = String(kind || "")
        if (k === "mask" || k === "inpaint" || k === "drawing" || k === "photoshop")
            return "../shell/assets/bottombar_paintmode.svg"
        if (k === "geometry" || k === "angle" || k === "squeeze"
                || k === "align" || k === "move")
            return "../shell/assets/rail_transform.svg"
        if (k === "text")
            return "../shell/assets/bottombar_textblock.svg"
        return "../shell/assets/rail_history.svg"
    }

    Column {
        id: historyColumn
        objectName: "historyList"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: 0

        Text {
            visible: root.entries.length === 0
            width: parent.width
            height: Theme.space6
            verticalAlignment: Text.AlignVCenter
            text: qsTranslate("TextPanel", "No history")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }

        Repeater {
            model: root.entries

            delegate: Rectangle {
                id: historyRow
                required property var modelData

                readonly property bool current: historyRow.modelData.index
                    === MainWindow.currentHistoryIndex

                objectName: "historyRow_" + historyRow.modelData.index
                width: historyColumn.width
                height: Theme.space6
                radius: Theme.radiusSm
                color: historyRow.current ? Theme.accentSelected
                     : rowMouse.containsMouse ? Theme.bgHover : "transparent"

                MouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: MainWindow.jumpHistory(historyRow.modelData.index)
                }

                Row {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: Theme.space1
                    anchors.rightMargin: Theme.space1
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.space1

                    IconCell {
                        iconSource: root.iconForKind(historyRow.modelData.kind)
                        checkable: false
                    }

                    Text {
                        width: parent.width - Theme.space6 - Theme.space1
                            - (savedDot.visible ? Theme.space2 + Theme.space1 : 0)
                        anchors.verticalCenter: parent.verticalCenter
                        text: String(historyRow.modelData.label || "")
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.weight: historyRow.current ? Font.DemiBold : Font.Normal
                        color: historyRow.modelData.applied
                            ? Theme.textPrimary : Theme.textMuted
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }

                    Rectangle {
                        id: savedDot
                        visible: !!historyRow.modelData.saved
                        width: Theme.space1
                        height: Theme.space1
                        radius: width / 2
                        anchors.verticalCenter: parent.verticalCenter
                        color: Theme.accent
                    }
                }
            }
        }
    }
}
