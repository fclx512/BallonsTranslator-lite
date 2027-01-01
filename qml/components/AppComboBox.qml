pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import Ballons.Theme 1.0

ComboBox {
    id: control

    implicitWidth: Theme.comboWidthMedium
    implicitHeight: Theme.controlHeight
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody
    hoverEnabled: true
    property string tip: ""
    // Optional per-item metadata (same index space as model; flat models keep
    // working unchanged): tooltip text and separator line boundaries.
    property var itemTooltips: []
    property var separatorIndexes: []
    property int textLeftPadding: Theme.space3
    property int textRightPadding: Theme.space3
    property int indicatorSize: Theme.iconSize
    property int indicatorRightMargin: Theme.space3
    // Type-to-filter popup mode (used for long lists such as model ids).
    property bool searchable: false
    property string searchPlaceholder: qsTranslate("TitleBar", "Search")
    property string filterQuery: ""
    property var filteredEntries: []
    property int filteredHighlight: -1

    function applyFilter(text) {
        control.filterQuery = String(text || "")
        var query = control.filterQuery.trim().toLowerCase()
        var items = []
        var tips = control.itemTooltips || []
        var separators = control.separatorIndexes || []
        var total = control.count
        for (var i = 0; i < total; ++i) {
            var label = String(control.textAt(i) === undefined ? "" : control.textAt(i))
            if (query.length > 0 && label.toLowerCase().indexOf(query) < 0)
                continue
            items.push({
                "index": i,
                "text": label,
                "showSeparator": separators.indexOf(i) >= 0,
                "tip": i < tips.length ? String(tips[i] || "") : ""
            })
        }
        control.filteredEntries = items
        control.filteredHighlight = items.length > 0 ? 0 : -1
    }

    function openFilteredList() {
        control.filterQuery = ""
        control.applyFilter("")
    }

    function moveFiltered(delta) {
        var total = control.filteredEntries.length
        if (total === 0)
            return
        var next = control.filteredHighlight + delta
        if (next < 0)
            next = total - 1
        if (next >= total)
            next = 0
        control.filteredHighlight = next
        popupList.positionViewAtIndex(next, ListView.Contain)
    }

    function activateFiltered() {
        if (control.filteredHighlight < 0
                || control.filteredHighlight >= control.filteredEntries.length)
            return
        var entry = control.filteredEntries[control.filteredHighlight]
        control.popup.close()
        control.activated(entry.index)
    }

    ToolTip.visible: control.tip.length > 0 && control.hovered
    ToolTip.text: control.tip
    ToolTip.delay: 400

    background: Rectangle {
        radius: Theme.radiusMd
        color: control.popup.visible ? Theme.bgCard
             : control.hovered ? Theme.bgHover
             : Theme.bgInput
        border.width: control.activeFocus || control.popup.visible
                      ? Theme.focusRingWidth : 1
        border.color: control.activeFocus || control.popup.visible
                      ? Theme.accent
                      : Theme.border
        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
        Behavior on border.color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    contentItem: Text {
        leftPadding: control.textLeftPadding
        rightPadding: control.indicator.width + control.textRightPadding
        text: control.displayText
        font: control.font
        color: control.enabled ? Theme.textPrimary : Theme.textDisabled
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: Item {
        x: control.width - width - control.indicatorRightMargin
        y: (control.height - height) / 2
        width: control.indicatorSize
        height: control.indicatorSize

        Image {
            id: arrowImage
            anchors.centerIn: parent
            source: "../assets/icons/chevron-down.svg"
            sourceSize.width: Theme.iconSizeSm
            sourceSize.height: Theme.iconSizeSm
            visible: false
        }
        MultiEffect {
            anchors.fill: arrowImage
            source: arrowImage
            colorization: 1.0
            colorizationColor: control.enabled ? Theme.iconNormal : Theme.textDisabled
        }
    }

    delegate: ItemDelegate {
        id: delegateItem
        required property int index
        required property var modelData

        readonly property bool showSeparator: control.separatorIndexes.indexOf(index) >= 0
        readonly property string itemTip: {
            var tips = control.itemTooltips || []
            return delegateItem.index < tips.length
                    ? String(tips[delegateItem.index] || "") : ""
        }

        width: control.popup.availableWidth
        height: Theme.controlHeight + (showSeparator ? Theme.space2 : 0)
        highlighted: control.highlightedIndex === index
        hoverEnabled: true

        contentItem: Text {
            leftPadding: Theme.space3
            rightPadding: Theme.space3
            topPadding: delegateItem.showSeparator ? Theme.space2 : 0
            text: delegateItem.modelData
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: Theme.radiusSm
            color: delegateItem.highlighted ? Theme.bgHover : "transparent"
            Rectangle {
                visible: delegateItem.showSeparator
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.leftMargin: Theme.space2
                anchors.rightMargin: Theme.space2
                height: 1
                color: Theme.border
            }
        }
        HoverHandler {
            id: itemHover
        }
        ToolTip {
            visible: itemHover.hovered && delegateItem.itemTip.length > 0
            delay: 300
            padding: Theme.space3
            text: delegateItem.itemTip

            contentItem: Text {
                width: Math.min(implicitWidth, Theme.comboWidthMedium)
                text: delegateItem.itemTip
                wrapMode: Text.Wrap
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
            }
            background: Rectangle {
                color: Theme.bgCard
                border.width: 1
                border.color: Theme.border
                radius: Theme.radiusMd
            }
        }
        onClicked: {
            control.popup.close()
            control.activated(delegateItem.index)
        }
    }

    popup: Popup {
        id: comboPopup
        y: control.height + Theme.space1
        width: control.width
        implicitHeight: control.searchable
            ? Theme.controlHeightSm + Theme.space2 * 2
              + Math.min(Math.max(control.filteredEntries.length, 1), 10) * Theme.controlHeight
              + topPadding + bottomPadding
            : Math.min(Math.max(control.count, 1), 10) * Theme.controlHeight
              + (control.separatorIndexes ? control.separatorIndexes.length : 0)
              * Theme.space2
              + topPadding + bottomPadding
        padding: Theme.space1

        background: Rectangle {
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.border
            radius: Theme.radiusMd
        }

        onAboutToShow: {
            if (control.searchable)
                control.openFilteredList()
        }
        onOpened: {
            if (control.searchable && popupList.headerItem)
                popupList.headerItem.forceActiveFocus()
        }

        contentItem: ListView {
            id: popupList
            clip: true
            model: control.searchable
                   ? control.filteredEntries
                   : (control.popup.visible ? control.delegateModel : null)
            currentIndex: control.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            spacing: 0
            header: control.searchable ? searchHeaderComponent : null
            footer: control.searchable && control.filteredEntries.length === 0
                    ? emptyFooterComponent : null
            delegate: control.searchable ? filteredDelegate : null
        }
    }

    Component {
        id: searchHeaderComponent

        Rectangle {
            width: ListView.view ? ListView.view.width : control.width
            height: Theme.controlHeightSm + Theme.space2
            color: "transparent"

            Rectangle {
                anchors.fill: parent
                anchors.topMargin: Theme.space1
                anchors.bottomMargin: Theme.space1
                radius: Theme.radiusSm
                color: Theme.bgInput
                border.width: popupSearchField.activeFocus ? Theme.focusRingWidth : 0
                border.color: Theme.accent

                TextField {
                    id: popupSearchField
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space2
                    anchors.rightMargin: Theme.space2
                    leftPadding: 0
                    rightPadding: 0
                    topPadding: 0
                    bottomPadding: 0
                    verticalAlignment: TextInput.AlignVCenter
                    placeholderText: control.searchPlaceholder
                    placeholderTextColor: Theme.textMuted
                    color: Theme.textPrimary
                    selectionColor: Theme.accent
                    selectedTextColor: Theme.inverseText
                    background: Item {}
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    onTextChanged: control.applyFilter(text)
                    Keys.onDownPressed: function(event) {
                        control.moveFiltered(1)
                        event.accepted = true
                    }
                    Keys.onUpPressed: function(event) {
                        control.moveFiltered(-1)
                        event.accepted = true
                    }
                    Keys.onReturnPressed: function(event) {
                        control.activateFiltered()
                        event.accepted = true
                    }
                    Keys.onEnterPressed: function(event) {
                        control.activateFiltered()
                        event.accepted = true
                    }
                    Keys.onEscapePressed: function(event) {
                        control.popup.close()
                        event.accepted = true
                    }
                    Component.onCompleted: {
                        if (control.popup.opened)
                            forceActiveFocus()
                    }
                }
            }
        }
    }

    Component {
        id: filteredDelegate

        Rectangle {
            id: filteredRow
            required property var modelData
            required property int index

            width: ListView.view ? ListView.view.width : control.width
            height: Theme.controlHeight + (filteredRow.modelData.showSeparator ? Theme.space2 : 0)
            radius: Theme.radiusSm
            color: filteredRow.index === control.filteredHighlight ? Theme.bgHover : "transparent"

            HoverHandler {
                id: rowHover
                onHoveredChanged: {
                    if (hovered)
                        control.filteredHighlight = filteredRow.index
                }
            }

            Rectangle {
                visible: filteredRow.modelData.showSeparator
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.leftMargin: Theme.space2
                anchors.rightMargin: Theme.space2
                height: 1
                color: Theme.border
            }

            Text {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: Theme.space3
                anchors.rightMargin: Theme.space3
                anchors.verticalCenter: parent.verticalCenter
                text: filteredRow.modelData.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                elide: Text.ElideRight
            }

            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    control.popup.close()
                    control.activated(filteredRow.modelData.index)
                }
            }
        }
    }

    Component {
        id: emptyFooterComponent

        Text {
            width: ListView.view ? ListView.view.width : control.width
            height: Theme.controlHeight
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: qsTranslate("PageSearchWidget", "No result")
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textMuted
        }
    }
}
