pragma Singleton
import QtQuick
import Ballons.Backend 1.0

// Single QML design-token namespace. All colors, spacing, radii and type
// sizes come from ThemeBridge (config/themes.json + utils/design_tokens.py).
QtObject {
    // Zero-alpha counterpart of a token: keeps ColorAnimation from flashing
    // through transparent black when fading from "no background" to a light
    // or dark hover surface.
    function withAlpha(color: color, alpha: real): color {
        return Qt.rgba(color.r, color.g, color.b, alpha)
    }

    readonly property bool isDark: ThemeBridge.isDark
    readonly property int themeFamily: ThemeBridge.themeFamily
    readonly property string themeName: ThemeBridge.themeName
    readonly property bool animationEnabled: ThemeBridge.animationEnabled

    // Surfaces
    readonly property color bgWindow: ThemeBridge.bgWindow
    readonly property color bgSidebar: ThemeBridge.bgSidebar
    readonly property color bgCard: ThemeBridge.bgCard
    readonly property color bgInput: ThemeBridge.bgInput
    readonly property color bgButton: ThemeBridge.bgButton
    readonly property color bgHover: ThemeBridge.bgHover
    readonly property color bgPressed: ThemeBridge.bgPressed
    readonly property color bgRecessed: ThemeBridge.bgRecessed
    readonly property color border: ThemeBridge.border

    // Text and accents
    readonly property color textPrimary: ThemeBridge.textPrimary
    readonly property color textSecondary: ThemeBridge.textSecondary
    readonly property color textMuted: ThemeBridge.textMuted
    readonly property color textDisabled: ThemeBridge.textDisabled
    readonly property color accent: ThemeBridge.accent
    readonly property color inverseText: ThemeBridge.inverseText
    readonly property color accentSoft: ThemeBridge.accentSoft
    readonly property color accentSelected: ThemeBridge.accentSelected
    readonly property color accentDetect: ThemeBridge.accentDetect
    readonly property color accentOCR: ThemeBridge.accentOCR
    readonly property color accentInpaint: ThemeBridge.accentInpaint
    readonly property color accentTranslate: ThemeBridge.accentTranslate
    readonly property color danger: ThemeBridge.danger
    readonly property color success: ThemeBridge.success
    readonly property color warning: ThemeBridge.warning
    readonly property color iconActive: ThemeBridge.iconActive
    readonly property color iconNormal: ThemeBridge.iconNormal
    readonly property color sliderHandle: ThemeBridge.sliderHandle

    // Spacing (4px grid; spaceHalf is only for hairlines/icon optics)
    readonly property int spaceHalf: ThemeBridge.spaceHalf
    readonly property int space1: ThemeBridge.space1
    readonly property int space2: ThemeBridge.space2
    readonly property int space3: ThemeBridge.space3
    readonly property int space4: ThemeBridge.space4
    readonly property int space5: ThemeBridge.space5
    readonly property int space6: ThemeBridge.space6
    readonly property int space8: ThemeBridge.space8
    readonly property int space10: ThemeBridge.space10
    readonly property int spaceIconText: ThemeBridge.spaceIconText
    readonly property int spaceInline: ThemeBridge.spaceInline
    readonly property int spaceRow: ThemeBridge.spaceRow
    readonly property int spaceCardPad: ThemeBridge.spaceCardPad
    readonly property int spacePage: ThemeBridge.spacePage

    // Radii and control sizes
    readonly property int radiusSm: ThemeBridge.radiusSm
    readonly property int radiusMd: ThemeBridge.radiusMd
    readonly property int radiusLg: ThemeBridge.radiusLg
    readonly property int controlHeight: ThemeBridge.controlHeight
    readonly property int controlHeightSm: ThemeBridge.controlHeightSm
    readonly property int navItemHeight: ThemeBridge.navItemHeight
    readonly property int configLabelWidth: ThemeBridge.configLabelWidth
    readonly property int iconSizeSm: ThemeBridge.iconSizeSm
    readonly property int iconSize: ThemeBridge.iconSize
    readonly property int checkboxSize: ThemeBridge.checkboxSize
    readonly property int sidebarWidth: ThemeBridge.sidebarWidth
    readonly property int comboWidthShort: ThemeBridge.comboWidthShort
    readonly property int comboWidthMedium: ThemeBridge.comboWidthMedium
    readonly property int comboWidthLong: ThemeBridge.comboWidthLong

    // Typography
    readonly property string fontFamily: ThemeBridge.fontFamily
    readonly property int fontSizePageTitle: ThemeBridge.fontSizePageTitle
    readonly property int fontSizeCardTitle: ThemeBridge.fontSizeCardTitle
    readonly property int fontSizeBody: ThemeBridge.fontSizeBody
    readonly property int fontSizeSmall: ThemeBridge.fontSizeSmall

    // Motion
    readonly property int motionFast: ThemeBridge.motionFast
    readonly property int motionNormal: ThemeBridge.motionNormal
}
