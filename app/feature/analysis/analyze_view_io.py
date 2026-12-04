from math import isfinite

import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QSplitter,
    QWidget,
)

from app.feature.analysis.display_options import AnalysisDisplayOptions
from app.feature.analysis.display_selection import (
    display_pin_numbers,
    focused_display_id,
    parse_display_selection,
    selected_stimulus_slices,
    slice_stimulus_trace,
)
from app.feature.analysis.io_recording import (
    RecordedStimulusLayout,
    StimulusPeaks,
    bounded_extrema,
)
from app.feature.analysis.io_response_plot import IOResponsePlot
from app.feature.analysis.region_selection import (
    DetectionRegionEditor,
    clear_region_guides,
    create_peak_markers,
    draw_region_guides,
)
from app.feature.analysis.trace_clipping import TraceClipping
from app.feature.analysis.trace_rendering import RecordingTrace
from app.feature.analysis.vertical_scale import (
    apply_vertical_range,
    create_analysis_trace_plot,
    set_sample_zoom_limit,
)
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.recording_metadata import recording_pin_channels
from app.shared.view_helpers import (
    Blocker,
    plot_scene,
    setup_ui_custom,
)
from app.ui.generated.analyze_io_window import Ui_AnalyzeIOWindow


class AnalyzeIOView(QWidget):
    """Display the concatenated recording as one trace for the selected pin."""

    display_selection_changed = Signal(str, str)

    def __init__(self):
        """Initialize the IO controls and the received-stimulus plot."""
        super().__init__()

        self.ui = Ui_AnalyzeIOWindow()
        self.ui.setupUi(self)
        self.display_options = AnalysisDisplayOptions(self)
        self._region_editor = DetectionRegionEditor(
            self.ui.detectionStartLineEdit,
            self.ui.detectionEndLineEdit,
            self.ui.regionErrorLabel,
        )

        self.pin_selector = QComboBox(self)
        self.pin_selector.setAccessibleName("Recording pin")
        self.ui.leftLayout.insertWidget(2, self.pin_selector)
        self.ui.channelSlider.hide()

        self.stimuli_selector = QLineEdit(self)
        self.stimuli_selector.setAccessibleName("Stimuli on display")
        self.stimuli_selector.setPlaceholderText("All stimuli")
        self.stimuli_selector.setToolTip(
            "Enter stimulus numbers or ranges, for example 1, 3-5."
        )
        self.stimuli_selector.editingFinished.connect(self._apply_stimulus_selection)
        self.stimuli_error = QLabel(self)
        self.stimuli_error.setWordWrap(True)
        self.stimuli_error.hide()
        self.ui.leftLayout.insertWidget(3, QLabel("Stimuli on display"))
        self.ui.leftLayout.insertWidget(4, self.stimuli_selector)
        self.ui.leftLayout.insertWidget(5, self.stimuli_error)

        self.recording_status = QLabel(self)
        self.recording_status.setWordWrap(True)
        status_position = self.ui.leftLayout.indexOf(self.ui.regionErrorLabel) + 1
        self.ui.leftLayout.insertWidget(status_position, self.recording_status)

        setup_ui_custom(self)

        self._trace_view_box = HorizontalViewBox()
        trace_panel, self.plot_widget, self.vertical_zoom = create_analysis_trace_plot(
            view_box=self._trace_view_box
        )
        self.response_plot = IOResponsePlot()

        plots = QSplitter(Qt.Orientation.Vertical)
        plots.setChildrenCollapsible(False)
        plots.addWidget(trace_panel)
        plots.addWidget(self.response_plot)
        plots.setSizes([280, 280])
        self.ui.rightLayout.addWidget(plots, 1)

        self.trace_clipping = TraceClipping(self, self.plot_widget)
        self.curve = RecordingTrace(self.plot_widget, self.trace_clipping)
        self.trace_clipping.changed.connect(self._update_clipping)
        self.peak_markers = create_peak_markers(self.plot_widget, self._peak_tooltip)
        self.responses = []
        self._displayed_responses = []
        self._response_peaks: list[StimulusPeaks] = []
        self._stimulus_selection = ""
        self._shared_pins = ""
        self._pin_ids: list[int] = []
        self.guide_lines = {"start": [], "lower": [], "upper": []}
        self.boundary_lines = self.guide_lines["start"]
        self._detection_region_ms: tuple[float | None, float | None] = (None, None)
        self._data: pd.DataFrame | None = None
        self._channels: list[str] = []
        self._metadata = {}
        self._pin_channels = {}
        self._recorded_layout: RecordedStimulusLayout | None = None
        self._layout_error = ""

        self.pin_selector.currentIndexChanged.connect(self._select_pin)
        self.ui.channelSlider.valueChanged.connect(self._channel_changed)
        self.vertical_zoom.zoomChanged.connect(self._apply_amplitude_range)
        self._region_editor.changed.connect(self._detection_region_changed)
        self.display_options.stimulus_onsets.toggled.connect(self.update_guide_lines)
        self.display_options.detection_bounds.toggled.connect(self.update_guide_lines)
        self.display_options.minimum.toggled.connect(self.update_peak_markers)
        self.display_options.maximum.toggled.connect(self.update_peak_markers)
        self.plot_widget.getViewBox().setMenuEnabled(False)
        self.plot_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        plot_scene(self.plot_widget).sigMouseClicked.connect(
            self._set_region_from_click
        )
        self.set_data(None)

    @staticmethod
    def _peak_tooltip(x: float, y: float, data: dict) -> str:
        """Describe the selected extreme and stimulus voltage on hover."""
        voltage = data["stimulus_voltage_v"]
        stimulus = f"{voltage:g} V" if voltage is not None else "unavailable"
        return (
            f"{data['pin']} · Stimulus {data['number']}\n"
            f"Recorded {data['kind']}: {data['voltage_v']:.6g} V\n"
            f"Time in recording: {x:.6g} s\n"
            f"Stimulation output peak: {stimulus}"
        )

    def set_data(
        self,
        data: pd.DataFrame | None,
        metadata: dict | None = None,
        config: dict | None = None,
        *,
        preserve_range: bool = False,
        refit_amplitude: bool = True,
    ) -> None:
        """Update the continuous recording, preserving the selected pin."""
        index = self.ui.channelSlider.value() - 1
        selected = self._channels[index] if self._channels else None

        self._data = data
        if refit_amplitude:
            set_sample_zoom_limit(self.plot_widget, data, metadata or {})
        self._metadata = metadata or {}
        self._pin_channels = recording_pin_channels(self._metadata)
        self._channels = (
            [column for column in data.columns if column != "t_(s)"]
            if data is not None and not data.empty and "t_(s)" in data.columns
            else []
        )
        pins, _ = display_pin_numbers(self._channels, self._pin_channels)
        self._pin_ids = [pins[column] for column in self._channels]

        # A filter refresh keeps the recording revision and does not change its sample layout.
        if not preserve_range:
            self._recorded_layout = None
            self._layout_error = ""
            if data is not None and self._channels and metadata:
                try:
                    self._recorded_layout = RecordedStimulusLayout.from_recording(
                        len(data), metadata, config or {}
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    self._layout_error = f"Peak markers unavailable: {exc}"

        # Keep the same column selected when a filter refreshes the recording.
        with Blocker(self.ui.channelSlider, self.pin_selector):
            self.ui.channelSlider.setRange(1, max(1, len(self._channels)))
            index = self._channels.index(selected) if selected in self._channels else 0
            if self._pin_ids and self._shared_pins:
                pin = focused_display_id(
                    self._shared_pins, self._pin_ids, self._pin_ids[index]
                )
                index = self._pin_ids.index(pin)
            self.ui.channelSlider.setValue(index + 1)
            self.ui.channelSlider.setEnabled(len(self._channels) > 1)

            self.pin_selector.clear()
            for column in self._channels:
                pin = self._pin_channels.get(column)
                self.pin_selector.addItem(f"Pin {pin}: {column}" if pin else column)
            self.pin_selector.setCurrentIndex(self.ui.channelSlider.value() - 1)
            self.pin_selector.setEnabled(bool(self._channels))


        if refit_amplitude and not preserve_range and data is not None and self._channels:
            self.vertical_zoom.fit_amplitude(data, self._channels, 1)

        self.plot_channel(preserve_range=preserve_range)

    def _select_pin(self, index: int) -> None:
        """Keep pin selection and the channel index synchronized."""
        if index >= 0:
            self.ui.channelSlider.setValue(index + 1)

    def _channel_changed(self, index: int) -> None:
        self.plot_channel()
        if 1 <= index <= len(self._pin_ids):
            self._shared_pins = str(self._pin_ids[index - 1])
            self.display_selection_changed.emit("pins", self._shared_pins)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        if dimension == "pins":
            self._shared_pins = text
        else:
            self._stimulus_selection = text
            self.stimuli_selector.setText(text)
            self.stimuli_error.hide()

    def _apply_stimulus_selection(self) -> None:
        """Keep the last valid selection until the new selection validates."""
        if not self.responses:
            return
        text = self.stimuli_selector.text().strip()
        try:
            parse_display_selection(
                text, (response.number for response in self.responses)
            )
        except ValueError as exc:
            self.stimuli_error.setText(str(exc))
            self.stimuli_error.show()
            return

        self.stimuli_error.hide()
        if text != self._stimulus_selection:
            self._stimulus_selection = text
            self.plot_channel()
            self.display_selection_changed.emit("stimuli", text)

    def plot_channel(self, *, preserve_range: bool = False) -> None:
        """Update the same line with all samples and refresh its peak markers."""
        self.responses = []
        self._displayed_responses = []
        self._response_peaks = []
        self.peak_markers.clear()
        self.recording_status.clear()
        self.display_options.minimum.setEnabled(False)
        self.display_options.maximum.setEnabled(False)
        self.vertical_zoom.setEnabled(bool(self._channels))

        if self._data is None or not self._channels:
            clear_region_guides(self.plot_widget, self.guide_lines)
            self.curve.clear()
            self._trace_view_box.clear_navigation()
            self.stimuli_selector.setEnabled(False)
            self.stimuli_error.hide()
            self.ui.channelLabel.setText("Channel: no data")
            self.trace_clipping.set_plot_title("No filtered recording available")
            self.response_plot.set_peaks(
                [], has_bounds=None not in self._detection_region_ms
            )
            return

        index = self.ui.channelSlider.value() - 1
        column = self._channels[index]
        with Blocker(self.pin_selector):
            self.pin_selector.setCurrentIndex(index)

        pin = self._pin_channels.get(column)
        self.ui.channelLabel.setText(
            f"Pin {pin}: {column}" if pin else f"Channel {index + 1:02d}: {column}"
        )
        self.trace_clipping.set_plot_title(
            f"Complete recording — Pin {pin}"
            if pin
            else f"Complete recording — {column}"
        )

        times = self._data["t_(s)"].to_numpy()
        samples = self._data[column].to_numpy()
        if self._recorded_layout is not None:
            self.responses = self._recorded_layout.responses(times, samples)
        else:
            self.recording_status.setText(
                self._layout_error or "All recorded samples for the selected pin."
            )
        self.stimuli_selector.setEnabled(bool(self.responses))
        if self.responses:
            chosen = parse_display_selection(
                self._stimulus_selection,
                (response.number for response in self.responses),
                strict=False,
            )
            chosen_ids = set(chosen)
            self._displayed_responses = [
                response for response in self.responses if response.number in chosen_ids
            ]
            if self._stimulus_selection:
                slices = selected_stimulus_slices(
                    len(times), len(self.responses[0].samples_v), chosen
                )
                times = slice_stimulus_trace(times, slices, repeat_last_at_gap=True)
                samples = slice_stimulus_trace(samples, slices)
        else:
            self.stimuli_error.hide()
        self.curve.set_samples(times, samples)

        if self._displayed_responses:
            self.display_options.minimum.setEnabled(True)
            self.display_options.maximum.setEnabled(True)
            self.recording_status.setText(
                f"Showing {len(self._displayed_responses)} of {len(self.responses)} stimuli. "
                "Min: cyan; Max: orange. "
                "Hover over a marker to read its voltage. Tied extremes use their first occurrence."
            )
            if self._metadata.get("device_name") == "SyntheticDAQ":
                self.recording_status.setText(
                    self.recording_status.text() + " Synthetic signals: test recording."
                )
        elif self.responses:
            self.recording_status.setText(
                "No selected stimuli in this recording. Clear the selection to show all."
            )

        self.update_guide_lines()
        self._refresh_response_peaks(preserve_range=preserve_range)
        if not preserve_range:
            self._fit_timeframe()
            self._apply_amplitude_range()

    def _fit_timeframe(self) -> None:
        """Fit the original timeline from the first selected trial to the last."""
        if self._displayed_responses:
            first = self._displayed_responses[0]
            last = self._displayed_responses[-1]
            start_s = float(first.times_s[0])
            end_s = float(last.times_s[-1])
            if len(self._displayed_responses) == last.number - first.number + 1:
                # Contiguous selections include the final sample's full interval.
                end_s += 1 / self._metadata["sample_rate_hz"]
            if isfinite(start_s) and isfinite(end_s) and start_s < end_s:
                self._trace_view_box.fit_x(start_s, end_s)
                return

        if self.responses and not self._displayed_responses:
            self._trace_view_box.clear_navigation()
        else:
            self._trace_view_box.fit_data()

    def _apply_detection_region(self) -> None:
        """Validate region edits through the shared editor."""
        self._region_editor.apply()

    def _detection_region_changed(self) -> None:
        """Refresh extrema and guides without changing trace data or zoom."""
        self._detection_region_ms = self._region_editor.bounds_ms
        self.update_guide_lines()
        self._refresh_response_peaks()

    def _refresh_response_peaks(self, *, preserve_range: bool = False) -> None:
        self._response_peaks = [
            StimulusPeaks(
                response, bounded_extrema(response, self._detection_region_ms)
            )
            for response in self._displayed_responses
        ]
        self.update_peak_markers()
        self.response_plot.set_peaks(
            self._response_peaks,
            has_bounds=None not in self._detection_region_ms,
            preserve_range=preserve_range,
        )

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
            not self._displayed_responses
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

    def _apply_amplitude_range(self, *_args) -> None:
        """Apply the selected centered voltage span without shifting raw data."""
        amplitude = self.vertical_zoom.visible_amplitude
        apply_vertical_range(self.plot_widget, amplitude, 1)

    def _update_clipping(self) -> None:
        self.curve.update_clipping()
        self.update_peak_markers()

    def update_peak_markers(self) -> None:
        """Show the selected extremes without changing the trace or plot zoom."""
        self.peak_markers.clear()
        if not self._displayed_responses:
            return
        column = self._channels[self.ui.channelSlider.value() - 1]
        pin = self._pin_channels.get(column)
        selected = {
            "min": self.display_options.minimum.isChecked(),
            "max": self.display_options.maximum.isChecked(),
        }
        markers = []
        for measurement in self._response_peaks:
            response = measurement.response
            for kind, (time_s, voltage_v) in measurement.extrema.items():
                if selected[kind]:
                    markers.append(
                        {
                            "pos": (time_s, self.trace_clipping.clip_voltage(voltage_v)),
                            "brush": pg.mkBrush("cyan" if kind == "min" else "orange"),
                            "pen": pg.mkPen("k"),
                            "data": {
                                "kind": "minimum" if kind == "min" else "maximum",
                                "number": response.number,
                                "pin": f"Pin {pin}" if pin else column,
                                "voltage_v": voltage_v,
                                "stimulus_voltage_v": response.stimulus_voltage_v,
                            },
                        }
                    )
        self.peak_markers.setData(markers)
