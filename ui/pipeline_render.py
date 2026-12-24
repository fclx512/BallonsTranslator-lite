"""Page result rendering without the desktop pipeline controller.

The module import stays free of QtWidgets and legacy UI controllers so the
QML pipeline worker can use it without pulling ``PipelineProgressOverlay`` or
``QMessageBox``. The legacy text item still drives the actual painting for
pixel parity with the desktop canvas, so it is imported only when rendering.
"""

import copy

from qtpy.QtCore import QRectF
from qtpy.QtGui import QPainter

from utils.qt_image import ndarray2pixmap


def render_page_image(project, page):
    """Render a non-current page on the GUI thread without changing the canvas."""
    from qtpy.QtWidgets import QGraphicsScene

    from ui.textitem import TextBlkItem

    view = copy.copy(project)
    view.set_current_img(page)
    image = ndarray2pixmap(view.inpainted_array, return_qimg=True).copy()
    scene = QGraphicsScene()
    rect = QRectF(0, 0, image.width(), image.height())
    scene.setSceneRect(rect)
    items = []
    try:
        for index, block in enumerate(project.pages[page]):
            item = TextBlkItem(copy.deepcopy(block), index)
            items.append(item)
            item._hide_badge = True
            item.refresh_seq_badge()
            item.refresh_tag_badge()
            item.settle_overflow_state()
            scene.addItem(item)
        painter = QPainter(image)
        try:
            painter.setRenderHints(QPainter.RenderHint.Antialiasing |
                                   QPainter.RenderHint.TextAntialiasing |
                                   QPainter.RenderHint.SmoothPixmapTransform)
            scene.render(painter, rect, rect)
        finally:
            painter.end()
        return image
    finally:
        for item in items:
            item.release_render_resources()
        scene.clear()
