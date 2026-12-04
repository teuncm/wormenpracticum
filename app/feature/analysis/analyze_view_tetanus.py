import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from app.feature.analysis.display_options import AnalysisDisplayOptions
from app.feature.analysis.io_recording import (
    StimulusResponse,
    split_stimulus_responses,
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
from app.feature.analysis.trace_clipping import TraceClipping
from app.feature.analysis.trace_rendering import RecordingTraceStack
from app.feature.analysis.vertical_scale import (
    apply_vertical_range,
    create_analysis_trace_plot,
    position_stacked_traces,
    set_sample_zoom_limit,
    vertical_pin_layout,
)
from app.shared.recording_metadata import recording_pin_channels
from app.shared.view_helpers import (
    plot_scene,
    setup_ui_custom,
)
from app.ui.generated.analyze_tetanus_window import Ui_AnalyzeTetanusWindow


class AnalyzeTetanusView(QWidget):
    """Display one complete recording across every pin for manual comparison."""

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

        setup_ui_custom(self)
        frame, self.plot_widget, self.vertical_zoom = create_analysis_trace_plot()
        self.trace_clipping = TraceClipping(self, self.plot_widget)
        self.trace_clipping.changed.connect(self._update_clipping)
        self.ui.rightLayout.addWidget(frame)
        self.plot_widget.setMouseEnabled(x=True, y=True)
        self.peak_markers = create_peak_markers(self.plot_widget, self._peak_tooltip)
        self._trace_stack = RecordingTraceStack(self.plot_widget, self.trace_clipping)
        self.curves = self._trace_stack.curves
        self.pin_labels = self._trace_stack.labels
        self._data = None
        self._channels = []
        self._metadata = {}
        self._responses = []
        self._pin_responses: list[tuple[StimulusResponse, str, int]] = []
        self._extrema: list[PinExtremum] = []
        self._offsets: list[float] = []
        self._marker_error = ""
        self.guide_lines = {"start": [], "lower": [], "upper": []}
        self._detection_region_ms: tuple[float | None, float | None] = (None, None)
        self.vertical_zoom.zoomChanged.connect(self._update_vertical_scale)
        self.display_options.minimum.toggled.connect(self.update_peak_markers)
        self.display_options.maximum.toggled.connect(self.update_peak_markers)
        self._region_editor.changed.connect(self._detection_region_changed)
        self.display_options.stimulus_onsets.toggled.connect(self.update_guide_lines)
        self.display_options.detection_bounds.toggled.connect(self.update_guide_lines)
        self.plot_widget.getViewBox().setMenuEnabled(False)
        self.plot_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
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
        if refit_amplitude:
            set_sample_zoom_limit(self.plot_widget, data, metadata or {})
        self._metadata = metadata or {}
        self._channels = []
        self._responses = []
        self._marker_error = ""

        if data is not None and not data.empty and "t_(s)" in data:
            mapping = recording_pin_channels(self._metadata)
            self._channels = [column for column in data if column != "t_(s)"]
            column_order = {
                column: rank + 1 for rank, column in enumerate(self._channels)
            }
            self._channels.sort(
                key=lambda column: mapping.get(column, column_order[column])
            )
            if self._channels:
                try:
                    self._responses = split_stimulus_responses(
                        data, self._channels[0], self._metadata, config or {}
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    self._marker_error = f"Min/max detection unavailable: {exc}"

        if refit_amplitude and not preserve_range and data is not None and self._channels:
            self.vertical_zoom.fit_amplitude(data, self._channels, len(self._channels))

        self.plot_recording(preserve_range=preserve_range)

    def plot_recording(self, *, preserve_range: bool = False) -> None:
        """Read each complete pin column directly and add a display-only offset."""
        self._pin_responses = []
        self.vertical_zoom.setEnabled(bool(self._channels))

        self.display_options.minimum.setEnabled(bool(self._responses))
        self.display_options.maximum.setEnabled(bool(self._responses))
        data = self._data
        if data is None or not self._channels:
            self._trace_stack.clear()
            self._extrema.clear()
            self._offsets.clear()
            self.peak_markers.clear()
            clear_region_guides(self.plot_widget, self.guide_lines)
            self.trace_clipping.set_plot_title("No recording available")
            self.ui.recordingStatusLabel.setText(
                "Load a recording to compare responses across all pins."
            )
            return
        times = data["t_(s)"].to_numpy()
        mapping = recording_pin_channels(self._metadata)
        pins = tuple(
            f"Pin {mapping[column]}" if column in mapping else column
            for column in self._channels
        )
        self._trace_stack.prepare(pins, float(times[0]), reuse=preserve_range)
        for rank, (column, pin, trace) in enumerate(
            zip(self._channels, pins, self.curves, strict=True)
        ):
            samples = data[column].to_numpy()
            trace.set_samples(times, samples)
            # Segment only for detection; the plotted line remains the entire CSV column.
            for step, template in enumerate(self._responses):
                size = len(template.samples_v)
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
        self._update_vertical_scale(fit_axis=not preserve_range)
        self.update_guide_lines()
        self.trace_clipping.set_plot_title("Complete recording — all pins")
        if not preserve_range:
            duration = max(float(times[-1] - times[0]), 1e-6)
            self.plot_widget.getViewBox().setXRange(
                float(times[0]) - duration * 0.1, float(times[-1]), padding=0.02
            )

    def _update_clipping(self) -> None:
        for trace in self.curves:
            trace.update_clipping()
        self.update_peak_markers()

    def _update_vertical_scale(self, *_args, fit_axis: bool = True) -> None:
        """Apply vertical zoom using the existing traces and measured extrema."""
        if not self.curves:
            return

        amplitude = self.vertical_zoom.visible_amplitude
        count = len(self.curves)
        spacing, self._offsets = vertical_pin_layout(amplitude, count)
        position_stacked_traces(self.curves, self.pin_labels, self._offsets)
        if fit_axis:
            apply_vertical_range(self.plot_widget, amplitude, count)
        self.trace_clipping.set_pin_layout(count, spacing)
        self.update_peak_markers()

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
            self._offsets,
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
        self.update_peak_markers()
        self.update_guide_lines()

    def _local_stimulus_time(self, timestamp: float) -> float | None:
        """Map a full recording timestamp to a stimulus-local time."""
        for response in self._responses:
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
            or not self._responses
            or not isinstance(rate, (int, float))
            or rate <= 0
        ):
            clear_region_guides(self.plot_widget, self.guide_lines)
            return
        draw_region_guides(
            self.plot_widget,
            self.guide_lines,
            self._responses,
            self._detection_region_ms,
            show_onsets=self.display_options.stimulus_onsets.isChecked(),
            show_bounds=self.display_options.detection_bounds.isChecked(),
            sample_rate_hz=rate,
        )
