"""Read-only debug text with a gutter separate from the document."""

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import QPlainTextEdit, QWidget


class DebugTextEdit(QPlainTextEdit):
    """Keep the snapshot selectable and line numbers outside its text viewport."""

    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        self._gutter = _LineNumberGutter(self)
        self._gutter.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self._update_gutter_width()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_gutter_width()

    def _update_gutter_width(self) -> None:
        digits = "9" * len(str(self.blockCount()))
        width = self.fontMetrics().horizontalAdvance(digits) + 12
        self.setViewportMargins(width, 0, 0, 0)
        self._update_gutter()

    def _update_gutter(self) -> None:
        viewport = self.viewport().geometry()
        width = self.viewportMargins().left()
        self._gutter.setGeometry(
            viewport.left() - width, viewport.top(), width, viewport.height()
        )
        self._gutter.update()


class _LineNumberGutter(QWidget):
    """Paint the numbers for the document blocks currently on screen."""

    def paintEvent(self, event: QPaintEvent) -> None:
        editor = self.parentWidget()
        if not isinstance(editor, DebugTextEdit):
            return

        region = event.rect()
        with QPainter(self) as painter:
            painter.fillRect(
                region, self.palette().brush(QPalette.ColorRole.AlternateBase)
            )
            if editor.document().isEmpty():
                return

            painter.setFont(editor.font())
            painter.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
            line_height = editor.fontMetrics().height()
            block = editor.firstVisibleBlock()
            offset = editor.contentOffset()

            # Use document coordinates so vertical scrolling keeps numbers aligned.
            while block.isValid():
                top = editor.blockBoundingGeometry(block).translated(offset).top()
                if top > region.bottom():
                    break
                if block.isVisible() and top + line_height >= region.top():
                    rect = QRectF(0, top, self.width() - 6, line_height)
                    painter.drawText(
                        rect, Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1)
                    )
                block = block.next()
