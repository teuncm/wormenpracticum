import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.feature.analysis.display_options import AnalysisDisplayOptions
from app.feature.analysis.display_selection import (
    display_pin_numbers,
    focused_display_id,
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
from app.feature.analysis.speed_recording import ordered_positive_peak
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.constants import DEFAULT_PIN_SPACING_MM
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.recording_metadata import recording_pin_channels
from app.shared.view_helpers import (
    Blocker,
    active_plot_item,
    create_plot_widget,
    plot_scene,
    setup_ui_custom,
)
from app.ui.generated.analyze_speed_window import Ui_AnalyzeSpeedWindow


class AnalyzeSpeedView(QWidget):
    """Compare one stimulus across physical pins with a shared voltage scale."""

    display_selection_changed = Signal(str, str)

    def __init__(self):
        super().__init__()

        self.ui = Ui_AnalyzeSpeedWindow()
        self.ui.setupUi(self)
        self.display_options = AnalysisDisplayOptions(self)
        self._region_editor = DetectionRegionEditor(
            self.ui.detectionStartLineEdit,
            self.ui.detectionEndLineEdit,
            self.ui.regionErrorLabel,
        )

        self._pin_spacing_mm = DEFAULT_PIN_SPACING_MM
        self.ui.pinSpacingLabel.setText(f"Adjacent pin spacing: {self._pin_spacing_mm:g} mm")
        self.pins_selector = QLineEdit(self)
        self.pins_selector.setPlaceholderText("All pins")
        self.pins_selector.setAccessibleName("Pins on display")
        self.pins_selector.setToolTip(
            "Enter pin numbers or ranges, for example 1, 3-5."
        )
        self._pin_selection = RangeSelectionEditor(self.pins_selector)
        self._pin_selection.changed.connect(self._pin_selection_changed)
        self.pins_error = QLabel(self)
        self.pins_error.setWordWrap(True)
        bind_range_errors(self.pins_error, self._pin_selection, hide_when_empty=True)

        self.peak_order = QComboBox(self)
        self.peak_order.addItems(("First positive peak", "Second positive peak"))
        self.peak_order.setAccessibleName("Peak for timing")
        self.peak_order.setToolTip(
            "Count local maxima in time order within the detection window."
        )
        self.peak_order.currentIndexChanged.connect(self._update_peak_timing)

        controls_position = self.ui.leftLayout.indexOf(self.ui.detectionStartLabel)
        timing_controls = QFormLayout()
        timing_controls.setContentsMargins(0, 0, 0, 0)
        timing_controls.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        timing_controls.addRow("Pins on display", self.pins_selector)
        timing_controls.addRow(self.pins_error)
        timing_controls.addRow("Peak for timing", self.peak_order)
        self.ui.leftLayout.insertLayout(controls_position, timing_controls)

        setup_ui_custom(self)
        self.trace_panel = AnalysisTracePanel(self, x_label="Time within stimulus")
        self.plot_widget = self.trace_panel.plot
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping
        self.peak_markers = create_peak_markers(self.plot_widget, self._peak_tooltip)
        self.timing_markers = pg.ScatterPlotItem(
            symbol="d", size=15, pen=pg.mkPen("#234f77", width=2), brush=None
        )
        self.timing_markers.setZValue(11)
        active_plot_item(self.plot_widget).addItem(
            self.timing_markers, ignoreBounds=True
        )

        self._timing_view_box = HorizontalViewBox()
        timing_panel, self.timing_plot = create_plot_widget(
            title="Peak timing across pins",
            x_label="Distance from pin 1",
            x_units="mm",
            y_label="Peak time",
            y_units="ms",
            view_box=self._timing_view_box,
        )
        for axis in ("bottom", "left"):
            self.timing_plot.getAxis(axis).enableAutoSIPrefix(False)
        self.timing_plot.getViewBox().setMenuEnabled(False)
        self.timing_plot.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.timing_points = pg.ScatterPlotItem(
            symbol="d",
            size=9,
            brush=pg.mkBrush("#397db4"),
            hoverable=True,
            tip=self._timing_tooltip,
        )
        self.timing_plot.addItem(self.timing_points)
        self.pin_distance = QLabel()
        self.pin_distance.setWordWrap(True)
        self.pin_distance.hide()
        timing_section = QWidget()
        timing_layout = QVBoxLayout(timing_section)
        timing_layout.setContentsMargins(0, 0, 0, 0)
        timing_layout.addWidget(timing_panel, 1)
        timing_layout.addWidget(self.pin_distance)

        plots = QSplitter(Qt.Orientation.Vertical)
        plots.setChildrenCollapsible(False)
        plots.addWidget(self.trace_panel.frame)
        plots.addWidget(timing_section)
        plots.setSizes([280, 240])
        self.ui.rightLayout.addWidget(plots, 1)

        self.curves = self.trace_panel.stack.curves
        self.pin_labels = self.trace_panel.stack.labels
        self._data = None
        self._channels = []
        self._pin_numbers: dict[str, int] = {}
        self._physical_pins: set[int] = set()
        self._shared_stimuli = ""
        self._metadata = {}
        self._responses = []
        self._pin_responses: list[tuple[StimulusResponse, int, int]] = []
        self._extrema: list[PinExtremum] = []
        self._timing_peaks: list[tuple[int, float, float]] = []
        self.guide_lines = {"start": [], "lower": [], "upper": []}
        self._detection_region_ms: tuple[float | None, float | None] = (None, None)

        self.ui.stimulusComboBox.currentIndexChanged.connect(self._stimulus_changed)
        self.trace_panel.scale_changed.connect(self._update_marker_positions)
        self.trace_clipping.changed.connect(self._update_marker_positions)
        self.display_options.minimum.toggled.connect(self.update_peak_markers)
        self.display_options.maximum.toggled.connect(self.update_peak_markers)
        self._region_editor.changed.connect(self._detection_region_changed)
        self.display_options.stimulus_onsets.toggled.connect(self.update_guide_lines)
        self.display_options.detection_bounds.toggled.connect(self.update_guide_lines)
        plot_scene(self.plot_widget).sigMouseClicked.connect(
            self._set_region_from_click
        )
        self.set_data(None)

    def set_pin_spacing(self, spacing_mm: float) -> None:
        """Recalculate the timing plot distances for the selected pin spacing."""
        if self._pin_spacing_mm == spacing_mm:
            return

        self._pin_spacing_mm = spacing_mm
        self.ui.pinSpacingLabel.setText(f"Adjacent pin spacing: {spacing_mm:g} mm")
        self._update_peak_timing()

    def set_data(
        self,
        data: pd.DataFrame | None,
        metadata: dict | None = None,
        config: dict | None = None,
        *,
        preserve_range: bool = False,
        refit_amplitude: bool = True,
    ) -> None:
        """Use saved stimulus boundaries and retain selection on filter refreshes."""
        previous_index = max(0, self.ui.stimulusComboBox.currentIndex())
        self._data = data
        self._metadata = metadata or {}
        self._channels = []
        self._pin_numbers = {}
        self._physical_pins = set()
        self._responses = []
        error = "Load a recording with stimulus metadata."

        if data is not None and not data.empty and "t_(s)" in data:
            mapping = recording_pin_channels(self._metadata)
            self._channels = [column for column in data if column != "t_(s)"]

            self._pin_numbers, self._physical_pins = display_pin_numbers(
                self._channels, mapping
            )
            self._channels.sort(key=self._pin_numbers.__getitem__)
            self.ui.pinSpacingLabel.setToolTip(
                "Unlabeled channels use CSV order for display. Distance requires a physical pin number."
                if any(
                    pin not in self._physical_pins for pin in self._pin_numbers.values()
                )
                else ""
            )
            if self._channels:
                try:
                    self._responses = split_stimulus_responses(
                        data, self._channels[0], self._metadata, config or {}
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    error = f"Cannot select stimuli: {exc}"

        with Blocker(self.ui.stimulusComboBox):
            self.ui.stimulusComboBox.clear()
            for response in self._responses:
                label = f"Stimulus {response.number}"
                if response.stimulus_voltage_v is not None:
                    label += f" · {response.stimulus_voltage_v:g} V"
                self.ui.stimulusComboBox.addItem(label)
            if self._responses:
                stimulus = focused_display_id(
                    self._shared_stimuli,
                    range(1, len(self._responses) + 1),
                    min(previous_index + 1, len(self._responses)),
                )
                self.ui.stimulusComboBox.setCurrentIndex(stimulus - 1)
            self.ui.stimulusComboBox.setEnabled(bool(self._responses))

        self.trace_panel.configure_recording(
            data, metadata or {}, self._channels,
            refit_amplitude=refit_amplitude, preserve_range=preserve_range,
        )

        self._pin_selection.set_available(self._pin_numbers.values() if self._responses else ())
        self.ui.recordingStatusLabel.setText(error)
        self.plot_stimulus(preserve_range=preserve_range)

    def _pin_selection_changed(self, text: str) -> None:
        self.plot_stimulus(preserve_x=True)
        self.display_selection_changed.emit("pins", text)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        if dimension == "pins":
            self._pin_selection.receive(text)
        else:
            self._shared_stimuli = text

    def _stimulus_changed(self, index: int) -> None:
        """Redraw when the selected stimulus changes."""
        if index >= 0:
            self._shared_stimuli = str(index + 1)
            self.plot_stimulus()
            self.display_selection_changed.emit("stimuli", self._shared_stimuli)

    def plot_stimulus(
        self, preserve_x: bool = False, *, preserve_range: bool = False
    ) -> None:
        """Slice the selected stimulus from the visible pins and stack their traces."""
        self._pin_responses = []
        self._timing_peaks.clear()

        selected = set(self._pin_selection.selected())
        channels = [
            column for column in self._channels if self._pin_numbers[column] in selected
        ]
        show_traces = bool(self._responses and channels)
        self.vertical_zoom.setEnabled(show_traces)
        self.display_options.minimum.setEnabled(show_traces)
        self.display_options.maximum.setEnabled(show_traces)
        self.peak_order.setEnabled(show_traces)

        data = self._data
        if data is None or not show_traces:
            self.trace_panel.stack.clear()
            self._extrema.clear()
            self.trace_panel.offsets.clear()
            self.peak_markers.clear()
            clear_region_guides(self.plot_widget, self.guide_lines)
            self.trace_panel.view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No stimulus available")
            if self._responses:
                self.ui.recordingStatusLabel.setText(
                    "No selected pins in this recording. Clear the selection to show all."
                )
            self.plot_widget.getAxis("left").setTicks(None)
            self._update_peak_timing()
            return

        index = self.ui.stimulusComboBox.currentIndex()
        size = self._metadata["stimulus_size_samples"]
        segment = data.iloc[index * size : (index + 1) * size]
        times = segment["t_(s)"].to_numpy()
        times = times - times[0]

        pins = tuple(f"Pin {self._pin_numbers[column]}" for column in channels)
        self.trace_panel.stack.prepare(pins, 0, reuse=preserve_range)
        for rank, (column, trace) in enumerate(zip(channels, self.curves, strict=True)):
            pin = self._pin_numbers[column]
            samples = segment[column].to_numpy()
            trace.set_samples(times, samples)
            response = StimulusResponse(
                index + 1,
                times,
                samples,
                self._responses[index].stimulus_voltage_v,
            )
            self._pin_responses.append((response, pin, rank))

        self._measure_extrema()
        self.trace_panel.update_vertical_scale(fit_axis=not preserve_range)
        self.update_guide_lines()
        self._update_peak_timing(preserve_range=preserve_range)
        reference = f"Pin {self._pin_numbers[channels[0]]}"
        self.trace_clipping.set_plot_title(f"Stimulus {index + 1} — {len(channels)} pins")
        self.ui.recordingStatusLabel.setText(
            f"Voltage axis refers to {reference}.\n"
            "Cyan: min. Orange: max. Diamonds: timing peaks."
        )
        if preserve_range:
            return

        duration = max(float(times[-1]), 1 / self._metadata["sample_rate_hz"])
        self.trace_panel.fit_timeline(0, duration, preserve_x=preserve_x)

    def _update_marker_positions(self) -> None:
        self.update_peak_markers()
        self._draw_timing_markers()

    @staticmethod
    def _peak_tooltip(x: float, y: float, data: dict) -> str:
        """Show measured voltage without the display offset and local response time."""
        return (
            f"{data['pin']} · Stimulus {data['number']}\n"
            f"Recorded {data['kind']}: {data['voltage_v']:.6g} V\n"
            f"Time within stimulus: {x:.6g} s"
        )

    def _measure_extrema(self) -> None:
        responses = (
            (response, f"Pin {pin}", rank)
            for response, pin, rank in self._pin_responses
        )
        self._extrema = measure_pin_extrema(responses, self._detection_region_ms)

    def update_peak_markers(self) -> None:
        """Mark selected first extrema for every pin without resetting plot zoom."""
        draw_pin_extrema(
            self.peak_markers,
            self._extrema,
            self.trace_panel.offsets,
            show_min=self.display_options.minimum.isChecked(),
            show_max=self.display_options.maximum.isChecked(),
            display_voltage=self.trace_clipping.clip_voltage,
        )

    @staticmethod
    def _timing_tooltip(distance_mm: float, time_ms: float, pin: int) -> str:
        return f"Pin {pin}\nDistance: {distance_mm:g} mm\nPeak time: {time_ms:.6g} ms"

    def _update_peak_timing(self, *, preserve_range: bool = False) -> None:
        """Show one timing peak per usable pin at its physical distance."""
        order = self.peak_order.currentIndex() + 1
        had_points = bool(self.timing_points.points().size)
        timing = []
        self._timing_peaks.clear()
        distances = {}
        for response, pin, rank in self._pin_responses:
            if pin not in self._physical_pins:
                continue
            distance_mm = (pin - 1) * self._pin_spacing_mm
            distances[pin] = distance_mm
            peak = ordered_positive_peak(response, self._detection_region_ms, order)
            if peak is not None:
                time_s, voltage = peak
                timing.append({"pos": (distance_mm, time_s * 1000), "data": pin})
                self._timing_peaks.append((rank, time_s, voltage))

        self._draw_timing_markers()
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
        elif not preserve_range or (timing and not had_points):
            if timing:
                self._timing_view_box.fit_data()
            first_mm = float(min(distances.values()))
            last_mm = float(max(distances.values()))
            if first_mm == last_mm:
                first_mm -= self._pin_spacing_mm / 2
                last_mm += self._pin_spacing_mm / 2
            self._timing_view_box.fit_x(first_mm, last_mm, padding=0.05)

    def _draw_timing_markers(self) -> None:
        self.timing_markers.setData(
            [
                {
                    "pos": (
                        time_s,
                        self.trace_clipping.clip_voltage(voltage) + self.trace_panel.offsets[rank],
                    )
                }
                for rank, time_s, voltage in self._timing_peaks
            ]
        )

    def _apply_detection_region(self) -> None:
        """Validate region edits through the shared editor."""
        self._region_editor.apply()

    def _detection_region_changed(self) -> None:
        """Refresh extrema and guides without changing trace data or zoom."""
        self._detection_region_ms = self._region_editor.bounds_ms
        self._measure_extrema()
        self.update_peak_markers()
        self.update_guide_lines()
        self._update_peak_timing()

    def _local_stimulus_time(self, timestamp: float) -> float | None:
        """Validate the local x coordinate within the currently displayed stimulus."""
        if not self._responses or self.ui.stimulusComboBox.currentIndex() < 0:
            return None
        response = self._responses[self.ui.stimulusComboBox.currentIndex()]
        duration = float(response.times_s[-1] - response.times_s[0])
        if 0 <= timestamp <= duration:
            return timestamp
        return None

    def _set_region_from_click(self, event) -> None:
        self._region_editor.set_bound_from_click(
            event, self.plot_widget.getViewBox(), self._local_stimulus_time
        )

    def update_guide_lines(self) -> None:
        """Draw guides for the currently selected stimulus on its local timeline."""
        index = self.ui.stimulusComboBox.currentIndex()
        rate = self._metadata.get("sample_rate_hz")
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
            self._detection_region_ms,
            show_onsets=self.display_options.stimulus_onsets.isChecked(),
            show_bounds=self.display_options.detection_bounds.isChecked(),
            sample_rate_hz=rate,
            local_timeline=True,
        )
