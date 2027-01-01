pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ballons.Theme 1.0
import Ballons.Shell 1.0

// Photoshop-style color picker, ported from legacy
// ui/custom_widget/color_picker.py: SV square + hue/alpha bars + HSV/RGB/hex
// fields + screen eyedropper + copy buttons + editable palette.
// Popup modal dialog matching the shell card look (radiusXl card, gray
// input fields, soft accents); replaces the native QtQuick.Dialogs ColorDialog.
Popup {
    id: root

    property color currentColor: "#000000"
    property bool alphaEnabled: false
    property string title: ""
    property color oldColor: "#000000"
    property var paletteColors: []
    property string copyFeedback: ""
    property bool screenPicking: false
    property bool resolved: true

    // Canonical HSV + alpha state (all 0..1); RGB/hex read from it.
    property real hue: 0
    property real sat: 1
    property real val: 1
    property real alpha: 1

    readonly property var rgb: hsvToRgb(hue, sat, val)
    readonly property color selectedColor: Qt.rgba(
        rgb.r / 255, rgb.g / 255, rgb.b / 255, alphaEnabled ? alpha : 1
    )
    readonly property color hueColor: {
        var pure = hsvToRgb(hue, 1, 1)
        return Qt.rgba(pure.r / 255, pure.g / 255, pure.b / 255, 1)
    }
    readonly property string hexText: {
        function comp(v) {
            var s = Math.max(0, Math.min(255, Math.round(Number(v)))).toString(16).toUpperCase()
            return s.length < 2 ? "0" + s : s
        }
        return comp(rgb.r) + comp(rgb.g) + comp(rgb.b)
    }

    signal accepted(color value)
    signal rejected()

    // ── lifecycle ────────────────────────────────────────────

    parent: Overlay.overlay
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    padding: Theme.space5
    topPadding: Theme.space4
    bottomPadding: Theme.space4
    width: contentLayout.implicitWidth + leftPadding + rightPadding
    height: contentLayout.implicitHeight + topPadding + bottomPadding
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.round((parent.height - height) / 2) : 0

    Overlay.modal: Rectangle {
        color: root.screenPicking ? "transparent" : Theme.overlayScrim
    }

    background: Rectangle {
        visible: !root.screenPicking
        color: Theme.bgCard
        radius: Theme.radiusXl
        border.width: 1
        border.color: Theme.cardBorder
    }

    onOpened: {
        root.resolved = false
        root.copyFeedback = ""
        var c = colorToRgb(root.currentColor)
        var hsv = rgbToHsv(c.r, c.g, c.b)
        root.hue = hsv.h
        root.sat = hsv.s
        root.val = hsv.v
        root.alpha = root.alphaEnabled ? clamp01(c.a) : 1
        root.oldColor = root.currentColor
        root.paletteColors = MainWindow.colorPalette()
        hexInput.text = root.hexText
    }

    onClosed: {
        if (!root.resolved) {
            root.resolved = true
            root.rejected()
        }
        if (root.screenPicking) {
            screenPicker.visible = false
            root.screenPicking = false
        }
    }

    function accept() {
        if (!root.opened || root.screenPicking)
            return
        var chosen = root.selectedColor
        root.resolved = true
        root.close()
        root.accepted(chosen)
    }

    function reject() {
        if (!root.opened)
            return
        root.resolved = true
        root.close()
        root.rejected()
    }

    // ── color helpers ────────────────────────────────────────

    function clamp01(v) {
        var n = Number(v)
        if (!isFinite(n))
            return 0
        return Math.max(0, Math.min(1, n))
    }

    function hsvToRgb(h, s, v) {
        var hh = ((Number(h) % 1) + 1) % 1
        var ss = clamp01(s)
        var vv = clamp01(v)
        var i = Math.floor(hh * 6)
        var f = hh * 6 - i
        var p = vv * (1 - ss)
        var q = vv * (1 - f * ss)
        var t = vv * (1 - (1 - f) * ss)
        var r = 0
        var g = 0
        var b = 0
        switch (i % 6) {
        case 0: r = vv; g = t; b = p; break
        case 1: r = q; g = vv; b = p; break
        case 2: r = p; g = vv; b = t; break
        case 3: r = p; g = q; b = vv; break
        case 4: r = t; g = p; b = vv; break
        default: r = vv; g = p; b = q; break
        }
        return { r: Math.round(r * 255), g: Math.round(g * 255), b: Math.round(b * 255) }
    }

    function rgbToHsv(r, g, b) {
        var rn = clamp01(Number(r) / 255)
        var gn = clamp01(Number(g) / 255)
        var bn = clamp01(Number(b) / 255)
        var max = Math.max(rn, gn, bn)
        var min = Math.min(rn, gn, bn)
        var d = max - min
        var h = 0
        if (d > 1e-9) {
            if (max === rn)
                h = ((gn - bn) / d) % 6
            else if (max === gn)
                h = (bn - rn) / d + 2
            else
                h = (rn - gn) / d + 4
            h = h / 6
            if (h < 0)
                h += 1
        }
        return { h: h, s: max <= 0 ? 0 : d / max, v: max }
    }

    function parseHexColor(value) {
        var text = String(value || "").trim().replace(/^#/, "")
        if (/^[0-9a-fA-F]{6}$/.test(text) || /^[0-9a-fA-F]{8}$/.test(text)) {
            var hasAlpha = text.length === 8
            return {
                r: parseInt(text.substr(0, 2), 16),
                g: parseInt(text.substr(2, 2), 16),
                b: parseInt(text.substr(4, 2), 16),
                a: hasAlpha ? parseInt(text.substr(6, 2), 16) / 255 : 1,
                hasAlpha: hasAlpha
            }
        }
        return null
    }

    function colorToRgb(value) {
        if (value === undefined || value === null || value === "")
            return { r: 0, g: 0, b: 0, a: 1 }
        if (typeof value === "object" && value.r !== undefined && value.g !== undefined
                && value.b !== undefined) {
            var scale = (value.r > 1 || value.g > 1 || value.b > 1) ? 1 : 255
            return {
                r: Math.max(0, Math.min(255, Math.round(Number(value.r) * scale))),
                g: Math.max(0, Math.min(255, Math.round(Number(value.g) * scale))),
                b: Math.max(0, Math.min(255, Math.round(Number(value.b) * scale))),
                a: value.a !== undefined ? clamp01(value.a) : 1
            }
        }
        var text = String(value).trim()
        var parsed = parseHexColor(text)
        if (parsed)
            return parsed
        // QML canonical string with alpha is #AARRGGBB.
        if (/^#[0-9a-fA-F]{8}$/.test(text)) {
            return {
                r: parseInt(text.substr(2, 2), 16),
                g: parseInt(text.substr(4, 2), 16),
                b: parseInt(text.substr(6, 2), 16),
                a: parseInt(text.substr(0, 2), 16) / 255
            }
        }
        return { r: 0, g: 0, b: 0, a: 1 }
    }

    function applyHsv(h, s, v, a) {
        root.hue = ((Number(h) % 1) + 1) % 1
        root.sat = clamp01(s)
        root.val = clamp01(v)
        root.alpha = clamp01(a)
        if (!hexInput.activeFocus)
            hexInput.text = root.hexText
    }

    function applyRgb(r, g, b, a) {
        var rr = Math.max(0, Math.min(255, Math.round(Number(r))))
        var gg = Math.max(0, Math.min(255, Math.round(Number(g))))
        var bb = Math.max(0, Math.min(255, Math.round(Number(b))))
        var hsv = rgbToHsv(rr, gg, bb)
        root.hue = hsv.h
        root.sat = hsv.s
        root.val = hsv.v
        root.alpha = clamp01(a)
        if (!hexInput.activeFocus)
            hexInput.text = root.hexText
    }

    function applyHex(text) {
        var c = parseHexColor(text)
        if (c)
            root.applyRgb(c.r, c.g, c.b, root.alphaEnabled && c.hasAlpha ? c.a : root.alpha)
    }

    function applyColor(value) {
        var c = colorToRgb(value)
        root.applyRgb(c.r, c.g, c.b, root.alphaEnabled ? clamp01(c.a) : 1)
    }

    function commitHex(text) {
        var clean = String(text || "").trim().replace(/^#/, "")
        if (/^[0-9a-fA-F]{6}$/.test(clean)) {
            root.applyRgb(
                parseInt(clean.substr(0, 2), 16),
                parseInt(clean.substr(2, 2), 16),
                parseInt(clean.substr(4, 2), 16),
                root.alpha
            )
        } else if (/^[0-9a-fA-F]{8}$/.test(clean)) {
            root.applyRgb(
                parseInt(clean.substr(0, 2), 16),
                parseInt(clean.substr(2, 2), 16),
                parseInt(clean.substr(4, 2), 16),
                root.alphaEnabled ? parseInt(clean.substr(6, 2), 16) / 255 : root.alpha
            )
        }
        hexInput.text = root.hexText
    }

    function copyColor(kind) {
        if (kind === "hex") {
            MainWindow.copyText("#" + root.hexText)
        } else {
            var c = root.rgb
            MainWindow.copyText("rgb(" + c.r + ", " + c.g + ", " + c.b + ")")
        }
        root.copyFeedback = kind
        copyFeedbackTimer.restart()
    }

    // ── screen eyedropper ────────────────────────────────────

    function beginScreenPick() {
        if (root.screenPicking)
            return
        root.screenPicking = true
        pickDelay.restart()
    }

    function startScreenPick() {
        var frame = MainWindow.beginScreenColorPick()
        if (!frame || !frame.ok || !frame.file) {
            root.screenPicking = false
            return
        }
        if (!screenPicker.start(frame))
            root.screenPicking = false
    }

    function finishScreenPick(color) {
        screenPicker.visible = false
        root.screenPicking = false
        if (color && typeof color === "object" && color.r !== undefined)
            root.applyColor(color)
    }

    Timer {
        id: pickDelay
        interval: 80
        repeat: false
        onTriggered: root.startScreenPick()
    }

    Timer {
        id: copyFeedbackTimer
        interval: 900
        repeat: false
        onTriggered: root.copyFeedback = ""
    }

    ScreenPicker {
        id: screenPicker
        onPicked: function(color) { root.finishScreenPick(color) }
        onCancelled: root.finishScreenPick(null)
    }

    // ── layout ───────────────────────────────────────────────

    contentItem: ColumnLayout {
        id: contentLayout
        opacity: root.screenPicking ? 0 : 1
        spacing: Theme.space3

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            Text {
                Layout.fillWidth: true
                text: root.title.length > 0
                      ? root.title
                      : qsTranslate("ColorPickerDialog", "Color Picker")
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSubheading
                font.weight: Font.DemiBold
                color: Theme.textPrimary
                elide: Text.ElideRight
            }

            Rectangle {
                implicitWidth: Theme.space6
                implicitHeight: Theme.space6
                radius: Theme.radiusSm
                color: root.oldColor
                border.width: 1
                border.color: Theme.border
                ToolTip.visible: oldHover.containsMouse
                ToolTip.text: qsTranslate("ColorPickerDialog", "Old")
                ToolTip.delay: 400
                MouseArea {
                    id: oldHover
                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.NoButton
                }
            }

            Rectangle {
                implicitWidth: Theme.space6
                implicitHeight: Theme.space6
                radius: Theme.radiusSm
                color: root.selectedColor
                border.width: 1
                border.color: Theme.cardBorder
                ToolTip.visible: newHover.containsMouse
                ToolTip.text: qsTranslate("ColorPickerDialog", "New")
                ToolTip.delay: 400
                MouseArea {
                    id: newHover
                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.NoButton
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            // Saturation / value square
            Rectangle {
                id: svArea
                Layout.preferredWidth: 200
                Layout.preferredHeight: 200
                Layout.alignment: Qt.AlignTop
                radius: Theme.radiusMd
                color: root.hueColor

                Rectangle {
                    anchors.fill: parent
                    radius: svArea.radius
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0.0; color: "#ffffffff" }
                        GradientStop { position: 1.0; color: "#00ffffff" }
                    }
                }
                Rectangle {
                    anchors.fill: parent
                    radius: svArea.radius
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: "#00000000" }
                        GradientStop { position: 1.0; color: "#ff000000" }
                    }
                }
                MouseArea {
                    id: svMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.CrossCursor
                    function pick(mx, my) {
                        root.applyHsv(root.hue, mx / svArea.width, 1 - my / svArea.height, root.alpha)
                    }
                    onPressed: function(mouse) { pick(mouse.x, mouse.y) }
                    onPositionChanged: function(mouse) {
                        if (pressed)
                            pick(mouse.x, mouse.y)
                    }
                }
                Rectangle {
                    width: 16
                    height: 16
                    radius: 8
                    z: 2
                    color: "transparent"
                    border.width: 2
                    border.color: "#ffffff"
                    x: root.sat * svArea.width - width / 2
                    y: (1 - root.val) * svArea.height - height / 2
                    Rectangle {
                        anchors.centerIn: parent
                        width: 10
                        height: 10
                        radius: 5
                        color: "transparent"
                        border.width: 1
                        border.color: "#000000"
                    }
                }
            }

            // Hue bar
            Rectangle {
                id: hueBar
                Layout.preferredWidth: 20
                Layout.preferredHeight: 200
                Layout.alignment: Qt.AlignTop
                radius: 10
                gradient: Gradient {
                    orientation: Gradient.Vertical
                    GradientStop { position: 0.0; color: "#ff0000" }
                    GradientStop { position: 0.16667; color: "#ffff00" }
                    GradientStop { position: 0.33333; color: "#00ff00" }
                    GradientStop { position: 0.5; color: "#00ffff" }
                    GradientStop { position: 0.66667; color: "#0000ff" }
                    GradientStop { position: 0.83333; color: "#ff00ff" }
                    GradientStop { position: 1.0; color: "#ff0000" }
                }
                MouseArea {
                    id: hueMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    function pick(my) {
                        root.applyHsv(my / hueBar.height, root.sat, root.val, root.alpha)
                    }
                    onPressed: function(mouse) { pick(mouse.y) }
                    onPositionChanged: function(mouse) {
                        if (pressed)
                            pick(mouse.y)
                    }
                    onWheel: function(wheel) {
                        var step = wheel.angleDelta.y > 0 ? 0.01 : -0.01
                        root.applyHsv(root.hue + step, root.sat, root.val, root.alpha)
                    }
                }
                Rectangle {
                    x: -3
                    width: hueBar.width + 6
                    height: 10
                    radius: 5
                    y: Math.max(-2, Math.min(hueBar.height - 8, root.hue * hueBar.height - height / 2))
                    color: "transparent"
                    border.width: 2
                    border.color: "#ffffff"
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: -1
                        radius: 6
                        color: "transparent"
                        border.width: 1
                        border.color: "#55000000"
                        z: -1
                    }
                }
            }

            // Optional alpha bar (checkerboard under opaque→transparent gradient)
            Rectangle {
                id: alphaBar
                visible: root.alphaEnabled
                Layout.preferredWidth: root.alphaEnabled ? 20 : 0
                Layout.preferredHeight: 200
                Layout.alignment: Qt.AlignTop
                radius: Theme.radiusSm
                color: "#d2d2d2"
                clip: true
                Canvas {
                    anchors.fill: parent
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.fillStyle = "#d2d2d2"
                        ctx.fillRect(0, 0, width, height)
                        ctx.fillStyle = "#a6a6a6"
                        var cell = 4
                        for (var y = 0; y < height; y += cell) {
                            for (var x = 0; x < width; x += cell) {
                                if (((x / cell) + (y / cell)) % 2 === 0)
                                    ctx.fillRect(x, y, cell, cell)
                            }
                        }
                    }
                    onWidthChanged: requestPaint()
                    onHeightChanged: requestPaint()
                }
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        GradientStop {
                            position: 0.0
                            color: Qt.rgba(root.rgb.r / 255, root.rgb.g / 255, root.rgb.b / 255, 1)
                        }
                        GradientStop {
                            position: 1.0
                            color: Qt.rgba(root.rgb.r / 255, root.rgb.g / 255, root.rgb.b / 255, 0)
                        }
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    function pick(my) {
                        root.applyHsv(root.hue, root.sat, root.val, 1 - my / alphaBar.height)
                    }
                    onPressed: function(mouse) { pick(mouse.y) }
                    onPositionChanged: function(mouse) {
                        if (pressed)
                            pick(mouse.y)
                    }
                }
                Rectangle {
                    x: -3
                    width: alphaBar.width + 6
                    height: 10
                    radius: 5
                    y: Math.max(-2, Math.min(alphaBar.height - 8, (1 - root.alpha) * alphaBar.height - height / 2))
                    color: "transparent"
                    border.width: 2
                    border.color: "#ffffff"
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: -1
                        radius: 6
                        color: "transparent"
                        border.width: 1
                        border.color: "#55000000"
                        z: -1
                    }
                }
            }

            // Numeric fields + hex
            ColumnLayout {
                Layout.preferredWidth: 204
                Layout.alignment: Qt.AlignTop
                spacing: Theme.space2

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space1
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "H"
                        maximum: 360
                        value: Math.round(root.hue * 360)
                        onEdited: function(v) { root.applyHsv(v / 360, root.sat, root.val, root.alpha) }
                    }
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "S"
                        maximum: 100
                        value: Math.round(root.sat * 100)
                        onEdited: function(v) { root.applyHsv(root.hue, v / 100, root.val, root.alpha) }
                    }
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "V"
                        maximum: 100
                        value: Math.round(root.val * 100)
                        onEdited: function(v) { root.applyHsv(root.hue, root.sat, v / 100, root.alpha) }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space1
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "R"
                        maximum: 255
                        value: root.rgb.r
                        onEdited: function(v) { root.applyRgb(v, root.rgb.g, root.rgb.b, root.alpha) }
                    }
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "G"
                        maximum: 255
                        value: root.rgb.g
                        onEdited: function(v) { root.applyRgb(root.rgb.r, v, root.rgb.b, root.alpha) }
                    }
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "B"
                        maximum: 255
                        value: root.rgb.b
                        onEdited: function(v) { root.applyRgb(root.rgb.r, root.rgb.g, v, root.alpha) }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: Theme.cardBorder
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: Theme.controlHeightSm
                    radius: Theme.radiusSm
                    color: hexInput.activeFocus ? Theme.bgCard : Theme.bgInput
                    border.width: hexInput.activeFocus ? Theme.focusRingWidth : 0
                    border.color: Theme.accent

                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space2
                        anchors.verticalCenter: parent.verticalCenter
                        text: "#"
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.textMuted
                    }

                    TextInput {
                        id: hexInput
                        objectName: "colorPickerHex"
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space5
                        anchors.rightMargin: Theme.space1
                        verticalAlignment: TextInput.AlignVCenter
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeBody
                        color: Theme.textPrimary
                        selectionColor: Theme.accent
                        selectedTextColor: Theme.inverseText
                        selectByMouse: true
                        maximumLength: root.alphaEnabled ? 8 : 6
                        onActiveFocusChanged: {
                            if (activeFocus)
                                selectAll()
                        }
                        onEditingFinished: root.commitHex(hexInput.text)
                        Keys.onEscapePressed: function(event) {
                            hexInput.text = root.hexText
                            event.accepted = true
                        }
                    }
                }

                RowLayout {
                    visible: root.alphaEnabled
                    Layout.fillWidth: true
                    spacing: Theme.space1
                    ChannelField {
                        Layout.fillWidth: true
                        letter: "A"
                        maximum: 100
                        value: Math.round(root.alpha * 100)
                        onEdited: function(v) { root.applyHsv(root.hue, root.sat, root.val, v / 100) }
                    }
                    Item { Layout.fillWidth: true }
                    Item { Layout.fillWidth: true }
                }

                Item { Layout.fillHeight: true }
            }
        }

        // Utility strip: screen eyedropper + copyable HEX / RGB readouts
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space2

            IconButton {
                objectName: "colorPickerEyedropper"
                iconSource: "assets/eyedropper.svg"
                iconTint: Theme.textPrimary
                tip: qsTranslate("ColorPickerDialog", "Pick color from screen")
                enabled: !root.screenPicking
                onClicked: root.beginScreenPick()
            }

            AppButton {
                objectName: "colorPickerCopyHex"
                implicitHeight: Theme.controlHeightSm
                leftPadding: Theme.space3
                rightPadding: Theme.space3
                font.pixelSize: Theme.fontSizeSmall
                text: root.copyFeedback === "hex"
                      ? qsTranslate("ColorPickerDialog", "Copied")
                      : qsTranslate("ColorPickerDialog", "HEX") + " #" + root.hexText
                onClicked: root.copyColor("hex")
            }

            AppButton {
                objectName: "colorPickerCopyRgb"
                implicitHeight: Theme.controlHeightSm
                leftPadding: Theme.space3
                rightPadding: Theme.space3
                font.pixelSize: Theme.fontSizeSmall
                text: root.copyFeedback === "rgb"
                      ? qsTranslate("ColorPickerDialog", "Copied")
                      : qsTranslate("ColorPickerDialog", "RGB") + "("
                        + root.rgb.r + ", " + root.rgb.g + ", " + root.rgb.b + ")"
                onClicked: root.copyColor("rgb")
            }

            Item { Layout.fillWidth: true }
        }

        // Palette + dialog actions
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space3

            ColumnLayout {
                spacing: Theme.space1

                Text {
                    text: qsTranslate("ColorPickerDialog", "Right-click a swatch to store the current color")
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeMicro
                    color: Theme.textMuted
                }

                Flow {
                    id: paletteFlow
                    Layout.preferredWidth: 10 * 20 + 9 * Theme.space1
                    Layout.preferredHeight: {
                        var rows = Math.max(1, Math.ceil(root.paletteColors.length / 10))
                        return rows * 20 + (rows - 1) * Theme.space1
                    }
                    spacing: Theme.space1

                    Repeater {
                        model: root.paletteColors
                        delegate: Rectangle {
                            id: paletteSwatch
                            required property string modelData
                            required property int index
                            objectName: "colorPickerSwatch_" + paletteSwatch.index
                            width: 20
                            height: 20
                            radius: Theme.radiusSm
                            color: modelData
                            border.width: paletteMouse.containsMouse ? 2 : 1
                            border.color: paletteMouse.containsMouse
                                          ? Theme.accent
                                          : Theme.withAlpha(Theme.textPrimary, 0.25)

                            MouseArea {
                                id: paletteMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: function(mouse) {
                                    if (mouse.button === Qt.RightButton)
                                        MainWindow.storeColorPaletteEntry(paletteSwatch.index, root.hexText)
                                    else
                                        root.applyHex(paletteSwatch.modelData)
                                }
                            }
                        }
                    }
                }
            }

            Item { Layout.fillWidth: true }

            RowLayout {
                Layout.alignment: Qt.AlignBottom
                spacing: Theme.space2
                AppButton {
                    objectName: "colorPickerCancel"
                    text: qsTranslate("ColorPickerDialog", "Cancel")
                    variant: "secondary"
                    onClicked: root.reject()
                }
                AppButton {
                    objectName: "colorPickerOk"
                    text: qsTranslate("ColorPickerDialog", "OK")
                    variant: "primary"
                    onClicked: root.accept()
                }
            }
        }
    }

    // Compact gray label + number field (matches reference inspector fields).
    component ChannelField: Rectangle {
        id: field
        property string letter: ""
        property int value: 0
        property int maximum: 255
        signal edited(int value)

        implicitWidth: 64
        implicitHeight: Theme.controlHeightSm
        radius: Theme.radiusSm
        color: input.activeFocus ? Theme.bgCard : Theme.bgInput
        border.width: input.activeFocus ? Theme.focusRingWidth : 0
        border.color: Theme.accent

        onValueChanged: {
            if (!input.activeFocus)
                input.text = String(field.value)
        }
        Component.onCompleted: input.text = String(field.value)

        Text {
            anchors.left: parent.left
            anchors.leftMargin: Theme.space2
            anchors.verticalCenter: parent.verticalCenter
            text: field.letter
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeMicro
            color: Theme.textMuted
        }

        TextInput {
            id: input
            objectName: "colorPickerField" + field.letter
            anchors.fill: parent
            anchors.leftMargin: Theme.space5
            anchors.rightMargin: Theme.space1
            verticalAlignment: TextInput.AlignVCenter
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeBody
            color: Theme.textPrimary
            selectionColor: Theme.accent
            selectedTextColor: Theme.inverseText
            selectByMouse: true
            inputMethodHints: Qt.ImhDigitsOnly
            validator: IntValidator { bottom: 0; top: field.maximum }
            onActiveFocusChanged: {
                if (activeFocus)
                    selectAll()
            }
            function commit() {
                var parsed = parseInt(String(input.text), 10)
                if (isFinite(parsed))
                    field.edited(Math.max(0, Math.min(field.maximum, parsed)))
                input.text = String(field.value)
            }
            onEditingFinished: commit()
        }
    }
}
