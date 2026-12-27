import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Backend 1.0
import Ballons.Shell 1.0
import Ballons.Prototype 1.0
import "../shell"
import "."

ApplicationWindow {
    id: window

    objectName: "typingPrototypeWindow"
    width: 1280
    height: 768
    minimumWidth: 900
    minimumHeight: 600
    visible: true
    title: "BallonsTranslator"
    header: Item {
        implicitHeight: Theme.space8
        Text {
            objectName: "pagePosition"
            anchors.centerIn: parent
            text: (MainWindow.currentPageIndex + 1) + " / " + MainWindow.pageCount
            visible: MainWindow.pageCount > 0
            color: Theme.textPrimary
            font: window.font
        }
        ProtoChip {
            objectName: "themeToggleButton"
            anchors.left: parent.left
            anchors.leftMargin: Theme.space2
            icon.source: "theme.svg"
            tip: qsTranslate("TitleBar", "Dark Mode")
            selected: Theme.isDark
            onClicked: ThemeBridge.apply_theme(!Theme.isDark)
        }
        RowLayout {
            anchors.right: parent.right
            anchors.rightMargin: Theme.space5
            spacing: Theme.space2

            ProtoChip {
                objectName: "textModeButton"
                icon.source: "../shell/assets/bottombar_textedit.svg"
                tip: qsTranslate("_ShortcutRow", "Text Editor")
                selected: window.mode === "text"
                onClicked: window.mode = "text"
            }
            ProtoChip {
                objectName: "inpaintModeButton"
                icon.source: "../shell/assets/bottombar_paintmode.svg"
                tip: qsTranslate("TypingWorkspace", "Paint a temporary mask (preview only)")
                selected: window.mode === "inpaint"
                onClicked: window.mode = "inpaint"
            }
        }
    }
    color: Theme.bgWindow
    font.family: Theme.fontFamily
    font.pixelSize: Theme.fontSizeBody

    readonly property bool narrowLayout: width < 1080
    readonly property int sidebarWidth: 360
    readonly property int sidebarInset: Theme.space1 + Theme.spaceHalf
    readonly property int sidebarContentWidth: sidebarWidth - sidebarInset * 2
    readonly property int pageBarWidth: narrowLayout
                                          ? Theme.space10 * 4 + Theme.space3
                                          : Theme.space10 * 4 + Theme.space5
    readonly property int rightSidebarWidth: sidebarWidth
    readonly property bool anyPopupOpen: fixedControls.popupOpen
                                         || window.popupKeys.length > 0
                                         || contextMenu.opened
    readonly property bool editingText: {
        var item = window.activeFocusItem
        if (!item)
            return false
        var name = String(item.objectName || "")
        if (name.indexOf("translationEditor_") === 0)
            return true
        if (item.cursorPosition !== undefined)
            return true
        if (item.editable === true)
            return true
        return false
    }
    readonly property bool inlineSectionEditing: {
        var item = window.activeFocusItem
        if (!item)
            return false
        if (item.cursorPosition === undefined && item.editable !== true)
            return false
        while (item) {
            if (String(item.objectName || "").indexOf("sectionPopupContent_") === 0)
                return true
            item = item.parent ? item.parent : null
        }
        return false
    }

    property string mode: "text"
    property var openSections: []
    property var popupKeys: []
    property var sectionMetrics: ({})
    readonly property int headerHeight: window.header ? window.header.height : Theme.space8
    readonly property var sectionLayout: {
        var winWidth = window.width
        var winHeight = window.height
        var header = window.headerHeight
        var sidebarLeft = rightSidebar.mapToItem(window.contentItem, 0, 0).x
        var canvasLeft = canvasStage.mapToItem(window.contentItem, 0, 0).x
        var canvasTop = canvasStage.mapToItem(window.contentItem, 0, 0).y
        var columnTop = formatGroup.mapToItem(window.contentItem, 0, 0).y
        var geometryStamp = winWidth + winHeight + header
            + rightSidebar.x + rightSidebar.width + rightSidebar.height
            + formatGroup.height + formatGroup.y + sectionStrip.width
        var host = {
            "sidebarLeft": sidebarLeft,
            "canvasLeft": canvasLeft,
            "canvasTop": canvasTop,
            "columnSide": canvasStage.columnSide,
            "columnTop": columnTop,
            "viewportHeight": winHeight - header,
            "margin": Theme.space2,
            "rightGap": Theme.space2,
            "gap": Theme.space2,
            "shadowPad": Theme.space1,
            "slideDistance": Theme.space4,
            "chromeHeight": Theme.space1 + Theme.space6 + Theme.space1 + Theme.space3,
            "minWidth": 348,
            "maxWidth": 480,
            "minHeight": 160
        }
        return window.computeSectionLayout(window.popupKeys, window.sectionMetrics, host)
    }

    function sectionTitle(key) {
        if (key === "style")
            return qsTranslate("FontFormatPanel", "Global Font Format")
        if (key === "advanced")
            return qsTranslate("FontFormatPanel", "Advanced Text Format")
        if (key === "effects")
            return qsTranslate("FontFormatPanel", "Text Effect")
        if (key === "transform")
            return qsTranslate("FontFormatPanel", "Text Transform")
        if (key === "bubble")
            return qsTranslate("FontFormatPanel", "Bubble")
        if (key === "emphasis")
            return qsTranslate("FontFormatPanel", "Emphasis Marks")
        if (key === "history")
            return qsTranslate("FontFormatPanel", "History")
        if (key === "symbol")
            return qsTranslate("FontFormatPanel", "Soft Keyboard")
        if (key === "convert")
            return qsTranslate("FontFormatPanel", "Auto Symbol Conversion")
        return ""
    }

    function sectionIconSource(key) {
        if (key === "advanced")
            return "../shell/assets/rail_annotation.svg"
        if (key === "emphasis")
            return "../shell/assets/rail_emphasis.svg"
        if (key === "effects")
            return "../shell/assets/rail_effects.svg"
        if (key === "transform")
            return "../shell/assets/rail_transform.svg"
        if (key === "bubble")
            return "../shell/assets/rail_bubble.svg"
        if (key === "history")
            return "../shell/assets/rail_history.svg"
        if (key === "symbol")
            return "../shell/assets/rail_symbol.svg"
        if (key === "convert")
            return "../shell/assets/rail_convert.svg"
        return ""
    }

    function isSectionOpen(key) {
        return window.openSections.indexOf(key) >= 0
    }

    function toggleSection(key) {
        if (window.isSectionOpen(key))
            window.closeSection(key)
        else
            window.openSection(key)
    }

    function openSection(key) {
        if (!key || key === "style" || window.isSectionOpen(key))
            return
        for (var i = 0; i < popupModel.count; ++i) {
            var row = popupModel.get(i)
            if (row.sectionKey !== key)
                continue
            if (i !== popupModel.count - 1)
                popupModel.move(i, popupModel.count - 1)
            popupModel.setProperty(popupModel.count - 1, "closing", false)
            window.syncPopupKeys()
            window.openSections = window.openSections.concat([key])
            return
        }
        popupModel.append({ "sectionKey": key, "closing": false })
        window.syncPopupKeys()
        window.openSections = window.openSections.concat([key])
    }

    function closeSection(key) {
        var index = window.openSections.indexOf(key)
        if (index < 0)
            return
        var next = window.openSections.slice()
        next.splice(index, 1)
        window.openSections = next
        for (var i = 0; i < popupModel.count; ++i) {
            var row = popupModel.get(i)
            if (row.sectionKey === key && !row.closing) {
                popupModel.setProperty(i, "closing", true)
                break
            }
        }
    }

    function closeLastSection() {
        if (window.openSections.length === 0)
            return
        window.closeSection(window.openSections[window.openSections.length - 1])
    }

    function removeClosedSection(key) {
        for (var i = 0; i < popupModel.count; ++i) {
            var row = popupModel.get(i)
            if (row.sectionKey === key && row.closing) {
                popupModel.remove(i)
                window.syncPopupKeys()
                return
            }
        }
    }

    function syncPopupKeys() {
        var keys = []
        for (var i = 0; i < popupModel.count; ++i)
            keys.push(popupModel.get(i).sectionKey)
        window.popupKeys = keys
    }

    function reportSectionMetrics(key, naturalWidth, naturalHeight) {
        var width = Math.max(0, Math.round(naturalWidth))
        var height = Math.max(0, Math.round(naturalHeight))
        var current = window.sectionMetrics[key]
        if (current && current.width === width && current.height === height)
            return
        var next = {}
        for (var existing in window.sectionMetrics) {
            if (existing !== key)
                next[existing] = window.sectionMetrics[existing]
        }
        next[key] = { "width": width, "height": height }
        window.sectionMetrics = next
    }

    function computeSectionLayout(keys, metrics, host) {
        var count = keys ? keys.length : 0
        var defaultColumnX = host.columnSide === "left"
                ? host.canvasLeft + host.margin
                : host.sidebarLeft - host.rightGap
        var result = {
            "width": 0,
            "columnX": defaultColumnX,
            "columnTop": host.columnTop,
            "canvasTop": host.canvasTop,
            "columnHeight": 0,
            "totalHeight": 0,
            "scrollable": false,
            "minHeight": host.minHeight,
            "chromeHeight": host.chromeHeight,
            "items": {}
        }
        if (count === 0)
            return result

        var maxNaturalWidth = host.minWidth
        var naturals = []
        var widths = []
        var i
        for (i = 0; i < count; ++i) {
            var entry = metrics ? metrics[keys[i]] : null
            var contentWidth = entry && entry.width > 0 ? entry.width : host.minWidth
            if (contentWidth > maxNaturalWidth)
                maxNaturalWidth = contentWidth
            widths.push(Math.max(host.minWidth, Math.min(host.maxWidth, contentWidth)))
            var contentHeight = entry && entry.height > 0 ? entry.height : 0
            var naturalHeight = contentHeight > 0
                ? host.chromeHeight + contentHeight
                : host.minHeight
            naturals.push(Math.max(1, naturalHeight))
        }
        var width = Math.max(host.minWidth, Math.min(host.maxWidth, maxNaturalWidth))
        result.width = width
        result.columnX = host.columnSide === "left"
                ? host.canvasLeft + host.margin
                : host.sidebarLeft - host.rightGap - width

        var viewportBottom = host.viewportHeight - host.margin
        var available = Math.max(0, viewportBottom - host.shadowPad - host.columnTop)
        var gapTotal = host.gap * (count - 1)
        var availableForCards = Math.max(0, available - gapTotal)
        var totalNatural = 0
        for (i = 0; i < count; ++i)
            totalNatural += naturals[i]

        var heights = []
        if (totalNatural <= availableForCards) {
            heights = naturals.slice()
        } else {
            var sumMin = 0
            var weightSum = 0
            for (i = 0; i < count; ++i) {
                sumMin += Math.min(naturals[i], host.minHeight)
                weightSum += Math.max(0, naturals[i] - host.minHeight)
            }
            if (sumMin >= availableForCards || weightSum <= 0.001) {
                for (i = 0; i < count; ++i)
                    heights.push(Math.min(naturals[i], host.minHeight))
            } else {
                var ratio = (availableForCards - sumMin) / weightSum
                for (i = 0; i < count; ++i) {
                    var floorHeight = Math.min(naturals[i], host.minHeight)
                    var extra = Math.max(0, naturals[i] - host.minHeight)
                    heights.push(floorHeight + extra * ratio)
                }
            }
        }

        var cursorY = host.columnTop
        var totalHeight = 0
        for (i = 0; i < count; ++i) {
            result.items[keys[i]] = {
                "x": host.columnSide === "left"
                     ? result.columnX
                     : result.columnX + width - widths[i],
                "y": cursorY,
                "width": widths[i],
                "height": heights[i]
            }
            cursorY += heights[i] + host.gap
            totalHeight += heights[i]
        }
        totalHeight += gapTotal
        result.totalHeight = totalHeight
        result.scrollable = totalHeight > available + 0.5
        result.columnHeight = Math.min(totalHeight, available) + host.shadowPad
        var maxColumnHeight = Math.max(0, viewportBottom - host.columnTop)
        if (result.columnHeight > maxColumnHeight)
            result.columnHeight = maxColumnHeight
        return result
    }

    function handleEscape() {
        if (MainWindow.colorSampleMode) {
            MainWindow.cancelColorSample()
            return
        }
        if (Prototype.isAdjusting) {
            Prototype.cancelAdjust()
            return
        }
        if (window.openSections.length > 0) {
            window.closeLastSection()
            return
        }
        if (window.mode === "inpaint")
            window.mode = "text"
    }

    function sequencesFor(actionId, extra) {
        var out = []
        var keys = window.shortcutMap[actionId] || []
        var i = 0
        for (i = 0; i < keys.length; ++i) {
            if (out.indexOf(keys[i]) < 0)
                out.push(keys[i])
        }
        if (extra) {
            for (i = 0; i < extra.length; ++i) {
                if (out.indexOf(extra[i]) < 0)
                    out.push(extra[i])
            }
        }
        return out
    }

    readonly property var shortcutMap: MainWindow.shortcutMap

    function previousPage() {
        if (MainWindow.pageCount <= 1)
            return
        if (MainWindow.currentPageIndex > 0)
            MainWindow.selectPage(MainWindow.currentPageIndex - 1)
        else
            MainWindow.selectPage(MainWindow.pageCount - 1)
    }

    function nextPage() {
        if (MainWindow.pageCount <= 1)
            return
        if (MainWindow.currentPageIndex + 1 < MainWindow.pageCount)
            MainWindow.selectPage(MainWindow.currentPageIndex + 1)
        else
            MainWindow.selectPage(0)
    }

    function applyPresetByKey(digit) {
        var index = digit === 0 ? 9 : digit - 1
        var presets = MainWindow.stylePresets
        if (index >= 0 && index < presets.length)
            MainWindow.activateStylePreset(presets[index].index)
    }

    Shortcut {
        sequence: "Esc"
        enabled: Prototype.isAdjusting || !window.anyPopupOpen
            || (window.openSections.length > 0 && !fixedControls.popupOpen
                && !window.inlineSectionEditing)
        onActivated: window.handleEscape()
    }

    Shortcut {
        sequences: window.sequencesFor("undo", [])
        enabled: MainWindow.canUndo && !window.editingText
        onActivated: MainWindow.undo()
    }
    Shortcut {
        sequences: window.sequencesFor("redo", ["Ctrl+Shift+Z"])
        enabled: MainWindow.canRedo && !window.editingText
        onActivated: MainWindow.redo()
    }
    Shortcut {
        sequences: window.sequencesFor("zoom_in", ["Ctrl+="])
        enabled: !window.editingText
        onActivated: MainWindow.requestZoomIn()
    }
    Shortcut {
        sequences: window.sequencesFor("zoom_out", [])
        enabled: !window.editingText
        onActivated: MainWindow.requestZoomOut()
    }
    Shortcut {
        sequence: "Ctrl+0"
        enabled: !window.editingText
        onActivated: MainWindow.requestFitToWindow()
    }
    Shortcut {
        sequences: window.sequencesFor("prev_page", [])
        enabled: MainWindow.pageCount > 1 && !window.editingText
        onActivated: window.previousPage()
    }
    Shortcut {
        sequences: window.sequencesFor("next_page", [])
        enabled: MainWindow.pageCount > 1 && !window.editingText
        onActivated: window.nextPage()
    }
    Shortcut {
        sequences: window.sequencesFor("prev_page_alt", [])
        enabled: MainWindow.pageCount > 1 && !window.editingText
        onActivated: window.previousPage()
    }
    Shortcut {
        sequences: window.sequencesFor("next_page_alt", [])
        enabled: MainWindow.pageCount > 1 && !window.editingText
        onActivated: window.nextPage()
    }
    Shortcut {
        sequences: window.sequencesFor("textedit_mode", [])
        enabled: !window.editingText
        onActivated: window.mode = "text"
    }
    Shortcut {
        sequences: window.sequencesFor("drawboard_mode", [])
        enabled: !window.editingText
        onActivated: window.mode = "inpaint"
    }
    Shortcut {
        sequence: "Ctrl+B"
        enabled: MainWindow.selectedBlockCount > 0 && !window.editingText
        onActivated: MainWindow.setSelectedBold(!MainWindow.selectedBold)
    }
    Shortcut {
        sequences: window.sequencesFor("italic", [])
        enabled: MainWindow.selectedBlockCount > 0 && !window.editingText
        onActivated: MainWindow.setSelectedItalic(!MainWindow.selectedItalic)
    }
    Shortcut {
        sequences: window.sequencesFor("underline", [])
        enabled: MainWindow.selectedBlockCount > 0 && !window.editingText
        onActivated: MainWindow.setSelectedUnderline(!MainWindow.selectedUnderline)
    }
    Shortcut {
        sequences: window.sequencesFor("strike", [])
        enabled: MainWindow.selectedBlockCount > 0 && !window.editingText
        onActivated: MainWindow.setSelectedStrikeout(!MainWindow.selectedStrikeout)
    }
    Shortcut {
        sequences: window.sequencesFor("select_all", [])
        enabled: !window.editingText
        onActivated: MainWindow.selectAllBlocks()
    }
    Shortcut {
        sequences: window.sequencesFor("delete_blks", [])
        enabled: !window.editingText
        onActivated: MainWindow.deleteSelectedBlocks(1)
    }
    Shortcut {
        sequences: window.sequencesFor("delete_blks_alt", [])
        enabled: !window.editingText
        onActivated: {
            if (window.mode === "text")
                MainWindow.deleteSelectedBlocks(0)
        }
    }
    Shortcut {
        sequence: "Ctrl+Shift+D"
        enabled: !window.editingText
        onActivated: MainWindow.deleteSelectedBlocks(1)
    }
    Shortcut {
        sequence: "1"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(1)
    }
    Shortcut {
        sequence: "2"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(2)
    }
    Shortcut {
        sequence: "3"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(3)
    }
    Shortcut {
        sequence: "4"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(4)
    }
    Shortcut {
        sequence: "5"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(5)
    }
    Shortcut {
        sequence: "6"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(6)
    }
    Shortcut {
        sequence: "7"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(7)
    }
    Shortcut {
        sequence: "8"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(8)
    }
    Shortcut {
        sequence: "9"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(9)
    }
    Shortcut {
        sequence: "0"
        enabled: !window.editingText && !window.anyPopupOpen
        onActivated: window.applyPresetByKey(0)
    }

    Item {
        id: mainRow
        anchors.fill: parent
        anchors.margins: Theme.space2

        PageListPanel {
            id: pageBar
            objectName: "prototypePageBar"
            x: 0
            y: 0
            width: window.pageBarWidth
            height: parent.height
        }

        Item {
            id: canvasCell
            objectName: "canvasCell"
            x: pageBar.width + Theme.space2
            y: 0
            width: parent.width - x - rightSidebar.width - Theme.space2
            height: parent.height

            CanvasStage {
                id: canvasStage
                objectName: "canvasStage"
                anchors.fill: parent
                mode: window.mode
                columnWidth: window.sectionLayout.width
                columnHeight: window.sectionLayout.columnHeight
                columnTop: window.sectionLayout.columnTop - window.sectionLayout.canvasTop
            }
        }

        Item {
            id: rightSidebar
            objectName: "rightSidebar"
            x: parent.width - width
            y: 0
            width: window.rightSidebarWidth
            height: parent.height

            Item {
                id: sidebarContent
                anchors.fill: parent
                anchors.margins: window.sidebarInset

                ProtoCard {
                    id: formatGroup
                    objectName: "formatGroup"
                    x: 0
                    y: 0
                    width: parent.width
                    height: formatColumn.childrenRect.height + Theme.space2

                    Column {
                        id: formatColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.leftMargin: Theme.space1
                        anchors.rightMargin: Theme.space1
                        anchors.topMargin: Theme.space1
                        spacing: Theme.space2

                        StylePresetView {
                            id: stylePresetView
                            width: parent.width
                        }

                        FixedControls {
                            id: fixedControls
                            objectName: "fixedControls"
                            hostWindow: window
                            width: parent.width
                            selectionStart: textList.selectionStart
                            selectionEnd: textList.selectionEnd
                            selectedText: textList.selectedText
                        }

                        SectionStrip {
                            id: sectionStrip
                            objectName: "sectionStrip"
                            width: parent.width
                            openSections: window.openSections
                            onSectionClicked: function(key) {
                                window.toggleSection(key)
                            }
                        }
                    }
                }

                ProtoCard {
                    id: textListGroup
                    objectName: "textListGroup"
                    x: 0
                    y: formatGroup.height + Theme.space2
                    width: parent.width
                    height: parent.height - y

                    TextListPanel {
                        id: textList
                        objectName: "textListPanel"
                        anchors.fill: parent
                        anchors.margins: Theme.space1
                        hostWindow: window
                    }
                }
            }
        }
    }

    Item {
        id: sectionPopupLayer
        objectName: "sectionPopupLayer"
        anchors.fill: parent

        Flickable {
            id: sectionColumn
            objectName: "sectionPopupColumn"
            x: window.sectionLayout.columnX
            y: window.sectionLayout.columnTop
            width: window.sectionLayout.width + Theme.space2
            height: window.sectionLayout.columnHeight
            visible: window.popupKeys.length > 0
            contentWidth: window.sectionLayout.width
            contentHeight: window.sectionLayout.totalHeight
            clip: window.sectionLayout.scrollable
            interactive: window.sectionLayout.scrollable
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick

            Behavior on x {
                enabled: Theme.animationEnabled
                NumberAnimation {
                    duration: Theme.motionNormal
                    easing.type: Easing.OutCubic
                }
            }
            Behavior on y {
                enabled: Theme.animationEnabled
                NumberAnimation {
                    duration: Theme.motionNormal
                    easing.type: Easing.OutCubic
                }
            }
            Behavior on width {
                enabled: Theme.animationEnabled
                NumberAnimation {
                    duration: Theme.motionNormal
                    easing.type: Easing.OutCubic
                }
            }
            Behavior on height {
                enabled: Theme.animationEnabled
                NumberAnimation {
                    duration: Theme.motionNormal
                    easing.type: Easing.OutCubic
                }
            }

            Repeater {
                id: popupRepeater
                model: popupModel

                delegate: Item {
                    id: popupRoot
                    required property string sectionKey
                    required property bool closing

                    objectName: "sectionPopup_" + popupRoot.sectionKey
                    readonly property var layoutItem: window.sectionLayout.items[popupRoot.sectionKey] || null
                    readonly property string iconSource: window.sectionIconSource(popupRoot.sectionKey)
                    property bool entered: false
                    property bool animated: false
                    property bool reportPending: false

                    visible: popupRoot.layoutItem !== null
                    readonly property real slideDirection:
                        canvasStage.columnSide === "left" ? -1 : 1
                    readonly property real slideOffset: popupRoot.slideDirection
                        * (popupRoot.entered
                           ? (popupRoot.closing ? Theme.space4 : 0) : Theme.space4)
                    x: (popupRoot.layoutItem
                        ? popupRoot.layoutItem.x - window.sectionLayout.columnX : 0)
                       + popupRoot.slideOffset
                    y: popupRoot.layoutItem
                       ? popupRoot.layoutItem.y - window.sectionLayout.columnTop
                       : 0
                    width: popupRoot.layoutItem ? popupRoot.layoutItem.width : 348
                    height: popupRoot.layoutItem ? popupRoot.layoutItem.height : 160
                    opacity: popupRoot.entered ? (popupRoot.closing ? 0 : 1) : 0

                    Behavior on opacity {
                        enabled: Theme.animationEnabled
                        NumberAnimation {
                            duration: popupRoot.closing
                                ? Theme.motionFast : Theme.motionNormal
                            easing.type: popupRoot.closing
                                ? Easing.InCubic : Easing.OutCubic
                        }
                    }
                    Behavior on x {
                        enabled: Theme.animationEnabled
                        NumberAnimation {
                            duration: popupRoot.closing
                                ? Theme.motionFast : Theme.motionNormal
                            easing.type: popupRoot.closing
                                ? Easing.InCubic : Easing.OutCubic
                        }
                    }
                    Behavior on y {
                        enabled: Theme.animationEnabled && popupRoot.animated
                        NumberAnimation {
                            duration: Theme.motionNormal
                            easing.type: Easing.OutCubic
                        }
                    }
                    Behavior on width {
                        enabled: Theme.animationEnabled && popupRoot.animated
                        NumberAnimation {
                            duration: Theme.motionNormal
                            easing.type: Easing.OutCubic
                        }
                    }
                    Behavior on height {
                        enabled: Theme.animationEnabled && popupRoot.animated
                        NumberAnimation {
                            duration: Theme.motionNormal
                            easing.type: Easing.OutCubic
                        }
                    }

                    function reportMetrics() {
                        if (popupRoot.reportPending)
                            return
                        popupRoot.reportPending = true
                        Qt.callLater(popupRoot.flushMetrics)
                    }

                    function flushMetrics() {
                        popupRoot.reportPending = false
                        window.reportSectionMetrics(
                            popupRoot.sectionKey,
                            popupContent.implicitWidth,
                            popupContent.implicitHeight
                        )
                    }

                    onClosingChanged: {
                        if (popupRoot.closing)
                            closeTimer.restart()
                        else
                            closeTimer.stop()
                    }

                    Component.onCompleted: {
                        popupRoot.reportMetrics()
                        popupRoot.entered = true
                        Qt.callLater(function() {
                            popupRoot.animated = true
                        })
                    }

                    Timer {
                        id: closeTimer
                        interval: Theme.animationEnabled ? Theme.motionFast + 48 : 0
                        onTriggered: window.removeClosedSection(popupRoot.sectionKey)
                    }

                    ProtoCard {
                        id: popupCard
                        objectName: "sectionPopupCard_" + popupRoot.sectionKey
                        anchors.fill: parent

                        MouseArea {
                            anchors.fill: parent
                            acceptedButtons: Qt.AllButtons
                            onPressed: function(event) {
                                event.accepted = true
                            }
                        }

                        Item {
                            id: popupHeader
                            objectName: "sectionPopupHeader_" + popupRoot.sectionKey
                            x: Theme.space3
                            y: Theme.space1
                            width: parent.width - Theme.space3 - Theme.space1
                            height: Theme.space6

                            Image {
                                id: headerIcon
                                anchors.left: parent.left
                                anchors.verticalCenter: parent.verticalCenter
                                width: Theme.iconSize
                                height: Theme.iconSize
                                source: popupRoot.iconSource
                                sourceSize.width: Theme.iconSize
                                sourceSize.height: Theme.iconSize
                                visible: false
                            }
                            MultiEffect {
                                anchors.fill: headerIcon
                                visible: popupRoot.iconSource.length > 0
                                source: headerIcon
                                colorization: 1.0
                                colorizationColor: Theme.iconActive
                            }
                            Text {
                                objectName: "sectionPopupTitle_" + popupRoot.sectionKey
                                anchors.left: headerIcon.right
                                anchors.leftMargin: Theme.space1
                                anchors.right: closeButton.left
                                anchors.rightMargin: Theme.space1
                                anchors.verticalCenter: parent.verticalCenter
                                text: window.sectionTitle(popupRoot.sectionKey)
                                elide: Text.ElideRight
                                color: Theme.textSecondary
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                font.weight: Font.DemiBold
                            }
                            IconCell {
                                id: closeButton
                                objectName: "sectionPopupClose_" + popupRoot.sectionKey
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                iconSource: "../shell/assets/titlebar_close.svg"
                                onClicked: window.closeSection(popupRoot.sectionKey)
                            }
                        }

                        Flickable {
                            id: sectionPopupScroll
                            objectName: "sectionPopupScroll_" + popupRoot.sectionKey
                            x: Theme.space3
                            y: Theme.space1 + Theme.space6 + Theme.space1
                            width: parent.width - Theme.space3 * 2
                            height: parent.height - y - Theme.space3
                            clip: true
                            boundsBehavior: Flickable.StopAtBounds
                            contentWidth: width
                            contentHeight: popupContent.height
                            interactive: contentHeight > height

                            SectionContent {
                                id: popupContent
                                objectName: "sectionPopupContent_" + popupRoot.sectionKey
                                x: 0
                                y: 0
                                width: sectionPopupScroll.width
                                section: popupRoot.sectionKey
                                selectionStart: textList.selectionStart
                                selectionEnd: textList.selectionEnd
                                selectedText: textList.selectedText
                                listOps: textList
                                onImplicitWidthChanged: popupRoot.reportMetrics()
                                onImplicitHeightChanged: popupRoot.reportMetrics()
                            }
                        }
                    }
                }
            }
        }
    }

    ListModel {
        id: popupModel
    }

    TypingContextMenu {
        id: contextMenu
        hostWindow: window
    }

    Connections {
        target: MainWindow
        function onContextMenuRequested(windowX, windowY) {
            contextMenu.openAt(windowX, windowY)
        }
    }
}
