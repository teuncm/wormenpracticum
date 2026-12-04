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
from PySide6.QtGui import QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QFrame, QListView, QSizePolicy

from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.constants import TARGET_N_SAMPLES_PULSE_PLOT
from app.shared.view_helpers import Blocker


class _StimulusCardModel(QAbstractListModel):
    """Expose the sequence as numbered items with on-demand waveform icons."""

    thumbnail_size = QSize(82, 34)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._generator: StimulusGenerator | None = None
        self._thumbnails: dict[int, QIcon] = {}

    def set_sequence(self, generator: StimulusGenerator) -> None:
        if generator is self._generator:
            return

        # Keep list indexes and scroll position when only the waveforms change.
        count_changed = generator.config.n_steps != self.rowCount()
        if count_changed:
            self.beginResetModel()

        self._generator = generator
        self._thumbnails.clear()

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
        return self._generator.config.n_steps

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole.value,
    ) -> str | QIcon | None:
        if not index.isValid():
            return None

        step = index.row()
        if role == Qt.ItemDataRole.DisplayRole.value:
            return f"Stim {step + 1}/{self.rowCount()}"

        if role == Qt.ItemDataRole.DecorationRole.value and self._generator is not None:
            # Render thumbnails as the list requests them, so editing does not sample every card.
            if step not in self._thumbnails:
                self._thumbnails[step] = self._render_thumbnail(self._generator, step)
            return self._thumbnails[step]

        return None

    def _render_thumbnail(self, generator: StimulusGenerator, step: int) -> QIcon:
        rate = TARGET_N_SAMPLES_PULSE_PLOT / generator.config.stim.dur_s
        samples, _ = generator.sample_at_idx(rate, step)

        pixmap = QPixmap(self.thumbnail_size)
        palette = QApplication.palette()
        pixmap.fill(palette.base().color())
        ink = palette.text().color()

        x_margin, y_margin = 3, 4
        width = pixmap.width() - 2 * x_margin - 1
        center_y = pixmap.height() / 2
        # Use the same voltage scale for every card, even when the sequence changes.
        y_scale = (center_y - y_margin) / generator.config.limit_v

        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            baseline = palette.text().color()
            baseline.setAlpha(70)
            painter.setPen(baseline)
            painter.drawLine(
                QPointF(x_margin, center_y), QPointF(x_margin + width, center_y)
            )

            if samples.size > 1:
                # Keep both sides of each transition so short pulses survive thumbnail scaling.
                changes = np.flatnonzero(samples[:-1] != samples[1:])
                vertices = np.unique(np.r_[0, changes, changes + 1, samples.size - 1])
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
        self.setIconSize(self._cards.thumbnail_size)
        self.selectionModel().currentChanged.connect(self._step_changed)
        self._cards.modelReset.connect(self._update_card_size)
        self.horizontalScrollBar().rangeChanged.connect(self._update_strip_height)
        self._update_card_size()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_card_size()

    def _update_card_size(self) -> None:
        font = self.fontMetrics()
        digits = "0" * len(str(self._cards.rowCount()))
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
            self.select_step(min(step, self._cards.rowCount() - 1))

    @property
    def current_step(self) -> int:
        """Return the zero-based step, defaulting to the first card."""
        return max(0, self.currentIndex().row())

    def select_step(self, step: int) -> None:
        index = self._cards.index(step)
        if index.isValid() and index != self.currentIndex():
            self.setCurrentIndex(index)
            self.scrollTo(index)

    def _step_changed(self, current, _previous) -> None:
        if current.isValid():
            self.step_selected.emit(current.row())
