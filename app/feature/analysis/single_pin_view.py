from math import isfinite

import pandas as pd
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QWidget,
)

from app.feature.analysis.analysis_names import Analysis, Dimension, DisplayOption
from app.feature.analysis.display_options import AnalysisDisplayOptions
from app.feature.analysis.display_selection import (
    selected_stimulus_slices,
    slice_stimulus_trace,
)
from app.feature.analysis.measurement_selector import MeasurementSelector
from app.feature.analysis.range_selection_editor import (
    RangeSelectionEditor,
    bind_range_errors,
    insert_selection_form,
)
from app.feature.analysis.recording_layout import RecordingLayout
from app.feature.analysis.recording_view import RecordingView
from app.feature.analysis.region_selection import (
    DetectionRegionEditor,
    clear_region_guides,
    create_peak_markers,
    draw_region_guides,
    set_extremum_markers,
)
from app.feature.analysis.stimulus_peaks import (
    StimulusPeaks,
    bounded_extrema,
)
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.recorded_setup import RecordedSetup
from app.shared.view_helpers import (
    Blocker,
    plot_scene,
    set_optional_text,
    setup_ui_custom,
)
from app.ui.generated.analyze_io_window import Ui_AnalyzeIOWindow
from app.ui.generated.analyze_tetanus_window import Ui_AnalyzeTetanusWindow


