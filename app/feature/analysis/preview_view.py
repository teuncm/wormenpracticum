from functools import partial

import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from app.feature.analysis.display_selection import (
    display_pin_numbers,
    selected_stimulus_slices,
    slice_stimulus_trace,
)
from app.feature.analysis.range_selection_editor import (
    RangeSelectionEditor,
    bind_range_errors,
)
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.recording_metadata import recording_pin_channels, stimulus_layout
from app.shared.view_helpers import (
    plot_scene,
    setup_ui_custom,
    sync_vertical_guides,
)
from app.ui.generated.preview_window import Ui_PreviewWindow


class PreviewView(QWidget):
    """Preview filtered recording traces on their original timeline."""

    display_selection_changed = Signal(str, str)

    def __init__(self):
        super().__init__()

        self.ui = Ui_PreviewWindow()
        self.ui.setupUi(self)
        self.show_stimulus_onsets = QAction("Show stimulus onsets", self)
        self.show_stimulus_onsets.setCheckable(True)
        self.show_stimulus_onsets.setChecked(True)

        setup_ui_custom(self)
        self.trace_panel = AnalysisTracePanel(self)
        self.plot_widget = self.trace_panel.plot
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping
        self.ui.rightLayout.addWidget(self.trace_panel.frame)
        self.plot_widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plot_widget.installEventFilter(self)
        self._plot_scene = plot_scene(self.plot_widget)
        self._plot_scene.installEventFilter(self)
        self.curves = self.trace_panel.stack.curves
        self.pin_labels = self.trace_panel.stack.labels
        self.onset_lines: list[pg.InfiniteLine] = []
        self._data = None
        self._channels = []
        self._stimulus_size = 0
        self._stimulus_ids = range(0)
        self._sample_interval_s = 0.0
        self._physical_pins = {}
        self._pin_selection = RangeSelectionEditor(self.ui.pinsLineEdit)
        self._stimulus_selection = RangeSelectionEditor(self.ui.stimuliLineEdit)
        bind_range_errors(
            self.ui.selectionErrorLabel, self._pin_selection, self._stimulus_selection
        )
        self._pin_selection.changed.connect(partial(self._selection_changed, "pins"))
        self._stimulus_selection.changed.connect(partial(self._selection_changed, "stimuli"))
        self.trace_panel.scale_changed.connect(self._update_voltage_status)
        self.show_stimulus_onsets.toggled.connect(self.update_stimulus_onsets)
        self.set_data(None)

    def eventFilter(self, watched, event) -> bool:
        """Block plot keyboard navigation without affecting the input controls."""
        if event.type() == QEvent.Type.KeyPress and (
            watched is self.plot_widget or watched is self._plot_scene
        ):
            return True
        return super().eventFilter(watched, event)

    def set_data(
        self,
        data: pd.DataFrame | None,
        metadata: dict | None = None,
        config: dict | None = None,
        *,
        preserve_range: bool = False,
        refit_amplitude: bool = True,
    ) -> None:
        """Replace the recording and use saved sample boundaries for display."""
        self._data = data
        self._channels = []
        self._physical_pins = {}
        self._stimulus_size = 0
        self._stimulus_ids = range(0)
        self._sample_interval_s = 0.0

        if data is not None and not data.empty and "t_(s)" in data:
            mapping = recording_pin_channels(metadata or {})
            self._channels = [column for column in data if column != "t_(s)"]
            self._physical_pins, _ = display_pin_numbers(self._channels, mapping)
            self._channels.sort(key=lambda column: self._physical_pins[column])
            if self._channels:
                # Legacy recordings can still be previewed as one continuous trace.
                try:
                    size, count, rate = stimulus_layout(metadata or {}, len(data))
                except ValueError:
                    pass
                else:
                    self._stimulus_size = size
                    self._stimulus_ids = range(1, count + 1)
                    self._sample_interval_s = 1 / rate
        self.trace_panel.configure_recording(
            data, metadata or {}, self._channels,
            refit_amplitude=refit_amplitude, preserve_range=preserve_range,
        )

        self._pin_selection.set_available(self._physical_pins.values())
        self._stimulus_selection.set_available(self._stimulus_ids)
        self.plot_recording(preserve_range=preserve_range)

    def _selection_changed(self, dimension: str, text: str) -> None:
        self.plot_recording(preserve_x=dimension == "pins")
        self.display_selection_changed.emit(dimension, text)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        editor = self._pin_selection if dimension == "pins" else self._stimulus_selection
        editor.receive(text)

    def plot_recording(
        self, preserve_x: bool = False, *, preserve_range: bool = False
    ) -> None:
        """Plot selected pins and stimulus segments on the original timeline."""
        displayed_pins = set(self._pin_selection.selected())
        displayed_stimuli = self._stimulus_selection.selected()
        displayed_channels = [
            column
            for column in self._channels
            if self._physical_pins.get(column) in displayed_pins
        ]
        self.vertical_zoom.setEnabled(bool(self._channels))
        data = self._data
        if data is None or not self._channels:
            self.trace_panel.stack.clear()
            self.update_stimulus_onsets()
            self.trace_panel.view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No recording available")
            self.ui.recordingStatusLabel.setText(
                "Load a recording to preview its traces."
            )
            return
        if not displayed_channels:
            self.trace_panel.stack.clear()
            self.update_stimulus_onsets()
            self.trace_panel.view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No selected pins")
            self.ui.recordingStatusLabel.setText(
                "No selected pins are present in this recording. Choose available pin IDs."
            )
            return

        times = data["t_(s)"].to_numpy()
        first_time = float(times[0])
        last_time = float(times[-1])
        if displayed_stimuli:
            start = (displayed_stimuli[0] - 1) * self._stimulus_size
            end = displayed_stimuli[-1] * self._stimulus_size
            first_time = float(times[start])
            # Include the whole final stimulus interval, not just its last sample.
            last_time = float(times[end - 1]) + self._sample_interval_s

        # All pins share the same selection and time array.
        slices = (
            selected_stimulus_slices(
                len(times), self._stimulus_size, displayed_stimuli
            )
            if self._stimulus_ids
            else [slice(None)]
        )
        plot_times = slice_stimulus_trace(times, slices, repeat_last_at_gap=True)
        pins = tuple(f"Pin {self._physical_pins[column]}" for column in displayed_channels)
        self.trace_panel.stack.prepare(pins, first_time, reuse=preserve_range)
        for column, trace in zip(displayed_channels, self.curves, strict=True):
            samples = slice_stimulus_trace(data[column].to_numpy(), slices)
            trace.set_samples(plot_times, samples)

        self.trace_panel.update_vertical_scale(fit_axis=not preserve_range)
        self.update_stimulus_onsets()
        pin_summary = (
            "all pins"
            if len(displayed_channels) == len(self._channels)
            else f"{len(displayed_channels)} pins"
        )
        stimulus_summary = (
            "complete recording"
            if not self._stimulus_ids
            else f"stimuli {', '.join(map(str, displayed_stimuli)) or 'none matched'}"
        )
        self.trace_clipping.set_plot_title(f"{stimulus_summary.capitalize()} — {pin_summary}")
        if not slices:
            self.trace_panel.view_box.clear_navigation()
            return
        self.trace_panel.fit_timeline(
            first_time, last_time, preserve_x=preserve_range or preserve_x
        )

    def _update_voltage_status(self) -> None:
        spacing = self.trace_panel.spacing
        reference = self.pin_labels[0].toPlainText()
        self.ui.recordingStatusLabel.setText(
            f"Voltage axis refers to {reference}. "
            f"Each next pin is shifted up by {spacing:g} V."
        )

    def update_stimulus_onsets(self) -> None:
        """Draw optional guides at saved stimulus starts without changing the axes."""
        positions = []
        data = self._data
        if data is not None and self.curves and self.show_stimulus_onsets.isChecked():
            times = data["t_(s)"].to_numpy()
            positions = [
                float(times[(stimulus - 1) * self._stimulus_size])
                for stimulus in self._stimulus_selection.selected()
            ]
        sync_vertical_guides(
            self.plot_widget, self.onset_lines, positions, color="#888888", z_value=-10
        )
