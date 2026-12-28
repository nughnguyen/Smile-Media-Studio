from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QWidget


class AspectBox(QWidget):
    """Center one content widget and keep its available rectangle at 16:9."""

    def __init__(self, child: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.child = child
        self.child.setParent(self)
        self.child.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        width, height = self.width(), self.height()
        child_width = min(width, height * 16 // 9)
        child_height = child_width * 9 // 16
        self.child.setGeometry(
            (width - child_width) // 2,
            (height - child_height) // 2,
            child_width,
            child_height,
        )
