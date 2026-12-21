pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../components"
import "../dialogs"

// Global search panel (legacy GlobalSearchWidget, width 300): find/replace
// editors, case/whole-word/regex toggles, range selector, format condition
// and replace-format editors, grouped page results with match highlighting.
Rectangle {
    id: root

    objectName: "searchPanel"
    color: Theme.bgRecessed
    radius: Theme.radiusMd
    border.width: 1
    border.color: Theme.border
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

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space2

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space1

            TextField {
                id: searchInput
                objectName: "searchInput"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                topPadding: 0
                bottomPadding: 0
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                placeholderText: qsTranslate("GlobalSearchWidget", "Find")
                placeholderTextColor: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
                selectedTextColor: Theme.inverseText
                selectionColor: Theme.accent
                text: MainWindow.searchQuery
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: Theme.bgInput
                    border.width: 1
                    border.color: searchInput.activeFocus ? Theme.accent : Theme.border
                }
                onTextChanged: {
                    if (text !== MainWindow.searchQuery)
                        MainWindow.setSearchQuery(text)
                }
            }

            AppButton {
                objectName: "caseSensitiveToggle"
                Layout.preferredWidth: Theme.space8
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: 0
                rightPadding: 0
                text: "Aa"
                variant: "ghost"
                selected: MainWindow.searchCase
                tip: qsTranslate("GlobalSearchWidget", "Match Case")
                onClicked: MainWindow.setSearchCase(!MainWindow.searchCase)
            }
            AppButton {
                objectName: "wholeWordToggle"
                Layout.preferredWidth: Theme.space8
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: 0
                rightPadding: 0
                text: "ab"
                variant: "ghost"
                selected: MainWindow.searchWholeWord
                tip: qsTranslate("GlobalSearchWidget", "Match Whole Word")
                onClicked: MainWindow.setSearchWholeWord(!MainWindow.searchWholeWord)
            }
            AppButton {
                objectName: "regexToggle"
                Layout.preferredWidth: Theme.space8
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: 0
                rightPadding: 0
                text: ".*"
                variant: "ghost"
                selected: MainWindow.searchRegex
                tip: qsTranslate("GlobalSearchWidget", "Use Regular Expression")
                onClicked: MainWindow.setSearchRegex(!MainWindow.searchRegex)
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space1

            TextField {
                id: replaceInput
                objectName: "replaceInput"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                topPadding: 0
                bottomPadding: 0
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                placeholderText: qsTranslate("GlobalSearchWidget", "Replace")
                placeholderTextColor: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
                selectedTextColor: Theme.inverseText
                selectionColor: Theme.accent
                text: MainWindow.searchReplace
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: Theme.bgInput
                    border.width: 1
                    border.color: replaceInput.activeFocus ? Theme.accent : Theme.border
                }
                onTextChanged: {
                    if (text !== MainWindow.searchReplace)
                        MainWindow.setSearchReplace(text)
                }
            }

            Text {
                text: qsTranslate("GlobalSearchWidget", " in")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.textPrimary
            }

            AppComboBox {
                id: rangeCombo
                objectName: "searchRangeCombo"
                Layout.preferredWidth: Theme.comboWidthShort
                Layout.preferredHeight: Theme.controlHeightSm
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
            Layout.fillWidth: true
            spacing: Theme.space1

            AppButton {
                id: findFormatButton
                objectName: "findFormatButton"
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                text: qsTranslate("GlobalSearchWidget", "Format Conditions")
                      + (Object.keys(MainWindow.searchFindFormat).length > 0
                         ? " (" + Object.keys(MainWindow.searchFindFormat).length + ")" : "")
                variant: "secondary"
                selected: findFormatPopup.opened
                onClicked: {
                    replaceFormatPopup.close()
                    if (findFormatPopup.opened)
                        findFormatPopup.close()
                    else
                        findFormatPopup.open()
                }
            }
            AppButton {
                id: replaceFormatButton
                objectName: "replaceFormatButton"
                Layout.preferredHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                text: qsTranslate("GlobalSearchWidget", "Replace Format")
                      + (Object.keys(MainWindow.searchReplaceFormat).length > 0
                         ? " (" + Object.keys(MainWindow.searchReplaceFormat).length + ")" : "")
                variant: "secondary"
                selected: replaceFormatPopup.opened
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

        Text {
            Layout.fillWidth: true
            text: {
                MainWindow.searchRevision
                if (MainWindow.searchInvalidRegex)
                    return qsTranslate("GlobalSearchWidget", "Invalid regular expression.")
                if (MainWindow.searchResultCount > 0)
                    return qsTranslate("GlobalSearchWidget", "Found results: ")
                           + String(MainWindow.searchResultCount)
                return qsTranslate("GlobalSearchWidget", "No results found. ")
            }
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.textPrimary
            wrapMode: Text.Wrap
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: Theme.radiusMd
            color: Theme.bgInput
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
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: MainWindow.openSearchResult(
                                            resultRow.modelData.pageIndex,
                                            resultRow.modelData.blockId
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        AppButton {
            objectName: "replaceAllButton"
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.controlHeightSm
            enabled: MainWindow.searchResultCount > 0
                     && !MainWindow.searchInvalidRegex
            text: qsTranslate("GlobalSearchWidget", "Replace All")
            variant: "secondary"
            onClicked: replaceConfirm.open()
        }
    }

    Popup {
        id: findFormatPopup
        objectName: "findFormatPopup"
        anchors.centerIn: Overlay.overlay
        width: Theme.space10 * 7 + Theme.space5
        height: Math.min(root.height - Theme.space8 * 2, Theme.space10 * 12)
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
                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("GlobalSearchWidget", "Format Conditions")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeCardTitle
                    font.weight: Font.DemiBold
                    color: Theme.textPrimary
                }
                AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("GlobalSearchWidget", "Clear")
                    variant: "secondary"
                    onClicked: MainWindow.clearSearchFindFormat()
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
        anchors.centerIn: Overlay.overlay
        width: Theme.space10 * 7 + Theme.space5
        height: Math.min(root.height - Theme.space8 * 2, Theme.space10 * 12)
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
                AppButton {
                    Layout.preferredHeight: Theme.controlHeightSm
                    text: qsTranslate("GlobalSearchWidget", "Clear")
                    variant: "secondary"
                    onClicked: MainWindow.clearSearchReplaceFormat()
                }
            }

            AppComboBox {
                id: baseStyleCombo
                objectName: "replaceBaseStyleCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.controlHeightSm
                visible: MainWindow.searchReplaceMode === 1
                model: {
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
        onConfirmed: MainWindow.replaceAllSearch()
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
    }
}
