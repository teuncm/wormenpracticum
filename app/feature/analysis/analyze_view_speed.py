import pandas as pd
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from app.feature.analysis.analysis_names import Analysis, Dimension, DisplayOption
from app.feature.analysis.display_options import AnalysisDisplayOptions
from app.feature.analysis.measurement_selector import MeasurementSelector
from app.feature.analysis.range_selection_editor import (
    RangeSelectionEditor,
    bind_range_errors,
    insert_selection_form,
)
from app.feature.analysis.recording_layout import RecordingLayout, StimulusResponse
from app.feature.analysis.recording_view import RecordingView
from app.feature.analysis.region_selection import (
    DetectionRegionEditor,
    PinExtremum,
    clear_region_guides,
    create_peak_markers,
    draw_pin_extrema,
    draw_region_guides,
    measure_pin_extrema,
)
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.constants import DEFAULT_PIN_SPACING_MM
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.recorded_setup import RecordedSetup
from app.shared.view_helpers import (
    Blocker,
    create_plot_widget,
    create_result_points,
    plot_scene,
    set_optional_text,
    setup_ui_custom,
)
from app.ui.generated.analyze_speed_window import Ui_AnalyzeSpeedWindow


class AnalyzeSpeedView(RecordingView):
    """Compare one stimulus across physical pins with a shared voltage scale."""

    focus_dimension = Dimension.STIMULI

    def __init__(self):
        super().__init__()

        self.ui = Ui_AnalyzeSpeedWindow()
        self.ui.setupUi(self)
        self.display_options = AnalysisDisplayOptions(self)
        self.region_editor = DetectionRegionEditor(
            self.ui.detectionStartLineEdit,
            self.ui.detectionEndLineEdit,
            self.ui.regionErrorLabel,
        )

        self._preferred_spacing_mm = self._pin_spacing_mm = DEFAULT_PIN_SPACING_MM
        self.pins_selector = QLineEdit(self)
        self.pins_selector.setPlaceholderText("All")
        self.pins_selector.setAccessibleName("Pins on display")
        self.pins_selector.setToolTip(
            "Enter pin numbers or ranges, for example 1, 3-5."
        )
        self._pin_selection = RangeSelectionEditor(self.pins_selector)
        self._pin_selection.changed.connect(self._pin_selection_changed)
        self.pins_error = QLabel(self)
        self.pins_error.setWordWrap(True)
        bind_range_errors(self.pins_error, self._pin_selection, hide_when_empty=True)

        timing_controls = insert_selection_form(
            self.ui.leftLayout, self.pins_selector, self.ui.stimulusComboBox,
            form=self.ui.selectionLayout,
        )
        timing_controls.insertRow(2, self.pins_error)
        self.measurement_selector = MeasurementSelector(timing_controls, Analysis.SPEED)
        self.measurement_selector.changed.connect(self._update_peak_timing)

        setup_ui_custom(self)
        self.trace_panel = AnalysisTracePanel(self, x_label="Time within stimulus")
        self.plot_widget = self.trace_panel.plot
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping
        self.peak_markers = create_peak_markers(self.plot_widget, self._peak_tooltip)

        self._timing_view_box = HorizontalViewBox()
        timing_panel, self.timing_plot = create_plot_widget(
            title="Peak timing across pins",
            x_label="Distance from pin 1",
            x_units="m",
            y_label="Peak time",
            y_units="s",
            view_box=self._timing_view_box,
            csv_data=self._timing_csv_data,
        )
        # Points use metres and seconds so the axes can pick the best SI prefix.
        self.timing_points = create_result_points(self._timing_tooltip)
        self.timing_plot.addItem(self.timing_points)
        self.pin_distance = QLabel()
        self.pin_distance.setWordWrap(True)
        self.pin_distance.hide()
        timing_section = QWidget()
        timing_layout = QVBoxLayout(timing_section)
        timing_layout.setContentsMargins(0, 0, 0, 0)
        timing_layout.addWidget(timing_panel, 1)
        timing_layout.addWidget(self.pin_distance)

        self.plot_splitter = self.trace_panel.split_with(timing_section, "speedPlotSplitter")
        self.ui.rightLayout.addWidget(self.plot_splitter, 1)

        self.curves = self.trace_panel.stack.curves
        self.pin_labels = self.trace_panel.stack.labels
        self._layout: RecordingLayout | None = None
        self._data = None
        self._channels = []
        self._pin_numbers: dict[str, int] = {}
        self._physical_pins: set[int] = set()
        self.focused_stimulus: int | None = None
        self._responses = []
        self._pin_responses: list[tuple[StimulusResponse, int, int]] = []
        self._extrema: list[PinExtremum] = []
        self.guide_lines = {"start": [], "lower": [], "upper": []}

        self.ui.stimulusComboBox.currentIndexChanged.connect(self._stimulus_changed)
        self.trace_panel.scale_changed.connect(self.update_peak_markers)
        self.trace_panel.clipping_changed.connect(self.update_peak_markers)
        self.display_options.minimum.toggled.connect(self.update_peak_markers)
        self.display_options.maximum.toggled.connect(self.update_peak_markers)
        self.region_editor.changed.connect(self.refresh_measurements)
        self.region_editor.changed.connect(self.update_guides)
        self.display_options.stimulus_onsets.toggled.connect(self.update_guides)
        self.display_options.detection_bounds.toggled.connect(self.update_guides)
        self.display_options.detection_lines.toggled.connect(self.update_guides)
        plot_scene(self.plot_widget).sigMouseClicked.connect(
            self._set_region_from_click
        )
        self.set_data(None)


    def tab_actions(self) -> dict[DisplayOption, QAction]:
        return self.display_options.by_name

    def set_focus(self, number: int | None) -> None:
        self.focused_stimulus = number

    def set_pin_spacing(self, spacing_mm: float) -> None:
        """Recalculate the timing plot distances for the selected pin spacing."""
        self._preferred_spacing_mm = spacing_mm
        recorded = self._layout.pin_spacing_mm if self._layout is not None else None
        if recorded is not None or self._pin_spacing_mm == spacing_mm:
            return

        self._pin_spacing_mm = spacing_mm
        self._update_peak_timing()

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
        """Use saved stimulus boundaries and retain selection on filter refreshes."""
        previous_index = max(0, self.ui.stimulusComboBox.currentIndex())
        self._data = data
        layout = layout or RecordingLayout.from_recording(data, metadata or {}, setup)
        # Recordings that saved their pin spacing keep it, regardless of the preference.
        self._pin_spacing_mm = (
            layout.pin_spacing_mm
            if layout.pin_spacing_mm is not None
            else self._preferred_spacing_mm
        )
        if layout is self._layout and preserve_range:
            # Filtering leaves selectors, timestamps and stimulus guides in place.
            self.plot_stimulus(preserve_range=True)
            return

        self._layout = layout
        self._channels = layout.ordered_channels
        self._pin_numbers = layout.pin_numbers
        self._physical_pins = layout.physical_pins
        self.timing_plot.setToolTip(
            "Unlabeled channels use recording order for display. Distance requires a physical pin number."
            if any(pin not in self._physical_pins for pin in self._pin_numbers.values())
            else ""
        )
        self._responses = []
        self._layout_error = ""
        if data is not None and self._channels:
            try:
                self._responses = layout.windows(data["t_(s)"].to_numpy())
            except (ValueError, TypeError, KeyError) as exc:
                self._layout_error = f"Cannot select stimuli: {exc}"

        with Blocker(self.ui.stimulusComboBox):
            self.ui.stimulusComboBox.clear()
            for response in self._responses:
                label = f"Stimulus {response.number}"
                if response.stimulus_voltage_v is not None:
                    label += f" · {response.stimulus_voltage_v:g} V"
                self.ui.stimulusComboBox.addItem(label)
            if self._responses:
                stimulus = min(self.focused_stimulus or previous_index + 1, len(self._responses))
                self.ui.stimulusComboBox.setCurrentIndex(stimulus - 1)
            self.ui.stimulusComboBox.setEnabled(bool(self._responses))

        self.trace_panel.configure_recording(
            data, layout.sample_rate_hz, self._channels,
            refit_amplitude=refit_amplitude, preserve_range=preserve_range,
        )

        self._pin_selection.set_available(self._pin_numbers.values() if self._responses else ())
        self.plot_stimulus(preserve_range=preserve_range, preserve_x=preserve_x)

    def _pin_selection_changed(self, text: str) -> None:
        self.display_selection_changed.emit(Dimension.PINS, text)
        self.plot_stimulus(preserve_x=True)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        if dimension == Dimension.PINS:
            self._pin_selection.receive(text)

    def _stimulus_changed(self, index: int) -> None:
        """Redraw when the selected stimulus changes."""
        if index >= 0:
            self.focused_stimulus = index + 1
            self.display_selection_changed.emit(Dimension.STIMULI, str(self.focused_stimulus))
            self.plot_stimulus(preserve_x=True)

    def plot_stimulus(self, *, preserve_range: bool = False, preserve_x: bool = False) -> None:
        """Slice the selected stimulus from the visible pins and stack their traces."""
        self._pin_responses = []

        selected = set(self._pin_selection.selected())
        channels = [
            column for column in self._channels if self._pin_numbers[column] in selected
        ]
        show_traces = bool(self._responses and channels)
        self.vertical_zoom.setEnabled(show_traces)

        data = self._data
        if data is None or not show_traces:
            self.trace_panel.stack.clear()
            self._extrema.clear()
            self.trace_panel.offsets.clear()
            self.peak_markers.clear()
            clear_region_guides(self.plot_widget, self.guide_lines)
            self.trace_panel.view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No stimulus available")
            set_optional_text(
                self.ui.recordingStatusLabel,
                "No selected pins in this recording." if self._responses else self._layout_error,
            )
            self.plot_widget.getAxis("left").setTicks(None)
            self._update_peak_timing()
            return

        index = self.ui.stimulusComboBox.currentIndex()
        window = self._responses[index]
        interval = window.interval
        segment = data.iloc[interval]
        times = segment["t_(s)"].to_numpy()
        times = times - window.onset_s

        pins = tuple(self._pin_numbers[column] for column in channels)
        self.trace_panel.stack.prepare(pins, 0)
        self.trace_panel.stack.set_overlay_window(times, channels, [interval])
        for rank, (column, trace) in enumerate(zip(channels, self.curves, strict=True)):
            pin = self._pin_numbers[column]
            samples = segment[column].to_numpy()
            trace.set_samples(times, samples)
            response = StimulusResponse(
                index + 1,
                times,
                samples,
                window.stimulus_voltage_v,
                onset_s=0.0,
                duration_s=window.duration_s,
            )
            self._pin_responses.append((response, pin, rank))

        self._measure_extrema()
        self.trace_panel.update_vertical_scale(fit_axis=not preserve_range)
        self.update_guides()
        self._update_peak_timing(preserve_range=preserve_range, preserve_x=preserve_x)
        set_optional_text(self.ui.recordingStatusLabel, "")
        self.trace_clipping.set_plot_title(f"Stimulus {index + 1} — {len(channels)} pins")
        if preserve_range:
            return

        duration = max(float(times[-1]), 1 / self._layout.sample_rate_hz)
        if self._layout is not None and self._layout.step_duration_s is not None:
            duration = window.duration_s
        self.trace_panel.fit_timeline(0, duration, preserve_x=preserve_x)

    @staticmethod
    def _peak_tooltip(x: float, y: float, data: dict) -> str:
        """Show measured voltage without the display offset and local response time."""
        return (
            f"{data['pin']} · Stimulus {data['number']}\n"
            f"Recorded {data['kind']}: {data['voltage_v']:.6g} V\n"
            f"Time within stimulus: {x:.6g} s"
        )

    def _measure_extrema(self) -> None:
        if not self.region_editor.can_detect:
            self._extrema.clear()
            return

        responses = (
            (response, f"Pin {pin}", rank)
            for response, pin, rank in self._pin_responses
        )
        self._extrema = measure_pin_extrema(responses, self.region_editor.guide_bounds_ms)

    def update_peak_markers(self) -> None:
        """Mark selected extrema for every pin without resetting plot zoom."""
        if self._data is None:
            return

        draw_pin_extrema(
            self.peak_markers,
            self._extrema,
            self.trace_panel.offsets,
            show_min=self.display_options.minimum.isChecked(),
            show_max=self.display_options.maximum.isChecked(),
            display_voltage=self.trace_clipping.clip_voltage,
        )

    @staticmethod
    def _timing_tooltip(x: float, y: float, data: int) -> str:
        """Show the pin number, distance in millimetres, and peak time."""
        return f"Pin {data}\nDistance: {x * 1000:g} mm\nPeak time: {y * 1000:.6g} ms"

    def _timing_csv_data(self) -> pd.DataFrame:
        """Export the physical pin distances and stimulus-relative times in SI units."""
        distances, times = self.timing_points.getData()
        return pd.DataFrame({
            "pin": [point.data() for point in self.timing_points.points()],
            "stimulus": self.ui.stimulusComboBox.currentIndex() + 1,
            "distance_from_pin_1_m": distances,
            "peak_time_s": times,
            "measurement": self.measurement_selector.currentText(),
        })

    def _update_peak_timing(self, *, preserve_range: bool = False, preserve_x: bool = False) -> None:
        """Show one timing point per usable pin at its physical distance."""
        # Use the same bounded extrema as the trace markers, even when hidden.
        extrema: dict[int, dict[str, tuple[float, float]]] = {}
        for peak in self._extrema:
            extrema.setdefault(peak.rank, {})[peak.kind] = (peak.time_s, peak.voltage_v)
        mode = self.measurement_selector.measurement
        threshold_v = self.measurement_selector.threshold_v
        timing = []
        distances = {}
        for _, pin, rank in self._pin_responses:
            if pin not in self._physical_pins:
                continue
            distance_mm = (pin - 1) * self._pin_spacing_mm
            distances[pin] = distance_mm
            measured = mode.measure(extrema.get(rank, {}))
            # Compare the voltage, even though the plotted coordinate is time.
            if measured is not None and mode.passes_threshold(measured[1], threshold_v):
                x, y = distance_mm / 1000, measured[0]
                timing.append({"pos": (x, y), "data": pin})

        self.timing_points.setData(timing)
        count = len(self._pin_responses)
        title = "Peak timing across pins"
        if count:
            title += f" ({len(timing)} of {count} pins)"
        self.timing_plot.setTitle(title)

        show_distance = count == len(distances) == 2
        self.pin_distance.setVisible(show_distance)
        if show_distance:
            first, last = sorted(distances)
            separation_mm = (last - first) * self._pin_spacing_mm
            self.pin_distance.setText(f"Pins {first} and {last} are {separation_mm:g} mm apart.")

        if not distances:
            self._timing_view_box.clear_navigation()
            return

        # Filtering can move arrivals in time, but the selected pins stay in place.
        if timing:
            self._timing_view_box.fit_y()
        if not preserve_range:
            first_mm = float(min(distances.values()))
            last_mm = float(max(distances.values()))
            if first_mm == last_mm:
                first_mm -= self._pin_spacing_mm / 2
                last_mm += self._pin_spacing_mm / 2
            self._timing_view_box.fit_x(
                first_mm / 1000, last_mm / 1000, padding=0.05,
                viewport=self._timing_view_box.zoomed_range() if preserve_x else None,
            )

    def refresh_measurements(self) -> None:
        """Refresh extrema and guides without changing trace data or zoom."""
        self._measure_extrema()
        self.update_peak_markers()
        self._update_peak_timing()

    def _local_stimulus_time(self, timestamp: float) -> float | None:
        """Validate the local x coordinate within the currently displayed stimulus."""
        if not self._responses or self.ui.stimulusComboBox.currentIndex() < 0:
            return None
        response = self._responses[self.ui.stimulusComboBox.currentIndex()]
        duration = response.duration_s
        if 0 <= timestamp <= duration:
            return timestamp
        return None

    def _set_region_from_click(self, event) -> None:
        self.region_editor.set_bound_from_click(
            event, self.plot_widget.getViewBox(), self._local_stimulus_time
        )

    def update_guides(self) -> None:
        """Draw guides for the currently selected stimulus on its local timeline."""
        index = self.ui.stimulusComboBox.currentIndex()
        rate = self._layout.sample_rate_hz if self._layout is not None else None
        if (
            not self.curves
            or not self._responses
            or index < 0
            or not isinstance(rate, (int, float))
            or rate <= 0
        ):
            clear_region_guides(self.plot_widget, self.guide_lines)
            return
        draw_region_guides(
            self.plot_widget,
            self.guide_lines,
            [self._responses[index]],
            self.region_editor.guide_bounds_ms,
            show_onsets=self.display_options.stimulus_onsets.isChecked(),
            show_markers=self.display_options.detection_bounds.isChecked(),
            show_lines=self.display_options.detection_lines.isChecked(),
            sample_rate_hz=rate,
            local_timeline=True,
        )
