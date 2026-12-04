import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from app.feature.analysis.display_selection import (
    display_pin_numbers,
    parse_display_selection,
    selected_stimulus_slices,
    slice_stimulus_trace,
)
from app.feature.analysis.trace_clipping import TraceClipping
from app.feature.analysis.trace_rendering import RecordingTraceStack
from app.feature.analysis.vertical_scale import (
    apply_vertical_range,
    create_analysis_trace_plot,
    position_stacked_traces,
    set_sample_zoom_limit,
    vertical_pin_layout,
)
from app.shared.plot_navigation import HorizontalViewBox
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
        self._trace_view_box = HorizontalViewBox()
        frame, self.plot_widget, self.vertical_zoom = create_analysis_trace_plot(
            view_box=self._trace_view_box
        )
        self.trace_clipping = TraceClipping(self, self.plot_widget)
        self.trace_clipping.changed.connect(self._update_clipping)
        self.ui.rightLayout.addWidget(frame)
        self.plot_widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plot_widget.installEventFilter(self)
        self._plot_scene = plot_scene(self.plot_widget)
        self._plot_scene.installEventFilter(self)
        self._trace_stack = RecordingTraceStack(self.plot_widget, self.trace_clipping)
        self.curves = self._trace_stack.curves
        self.pin_labels = self._trace_stack.labels
        self.onset_lines: list[pg.InfiniteLine] = []
        self._data = None
        self._channels = []
        self._stimulus_size = 0
        self._stimulus_ids = range(0)
        self._sample_interval_s = 0.0
        self._physical_pins = {}
        self._displayed_pins = []
        self._displayed_stimuli = []
        self._valid_pin_text = ""
        self._valid_stimulus_text = ""
        self._pin_selector_error = ""
        self._stimulus_selector_error = ""
        self.vertical_zoom.zoomChanged.connect(self._update_vertical_scale)
        self.ui.pinsLineEdit.editingFinished.connect(self._apply_pin_selection)
        self.ui.stimuliLineEdit.editingFinished.connect(self._apply_stimulus_selection)
        self.show_stimulus_onsets.toggled.connect(self.update_stimulus_onsets)
        self.plot_widget.getViewBox().setMenuEnabled(False)
        self.plot_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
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
        if refit_amplitude:
            set_sample_zoom_limit(self.plot_widget, data, metadata or {})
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
        if refit_amplitude and not preserve_range and data is not None and self._channels:
            self.vertical_zoom.fit_amplitude(data, self._channels, len(self._channels))

        self._refresh_selections()
        self.plot_recording(preserve_range=preserve_range)

    def _refresh_selections(self) -> None:
        """Intersect previous valid selectors with IDs in the new recording."""
        pin_ids = sorted(set(self._physical_pins.values()))
        self._displayed_pins = parse_display_selection(
            self._valid_pin_text, pin_ids, strict=False
        )
        self._displayed_stimuli = parse_display_selection(
            self._valid_stimulus_text, self._stimulus_ids, strict=False
        )
        self.ui.pinsLineEdit.setEnabled(bool(pin_ids))
        self.ui.stimuliLineEdit.setEnabled(bool(self._stimulus_ids))
        self._show_selector_errors()

    def _show_selector_errors(self) -> None:
        """Show any pending selector errors without clearing the other field."""
        message = " ".join(
            error
            for error in (self._pin_selector_error, self._stimulus_selector_error)
            if error
        )
        self.ui.selectionErrorLabel.setText(message)

    def _apply_pin_selection(self) -> None:
        """Apply the pin selector only after its full text validates."""
        text = self.ui.pinsLineEdit.text().strip()
        try:
            chosen = parse_display_selection(text, self._physical_pins.values())
        except ValueError as exc:
            self._pin_selector_error = str(exc)
            self._show_selector_errors()
            return
        self._pin_selector_error = ""
        self._show_selector_errors()
        if text != self._valid_pin_text:
            self._displayed_pins = chosen
            self._valid_pin_text = text
            self.plot_recording(preserve_x=True)
            self.display_selection_changed.emit("pins", text)

    def _apply_stimulus_selection(self) -> None:
        """Apply the stimulus selector only when recorded boundaries exist."""
        text = self.ui.stimuliLineEdit.text().strip()
        try:
            chosen = parse_display_selection(text, self._stimulus_ids)
        except ValueError as exc:
            self._stimulus_selector_error = str(exc)
            self._show_selector_errors()
            return
        self._stimulus_selector_error = ""
        self._show_selector_errors()
        if text != self._valid_stimulus_text:
            self._displayed_stimuli = chosen
            self._valid_stimulus_text = text
            self.plot_recording()
            self.display_selection_changed.emit("stimuli", text)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        if dimension == "pins":
            self._valid_pin_text = text
            self.ui.pinsLineEdit.setText(text)
            self._pin_selector_error = ""
        else:
            self._valid_stimulus_text = text
            self.ui.stimuliLineEdit.setText(text)
            self._stimulus_selector_error = ""
        self._show_selector_errors()

    def plot_recording(
        self, preserve_x: bool = False, *, preserve_range: bool = False
    ) -> None:
        """Plot selected pins and stimulus segments on the original timeline."""
        displayed_channels = [
            column
            for column in self._channels
            if self._physical_pins.get(column) in self._displayed_pins
        ]
        self.vertical_zoom.setEnabled(bool(self._channels))
        data = self._data
        if data is None or not self._channels:
            self._trace_stack.clear()
            self.update_stimulus_onsets()
            self._trace_view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No recording available")
            self.ui.recordingStatusLabel.setText(
                "Load a recording to preview its traces."
            )
            return
        if not displayed_channels:
            self._trace_stack.clear()
            self.update_stimulus_onsets()
            self._trace_view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No selected pins")
            self.ui.recordingStatusLabel.setText(
                "No selected pins are present in this recording. Choose available pin IDs."
            )
            return

        times = data["t_(s)"].to_numpy()
        first_time = float(times[0])
        last_time = float(times[-1])
        if self._displayed_stimuli:
            start = (self._displayed_stimuli[0] - 1) * self._stimulus_size
            end = self._displayed_stimuli[-1] * self._stimulus_size
            first_time = float(times[start])
            # Include the whole final stimulus interval, not just its last sample.
            last_time = float(times[end - 1]) + self._sample_interval_s

        # All pins share the same selection and time array.
        slices = (
            selected_stimulus_slices(
                len(times), self._stimulus_size, self._displayed_stimuli
            )
            if self._stimulus_ids
            else [slice(None)]
        )
        plot_times = slice_stimulus_trace(times, slices, repeat_last_at_gap=True)
        pins = tuple(f"Pin {self._physical_pins[column]}" for column in displayed_channels)
        self._trace_stack.prepare(pins, first_time, reuse=preserve_range)
        for column, trace in zip(displayed_channels, self.curves, strict=True):
            samples = slice_stimulus_trace(data[column].to_numpy(), slices)
            trace.set_samples(plot_times, samples)

        self._update_vertical_scale(fit_axis=not preserve_range)
        self.update_stimulus_onsets()
        pin_summary = (
            "all pins"
            if len(displayed_channels) == len(self._channels)
            else f"{len(displayed_channels)} pins"
        )
        stimulus_summary = (
            "complete recording"
            if not self._stimulus_ids
            else f"stimuli {', '.join(map(str, self._displayed_stimuli)) or 'none matched'}"
        )
        self.trace_clipping.set_plot_title(f"{stimulus_summary.capitalize()} — {pin_summary}")
        if not slices:
            self._trace_view_box.clear_navigation()
            return
        if (preserve_range or preserve_x) and self._trace_view_box.mouseEnabled()[0]:
            return

        duration = max(last_time - first_time, 1e-6)
        self._trace_view_box.fit_x(
            first_time - duration * 0.1, last_time, padding=0.02
        )

    def _update_clipping(self) -> None:
        for trace in self.curves:
            trace.update_clipping()

    def _update_vertical_scale(self, *_args, fit_axis: bool = True) -> None:
        """Move pin baselines while keeping the samples and onset guides in place."""
        if not self.curves:
            return

        amplitude = self.vertical_zoom.visible_amplitude
        count = len(self.curves)
        spacing, offsets = vertical_pin_layout(amplitude, count)
        position_stacked_traces(self.curves, self.pin_labels, offsets)

        reference = self.pin_labels[0].toPlainText()
        self.ui.recordingStatusLabel.setText(
            f"Voltage axis refers to {reference}. "
            f"Each next pin is shifted up by {spacing:g} V."
        )
        if fit_axis:
            apply_vertical_range(self.plot_widget, amplitude, count)
        self.trace_clipping.set_pin_layout(count, spacing)

    def update_stimulus_onsets(self) -> None:
        """Draw optional guides at saved stimulus starts without changing the axes."""
        positions = []
        data = self._data
        if data is not None and self.curves and self.show_stimulus_onsets.isChecked():
            times = data["t_(s)"].to_numpy()
            positions = [
                float(times[(stimulus - 1) * self._stimulus_size])
                for stimulus in self._displayed_stimuli
            ]
        sync_vertical_guides(
            self.plot_widget, self.onset_lines, positions, color="#888888", z_value=-10
        )
