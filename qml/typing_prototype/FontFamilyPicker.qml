import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import Ballons.Prototype 1.0

Item {
    id: root

    property alias popupOpen: popup.opened
    property string currentFamily: MainWindow.selectedFontFamily
    property var families: []
    property var filteredFamilies: []
    property var hostWindow: null
    signal picked(string family)

    readonly property var win: hostWindow ? hostWindow : root.Window.window
    readonly property real winWidth: win ? win.width : 1280
    readonly property real winHeight: win ? win.height : 800
    readonly property real popupLeft: {
        if (!popup.opened || !win)
            return 0
        return root.mapToItem(win.contentItem, popup.x, popup.y).x
    }
    readonly property real popupTop: {
        if (!popup.opened || !win)
            return 0
        return root.mapToItem(win.contentItem, popup.x, popup.y).y
    }

    Accessible.name: qsTranslate("FontFormatPanel", "Font Family")
    ToolTip.visible: pickerMouse.containsMouse && !popup.opened
    ToolTip.delay: 450
    ToolTip.text: Accessible.name + ": " + root.currentFamily

    implicitHeight: Theme.controlHeightSm
    implicitWidth: Theme.comboWidthMedium

    function refreshModel() {
        var next = Prototype.scalableFontFamilies()
        families = next && next.length !== undefined ? next : []
        applyFilter("")
    }

    function applyFilter(text) {
        var query = String(text || "").trim().toLowerCase()
        if (query.length === 0) {
            filteredFamilies = families.slice()
            return
        }
        var out = []
        for (var i = 0; i < families.length; ++i) {
            if (String(families[i]).toLowerCase().indexOf(query) >= 0)
                out.push(families[i])
        }
        filteredFamilies = out
    }

    function click() {
        refreshModel()
        popup.open()
    }

    function popupX() {
        if (!win)
            return 0
        var pos = root.mapToItem(win.contentItem, 0, 0)
        var anchorX = pos.x
        var minX = Theme.space2 - anchorX
        var maxX = winWidth - Theme.space2 - popup.width - anchorX
        return Math.max(minX, Math.min(0, maxX))
    }

    function popupY() {
        if (!win)
            return root.height + Theme.space1
        var pos = root.mapToItem(win.contentItem, 0, 0)
        var below = root.height + Theme.space1
        if (pos.y + below + popup.implicitHeight <= winHeight - Theme.space2)
            return below
        return Math.max(Theme.space2 - pos.y, -popup.implicitHeight - Theme.space1)
    }

    Rectangle {
        id: background
        anchors.fill: parent
        radius: Theme.radiusSm
        color: popup.opened ? Theme.bgCard
             : pickerMouse.containsMouse ? Theme.bgHover
             : Theme.bgInput
        border.width: popup.opened ? 1 : (root.activeFocus ? Theme.focusRingWidth : 0)
        border.color: Theme.accent

        Behavior on color {
            enabled: Theme.animationEnabled
            ColorAnimation { duration: Theme.motionFast }
        }
    }

    Text {
        anchors.left: parent.left
        anchors.leftMargin: Theme.space2
        anchors.right: arrowImage.left
        anchors.rightMargin: Theme.space1
        anchors.verticalCenter: parent.verticalCenter
        text: root.currentFamily
        font.family: root.currentFamily
        font.pixelSize: Theme.fontSizeBody
        color: Theme.textPrimary
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Image {
        id: arrowImage
        anchors.right: parent.right
        anchors.rightMargin: Theme.space2
        anchors.verticalCenter: parent.verticalCenter
        width: Theme.iconSizeSm
        height: Theme.iconSizeSm
        source: "../assets/icons/chevron-down.svg"
        sourceSize.width: Theme.iconSizeSm
        sourceSize.height: Theme.iconSizeSm
        visible: false
    }

    MultiEffect {
        anchors.fill: arrowImage
        source: arrowImage
        colorization: 1.0
        colorizationColor: Theme.iconNormal
    }

    MouseArea {
        id: pickerMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.click()
    }

    Popup {
        id: popup
        objectName: "fontFamilyPopup"
        parent: root
        width: Math.min(Math.max(root.width, 340), root.winWidth - Theme.space4)
        implicitHeight: Math.min(
            360,
            Math.max(1, list.count) * 36
                + searchField.implicitHeight + Theme.space2 + Theme.space2
        )
        padding: Theme.space1
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent

        onOpened: {
            searchField.text = ""
            root.applyFilter("")
            var row = root.filteredFamilies.indexOf(root.currentFamily)
            if (row >= 0)
                list.positionViewAtIndex(row, ListView.Contain)
            searchField.forceActiveFocus()
            x = root.popupX()
            y = root.popupY()
        }

        background: Rectangle {
            radius: Theme.radiusMd
            color: Theme.bgCard
            border.width: 1
            border.color: Theme.withAlpha(Theme.border, 0.75)
        }

        contentItem: ColumnLayout {
            spacing: Theme.space1

            TextField {
                id: searchField
                objectName: "fontFamilySearch"
                Layout.fillWidth: true
                implicitHeight: Theme.controlHeightSm
                leftPadding: Theme.space2
                rightPadding: Theme.space2
                topPadding: 0
                bottomPadding: 0
                verticalAlignment: TextInput.AlignVCenter
                placeholderText: qsTranslate("TitleBar", "Search")
                placeholderTextColor: Theme.textMuted
                color: Theme.textPrimary
                selectionColor: Theme.accent
                selectedTextColor: Theme.inverseText
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                background: Rectangle {
                    radius: Theme.radiusSm
                    color: Theme.bgInput
                }
                onTextChanged: root.applyFilter(text)
                Keys.onEscapePressed: function(event) {
                    popup.close()
                    event.accepted = true
                }
                Keys.onDownPressed: function(event) {
                    list.forceActiveFocus()
                    if (list.currentIndex < 0 && list.count > 0)
                        list.currentIndex = 0
                    event.accepted = true
                }
            }

            ListView {
                id: list
                objectName: "fontFamilyList"
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(
                    316,
                    Math.max(1, list.count) * 36
                )
                clip: true
                spacing: 0
                model: root.filteredFamilies
                boundsBehavior: Flickable.StopAtBounds

                delegate: Rectangle {
                    id: optionRow
                    required property int index
                    required property string modelData

                    readonly property bool current: modelData === root.currentFamily
                    objectName: "fontOption_" + optionRow.index
                    width: ListView.view ? ListView.view.width : 0
                    height: 36
                    radius: Theme.radiusSm
                    color: optionMouse.containsMouse
                           ? Theme.bgHover
                           : optionRow.current ? Theme.accentSelected : "transparent"

                    Text {
                        id: nameText
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space2
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(132, optionRow.width * 0.44)
                        text: optionRow.modelData
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textPrimary
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }

                    Text {
                        id: sampleText
                        objectName: "fontOptionSample_" + optionRow.index
                        anchors.left: nameText.right
                        anchors.leftMargin: Theme.space3
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.space2
                        anchors.verticalCenter: parent.verticalCenter
                        text: "Aa 永 あ 아"
                        font.family: optionRow.modelData
                        font.pixelSize: Theme.fontSizeLeading
                        color: optionRow.current ? Theme.accent : Theme.textPrimary
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }

                    MouseArea {
                        id: optionMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            root.picked(optionRow.modelData)
                            popup.close()
                        }
                    }
                }
            }
        }
    }
}
