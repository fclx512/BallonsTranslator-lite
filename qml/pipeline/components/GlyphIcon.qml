import QtQuick
import QtQuick.Effects
import Ballons.Theme 1.0

// White SVG master tinted by MultiEffect; never rewrites icons/ at runtime.
Item {
    id: root

    property string iconName: "chevron-down"
    property color iconColor: Theme.iconNormal
    property int iconSize: Theme.iconSize

    implicitWidth: iconSize
    implicitHeight: iconSize

    Image {
        id: glyph
        anchors.centerIn: parent
        width: root.iconSize
        height: root.iconSize
        source: "../assets/icons/" + root.iconName + ".svg"
        sourceSize.width: root.iconSize
        sourceSize.height: root.iconSize
        fillMode: Image.PreserveAspectFit
        visible: false
    }

    MultiEffect {
        anchors.centerIn: parent
        width: root.iconSize
        height: root.iconSize
        source: glyph
        colorization: 1.0
        colorizationColor: root.iconColor
    }
}