class SinglePinAnalysisView(RecordingView):
    """Display the concatenated recording as one trace for the selected pin."""

    focus_dimension = Dimension.PINS

    def __init__(self, ui: Ui_AnalyzeIOWindow | Ui_AnalyzeTetanusWindow, analysis: Analysis):
        super().__init__()

        self.ui = ui
        self.ui.setupUi(self)
        self.display_options = AnalysisDisplayOptions(self)
        self.region_editor = DetectionRegionEditor(
            self.ui.detectionStartLineEdit,
            self.ui.detectionEndLineEdit,
            self.ui.regionErrorLabel,
        )

        self.pin_selector = QComboBox(self)
        self.pin_selector.setAccessibleName("Recording pin")

        self.stimuli_selector = QLineEdit(self)
        self.stimuli_selector.setAccessibleName("Stimuli on display")
        self.stimuli_selector.setPlaceholderText("All")
        self.stimuli_selector.setToolTip(
            "Enter stimulus numbers or ranges, for example 1, 3-5."
        )
        self._stimulus_selection = RangeSelectionEditor(self.stimuli_selector)
        self._stimulus_selection.changed.connect(self._stimulus_selection_changed)
        self.stimuli_error = QLabel(self)
        self.stimuli_error.setWordWrap(True)
        bind_range_errors(self.stimuli_error, self._stimulus_selection, hide_when_empty=True)
        selectors = insert_selection_form(
            self.ui.leftLayout, self.pin_selector, self.stimuli_selector,
            form=self.ui.selectionLayout,
        )
        selectors.insertRow(2, self.stimuli_error)
        self.measurement_selector = MeasurementSelector(selectors, analysis)
        self.measurement_selector.changed.connect(
            lambda: self._update_response_plot(preserve_range=False)
        )

        self.recording_status = self.ui.recordingStatusLabel

        setup_ui_custom(self)

        self.trace_panel = AnalysisTracePanel(self, stacked=False)
        self.plot_widget = self.trace_panel.plot
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping

        self.curve = self.trace_panel.stack.curves[0]
        self.peak_markers = create_peak_markers(self.plot_widget, self._peak_tooltip)
        self.responses = []
        self._displayed_responses = []
        self._response_peaks: list[StimulusPeaks] = []
        self.focused_pin: int | None = None
        self._pin_ids: list[int] = []
        self.guide_lines = {"start": [], "lower": [], "upper": []}
        self.boundary_lines = self.guide_lines["start"]
        self._data: pd.DataFrame | None = None
        self._channels: tuple[str, ...] = ()
        self._pin_channels = {}
        self._recorded_layout: RecordingLayout | None = None
        self._layout_error = ""

        self.pin_selector.currentIndexChanged.connect(self._select_pin)
        self.trace_clipping.changed.connect(self.update_peak_markers)
        self.region_editor.changed.connect(self.refresh_measurements)
        self.region_editor.changed.connect(self.update_guides)
        self.display_options.stimulus_onsets.toggled.connect(self.update_guides)
        self.display_options.detection_bounds.toggled.connect(self.update_guides)
        self.display_options.detection_lines.toggled.connect(self.update_guides)
        self.display_options.minimum.toggled.connect(self.update_peak_markers)
        self.display_options.maximum.toggled.connect(self.update_peak_markers)
        plot_scene(self.plot_widget).sigMouseClicked.connect(
            self._set_region_from_click
        )


    def tab_actions(self) -> dict[DisplayOption, QAction]:
        return self.display_options.by_name

    def set_focus(self, number: int | None) -> None:
        self.focused_pin = number

    def _setup_plots(self, response_plot: QWidget, splitter_name: str) -> None:
        """Place the analysis-specific response below the shared recording trace."""
        self.plot_splitter = self.trace_panel.split_with(response_plot, splitter_name)
        self.ui.rightLayout.addWidget(self.plot_splitter, 1)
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
        setup: RecordedSetup | dict | None = None,
        *,
        preserve_range: bool = False,
        preserve_x: bool = False,
        refit_amplitude: bool = True,
        layout: RecordingLayout | None = None,
    ) -> None:
        """Update the continuous recording, preserving the selected pin."""
        index = self.pin_selector.currentIndex()
        selected = self._channels[index] if self._channels else None

        self._data = data
        layout = layout or RecordingLayout.from_recording(data, metadata or {}, setup)
        if layout is self._recorded_layout and preserve_range:
            self.plot_channel(preserve_range=True)
            return

        self._pin_channels = layout.pin_channels
        self._channels = layout.channels
        self._pin_ids = [layout.pin_numbers[column] for column in self._channels]
        self._recorded_layout = layout
        self._layout_error = ""

        # Keep the same column selected when a filter refreshes the recording.
        with Blocker(self.pin_selector):
            index = self._channels.index(selected) if selected in self._channels else 0
            if self.focused_pin is not None and self.focused_pin in self._pin_ids:
                index = self._pin_ids.index(self.focused_pin)

            self.pin_selector.clear()
            for column in self._channels:
                pin = self._pin_channels.get(column)
                label = f"Pin {pin}" if pin else f"Channel {layout.pin_numbers[column]:02d}"
                self.pin_selector.addItem(f"{label}: {column}")
            self.pin_selector.setCurrentIndex(index)
            self.pin_selector.setEnabled(len(self._channels) > 1)

        self.trace_panel.configure_recording(
            data, layout.sample_rate_hz, self._channels,
            refit_amplitude=refit_amplitude, preserve_range=preserve_range,
        )

        self.plot_channel(preserve_range=preserve_range, preserve_x=preserve_x)

    def _select_pin(self, index: int) -> None:
        """Publish only explicit pin changes, never a synchronized selection."""
        if index < 0:
            return

        self.focused_pin = self._pin_ids[index]
        self.display_selection_changed.emit(Dimension.PINS, str(self.focused_pin))
        self.plot_channel(preserve_x=True)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        if dimension == Dimension.STIMULI:
            self._stimulus_selection.receive(text)

    def _stimulus_selection_changed(self, text: str) -> None:
        self.display_selection_changed.emit(Dimension.STIMULI, text)
        self.plot_channel()

    @property
    def selected_pin(self) -> int | None:
        index = self.pin_selector.currentIndex()
        if 0 <= index < len(self._channels):
            return self._pin_channels.get(self._channels[index])
        return None

    def plot_channel(self, *, preserve_range: bool = False, preserve_x: bool = False) -> None:
        """Update the same line with all samples and refresh its peak markers."""
        self.responses = []
        self._displayed_responses = []
        self._response_peaks = []
        self.trace_panel.cursor.hide()
        self.vertical_zoom.setEnabled(bool(self._channels))

        if self._data is None or not self._channels:
            clear_region_guides(self.plot_widget, self.guide_lines)
            self.peak_markers.clear()
            self.curve.clear()
            self.trace_panel.stack.clear_overlay_window()
            self.trace_panel.view_box.clear_navigation()
            self._stimulus_selection.set_available(())
            set_optional_text(self.recording_status, "")
            self.trace_clipping.set_plot_title("No filtered recording available")
            self._update_response_plot(preserve_range=False)
            return

        column = self._channels[self.pin_selector.currentIndex()]
        pin = self.selected_pin
        self.trace_panel.pin_label = f"Pin {pin}" if pin else column
        self.trace_clipping.set_plot_title(
            f"Complete recording — Pin {pin}"
            if pin
            else f"Complete recording — {column}"
        )

        times = self._data["t_(s)"].to_numpy()
        slices = [slice(None)]
        samples = self._data[column].to_numpy()
        if self._recorded_layout is not None:
            try:
                self.responses = self._recorded_layout.responses(times, samples)
            except (ValueError, TypeError, KeyError) as exc:
                self._layout_error = f"Peak markers unavailable: {exc}"
        self._stimulus_selection.set_available(response.number for response in self.responses)
        if self.responses:
            chosen = self._stimulus_selection.selected()
            chosen_ids = set(chosen)
            self._displayed_responses = [
                response for response in self.responses if response.number in chosen_ids
            ]
            if self._stimulus_selection.text and self._recorded_layout is not None:
                slices = selected_stimulus_slices(
                    self._recorded_layout.boundaries, chosen
                )
                times = slice_stimulus_trace(times, slices, repeat_last_at_gap=True)
                samples = slice_stimulus_trace(samples, slices)
        self.curve.set_samples(times, samples)
        self.trace_panel.stack.set_overlay_window(times, [column], slices)

        message = self._layout_error
        if self.responses and not self._displayed_responses:
            message = "No selected stimuli in this recording."
        set_optional_text(self.recording_status, message)

        self.update_guides()
        self.refresh_measurements(preserve_range=preserve_range or preserve_x)
        if not preserve_range:
            if not preserve_x or not self.trace_panel.view_box.mouseEnabled()[0]:
                self._fit_timeframe()
            self.trace_panel.update_vertical_scale()

    def _fit_timeframe(self) -> None:
        """Fit the original timeline from the first selected trial to the last."""
        if self._displayed_responses:
            first = self._displayed_responses[0]
            last = self._displayed_responses[-1]
            start_s = first.start_s
            end_s = float(last.times_s[-1])
            if self._recorded_layout is not None and self._recorded_layout.step_duration_s is not None:
                end_s = last.start_s + self._recorded_layout.step_duration_s
            elif len(self._displayed_responses) == last.number - first.number + 1:
                # Contiguous selections include the final sample's full interval.
                end_s += 1 / self._recorded_layout.sample_rate_hz
            if isfinite(start_s) and isfinite(end_s) and start_s < end_s:
                self.trace_panel.fit_timeline(start_s, end_s)
                return

        if self.responses and not self._displayed_responses:
            self.trace_panel.view_box.clear_navigation()
        else:
            self.trace_panel.view_box.fit_data()

    def refresh_measurements(self, *, preserve_range: bool = False) -> None:
        """Recompute bounded extrema and update both plots from the same measurements."""
        responses = self._displayed_responses if self.region_editor.can_detect else ()
        self._response_peaks = [
            StimulusPeaks(
                response, bounded_extrema(response, self.region_editor.guide_bounds_ms)
            )
            for response in responses
        ]
        self.update_peak_markers()
        self._update_response_plot(preserve_range=preserve_range)

    def _update_response_plot(self, *, preserve_range: bool) -> None:
        """Render the measured extrema using the analysis-specific x axis."""
        raise NotImplementedError

    def _local_stimulus_time(self, timestamp: float) -> float | None:
        """Map a full recording timestamp to a stimulus-local time."""
        for response in self._displayed_responses:
            if response.start_s <= timestamp <= response.times_s[-1]:
                return timestamp - response.start_s
        return None

    def _set_region_from_click(self, event) -> None:
        self.region_editor.set_bound_from_click(
            event, self.plot_widget.getViewBox(), self._local_stimulus_time
        )

    def update_guides(self) -> None:
        """Draw optional stimulus starts and local-time bounds for all responses."""
        layout = self._recorded_layout
        rate = layout.sample_rate_hz if layout is not None else None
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
            self.region_editor.guide_bounds_ms,
            show_onsets=self.display_options.stimulus_onsets.isChecked(),
            show_markers=self.display_options.detection_bounds.isChecked(),
            show_lines=self.display_options.detection_lines.isChecked(),
            sample_rate_hz=rate,
        )

    def update_peak_markers(self) -> None:
        """Show the selected extremes without changing the trace or plot zoom."""
        if self._data is None:
            return

        self.peak_markers.clear()
        if not self._displayed_responses:
            return
        column = self._channels[self.pin_selector.currentIndex()]
        pin = self.selected_pin
        selected = {
            "min": self.display_options.minimum.isChecked(),
            "max": self.display_options.maximum.isChecked(),
        }
        label = f"Pin {pin}" if pin else column
        clip = self.trace_clipping.clip_voltage
        kinds, times, heights, data = [], [], [], []
        for measurement in self._response_peaks:
            response = measurement.response
            for kind, (time_s, voltage_v) in measurement.extrema.items():
                if selected[kind]:
                    kinds.append(kind)
                    times.append(time_s)
                    heights.append(clip(voltage_v))
                    data.append(
                        {
                            "kind": "minimum" if kind == "min" else "maximum",
                            "number": response.number,
                            "pin": label,
                            "voltage_v": voltage_v,
                            "stimulus_voltage_v": response.stimulus_voltage_v,
                        }
                    )
        set_extremum_markers(self.peak_markers, kinds, times, heights, data)
