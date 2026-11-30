"""A scrollable overview of the waveforms in a stimulus sequence."""

import numpy as np
from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPointF,
    QRect,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QListView,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.constants import TARGET_N_SAMPLES_PULSE_PLOT
from app.shared.view_helpers import Blocker


class _StimulusCardModel(QAbstractListModel):
    """Expose the sequence as numbered items with on-demand waveform icons."""

    thumbnail_size = QSize(82, 34)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._generator: StimulusGenerator | None = None
        self._sample_rate_hz: float | None = None
        self._span_v = 1.0
        self._thumbnails: dict[int, QIcon] = {}

    def set_sequence(
        self, generator: StimulusGenerator, span_v: float, sample_rate_hz: float | None
    ) -> None:
        if (
            generator is self._generator
            and span_v == self._span_v
            and sample_rate_hz == self._sample_rate_hz
        ):
            return

        # Keep list indexes and scroll position when only the waveforms change.
        count_changed = generator.config.n_steps != self.rowCount()
        if count_changed:
            self.beginResetModel()

        self._generator = generator
        self._span_v = span_v
        self._sample_rate_hz = sample_rate_hz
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
            return f"Stimulus {step + 1}"

        if role == Qt.ItemDataRole.DecorationRole.value and self._generator is not None:
            # Render thumbnails as the list requests them, so editing does not sample every card.
            if step not in self._thumbnails:
                self._thumbnails[step] = self._render_thumbnail(self._generator, step)
            return self._thumbnails[step]

        return None

    def _render_thumbnail(self, generator: StimulusGenerator, step: int) -> QIcon:
        # The designer uses a dense preview. The Record tab supplies the DAQ rate.
        rate = self._sample_rate_hz
        if rate is None:
            rate = TARGET_N_SAMPLES_PULSE_PLOT / generator.config.stim.dur_s
        samples, _ = generator.sample_at_idx(rate, step)

        pixmap = QPixmap(self.thumbnail_size)
        palette = QApplication.palette()
        pixmap.fill(palette.base().color())
        ink = palette.text().color()

        x_margin, y_margin = 3, 4
        width = pixmap.width() - 2 * x_margin - 1
        center_y = pixmap.height() / 2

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
                y_scale = (center_y - y_margin) / self._span_v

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
                height = center_y - samples[0] * (center_y - y_margin) / self._span_v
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
        self._update_card_size()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_card_size()

    def _update_card_size(self) -> None:
        font = self.fontMetrics()
        width = max(self.iconSize().width(), font.horizontalAdvance("Stimulus 99")) + 14
        height = self.iconSize().height() + font.height() + 14

        self.setGridSize(QSize(width, height))
        self.setFixedHeight(height + self.horizontalScrollBar().sizeHint().height() + 2)

    def set_sequence(
        self,
        generator: StimulusGenerator,
        span_v: float,
        *,
        sample_rate_hz: float | None = None,
    ) -> None:
        """Keep the selected step when editing and clamp it when the sequence shrinks."""
        step = self.current_step

        # The controller redraws once after rebuilding the cards and restoring the selection.
        with Blocker(self):
            self._cards.set_sequence(generator, span_v, sample_rate_hz)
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


class StimulusDeck(QWidget):
    """Show the selected waveform on a cover that opens the full card strip."""

    def __init__(self):
        super().__init__()

        self.toggle_button = QPushButton("Stimulus preview")
        self.toggle_button.setCheckable(True)
        self.toggle_button.setEnabled(False)
        self.toggle_button.setToolTip(
            "Show or hide all stimulus waveforms. A flat waveform at this sample rate has no stimulation."
        )

        self.cards = StimulusCards()
        self.cards.setAccessibleName("Stimuli at the recording sample rate")
        self.cards.setToolTip("A flat waveform at this sample rate has no stimulation.")
        self.cards.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toggle_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.cards)

        self.toggle_button.toggled.connect(self._set_expanded)
        self.cards.step_selected.connect(self._update_cover)

    def set_sequence(
        self,
        generator: StimulusGenerator,
        span_v: float,
        *,
        sample_rate_hz: float | None,
    ) -> None:
        """Refresh the waveform while keeping the current card and expansion state."""
        self.cards.set_sequence(generator, span_v, sample_rate_hz=sample_rate_hz)
        if not self.cards.currentIndex().isValid():
            self.toggle_button.setChecked(False)
        self._update_cover()

    def _set_expanded(self, expanded: bool) -> None:
        self.cards.setVisible(expanded)
        if expanded:
            self.cards.scrollTo(self.cards.currentIndex())
        self._update_cover()

    def _update_cover(self) -> None:
        current = self.cards.currentIndex()
        self.toggle_button.setEnabled(current.isValid())
        if not current.isValid():
            self.toggle_button.setText("Stimulus preview")
            self.toggle_button.setAccessibleName("Stimulus preview")
            self.toggle_button.setIcon(QIcon())
            return

        count = self.cards.model().rowCount()
        position = f"Stimulus {self.cards.current_step + 1} of {count}"
        if self.toggle_button.isChecked():
            self.toggle_button.setText(f"{position}  ▾")
            self.toggle_button.setAccessibleName(f"Hide stimulus preview, {position}")
            self.toggle_button.setIcon(QIcon())
            return

        self.toggle_button.setText(f"{position}  ▸")
        self.toggle_button.setAccessibleName(f"Show stimulus preview, {position}")
        thumbnail = current.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(thumbnail, QIcon):
            cover = self._stacked_cover(thumbnail, count)
            self.toggle_button.setIconSize(cover.size())
            self.toggle_button.setIcon(QIcon(cover))

    def _stacked_cover(self, thumbnail: QIcon, count: int) -> QPixmap:
        """Draw the card edges behind the cached waveform thumbnail."""
        size = self.cards.iconSize()
        card = QRect(0, 0, size.width() + 2, size.height() + 2)
        layers = min(count - 1, 2)
        offset = 3
        palette = self.palette()
        cover = QPixmap(card.size() + QSize(layers * offset, layers * offset))
        cover.fill(Qt.GlobalColor.transparent)

        with QPainter(cover) as painter:
            painter.setPen(palette.mid().color())
            painter.setBrush(palette.base())
            for layer in range(layers, -1, -1):
                outline = card.translated(layer * offset, layer * offset)
                painter.drawRect(outline.adjusted(0, 0, -1, -1))
            painter.drawPixmap(1, 1, thumbnail.pixmap(size))

        return cover
