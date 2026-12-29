pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Effects
import QtQuick.Window
import Ballons.Theme 1.0
import Ballons.Shell 1.0
import "../typing_prototype"

// Floating section cards for the formal typing panel. Each card opens from
// its trigger icon and retracts back to the same icon on close; stacked cards
// reflow with Behaviors and metric updates arrive via Qt.callLater.
Item {
    id: root

    objectName: "typingSectionOverlay"

    property var panel: null
    property var canvasItem: null
    property var openSections: []
    property var popupKeys: []
    property var sectionMetrics: ({})
    property var sectionCards: ({})

    readonly property var sectionLayout: root.computeSectionLayout(
        root.openSections, root.sectionMetrics, root.hostMetrics
    )
    readonly property string geometryStamp: {
        var parts = [root.width, root.height]
        if (root.panel) {
            parts.push(root.panel.x, root.panel.y, root.panel.width, root.panel.height)
            if (root.panel.formatCard)
                parts.push(root.panel.formatCard.y, root.panel.formatCard.height)
        }
        if (root.canvasItem)
            parts.push(root.canvasItem.x, root.canvasItem.y,
                       root.canvasItem.width, root.canvasItem.height)
        return parts.join("|")
    }
    readonly property var hostMetrics: {
        var stamp = root.geometryStamp
        var sidebarLeft = root.panel ? root.panel.mapToItem(root, 0, 0).x : root.width
        var canvasPos = root.canvasItem
                ? root.canvasItem.mapToItem(root, 0, 0)
                : Qt.point(0, 0)
        var columnTop = root.panel && root.panel.formatCard
                ? root.panel.formatCard.mapToItem(root, 0, 0).y
                : canvasPos.y
        var bottom = root.canvasItem
                ? root.canvasItem.mapToItem(root, 0, root.canvasItem.height).y
                : root.height
        return {
            "sidebarLeft": sidebarLeft,
            "canvasLeft": canvasPos.x,
            "canvasTop": canvasPos.y,
            "columnTop": columnTop,
            "viewportHeight": bottom,
            "margin": Theme.space2,
            "rightGap": Theme.space2,
            "gap": Theme.space2,
            "shadowPad": Theme.space1,
            "minWidth": 348,
            "maxWidth": 480,
            "minHeight": 160,
            "chromeHeight": Theme.space1 + Theme.space6 + Theme.space1 + Theme.space3,
            "stamp": stamp
        }
    }

    readonly property bool anyPopupOpen: root.openSections.length > 0
                                           || root.popupKeys.length > 0
                                           || exitModel.count > 0
    readonly property real reservedWidth: {
        var width = root.sectionLayout.preferredWidth || 0
        for (var i = 0; i < exitModel.count; ++i) {
            var exitWidth = exitModel.get(i).startWidth
            if (exitWidth > width)
                width = exitWidth
        }
        return width
    }
    readonly property bool inlineSectionEditing: {
        var win = Window.window
        var item = win ? win.activeFocusItem : null
        if (!item)
            return false
        var node = item
        while (node) {
            if (String(node.objectName || "").indexOf("sectionPopupContent_") === 0)
                return true
            node = node.parent ? node.parent : null
        }
        return false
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
        return root.openSections.indexOf(key) >= 0
    }

    function rowIndex(key) {
        for (var i = 0; i < popupModel.count; ++i) {
            if (popupModel.get(i).sectionKey === key)
                return i
        }
        return -1
    }

    function anchorMetrics(key) {
        var item = root.panel && typeof root.panel.sectionAnchorItem === "function"
                ? root.panel.sectionAnchorItem(key)
                : null
        if (!item)
            return { "cx": root.width - Theme.space8, "cy": root.height * 0.4,
                     "size": Theme.space6 }
        var center = item.mapToItem(root, item.width / 2, item.height / 2)
        var size = Math.min(item.width, item.height)
        if (!(size > 0))
            size = Theme.space6
        return { "cx": center.x, "cy": center.y,
                 "size": Math.max(Theme.space6, size) }
    }

    function syncPopupKeys() {
        var keys = []
        for (var i = 0; i < popupModel.count; ++i)
            keys.push(popupModel.get(i).sectionKey)
        root.popupKeys = keys
    }

    function exitIndex(key) {
        for (var i = 0; i < exitModel.count; ++i) {
            if (exitModel.get(i).sectionKey === key)
                return i
        }
        return -1
    }

    function removeExit(key) {
        var index = root.exitIndex(key)
        if (index >= 0)
            exitModel.remove(index)
    }

    function openSection(key) {
        if (!key || key === "style" || root.isSectionOpen(key))
            return
        root.removeExit(key)
        var anchor = root.anchorMetrics(key)
        popupModel.append({
            "sectionKey": key,
            "originCX": anchor.cx,
            "originCY": anchor.cy,
            "originSize": anchor.size
        })
        root.syncPopupKeys()
        root.openSections = root.openSections.concat([key])
    }

    function closeSection(key) {
        var index = root.openSections.indexOf(key)
        if (index < 0)
            return
        var row = root.rowIndex(key)
        var card = root.sectionCards[key] || null
        var anchor = root.anchorMetrics(key)
        var exit = null
        if (Theme.animationEnabled) {
            var startX = 0
            var startY = 0
            var startWidth = 0
            var startHeight = 0
            var startAppear = 1
            if (card) {
                var rect = card.captureExitRect()
                startX = rect.x
                startY = rect.y
                startWidth = rect.width
                startHeight = rect.height
                startAppear = rect.appear
            } else if (root.sectionLayout.items[key]) {
                var layoutItem = root.sectionLayout.items[key]
                startX = layoutItem.x
                startY = layoutItem.y
                startWidth = layoutItem.width
                startHeight = layoutItem.height
            }
            if (startWidth > 0 && startHeight > 0) {
                exit = {
                    "sectionKey": key,
                    "originCX": anchor.cx,
                    "originCY": anchor.cy,
                    "originSize": anchor.size,
                    "startX": startX,
                    "startY": startY,
                    "startWidth": startWidth,
                    "startHeight": startHeight,
                    "startAppear": startAppear
                }
            }
        }
        if (exit)
            exitModel.append(exit)
        var next = root.openSections.slice()
        next.splice(index, 1)
        root.openSections = next
        if (row >= 0) {
            popupModel.remove(row)
            root.syncPopupKeys()
        }
    }

    function closeAllSections() {
        var keys = root.openSections.slice()
        for (var i = 0; i < keys.length; ++i)
            root.closeSection(keys[i])
    }

    function closeLastSection() {
        if (root.openSections.length === 0)
            return
        root.closeSection(root.openSections[root.openSections.length - 1])
    }

    function toggleSection(key) {
        if (root.isSectionOpen(key))
            root.closeSection(key)
        else
            root.openSection(key)
    }

    function clearOverlayImmediately() {
        root.openSections = []
        popupModel.clear()
        exitModel.clear()
        root.popupKeys = []
    }

    function settleAnimations() {
        exitModel.clear()
    }

    function reportSectionMetrics(key, naturalWidth, naturalHeight) {
        var width = Math.max(0, Math.round(naturalWidth))
        var height = Math.max(0, Math.round(naturalHeight))
        var current = root.sectionMetrics[key]
        if (current && current.width === width && current.height === height)
            return
        var next = {}
        for (var existing in root.sectionMetrics) {
            if (existing !== key)
                next[existing] = root.sectionMetrics[existing]
        }
        next[key] = { "width": width, "height": height }
        root.sectionMetrics = next
    }

    function computeSectionLayout(keys, metrics, host) {
        var count = keys ? keys.length : 0
        var result = {
            "width": 0,
            "preferredWidth": 0,
            "columnX": host.sidebarLeft - host.rightGap,
            "columnTop": host.columnTop,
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
        var preferredWidth = Math.max(host.minWidth, Math.min(host.maxWidth, maxNaturalWidth))
        var availableWidth = Math.max(
            host.minWidth, host.sidebarLeft - host.rightGap - host.canvasLeft
        )
        var width = Math.min(preferredWidth, availableWidth)
        result.preferredWidth = preferredWidth
        result.width = width
        result.columnX = host.sidebarLeft - host.rightGap - width
        for (i = 0; i < count; ++i)
            widths[i] = Math.min(widths[i], width)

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
                "x": result.columnX + width - widths[i],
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

    component SectionCard: ProtoCard {
        id: popupCard
        required property string sectionKey
        property string titleText: ""
        property string iconSource: ""
        property var listPanel: null
        property int selectionStart: 0
        property int selectionEnd: 0
        property string selectedText: ""
        readonly property real contentImplicitWidth: popupContent.implicitWidth
        readonly property real contentImplicitHeight: popupContent.implicitHeight

        signal closeRequested()
        signal contentMetricsChanged()

        objectName: "sectionPopupCard_" + popupCard.sectionKey

        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onPressed: function(event) {
                event.accepted = true
            }
        }

        Item {
            id: popupHeader
            objectName: "sectionPopupHeader_" + popupCard.sectionKey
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
                source: popupCard.iconSource
                sourceSize.width: Theme.iconSize
                sourceSize.height: Theme.iconSize
                visible: false
            }
            MultiEffect {
                anchors.fill: headerIcon
                visible: popupCard.iconSource.length > 0
                source: headerIcon
                colorization: 1.0
                colorizationColor: Theme.iconActive
            }
            Text {
                objectName: "sectionPopupTitle_" + popupCard.sectionKey
                anchors.left: headerIcon.right
                anchors.leftMargin: Theme.space1
                anchors.right: closeButton.left
                anchors.rightMargin: Theme.space1
                anchors.verticalCenter: parent.verticalCenter
                text: popupCard.titleText
                elide: Text.ElideRight
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                font.weight: Font.DemiBold
            }
            IconCell {
                id: closeButton
                objectName: "sectionPopupClose_" + popupCard.sectionKey
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                iconSource: "../shell/assets/titlebar_close.svg"
                onClicked: popupCard.closeRequested()
            }
        }

        Flickable {
            id: sectionPopupScroll
            objectName: "sectionPopupScroll_" + popupCard.sectionKey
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
                objectName: "sectionPopupContent_" + popupCard.sectionKey
                x: 0
                y: 0
                width: sectionPopupScroll.width
                section: popupCard.sectionKey
                selectionStart: popupCard.selectionStart
                selectionEnd: popupCard.selectionEnd
                selectedText: popupCard.selectedText
                listOps: popupCard.listPanel
                onImplicitWidthChanged: popupCard.contentMetricsChanged()
                onImplicitHeightChanged: popupCard.contentMetricsChanged()
            }
        }
    }

    Shortcut {
        sequence: "Esc"
        enabled: root.openSections.length > 0
                 && root.visible
                 && !(root.panel && root.panel.controlsPopupOpen)
                 && !root.inlineSectionEditing
                 && !MainWindow.inlineEditing
                 && MainWindow.pieMenuState === "hidden"
        onActivated: root.closeLastSection()
    }

    Connections {
        target: MainWindow
        function onModeChanged() {
            if (!MainWindow.textEditMode)
                root.clearOverlayImmediately()
        }
        function onSoftKeyboardChanged() {
            if (!MainWindow.softKeyboardEnabled && root.isSectionOpen("symbol"))
                root.closeSection("symbol")
        }
    }

    Connections {
        target: Theme
        function onAnimationEnabledChanged() {
            if (!Theme.animationEnabled)
                root.settleAnimations()
        }
    }

    // Preserve the legacy soft-keyboard popup semantics: a click outside the
    // symbol card dismisses it and consumes that press.
    MouseArea {
        id: symbolBackdrop
        anchors.fill: parent
        z: 0
        visible: root.isSectionOpen("symbol")
        acceptedButtons: Qt.AllButtons
        onPressed: function(mouse) {
            root.closeSection("symbol")
            mouse.accepted = true
        }
    }

    Flickable {
        id: sectionColumn
        objectName: "sectionPopupColumn"
        x: root.sectionLayout.columnX
        y: root.sectionLayout.columnTop
        z: 1
        width: root.sectionLayout.width + Theme.space2
        height: root.sectionLayout.columnHeight
        visible: root.popupKeys.length > 0
        contentWidth: root.sectionLayout.width
        contentHeight: root.sectionLayout.totalHeight
        clip: root.sectionLayout.scrollable
        interactive: root.sectionLayout.scrollable
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick

        Behavior on x {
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
                required property int index
                required property string sectionKey
                required property real originCX
                required property real originCY
                required property real originSize

                objectName: "sectionPopup_" + popupRoot.sectionKey
                readonly property var layoutItem: root.sectionLayout.items[popupRoot.sectionKey] || null
                property bool animated: false
                property bool reportPending: false
                property real appear: 0
                property real layoutX: layoutItem ? layoutItem.x - root.sectionLayout.columnX : 0
                property real layoutY: layoutItem ? layoutItem.y - root.sectionLayout.columnTop : 0
                property real layoutWidth: layoutItem ? layoutItem.width : 348
                property real layoutHeight: layoutItem ? layoutItem.height : 160
                readonly property real originLocalX: popupRoot.originCX - root.sectionLayout.columnX
                readonly property real originLocalY: popupRoot.originCY - root.sectionLayout.columnTop
                readonly property real originScale: {
                    var base = popupRoot.originSize / Math.max(1.0, popupRoot.layoutWidth)
                    return Math.max(0.18, Math.min(0.45, base))
                }

                visible: popupRoot.layoutItem !== null
                x: popupRoot.layoutX
                   + (popupRoot.originLocalX - popupRoot.width / 2 - popupRoot.layoutX)
                     * (1 - popupRoot.appear)
                y: popupRoot.layoutY
                   + (popupRoot.originLocalY - popupRoot.height / 2 - popupRoot.layoutY)
                     * (1 - popupRoot.appear)
                width: popupRoot.layoutWidth
                height: popupRoot.layoutHeight
                scale: popupRoot.originScale + (1 - popupRoot.originScale) * popupRoot.appear
                opacity: popupRoot.appear

                Behavior on layoutX {
                    enabled: Theme.animationEnabled && popupRoot.animated
                    NumberAnimation {
                        duration: Theme.motionNormal
                        easing.type: Easing.OutCubic
                    }
                }
                Behavior on layoutY {
                    enabled: Theme.animationEnabled && popupRoot.animated
                    NumberAnimation {
                        duration: Theme.motionNormal
                        easing.type: Easing.OutCubic
                    }
                }
                Behavior on layoutWidth {
                    enabled: Theme.animationEnabled && popupRoot.animated
                    NumberAnimation {
                        duration: Theme.motionNormal
                        easing.type: Easing.OutCubic
                    }
                }
                Behavior on layoutHeight {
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
                    root.reportSectionMetrics(
                        popupRoot.sectionKey,
                        popupCard.contentImplicitWidth,
                        popupCard.contentImplicitHeight
                    )
                }

                function captureExitRect() {
                    var columnOrigin = sectionColumn.mapToItem(root, 0, 0)
                    return {
                        "x": columnOrigin.x + popupRoot.layoutX - sectionColumn.contentX,
                        "y": columnOrigin.y + popupRoot.layoutY - sectionColumn.contentY,
                        "width": popupRoot.width,
                        "height": popupRoot.height,
                        "appear": popupRoot.appear
                    }
                }

                Connections {
                    target: Theme
                    function onAnimationEnabledChanged() {
                        if (!Theme.animationEnabled) {
                            openAnim.stop()
                            popupRoot.appear = 1
                        }
                    }
                }

                NumberAnimation {
                    id: openAnim
                    target: popupRoot
                    property: "appear"
                    from: 0
                    to: 1
                    duration: Theme.animationEnabled ? Theme.motionNormal : 0
                    easing.type: Easing.OutCubic
                }

                Component.onCompleted: {
                    root.sectionCards[popupRoot.sectionKey] = popupRoot
                    popupRoot.reportMetrics()
                    if (!Theme.animationEnabled) {
                        popupRoot.appear = 1
                    } else {
                        popupRoot.appear = 0
                        openAnim.restart()
                    }
                    Qt.callLater(function() {
                        popupRoot.animated = true
                    })
                }

                Component.onDestruction: {
                    if (root.sectionCards[popupRoot.sectionKey] === popupRoot)
                        delete root.sectionCards[popupRoot.sectionKey]
                }

                SectionCard {
                    id: popupCard
                    anchors.fill: parent
                    sectionKey: popupRoot.sectionKey
                    titleText: root.sectionTitle(popupRoot.sectionKey)
                    iconSource: root.sectionIconSource(popupRoot.sectionKey)
                    listPanel: root.textListPanelRef
                    selectionStart: root.textListPanelRef
                                    ? root.textListPanelRef.selectionStart : 0
                    selectionEnd: root.textListPanelRef
                                  ? root.textListPanelRef.selectionEnd : 0
                    selectedText: root.textListPanelRef
                                  ? root.textListPanelRef.selectedText : ""
                    onCloseRequested: root.closeSection(popupRoot.sectionKey)
                    onContentMetricsChanged: popupRoot.reportMetrics()
                }
            }
        }
    }

    Item {
        id: exitLayer
        objectName: "sectionPopupExitLayer"
        anchors.fill: parent
        z: 2

        Repeater {
            id: exitRepeater
            model: exitModel

            delegate: Item {
                id: exitRoot
                required property int index
                required property string sectionKey
                required property real originCX
                required property real originCY
                required property real originSize
                required property real startX
                required property real startY
                required property real startWidth
                required property real startHeight
                required property real startAppear

                objectName: "sectionPopup_" + exitRoot.sectionKey
                enabled: false
                visible: true
                property real appear: exitRoot.startAppear
                readonly property real originScale: {
                    var base = exitRoot.originSize / Math.max(1.0, exitRoot.startWidth)
                    return Math.max(0.18, Math.min(0.45, base))
                }
                x: exitRoot.startX
                   + (exitRoot.originCX - exitRoot.width / 2 - exitRoot.startX)
                     * (1 - exitRoot.appear)
                y: exitRoot.startY
                   + (exitRoot.originCY - exitRoot.height / 2 - exitRoot.startY)
                     * (1 - exitRoot.appear)
                width: exitRoot.startWidth
                height: exitRoot.startHeight
                scale: exitRoot.originScale + (1 - exitRoot.originScale) * exitRoot.appear
                opacity: exitRoot.appear

                NumberAnimation {
                    id: exitCloseAnim
                    target: exitRoot
                    property: "appear"
                    from: exitRoot.startAppear
                    to: 0
                    duration: Theme.animationEnabled ? Theme.motionFast : 0
                    easing.type: Easing.InCubic
                    onFinished: root.removeExit(exitRoot.sectionKey)
                }

                Component.onCompleted: {
                    if (!Theme.animationEnabled) {
                        Qt.callLater(function() {
                            root.removeExit(exitRoot.sectionKey)
                        })
                    } else {
                        exitCloseAnim.restart()
                    }
                }

                SectionCard {
                    anchors.fill: parent
                    sectionKey: exitRoot.sectionKey
                    titleText: root.sectionTitle(exitRoot.sectionKey)
                    iconSource: root.sectionIconSource(exitRoot.sectionKey)
                    listPanel: root.textListPanelRef
                    selectionStart: root.textListPanelRef
                                    ? root.textListPanelRef.selectionStart : 0
                    selectionEnd: root.textListPanelRef
                                  ? root.textListPanelRef.selectionEnd : 0
                    selectedText: root.textListPanelRef
                                  ? root.textListPanelRef.selectedText : ""
                }
            }
        }
    }

    // Expose the active text list panel for SectionContent bindings.
    property var textListPanelRef: root.panel ? root.panel.textListPanel : null

    ListModel {
        id: popupModel
    }

    ListModel {
        id: exitModel
    }
}
