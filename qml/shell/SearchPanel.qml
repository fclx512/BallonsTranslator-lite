pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"
import "../dialogs"
import "components" as ShellParts

// Global search panel (legacy GlobalSearchWidget, width 300): find/replace
// editors, case/whole-word/regex toggles, range selector, format condition
// and replace-format editors, grouped page results with match highlighting.
Rectangle {
    id: root

    objectName: "searchPanel"
    color: Theme.bgCard
    radius: Theme.radiusLg
    border.width: 1
    border.color: Theme.cardBorder
    clip: true

    readonly property var defaultFormatFields: ({
        "fontFamily": "Microsoft YaHei UI",
        "fontSize": 24,
        "vertical": false,
        "alignment": 0,
        "fontWeight": 0,
        "italic": false,
        "underline": false,
        "strikeout": false,
        "textColor": "#000000",
        "strokeWidth": 0,
        "strokeColor": "#000000",
        "opacity": 1,
        "lineSpacing": 1.2,
        "letterSpacing": 1.15
    })

    readonly property string findFormatLabel: qsTranslate("GlobalSearchWidget", "Format Conditions")
        + (Object.keys(MainWindow.searchFindFormat).length > 0
           ? " (" + Object.keys(MainWindow.searchFindFormat).length + ")" : "")
    readonly property string replaceFormatLabel: qsTranslate("GlobalSearchWidget", "Replace Format")
        + (Object.keys(MainWindow.searchReplaceFormat).length > 0
           ? " (" + Object.keys(MainWindow.searchReplaceFormat).length + ")" : "")
    property int styleListRevision: 0
    // Legacy FloatDropPanel: anchored beside the 300px search column (left
    // edge pinned to its right side), top aligned below the format button.
    readonly property real formatFloatWidth: {
        var overlay = Overlay.overlay
        var winW = overlay && overlay.width > 0 ? overlay.width : root.width + 600
        var globalX = root.mapToItem(null, 0, 0).x
        var avail = winW - globalX - root.width - 4 - 8
        return Math.max(260, Math.min(420, avail))
    }
    function formatFloatHeight(anchorRootY) {
        var overlay = Overlay.overlay
        var winH = overlay && overlay.height > 0 ? overlay.height : root.height
        var globalY = root.mapToItem(null, 0, 0).y
        var avail = Math.max(240, winH - globalY - anchorRootY - 8)
        return Math.min(480, avail)
    }
    function formatFloatX() {
        var overlay = Overlay.overlay
        var winW = overlay && overlay.width > 0 ? overlay.width : root.width + 600
        var globalX = root.mapToItem(null, 0, 0).x
        var maxX = Math.max(8, winW - globalX - formatFloatWidth - 8)
        return Math.min(root.width + 4, maxX)
    }
    function formatFloatY(anchorRootY, popupHeight) {
        var overlay = Overlay.overlay
        var winH = overlay && overlay.height > 0 ? overlay.height : root.height
        var globalY = root.mapToItem(null, 0, 0).y
        var maxY = Math.max(8, winH - globalY - popupHeight - 8)
        return Math.min(anchorRootY, maxY)
    }

    onVisibleChanged: {
        if (!visible) {
            findFormatPopup.close()
            replaceFormatPopup.close()
        }
    }

    function mergedFormatFields(source) {
        var out = {}
        for (var key in defaultFormatFields)
            out[key] = defaultFormatFields[key]
        if (source) {
            for (var k in source)
                out[k] = source[k]
        }
        return out
    }

    function escapeHtml(value) {
        return String(value || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
    }

    function highlightedHtml(text, start, end) {
        var s = String(text || "")
        var a = Math.max(0, Math.min(s.length, Number(start || 0)))
        var b = Math.max(a, Math.min(s.length, Number(end || 0)))
        if (b <= a)
            return escapeHtml(s)
        return escapeHtml(s.slice(0, a))
            + "<span style='background-color:" + Theme.accent + ";'>"
            + escapeHtml(s.slice(a, b)) + "</span>"
            + escapeHtml(s.slice(b))
    }

    // Legacy CaseSensitive/WholeWord/Regex toggle (24px SVG indicator).
    component SearchToggle: Item {
        id: searchToggle
        property bool active: false
        property string normalSource: ""
        property string activeSource: ""
        property string tip: ""
        signal clicked()

        implicitWidth: 32
        implicitHeight: 32

        Rectangle {
            anchors.left: parent.left
            anchors.top: parent.top
            width: 24
            height: 24
            radius: Theme.radiusSm
            color: toggleMouse.containsMouse
                   ? Qt.rgba(0.5, 0.5, 0.5, 0.2) : "transparent"
        }
        Image {
            anchors.centerIn: parent
            width: 24
            height: 24
            source: searchToggle.active ? searchToggle.activeSource : searchToggle.normalSource
            sourceSize.width: 24
            sourceSize.height: 24
        }
        MouseArea {
            id: toggleMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: searchToggle.clicked()
        }
        ToolTip.visible: searchToggle.tip.length > 0 && toggleMouse.containsMouse
        ToolTip.text: searchToggle.tip
        ToolTip.delay: 400
    }

    component SearchIconButton: Item {
        id: iconButton
        property string source: ""
        property string tip: ""
        signal clicked()

        implicitWidth: 24
        implicitHeight: 24
        opacity: enabled ? 1.0 : 0.35

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            color: iconMouse.containsMouse && iconButton.enabled
                   ? Qt.rgba(0.5, 0.5, 0.5, 0.2) : "transparent"
        }
        Image {
            anchors.centerIn: parent
            width: 18
            height: 18
            source: iconButton.source
            sourceSize.width: 18
            sourceSize.height: 18
            smooth: true
        }
        MouseArea {
            id: iconMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: iconButton.clicked()
        }
        ToolTip.visible: iconButton.tip.length > 0 && iconMouse.containsMouse
        ToolTip.text: iconButton.tip
        ToolTip.delay: 400
    }

    // Legacy FormatToggleBtn (QToolButton with 3px 8px padding, no fill).
    component FormatToggleButton: Item {
        id: formatToggle
        property string label: ""
        property bool active: false
        property string tip: ""
        signal clicked()

        implicitWidth: 93
        implicitHeight: 35

        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusSm
            color: formatToggle.active
                   ? Theme.accentSelected
                   : (formatMouse.containsMouse
                      ? Qt.rgba(0.5, 0.5, 0.5, 0.2) : "transparent")
            border.width: 1
            border.color: formatToggle.active ? Theme.accent : Theme.border
        }
        Text {
            anchors.fill: parent
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: formatToggle.label
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            elide: Text.ElideRight
        }
        MouseArea {
            id: formatMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: formatToggle.clicked()
        }
        ToolTip.visible: formatToggle.tip.length > 0 && formatMouse.containsMouse
        ToolTip.text: formatToggle.tip
        ToolTip.delay: 400
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 9
        spacing: 7

        RowLayout {
            Layout.fillWidth: true
            spacing: 7

            TextField {
                id: searchInput
                objectName: "searchInput"
                Layout.fillWidth: true
                Layout.preferredHeight: 32
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                topPadding: 0
                bottomPadding: 0
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                placeholderText: qsTranslate("GlobalSearchWidget", "Find")
                placeholderTextColor: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                selectedTextColor: Theme.inverseText
                selectionColor: Theme.accent
                text: MainWindow.searchQuery
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.bgInput
                    border.width: 1
                    border.color: searchInput.activeFocus ? Theme.accent : Theme.border
                }
                onTextChanged: {
                    if (text !== MainWindow.searchQuery)
                        MainWindow.setSearchQuery(text)
                }
                Keys.onPressed: function(event) {
                    if (event.key === Qt.Key_Escape) {
                        MainWindow.setSearchPanelVisible(false)
                        event.accepted = true
                    } else if (event.key === Qt.Key_Return
                               || event.key === Qt.Key_Enter) {
                        const step = (event.modifiers & Qt.ShiftModifier) !== 0 ? -1 : 1
                        MainWindow.stepSearchResult(step)
                        event.accepted = true
                    }
                }
            }

            RowLayout {
                Layout.alignment: Qt.AlignVCenter
                spacing: 5

                SearchToggle {
                    objectName: "caseSensitiveToggle"
                    active: MainWindow.searchCase
                    normalSource: "../../icons/case-sensitive.svg"
                    activeSource: "../../icons/case-sensitive_activated.svg"
                    tip: qsTranslate("GlobalSearchWidget", "Match Case")
                    onClicked: MainWindow.setSearchCase(!MainWindow.searchCase)
                }
                SearchToggle {
                    objectName: "wholeWordToggle"
                    active: MainWindow.searchWholeWord
                    normalSource: "../../icons/whole-word.svg"
                    activeSource: "../../icons/whole-word_activate.svg"
                    tip: qsTranslate("GlobalSearchWidget", "Match Whole Word")
                    onClicked: MainWindow.setSearchWholeWord(!MainWindow.searchWholeWord)
                }
                SearchToggle {
                    objectName: "regexToggle"
                    active: MainWindow.searchRegex
                    normalSource: "../../icons/regex.svg"
                    activeSource: "../../icons/regex_activate.svg"
                    tip: qsTranslate("GlobalSearchWidget", "Use Regular Expression")
                    onClicked: MainWindow.setSearchRegex(!MainWindow.searchRegex)
                }
                SearchIconButton {
                    objectName: "searchCloseButton"
                    source: "../assets/icons/close.svg"
                    tip: qsTranslate("PageSearchWidget", "Close (Escape)")
                    onClicked: MainWindow.setSearchPanelVisible(false)
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 5

            TextField {
                id: replaceInput
                objectName: "replaceInput"
                Layout.fillWidth: true
                Layout.preferredHeight: 32
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                topPadding: 0
                bottomPadding: 0
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                placeholderText: qsTranslate("GlobalSearchWidget", "Replace")
                placeholderTextColor: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
                selectedTextColor: Theme.inverseText
                selectionColor: Theme.accent
                text: MainWindow.searchReplace
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.bgInput
                    border.width: 1
                    border.color: replaceInput.activeFocus ? Theme.accent : Theme.border
                }
                onTextChanged: {
                    if (text !== MainWindow.searchReplace)
                        MainWindow.setSearchReplace(text)
                }
                Keys.onPressed: function(event) {
                    if (event.key === Qt.Key_Escape) {
                        MainWindow.setSearchPanelVisible(false)
                        event.accepted = true
                    } else if (event.key === Qt.Key_Return
                               || event.key === Qt.Key_Enter) {
                        MainWindow.replaceCurrentSearch()
                        event.accepted = true
                    }
                }
            }

            SearchIconButton {
                objectName: "searchPrevButton"
                source: "../../icons/arrow-small-left.svg"
                tip: qsTranslate("PageSearchWidget", "Previous Match (Shift+Enter)")
                enabled: MainWindow.searchResultCount > 0 && !MainWindow.searchInvalidRegex
                onClicked: MainWindow.stepSearchResult(-1)
            }
            SearchIconButton {
                objectName: "searchNextButton"
                source: "../../icons/arrow-small-right.svg"
                tip: qsTranslate("PageSearchWidget", "Next Match (Enter)")
                enabled: MainWindow.searchResultCount > 0 && !MainWindow.searchInvalidRegex
                onClicked: MainWindow.stepSearchResult(1)
            }

            Text {
                Layout.preferredWidth: 20
                Layout.alignment: Qt.AlignVCenter
                text: qsTranslate("GlobalSearchWidget", " in")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeBody
                color: Theme.textPrimary
            }

            AppComboBox {
                id: rangeCombo
                objectName: "searchRangeCombo"
                Layout.preferredWidth: 55
                Layout.preferredHeight: 30
                Layout.alignment: Qt.AlignVCenter
                textLeftPadding: Theme.space2
                textRightPadding: -Theme.space2
                indicatorSize: Theme.iconSizeSm
                indicatorRightMargin: Theme.spaceHalf
                font.pixelSize: Theme.fontSizeSmall
                model: [
                    qsTranslate("GlobalSearchWidget", "Translation"),
                    qsTranslate("GlobalSearchWidget", "Source"),
                    qsTranslate("GlobalSearchWidget", "All")
                ]
                currentIndex: MainWindow.searchRange
                onActivated: function(index) {
                    MainWindow.setSearchRange(index)
                }
            }
        }

        RowLayout {
            id: formatButtonRow
            Layout.fillWidth: true
            spacing: 5

            FormatToggleButton {
                id: findFormatButton
                objectName: "findFormatButton"
                label: root.findFormatLabel
                active: findFormatPopup.opened
                onClicked: {
                    replaceFormatPopup.close()
                    if (findFormatPopup.opened)
                        findFormatPopup.close()
                    else
                        findFormatPopup.open()
                }
            }
            FormatToggleButton {
                id: replaceFormatButton
                objectName: "replaceFormatButton"
                label: root.replaceFormatLabel
                active: replaceFormatPopup.opened
                onClicked: {
                    findFormatPopup.close()
                    if (replaceFormatPopup.opened)
                        replaceFormatPopup.close()
                    else
                        replaceFormatPopup.open()
                }
            }
            Item { Layout.fillWidth: true }
        }

        RowLayout {
            id: activeFormatChips
            Layout.fillWidth: true
            spacing: Theme.space1
            visible: Object.keys(MainWindow.searchFindFormat).length > 0
                || Object.keys(MainWindow.searchReplaceFormat).length > 0

            AppChip {
                objectName: "findFormatChip"
                visible: Object.keys(MainWindow.searchFindFormat).length > 0
                text: root.findFormatLabel
                tone: "info"
                selected: true
                removable: true
                onClicked: findFormatPopup.open()
                onRemoved: MainWindow.clearSearchFindFormat()
            }
            AppChip {
                objectName: "replaceFormatChip"
                visible: Object.keys(MainWindow.searchReplaceFormat).length > 0
                text: root.replaceFormatLabel
                tone: "info"
                selected: true
                removable: true
                onClicked: replaceFormatPopup.open()
                onRemoved: MainWindow.clearSearchReplaceFormat()
            }
            Item { Layout.fillWidth: true }
        }

        Text {
            Layout.fillWidth: true
            Layout.preferredHeight: 24
            verticalAlignment: Text.AlignVCenter
            text: {
                MainWindow.searchRevision
                MainWindow.searchCurrentMatch
                if (MainWindow.searchInvalidRegex)
                    return qsTranslate("GlobalSearchWidget", "Invalid regular expression.")
                if (MainWindow.searchResultCount > 0) {
                    var base = qsTranslate("GlobalSearchWidget", "Found results: ")
                            + String(MainWindow.searchResultCount)
                    if (MainWindow.searchCurrentMatch > 0)
                        base += " (" + String(MainWindow.searchCurrentMatch)
                                + "/" + String(MainWindow.searchResultCount) + ")"
                    return base
                }
                return qsTranslate("GlobalSearchWidget", "No results found. ")
            }
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            wrapMode: Text.Wrap
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: Theme.radiusMd
            color: Theme.bgRecessed
            border.width: 1
            border.color: Theme.border
            clip: true

            Flickable {
                id: resultFlick
                anchors.fill: parent
                clip: true
                contentWidth: width
                contentHeight: resultsColumn.implicitHeight + Theme.space2
                boundsBehavior: Flickable.StopAtBounds

                Column {
                    id: resultsColumn
                    width: resultFlick.width
                    spacing: Theme.spaceHalf
                    topPadding: Theme.space1

                    Repeater {
                        model: {
                            MainWindow.searchRevision
                            return MainWindow.searchGroups()
                        }
                        delegate: Column {
                            id: groupColumn
                            required property var modelData
                            width: resultsColumn.width
                            spacing: Theme.spaceHalf

                            Text {
                                width: parent.width
                                leftPadding: Theme.space2
                                rightPadding: Theme.space2
                                topPadding: Theme.space1
                                text: String(groupColumn.modelData.pageCount)
                                      + " - " + String(groupColumn.modelData.pageName)
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                                color: Theme.textPrimary
                                elide: Text.ElideRight
                            }

                            Repeater {
                                model: groupColumn.modelData.items
                                delegate: Rectangle {
                                    id: resultRow
                                    required property var modelData
                                    width: groupColumn.width
                                    height: resultText.implicitHeight + Theme.space2
                                    color: resultMouse.containsMouse
                                           ? Theme.bgHover
                                           : Theme.withAlpha(Theme.bgHover, 0)

                                    Text {
                                        id: resultText
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        anchors.leftMargin: Theme.space2
                                        anchors.rightMargin: Theme.space2
                                        textFormat: Text.StyledText
                                        text: root.highlightedHtml(
                                            resultRow.modelData.text,
                                            resultRow.modelData.start,
                                            resultRow.modelData.end
                                        )
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.textPrimary
                                        wrapMode: Text.Wrap
                                    }

                                    MouseArea {
                                        id: resultMouse
                                        objectName: "searchResultItem"
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: MainWindow.openSearchResultRange(
                                            resultRow.modelData.pageIndex,
                                            resultRow.modelData.blockId,
                                            resultRow.modelData.is_src ? "source" : "translation",
                                            resultRow.modelData.start,
                                            resultRow.modelData.end
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            id: rollbackStrip
            objectName: "searchRollbackStrip"
            visible: MainWindow.searchReplaceUndoAvailable
            Layout.fillWidth: true
            Layout.preferredHeight: visible
                ? Math.max(Theme.controlHeight, rollbackLabel.implicitHeight) + Theme.space2
                : 0
            radius: Theme.radiusSm
            color: Theme.warningSoft
            border.width: 1
            border.color: Theme.withAlpha(Theme.warning, 0.35)

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: Theme.space2
                anchors.rightMargin: Theme.space2
                spacing: Theme.space1

                Text {
                    id: rollbackLabel
                    objectName: "searchRollbackLabel"
                    Layout.fillWidth: true
                    text: MainWindow.searchReplaceSummary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.warningInk
                    wrapMode: Text.Wrap
                    verticalAlignment: Text.AlignVCenter
                }
                AppButton {
                    id: rollbackButton
                    objectName: "searchRollbackButton"
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("GlobalSearchWidget", "Undo This Replace")
                    variant: "secondary"
                    onClicked: rollbackConfirm.open()
                }
            }
        }

        SplitButton {
            id: replaceSplitButton
            objectName: "replaceSplitButton"
            Layout.fillWidth: true
            Layout.preferredHeight: 32
            text: qsTranslate("GlobalSearchWidget", "Replace")
            enabled: MainWindow.searchResultCount > 0
                     && !MainWindow.searchInvalidRegex
            onClicked: MainWindow.replaceCurrentSearch()
            onMenuRequested: {
                var pos = replaceSplitButton.mapToItem(root, 0, replaceSplitButton.height)
                replaceMenu.x = pos.x
                replaceMenu.y = pos.y
                replaceMenu.open()
            }
        }
    }

    ShellParts.ShellMenu {
        id: replaceMenu
        ShellParts.ShellMenuItem {
            text: qsTranslate("GlobalSearchWidget", "Replace All")
            onTriggered: replaceConfirm.open()
        }
    }

    Popup {
        id: findFormatPopup
        objectName: "findFormatPopup"
        parent: root
        modal: false
        focus: true
        readonly property real anchorRootY: formatButtonRow.y + formatButtonRow.height + 4
        width: root.formatFloatWidth
        height: root.formatFloatHeight(anchorRootY)
        x: root.formatFloatX()
        y: root.formatFloatY(anchorRootY, height)
        padding: Theme.space3
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            color: Theme.bgCard
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    Layout.fillWidth: true
                    text: root.findFormatLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeCardTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("GlobalSearchWidget", "Clear")
                    variant: "secondary"
                    onClicked: MainWindow.clearSearchFindFormat()
                }
                IconButton {
                    Layout.preferredWidth: Theme.controlHeightSm
                    Layout.preferredHeight: Theme.controlHeightSm
                    iconSource: "../assets/icons/close.svg"
                    iconTint: Theme.textPrimary
                    tip: qsTranslate("FloatDropPanel", "Close")
                    onClicked: findFormatPopup.close()
                }
            }

            Flickable {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: findForm.implicitHeight

                StyleFieldsForm {
                    id: findForm
                    width: parent.width
                    fields: root.mergedFormatFields(MainWindow.searchFindFormat)
                    onFieldEdited: function(key, value) {
                        MainWindow.setSearchFindFormatField(key, value)
                    }
                }
            }
        }
    }

    Popup {
        id: replaceFormatPopup
        objectName: "replaceFormatPopup"
        parent: root
        modal: false
        focus: true
        readonly property real anchorRootY: formatButtonRow.y + formatButtonRow.height + 4
        width: root.formatFloatWidth
        height: root.formatFloatHeight(anchorRootY)
        x: root.formatFloatX()
        y: root.formatFloatY(anchorRootY, height)
        padding: Theme.space3
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            color: Theme.bgCard
            radius: Theme.radiusLg
            border.width: 1
            border.color: Theme.border
        }

        contentItem: ColumnLayout {
            spacing: Theme.space2

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space2
                Text {
                    Layout.fillWidth: true
                    text: root.replaceFormatLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeCardTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                    elide: Text.ElideRight
                }
                AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("GlobalSearchWidget", "Clear")
                    variant: "secondary"
                    onClicked: MainWindow.clearSearchReplaceFormat()
                }
                IconButton {
                    Layout.preferredWidth: Theme.controlHeightSm
                    Layout.preferredHeight: Theme.controlHeightSm
                    iconSource: "../assets/icons/close.svg"
                    iconTint: Theme.textPrimary
                    tip: qsTranslate("FloatDropPanel", "Close")
                    onClicked: replaceFormatPopup.close()
                }
            }

            AppComboBox {
                id: replaceModeCombo
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                model: [
                    qsTranslate("GlobalSearchWidget", "Patch Fields"),
                    qsTranslate("GlobalSearchWidget", "Apply Base Style")
                ]
                currentIndex: MainWindow.searchReplaceMode
                onActivated: function(index) {
                    MainWindow.setSearchReplaceMode(index)
                }
            }

            AppComboBox {
                id: baseStyleCombo
                objectName: "replaceBaseStyleCombo"
                searchable: true
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                visible: MainWindow.searchReplaceMode === 1
                model: {
                    root.styleListRevision
                    MainWindow.searchRevision
                    var styles = MainWindow.searchBaseStyles()
                    return styles.map(function(item) { return item.name })
                }
                currentIndex: MainWindow.searchReplaceBaseStyle
                onActivated: function(index) {
                    MainWindow.setSearchReplaceBaseStyle(index)
                }
            }

            Flickable {
                visible: MainWindow.searchReplaceMode !== 1
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: replaceForm.implicitHeight

                StyleFieldsForm {
                    id: replaceForm
                    width: parent.width
                    fields: root.mergedFormatFields(MainWindow.searchReplaceFormat)
                    onFieldEdited: function(key, value) {
                        MainWindow.setSearchReplaceFormatField(key, value)
                    }
                }
            }
        }
    }

    ConfirmDialog {
        id: replaceConfirm
        dialogTitle: qsTranslate("GlobalSearchWidget", "Replace All")
        message: qsTranslate("GlobalSearchWidget", "Replace all occurrences?")
        confirmText: qsTranslate("ConfigPanel", "Yes")
        cancelText: qsTranslate("ConfigPanel", "No")
        onConfirmed: MainWindow.replaceAllSearch()
    }

    ConfirmDialog {
        id: rollbackConfirm
        dialogTitle: qsTranslate("GlobalSearchWidget", "Undo This Replace")
        message: qsTranslate("GlobalSearchWidget", "Roll back the last batch replace? All edits made after it will be discarded.")
        confirmText: qsTranslate("ConfigPanel", "Yes")
        cancelText: qsTranslate("ConfigPanel", "No")
        onConfirmed: MainWindow.rollbackSearchReplace()
    }

    Connections {
        target: MainWindow
        function onSearchChanged() {
            if (searchInput.text !== MainWindow.searchQuery)
                searchInput.text = MainWindow.searchQuery
            if (replaceInput.text !== MainWindow.searchReplace)
                replaceInput.text = MainWindow.searchReplace
        }
        function onSearchFocusChanged() {
            searchInput.forceActiveFocus()
            searchInput.selectAll()
        }
        function onProjectStylesChanged() {
            root.styleListRevision += 1
        }
    }
}
