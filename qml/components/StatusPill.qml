pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import Ballons.Theme 1.0

// Soft-tinted semantic status pill (reference-design style): tinted surface,
// matching ink text, hairline tinted border and optional dot / SVG glyph.
Rectangle {
    id: root

    property string text: ""
    property string tone: "neutral" // neutral | info | success | warning | danger
    property string iconSource: ""
    property bool compact: false
    property bool showDot: true

    readonly property color toneColor: tone === "success" ? Theme.success
        : tone === "warning" ? Theme.warning
        : tone === "danger" ? Theme.danger
        : tone === "info" ? Theme.accent : Theme.textMuted
    readonly property color inkColor: tone === "success" ? Theme.successInk
        : tone === "warning" ? Theme.warningInk
        : tone === "danger" ? Theme.dangerInk
        : tone === "info" ? Theme.infoInk : Theme.textSecondary
    readonly property color fillColor: tone === "success" ? Theme.successSoft
        : tone === "warning" ? Theme.warningSoft
        : tone === "danger" ? Theme.dangerSoft
        : tone === "info" ? Theme.infoSoft : Theme.bgInput
    readonly property bool hasDot: showDot && iconSource.length === 0 && tone !== "neutral"

    implicitWidth: pill.implicitWidth + (compact ? Theme.space2 : Theme.space3) * 2
    implicitHeight: compact ? Theme.space5 : Theme.space6
    radius: height / 2
    color: fillColor
    border.width: 1
    border.color: tone === "neutral" ? Theme.cardBorder : Theme.withAlpha(toneColor, 0.35)

    RowLayout {
        id: pill
        anchors.centerIn: parent
        spacing: Theme.spaceIconText

        Item {
            visible: root.iconSource.length > 0
            Layout.preferredWidth: Theme.iconSizeSm
            Layout.preferredHeight: Theme.iconSizeSm

            Image {
                id: iconImage
                anchors.centerIn: parent
                source: root.iconSource
                sourceSize.width: Theme.iconSizeSm
                sourceSize.height: Theme.iconSizeSm
                visible: false
            }
            MultiEffect {
                anchors.fill: iconImage
                source: iconImage
                colorization: 1.0
                colorizationColor: root.inkColor
            }
        }

        Rectangle {
            visible: root.hasDot
            Layout.preferredWidth: 6
            Layout.preferredHeight: 6
            radius: 3
            color: root.toneColor
        }

        Text {
            Layout.alignment: Qt.AlignVCenter
            text: root.text
            font.family: Theme.fontFamily
            font.pixelSize: root.compact ? Theme.fontSizeMicro : Theme.fontSizeSmall
            font.weight: Font.DemiBold
            color: root.inkColor
        }
    }
}
