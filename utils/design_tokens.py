"""UI 设计 token：4px 间距体系与常用尺寸。

QSS 与 Python 布局共用这一份定义：

- Python 侧直接 import 常量（``SPACE_4`` / ``SPACE_CARD_PAD`` …）；
- QSS 侧由 ``ui/misc.py::build_stylesheet_from_dict`` 注入 ``@space1``…``@space10``
  与 ``@radius*`` 变量，``config/stylesheet.css`` 里可直接写
  ``padding: @space3 @space4;``。

约定：

- 布局间距只用 4 的倍数；``SPACE_HALF``（2px）仅用于描边与图标目检微调。
- 语义别名按格式塔关系赋值：内部 < 同级 < 容器 < 区域。
"""

SPACE_HALF = 2
SPACE_1 = 4
SPACE_2 = 8
SPACE_3 = 12
SPACE_4 = 16
SPACE_5 = 20
SPACE_6 = 24
SPACE_8 = 32
SPACE_10 = 40

# 语义别名：按元素关系赋值，不要在调用点临时挑数值。
SPACE_ICON_TEXT = SPACE_1  # 图标 ↔ 文字
SPACE_INLINE = SPACE_2  # 同一组内相邻控件
SPACE_ROW = SPACE_3  # 表单行距 / 标签 ↔ 控件
SPACE_CARD_PAD = SPACE_4  # 卡片内边距 / 卡片间距
SPACE_PAGE = SPACE_6  # 页面外边距

RADIUS_SM = 4
RADIUS_MD = 6
RADIUS_LG = 8
RADIUS_XL = 12  # dialogs / floating cards / popovers (not the dense panels)

CONTROL_HEIGHT = 32
CONTROL_HEIGHT_SM = 28
NAV_ITEM_HEIGHT = 32
CONFIG_LABEL_WIDTH = 120
FOCUS_RING_WIDTH = 2

# 图标/勾选框尺寸（QML 迁移阶段统一用 token，避免散落像素）。
ICON_SIZE_SM = 12
ICON_SIZE = 16
ICON_SIZE_LG = 20
CHECKBOX_SIZE = 16

# 独立 QML 窗口（迁移阶段）沿用的布局与字号 token。
SIDEBAR_WIDTH = 216
PANEL_WIDTH_PAGE_LIST = 248
PANEL_WIDTH_SEARCH = 300
PANEL_WIDTH_RIGHT = 360
FONT_SIZE_PAGE_TITLE = 16
FONT_SIZE_LEADING = 16  # setting/section labels at the larger settings scale
FONT_SIZE_SUBHEADING = 14
FONT_SIZE_CARD_TITLE = 13
FONT_SIZE_BODY = 13
FONT_SIZE_SMALL = 12
FONT_SIZE_MICRO = 11


def qss_vars() -> dict:
    """返回注入样式表的 ``@variable`` 映射（主题同名变量优先覆盖）。"""
    return {
        "@spaceHalf": f"{SPACE_HALF}px",
        "@space1": f"{SPACE_1}px",
        "@space2": f"{SPACE_2}px",
        "@space3": f"{SPACE_3}px",
        "@space4": f"{SPACE_4}px",
        "@space5": f"{SPACE_5}px",
        "@space6": f"{SPACE_6}px",
        "@space8": f"{SPACE_8}px",
        "@space10": f"{SPACE_10}px",
        "@radiusSm": f"{RADIUS_SM}px",
        "@radiusMd": f"{RADIUS_MD}px",
        "@radiusLg": f"{RADIUS_LG}px",
        "@controlHeight": f"{CONTROL_HEIGHT}px",
    }
