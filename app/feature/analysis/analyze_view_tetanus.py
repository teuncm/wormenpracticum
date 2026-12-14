from functools import partial

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QSplitter, QWidget

from app.feature.analysis.display_options import AnalysisDisplayOptions
from app.feature.analysis.display_selection import (
    display_pin_numbers,
    selected_stimulus_slices,
    slice_stimulus_trace,
)
from app.feature.analysis.io_recording import (
    StimulusResponse,
    split_stimulus_responses,
)
from app.feature.analysis.range_selection_editor import (
    RangeSelectionEditor,
    bind_range_errors,
)
from app.feature.analysis.region_selection import (
    DetectionRegionEditor,
    PinExtremum,
    clear_region_guides,
    create_peak_markers,
    draw_pin_extrema,
    draw_region_guides,
    measure_pin_extrema,
)
from app.feature.analysis.tetanus_response_plot import TetanusResponsePlot
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.recording_metadata import recording_pin_channels
from app.shared.view_helpers import (
    plot_scene,
    setup_ui_custom,
)
from app.ui.generated.analyze_tetanus_window import Ui_AnalyzeTetanusWindow


class AnalyzeTetanusView(QWidget):
    """Compare selected pins and stimuli on the recording timeline."""

    display_selection_changed = Signal(str, str)

    def __init__(self):
        super().__init__()

        self.ui = Ui_AnalyzeTetanusWindow()
        self.ui.setupUi(self)
        self.display_options = AnalysisDisplayOptions(self)
        self._region_editor = DetectionRegionEditor(
            self.ui.detectionStartLineEdit,
            self.ui.detectionEndLineEdit,
            self.ui.regionErrorLabel,
        )

        self.pins_selector = QLineEdit()
        self.stimuli_selector = QLineEdit()
        self._selections = {
            "pins": RangeSelectionEditor(self.pins_selector),
            "stimuli": RangeSelectionEditor(self.stimuli_selector),
        }
        self._selection_error = QLabel()
        self._selection_error.setWordWrap(True)
        selectors = QFormLayout()
        for dimension, edit in (
            ("pins", self.pins_selector), ("stimuli", self.stimuli_selector)
        ):
            edit.setPlaceholderText("All (e.g. 1,3,5-8)")
            self._selections[dimension].changed.connect(
                partial(self._selection_changed, dimension)
            )
            selectors.addRow(f"{dimension.capitalize()} on display", edit)
        bind_range_errors(self._selection_error, *self._selections.values())
        selectors.addRow(self._selection_error)
        self.ui.leftLayout.insertLayout(1, selectors)

        setup_ui_custom(self)
        self.trace_panel = AnalysisTracePanel(self)
        self.plot_widget = self.trace_panel.plot
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping
        self.response_plot = TetanusResponsePlot()

        plots = QSplitter(Qt.Orientation.Vertical)
        plots.setObjectName("tetanusPlotSplitter")
        plots.setChildrenCollapsible(False)
        plots.addWidget(self.trace_panel.frame)
        plots.addWidget(self.response_plot)
        plots.setSizes([280, 240])
        self.ui.rightLayout.addWidget(plots, 1)

        self.peak_markers = create_peak_markers(self.plot_widget, self._peak_tooltip)
        self.curves = self.trace_panel.stack.curves
        self.pin_labels = self.trace_panel.stack.labels
        self._data = None
        self._channels = []
        self._pin_numbers: dict[str, int] = {}
        self._metadata = {}
        self._responses = []
        self._displayed_responses = []
        self._pin_responses: list[tuple[StimulusResponse, str, int]] = []
        self._extrema: list[PinExtremum] = []
        self._marker_error = ""
        self.guide_lines = {"start": [], "lower": [], "upper": []}
        self._detection_region_ms: tuple[float | None, float | None] = (None, None)
        self.trace_panel.scale_changed.connect(self._update_voltage_status)
        self.trace_clipping.changed.connect(self.update_peak_markers)
        self.display_options.minimum.toggled.connect(self.update_peak_markers)
        self.display_options.maximum.toggled.connect(self.update_peak_markers)
        self._region_editor.changed.connect(self._detection_region_changed)
        self.display_options.stimulus_onsets.toggled.connect(self.update_guide_lines)
        self.display_options.detection_bounds.toggled.connect(self.update_guide_lines)
        plot_scene(self.plot_widget).sigMouseClicked.connect(
            self._set_region_from_click
        )
        self.set_data(None)

    def set_data(
        self,
        data: pd.DataFrame | None,
        metadata: dict | None = None,
        config: dict | None = None,
        *,
        preserve_range: bool = False,
        refit_amplitude: bool = True,
    ) -> None:
        """Replace the current recording and use its saved boundaries for detection."""
        self._data = data
        self._metadata = metadata or {}
        self._channels = []
        self._pin_numbers = {}
        self._responses = []
        self._marker_error = ""

        if data is not None and not data.empty and "t_(s)" in data:
            mapping = recording_pin_channels(self._metadata)
            self._channels = [column for column in data if column != "t_(s)"]
            self._pin_numbers, _ = display_pin_numbers(self._channels, mapping)
            self._channels.sort(key=self._pin_numbers.__getitem__)
            if self._channels:
                try:
                    self._responses = split_stimulus_responses(
                        data, self._channels[0], self._metadata, config or {}
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    self._marker_error = f"Min/max detection unavailable: {exc}"

        self.trace_panel.configure_recording(
            data, metadata or {}, self._channels,
            refit_amplitude=refit_amplitude, preserve_range=preserve_range,
        )

        self._selections["pins"].set_available(self._pin_numbers.values())
        self._selections["stimuli"].set_available(
            response.number for response in self._responses
        )
        self.plot_recording(preserve_range=preserve_range)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a validated selection without sending it back to the other tabs."""
        self._selections[dimension].receive(text)

    def _selection_changed(self, dimension: str, text: str) -> None:
        self.plot_recording(preserve_x=dimension == "pins")
        self.display_selection_changed.emit(dimension, text)

    def plot_recording(self, *, preserve_range: bool = False, preserve_x: bool = False) -> None:
        """Draw selected traces and measure only the visible response windows."""
        self._pin_responses = []
        pins = set(self._selections["pins"].selected())
        channels = [
            column for column in self._channels if self._pin_numbers[column] in pins
        ]
        stimuli = self._selections["stimuli"].selected()
        self._displayed_responses = [self._responses[number - 1] for number in stimuli]
        show_traces = bool(channels) and (bool(stimuli) or not self._responses)
        self.vertical_zoom.setEnabled(show_traces)

        self.display_options.minimum.setEnabled(show_traces and bool(stimuli))
        self.display_options.maximum.setEnabled(show_traces and bool(stimuli))
        data = self._data
        if data is None or not show_traces:
            self.trace_panel.view_box.clear_navigation()
            self.trace_panel.stack.clear()
            self._extrema.clear()
            self.response_plot.set_peaks(self._extrema)
            self.trace_panel.offsets.clear()
            self.peak_markers.clear()
            clear_region_guides(self.plot_widget, self.guide_lines)
            self.trace_clipping.set_plot_title(
                "No selected traces" if self._channels else "No recording available"
            )
            self.ui.recordingStatusLabel.setText(
                "Choose available pins and stimuli."
                if self._channels
                else "Load a recording to compare responses across all pins."
            )
            return
        times = data["t_(s)"].to_numpy()
        size = len(self._responses[0].samples_v) if self._responses else len(times)
        slices = (
            selected_stimulus_slices(len(times), size, stimuli)
            if self._responses
            else [slice(None)]
        )
        trace_times = slice_stimulus_trace(times, slices, repeat_last_at_gap=True)
        pin_labels = tuple(f"Pin {self._pin_numbers[column]}" for column in channels)
        first_time = float(trace_times[0])
        self.trace_panel.stack.prepare(pin_labels, first_time, reuse=preserve_range)
        for rank, (column, pin, trace) in enumerate(
            zip(channels, pin_labels, self.curves, strict=True)
        ):
            samples = data[column].to_numpy()
            trace.set_samples(trace_times, slice_stimulus_trace(samples, slices))
            for template in self._displayed_responses:
                step = template.number - 1
                response = StimulusResponse(
                    template.number,
                    template.times_s,
                    samples[step * size : (step + 1) * size],
                    template.stimulus_voltage_v,
                )
                self._pin_responses.append((response, pin, rank))

        self._extrema = measure_pin_extrema(
            self._pin_responses, self._detection_region_ms
        )
        self.response_plot.set_peaks(self._extrema, preserve_range=preserve_range)
        self.trace_panel.update_vertical_scale(fit_axis=not preserve_range)
        self.update_guide_lines()
        self.trace_clipping.set_plot_title(
            "Complete recording — all pins"
            if len(channels) == len(self._channels) and len(stimuli) == len(self._responses)
            else "Selected recording traces"
        )
        last_time = float(trace_times[-1])
        if self._responses:
            last_time += 1 / self._metadata["sample_rate_hz"]
        self.trace_panel.fit_timeline(
            first_time, last_time, preserve_x=preserve_range or preserve_x
        )

    def _update_voltage_status(self) -> None:
        self.update_peak_markers()
        spacing = self.trace_panel.spacing
        reference = self.pin_labels[0].toPlainText()
        status = (
            f"Voltage axis refers to {reference}. "
            f"Each next pin is shifted up by {spacing:g} V. "
            "Min: cyan; Max: orange. Hover for measured voltage and time."
        )
        if self._marker_error:
            status += f" {self._marker_error}"
        self.ui.recordingStatusLabel.setText(status)

    @staticmethod
    def _peak_tooltip(x: float, y: float, data: dict) -> str:
        """Show stimulus identity and measured values without the display offset."""
        return (
            f"{data['pin']} · Stimulus {data['number']}\n"
            f"Recorded {data['kind']}: {data['voltage_v']:.6g} V\n"
            f"Time in recording: {x:.6g} s"
        )

    def update_peak_markers(self) -> None:
        """Mark selected first extrema per stimulus per pin without resetting zoom."""
        draw_pin_extrema(
            self.peak_markers,
            self._extrema,
            self.trace_panel.offsets,
            show_min=self.display_options.minimum.isChecked(),
            show_max=self.display_options.maximum.isChecked(),
            display_voltage=self.trace_clipping.clip_voltage,
        )

    def _apply_detection_region(self) -> None:
        """Validate region edits through the shared editor."""
        self._region_editor.apply()

    def _detection_region_changed(self) -> None:
        """Refresh extrema and guides without changing trace data or zoom."""
        self._detection_region_ms = self._region_editor.bounds_ms
        self._extrema = measure_pin_extrema(
            self._pin_responses, self._detection_region_ms
        )
        self.response_plot.set_peaks(self._extrema)
        self.update_peak_markers()
        self.update_guide_lines()

    def _local_stimulus_time(self, timestamp: float) -> float | None:
        """Map a full recording timestamp to a stimulus-local time."""
        for response in self._displayed_responses:
            if response.times_s[0] <= timestamp <= response.times_s[-1]:
                return timestamp - float(response.times_s[0])
        return None

    def _set_region_from_click(self, event) -> None:
        self._region_editor.set_bound_from_click(
            event, self.plot_widget.getViewBox(), self._local_stimulus_time
        )

    def update_guide_lines(self) -> None:
        """Draw optional stimulus starts and local-time bounds for all responses."""
        rate = self._metadata.get("sample_rate_hz")
        if (
            not self.curves
            or not self._displayed_responses
            or not isinstance(rate, (int, float))
            or rate <= 0
        ):
            clear_region_guides(self.plot_widget, self.guide_lines)
            return
        draw_region_guides(
            self.plot_widget,
            self.guide_lines,
            self._displayed_responses,
            self._detection_region_ms,
            show_onsets=self.display_options.stimulus_onsets.isChecked(),
            show_bounds=self.display_options.detection_bounds.isChecked(),
            sample_rate_hz=rate,
        )
