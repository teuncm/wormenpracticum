"""A scrollable overview of the waveforms in a stimulus sequence."""

import numpy as np
from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPointF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QListView,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
)

from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.constants import DESIGN_PREVIEW_RATE_HZ
from app.shared.view_helpers import Blocker

# Row zero is the overview. Numbered cards retain zero-based generator indices.
ALL_STEPS = -1


class _StimulusCardModel(QAbstractListModel):
    """Expose the sequence as numbered items with on-demand waveform icons."""

    thumbnail_size = QSize(82, 34)

    def __init__(self, parent: QListView):
        super().__init__(parent)
        self._view = parent
        self._generator: StimulusGenerator | None = None
        self._thumbnails: dict[int, QIcon] = {}
        self._peak_v: float | None = None

    def refresh_colors(self) -> None:
        """Invalidate only the cached icons, preserving selection and scale."""
        self._thumbnails.clear()
        if self.rowCount():
            self.dataChanged.emit(
                self.index(0), self.index(self.rowCount() - 1), [Qt.ItemDataRole.DecorationRole]
            )

    def set_sequence(self, generator: StimulusGenerator) -> None:
        if generator is self._generator:
            return

        # Keep list indexes and scroll position when only the waveforms change.
        count_changed = generator.config.n_steps + 1 != self.rowCount()
        if count_changed:
            self.beginResetModel()

        self._generator = generator
        self._thumbnails.clear()
        self._peak_v = None

        if count_changed:
            self.endResetModel()
        elif self.rowCount():
            self.dataChanged.emit(
                self.index(0),
                self.index(self.rowCount() - 1),
                [Qt.ItemDataRole.DecorationRole],
            )

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex | None = None
    ) -> int:
        if self._generator is None or (parent is not None and parent.isValid()):
            return 0
        return self._generator.config.n_steps + 1

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole.value,
    ) -> str | QIcon | None:
        if not index.isValid():
            return None

        step = index.row() - 1
        if role == Qt.ItemDataRole.DisplayRole.value:
            if step == ALL_STEPS:
                return "All"
            return f"Stim {step + 1}/{self.rowCount() - 1}"

        if role == Qt.ItemDataRole.DecorationRole.value and self._generator is not None:
            # Render icons only as the list requests them.
            if step not in self._thumbnails:
                self._thumbnails[step] = self._render_thumbnail(self._generator, step)
            return self._thumbnails[step]

        return None

    def _render_thumbnail(self, generator: StimulusGenerator, step: int) -> QIcon:
        rate = DESIGN_PREVIEW_RATE_HZ

        # Fit once per sequence, including negative peaks and steps outside the strip.
        if self._peak_v is None:
            self._peak_v = generator.sampled_peak_v(rate)

        # Sample only representative steps for the small overview icon.
        last = generator.config.n_steps - 1
        steps = sorted({0, last // 2, last}) if step == ALL_STEPS else [step]

        pixmap = QPixmap(self.thumbnail_size)
        palette = self._view.palette()
        pixmap.fill(palette.base().color())
        ink = palette.text().color()

        x_margin, y_margin = 3, 4
        width = pixmap.width() - 2 * x_margin - 1
        center_y = pixmap.height() / 2
        y_scale = (center_y - y_margin) / self._peak_v if self._peak_v else 0.0

        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            baseline = palette.text().color()
            baseline.setAlpha(70)
            painter.setPen(baseline)
            painter.drawLine(
                QPointF(x_margin, center_y), QPointF(x_margin + width, center_y)
            )

            for preview_step in steps:
                samples, _ = generator.sample_at_idx(rate, preview_step)
                if samples.size > 1:
                    # Keep both sides of each transition so short pulses survive thumbnail scaling.
                    changes = np.flatnonzero(samples[:-1] != samples[1:])
                    vertices = np.unique(
                        np.r_[0, changes, changes + 1, samples.size - 1]
                    )
                    x_scale = width / (samples.size - 1)

                    points = QPolygonF(
                        [
                            QPointF(
                                x_margin + index * x_scale,
                                center_y - float(samples[index]) * y_scale,
                            )
                            for index in vertices
                        ]
                    )
                    painter.setPen(ink)
                    painter.drawPolyline(points)
                elif samples.size == 1:
                    height = center_y - samples[0] * y_scale
                    painter.setPen(ink)
                    painter.drawLine(
                        QPointF(x_margin, height), QPointF(x_margin + width, height)
                    )

        return QIcon(pixmap)


class _CardDelegate(QStyledItemDelegate):
    """Tint the complete card without regenerating the cached waveform."""

    def __init__(self, view: QListView):
        super().__init__(view)
        self.pressed = QModelIndex()

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        hovered = option.state & QStyle.StateFlag.State_MouseOver
        selected = option.state & QStyle.StateFlag.State_Selected
        if not (hovered or selected):
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if index == self.pressed:
            outline, opacity = "#002c62", 125
        elif hovered:
            outline, opacity = "#0074da", 68
        else:
            outline, opacity = "#004b99", 25

        painter.setPen(QPen(QColor(outline), 2))
        painter.setBrush(QColor(0, 126, 234, opacity))
        painter.drawRoundedRect(option.rect.adjusted(1, 1, -2, -2), 4, 4)
        painter.restore()


class StimulusCards(QListView):
    """Native horizontal card selection linked to the stimulus preview."""

    step_selected = Signal(int)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Stimulus overview")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setUniformItemSizes(True)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self._cards = _StimulusCardModel(self)
        self.setModel(self._cards)
        self._delegate = _CardDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.entered.connect(lambda _: self.viewport().setCursor(Qt.CursorShape.PointingHandCursor))
        # Resolve the Qt-owned viewport at signal time so PySide needn't register a slot on it.
        self.viewportEntered.connect(lambda: self.viewport().unsetCursor())
        self.setIconSize(self._cards.thumbnail_size)
        self.selectionModel().currentChanged.connect(self._step_changed)
        self._cards.modelReset.connect(self._update_card_size)
        self.horizontalScrollBar().rangeChanged.connect(self._update_strip_height)
        self._update_card_size()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._delegate.pressed = self.indexAt(event.position().toPoint())
            self.update(self._delegate.pressed)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pressed = self._delegate.pressed
            self._delegate.pressed = QModelIndex()
            self.update(pressed)
        super().mouseReleaseEvent(event)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_card_size()
        elif event.type() == QEvent.Type.PaletteChange and hasattr(self, "_cards"):
            self._cards.refresh_colors()

    def _update_card_size(self) -> None:
        font = self.fontMetrics()
        digits = "0" * len(str(max(1, self._cards.rowCount() - 1)))
        label_width = font.horizontalAdvance(f"Stim {digits}/{digits}")
        width = max(self.iconSize().width(), label_width) + 14
        height = self.iconSize().height() + font.height() + 8

        self.setGridSize(QSize(width, height))
        self._update_strip_height()

    def _update_strip_height(self) -> None:
        # A horizontal scrollbar takes up space only when the cards overflow.
        height = self.gridSize().height() + 2 * self.frameWidth()
        scrollbar = self.horizontalScrollBar()
        if scrollbar.maximum() > scrollbar.minimum():
            height += scrollbar.sizeHint().height()
        self.setFixedHeight(height)

    def set_sequence(self, generator: StimulusGenerator) -> None:
        """Keep the selected step when editing and clamp it when the sequence shrinks."""
        step = self.current_step

        # The controller redraws once after rebuilding the cards and restoring the selection.
        with Blocker(self):
            self._cards.set_sequence(generator)
            self.select_step(min(step, generator.config.n_steps - 1))

    @property
    def current_step(self) -> int:
        """Default to the first editable stimulus until a card is selected."""
        index = self.currentIndex()
        return index.row() - 1 if index.isValid() else 0

    def select_step(self, step: int) -> None:
        index = self._cards.index(step + 1)
        if index.isValid() and index != self.currentIndex():
            self.setCurrentIndex(index)
            self.scrollTo(index)

    def _step_changed(self, current, _previous) -> None:
        if current.isValid():
            self.step_selected.emit(self.current_step)
