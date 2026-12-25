from collections.abc import Iterable
from functools import partial

import pyqtgraph as pg
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from app.feature.acquisition.protocol_config import (
    RECORDING_DIVIDERS,
    STIMULATION_PAIR_REQUIRED,
    PinRole,
    ProtocolConfig,
)
from app.feature.acquisition.protocol_mapping import (
    LOGICAL_CHANNEL_COUNT,
    encode_stim_channel_pair,
)
from app.feature.nidaq.nidaq_constants import NI_DAQ_CHECKING_STATUS
from app.shared.constants import (
    DEFAULT_PROTOCOL_CONFIG,
    PLOT_HORIZONTAL_PADDING,
    PLOT_PIN_HIGHLIGHT_WIDTH,
)
from app.shared.formatting import format_sample_rate
from app.shared.plot_axis import PlotAxis
from app.shared.plot_navigation import HorizontalViewBox, limit_sample_zoom
from app.shared.plot_zoom_control import LogarithmicZoomControl
from app.shared.sampled_sequence import HeldSamples
from app.shared.trace_rendering import HeldSampleTrace, create_zero_baseline
from app.shared.view_helpers import (
    Blocker,
    active_plot_item,
    create_plot_widget,
    setup_ui_custom,
    style_label,
)
from app.ui.generated.protocol_window import Ui_ProtocolWindow

# The plot includes recording markers while recording buttons show only pin numbers.
PIN_APPEARANCE = {
    PinRole.POSITIVE: ("Positive", "#c92a2a", "+"),
    PinRole.NEGATIVE: ("Negative", "#1971c2", "−"),
    PinRole.RECORD: ("Record", "#2f9e44", "R"),
    PinRole.OFF: ("Off", "gray", ""),
}


class RecordingPinButton(QPushButton):
    """A numbered input toggle that highlights its pin in the plot."""

    hoverChanged = Signal()

    def __init__(self, pin: int):
        super().__init__(str(pin))
        self.setCheckable(True)
        self.setMinimumSize(0, 26)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setObjectName(f"recordingPinButton{pin}")
        self.setAccessibleName(f"Recording pin {pin}")
        green = PIN_APPEARANCE[PinRole.RECORD][1]
        self.setStyleSheet(
            "QPushButton { min-width: 0px; padding: 0px; }"
            f"QPushButton:checked {{ background-color: {green}; color: white; }}"
        )

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hoverChanged.emit()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hoverChanged.emit()


class ProtocolView(QWidget):
    run_requested = Signal()
    stimulation_requested = Signal(int, int)
    recording_requested = Signal(int, bool)
    record_all_requested = Signal(bool)
    record_by_stimulation_requested = Signal(bool)
    sample_rate_changed = Signal()
    stimulus_preview_enabled = False
    _sampled_stimulus_title = "All sampled stimuli"

    def __init__(self):
        super().__init__()

        self.ui = Ui_ProtocolWindow()
        self.ui.setupUi(self)

        setup_ui_custom(self)

        self._capture_error: str | None = None
        self.set_nidaq_status(NI_DAQ_CHECKING_STATUS)

        for divider in RECORDING_DIVIDERS:
            self.ui.sampleRateDividerComboBox.addItem(str(divider), divider)

        self.ui.pushButton.clicked.connect(self.request_run)
        self.ui.sampleRateDividerComboBox.currentIndexChanged.connect(
            self.sample_rate_changed
        )
        self.setup_widgets()
        self.update_from_config(DEFAULT_PROTOCOL_CONFIG)

    def setup_widgets(self):
        """Set up the sampled waveforms, pin diagram, and pin controls."""
        if self.stimulus_preview_enabled:
            self._setup_stimulus_preview()

        pin_axis = PlotAxis("bottom", tick_rows=2)
        # Leave space for the bottom of the hover outline above the pin numbers.
        pin_axis.setStyle(tickLength=0, tickTextOffset=9)

        # Draw horizontal grid lines without a visible voltage axis or gutter.
        grid_axis = PlotAxis("left", show_axis_line=False)
        grid_axis.setStyle(showValues=False, tickLength=0)
        grid_axis.setWidth(0)
        frame, plot = create_plot_widget(
            title="Pin assignments",
            x_label="Pin number (type below)",
            axis_items={"bottom": pin_axis, "left": grid_axis},
        )
        # Smooth fractional-pixel edges on the Qt hover outline as well as the curves.
        plot.setAntialiasing(True)
        pin_numbers = range(1, LOGICAL_CHANNEL_COUNT + 1)

        frame.setMinimumHeight(100)
        self.ui.rightLayout.addWidget(frame, 1)
        if not self.stimulus_preview_enabled:
            # Match the equal plot heights on the analysis tabs.
            self.ui.rightLayout.addStretch(1)
        self.plotWidget = plot
        # Leave room for the hover outline at the top while pins meet the baseline.
        margin = LOGICAL_CHANNEL_COUNT * PLOT_HORIZONTAL_PADDING
        plot.getViewBox().setRange(
            xRange=(0.5 - margin, LOGICAL_CHANNEL_COUNT + 0.5 + margin),
            yRange=(0, 1.2),
            padding=0,
        )
        self._pin_bars = [plot.plot([pin, pin], [0, 1]) for pin in pin_numbers]

        # The outline crosses the baseline and must sit outside the clipped ViewBox.
        self._pin_outline = QGraphicsPathItem(active_plot_item(plot))
        self._pin_outline.setPen(pg.mkPen(pin_axis.pen().color(), width=2))
        self._pin_outline.setBrush(pg.mkBrush(None))
        self._pin_outline.setZValue(1)
        self._pin_outline.hide()

        # A green lower half identifies a pin that is also recording.
        self._recording_segments = []
        pen = pg.mkPen(PIN_APPEARANCE[PinRole.RECORD][1], width=PLOT_PIN_HIGHLIGHT_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        for pin in pin_numbers:
            segment = QGraphicsLineItem(pin, 0, pin, 0.5)
            segment.setPen(pen)
            segment.setZValue(1)
            segment.hide()
            plot.addItem(segment, ignoreBounds=True)
            self._recording_segments.append(segment)

        pins_container = QWidget()
        pins_container.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        pins_container_layout = QVBoxLayout(pins_container)
        pins_container_layout.setContentsMargins(0, 0, 0, 0)
        pins_container_layout.setSpacing(4)

        pins_container_layout.addWidget(style_label(QLabel("Stimulation"), bold=True))
        selectors = QHBoxLayout()
        pins_container_layout.addLayout(selectors)
        self.positive_pin = self._add_polarity_selector(selectors, PinRole.POSITIVE)
        selectors.addSpacing(10)
        self.negative_pin = self._add_polarity_selector(selectors, PinRole.NEGATIVE)
        self.hold_negative_at_zero = QCheckBox("Hold at 0 V")
        self.hold_negative_at_zero.setToolTip("Hold the selected negative pin at 0 V.")
        selectors.addWidget(self.hold_negative_at_zero)

        self.zero_warning = QLabel()
        self.zero_warning.setWordWrap(True)
        self.zero_warning.setStyleSheet("border-left: 4px solid #d68b21; padding: 5px;")
        pins_container_layout.addWidget(self.zero_warning)
        pins_container_layout.addSpacing(6)
        self.recording_buttons = self._add_recording_grid(pins_container_layout)

        plot.getViewBox().sigResized.connect(self._update_pin_outline)

        select_all_btn = QPushButton("All")
        select_free_btn = QPushButton("Free")
        select_free_btn.setToolTip("Record only pins without a stimulation assignment")
        select_stimulated_btn = QPushButton("Stimulated")
        select_stimulated_btn.setToolTip("Record only the positive and negative stimulation pins")
        deselect_all_btn = QPushButton("None")
        select_all_btn.setObjectName("selectAllPinsButton")
        select_free_btn.setObjectName("selectFreePinsButton")
        select_stimulated_btn.setObjectName("selectStimulatedPinsButton")
        deselect_all_btn.setObjectName("deselectAllPinsButton")

        select_all_btn.clicked.connect(lambda: self.record_all_requested.emit(True))
        select_free_btn.clicked.connect(lambda: self.record_by_stimulation_requested.emit(False))
        select_stimulated_btn.clicked.connect(lambda: self.record_by_stimulation_requested.emit(True))
        deselect_all_btn.clicked.connect(lambda: self.record_all_requested.emit(False))

        # Keep the action buttons out of the pin grid so they do not widen columns.
        pin_actions_layout = QHBoxLayout()
        pin_actions_layout.setContentsMargins(0, 0, 0, 0)
        pin_actions_layout.setSpacing(4)
        pin_actions_layout.addStretch()
        self._pin_actions = (select_all_btn, select_free_btn, select_stimulated_btn, deselect_all_btn)
        for button in self._pin_actions:
            pin_actions_layout.addWidget(button)
        self._size_pin_actions()
        pin_actions_layout.addStretch()
        pins_container_layout.addLayout(pin_actions_layout)

        self.ui.leftLayout.insertWidget(1, pins_container)

    def _size_pin_actions(self) -> None:
        """Fit the widest label while keeping the four buttons centered."""
        width = max(button.sizeHint().width() for button in self._pin_actions)
        for button in self._pin_actions:
            button.setFixedWidth(width)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "_pin_actions"):
            self._size_pin_actions()

    def _add_polarity_selector(self, row: QHBoxLayout, role: PinRole) -> QComboBox:
        """Keep both electrodes available so either selector can swap the pair."""
        name, _, sign = PIN_APPEARANCE[role]
        label = QLabel(f"{name} ({sign})")
        combo = QComboBox()
        combo.setObjectName(f"{name.lower()}PinComboBox")
        combo.setAccessibleName(f"{name} stimulation pin")
        combo.setPlaceholderText("Select")
        combo.setToolTip("Choosing the other electrode swaps the two pins.")
        for pin in range(1, LOGICAL_CHANNEL_COUNT + 1):
            combo.addItem(str(pin), pin)
        combo.currentIndexChanged.connect(
            lambda index: self.stimulation_requested.emit(combo.itemData(index), role)
        )
        label.setBuddy(combo)
        row.addWidget(label)
        row.addWidget(combo, 1)
        return combo

    def _add_recording_grid(self, layout: QVBoxLayout) -> list[RecordingPinButton]:
        """Arrange recording inputs in two rows of eight physical pins."""
        layout.addWidget(style_label(QLabel("Recording"), bold=True))
        grid = QGridLayout()
        grid.setSpacing(4)
        layout.addLayout(grid)

        columns = 8
        for column in range(columns):
            grid.setColumnStretch(column, 1)

        buttons = []
        for pin in range(1, LOGICAL_CHANNEL_COUNT + 1):
            button = RecordingPinButton(pin)
            button.hoverChanged.connect(self._update_pin_outline)
            button.clicked[bool].connect(partial(self.recording_requested.emit, pin))
            grid.addWidget(button, *divmod(pin - 1, columns))
            buttons.append(button)
        return buttons

    def _setup_stimulus_preview(self) -> None:
        """Create the sampled waveform plot and its zoom and selection controls."""
        self._sampled_stimulus_view_box = HorizontalViewBox()
        self._sampled_stimulus_duration_s: float | None = None
        self._sampled_stimulus_peak_v = 1.0
        self._sampled_stimulus_traces: list[HeldSampleTrace | None] = []
        self.sampled_stimulus_zoom = LogarithmicZoomControl(
            0.01, 1, start_at_maximum=True
        )
        self.sampled_stimulus_zoom.setToolTip(
            "1× fits all sampled stimuli. Lower values show a smaller voltage range."
        )
        self.sampled_stimulus_zoom.setEnabled(False)

        selector = QWidget()
        selector_layout = QHBoxLayout(selector)
        selector_layout.setContentsMargins(6, 0, 6, 4)
        selector_layout.addWidget(QLabel("All"))
        self.sampled_stimulus_selector = QSlider(Qt.Orientation.Horizontal)
        self.sampled_stimulus_selector.setAccessibleName("Sampled stimulus selection")
        self.sampled_stimulus_selector.setToolTip(
            "The first position shows all sampled stimuli. Move right to select one."
        )
        self.sampled_stimulus_selector.setRange(0, 0)
        self.sampled_stimulus_selector.setPageStep(1)
        self.sampled_stimulus_selector.setEnabled(False)
        selector_layout.addWidget(self.sampled_stimulus_selector, 1)

        frame, self.sampled_stimulus_plot = create_plot_widget(
            title=self._sampled_stimulus_title,
            x_label="Time",
            x_units="ms",
            y_label="Voltage",
            y_units="V",
            view_box=self._sampled_stimulus_view_box,
            left_widget=self.sampled_stimulus_zoom,
            bottom_widget=selector,
            export_name="Sampled stimuli",
        )
        self.sampled_stimulus_zoom.zoomChanged.connect(self._apply_sampled_stimulus_zoom)
        self.sampled_stimulus_selector.valueChanged.connect(self._draw_sampled_selection)
        time_axis = self.sampled_stimulus_plot.getAxis("bottom")
        # Keep waveform coordinates in seconds for consistency with the DAQ.
        time_axis.enableAutoSIPrefix(False)
        time_axis.setScale(1000)
        self.sampled_stimulus_plot.setClipToView(False)
        self._sampled_stimulus_baseline = create_zero_baseline()
        active_plot_item(self.sampled_stimulus_plot).addItem(
            self._sampled_stimulus_baseline, ignoreBounds=True
        )
        self._sampled_stimulus_baseline.hide()
        frame.setMinimumHeight(150)
        self.ui.rightLayout.addWidget(frame, 2)

    def set_sampled_stimulus_range(
        self, duration_s: float, peak_v: float, rate: float | None
    ) -> None:
        """Use the designed duration and a voltage range shared by all stimuli."""
        box = self._sampled_stimulus_view_box
        limit_sample_zoom(box, rate, duration_s=duration_s)
        if duration_s != self._sampled_stimulus_duration_s:
            if duration_s > 0:
                box.fit_x(0, duration_s, padding=PLOT_HORIZONTAL_PADDING)
            else:
                box.clear_navigation()
            self._sampled_stimulus_duration_s = duration_s

        self._sampled_stimulus_peak_v = peak_v * 1.1
        self._apply_sampled_stimulus_zoom(self.sampled_stimulus_zoom.factor)

    def _apply_sampled_stimulus_zoom(self, factor: float) -> None:
        """Adjust the visible voltage symmetrically around the zero baseline."""
        visible_peak_v = self._sampled_stimulus_peak_v * factor
        self._sampled_stimulus_view_box.setYRange(-visible_peak_v, visible_peak_v, padding=0)

    def show_sampled_stimuli(self, waveforms: Iterable[HeldSamples], rate: float) -> None:
        """Cache compact traces so changing the selection never resamples stimuli."""
        pen = pg.mkPen(pg.getConfigOption("foreground"), width=1)
        self._sampled_stimulus_traces = [
            HeldSampleTrace(samples, rate, pen=pen) if samples.count else None
            for samples in waveforms
        ]
        if not any(self._sampled_stimulus_traces):
            self.clear_sampled_stimuli("no samples at this rate")
            return

        with Blocker(self.sampled_stimulus_selector):
            self.sampled_stimulus_selector.setMaximum(len(self._sampled_stimulus_traces))
        self.sampled_stimulus_selector.setEnabled(True)
        self.sampled_stimulus_zoom.setEnabled(True)
        self._sampled_stimulus_baseline.show()
        self._draw_sampled_selection(self.sampled_stimulus_selector.value())

    def _draw_sampled_selection(self, step: int) -> None:
        """Swap the visible traces while keeping the shared time and voltage ranges."""
        self._remove_sampled_traces()
        traces = self._sampled_stimulus_traces
        selected = traces[step - 1 : step] if step else traces
        title = (
            f"Sampled stimulus {step}/{len(traces)}"
            if step else self._sampled_stimulus_title
        )

        plot = self.sampled_stimulus_plot
        color = pg.mkColor(pg.getConfigOption("foreground"))
        for trace in selected:
            if trace is None:
                continue

            # The plot theme may have changed while this trace was detached.
            if trace.opts["pen"].color().rgb() != color.rgb():
                trace.set_trace_color(color)
            plot.addItem(trace)
            trace.viewRangeChanged()

        plot.setTitle(title)

    def clear_sampled_stimuli(self, reason: str) -> None:
        """Clear the plot and explain why the current settings have no samples."""
        self._remove_sampled_traces()
        self._sampled_stimulus_traces.clear()
        with Blocker(self.sampled_stimulus_selector):
            self.sampled_stimulus_selector.setMaximum(0)
        self.sampled_stimulus_selector.setEnabled(False)
        self.sampled_stimulus_zoom.setEnabled(False)
        self._sampled_stimulus_baseline.hide()
        self.sampled_stimulus_plot.setTitle(f"{self._sampled_stimulus_title} · {reason}")

    def _remove_sampled_traces(self) -> None:
        for trace in self.sampled_stimulus_plot.listDataItems():
            self.sampled_stimulus_plot.removeItem(trace)

    def update_from_config(self, protocol_config: ProtocolConfig):
        """Update protocol controls from a config object."""
        self._protocol_config = protocol_config
        combo = self.ui.sampleRateDividerComboBox
        # Refresh both selectors atomically. Incomplete saved drafts have no
        # single channel to display and keep the placeholder until corrected.
        with Blocker(combo, self.positive_pin, self.negative_pin, self.hold_negative_at_zero):
            self.hold_negative_at_zero.setChecked(protocol_config.hold_negative_at_zero)
            combo.setCurrentIndex(combo.findData(protocol_config.sample_rate_divider))
            for selector, channel in (
                (self.positive_pin, protocol_config.positive_channel),
                (self.negative_pin, protocol_config.negative_channel),
            ):
                selector.setCurrentIndex(channel if isinstance(channel, int) else -1)

        negative = protocol_config.negative_channel
        if isinstance(negative, int):
            self.zero_warning.setText(
                f"Warning: Pin {negative + 1} remains connected at 0 V. "
                "Only the positive output follows the stimulus."
            )
        else:
            self.zero_warning.setText("Select a negative pin to hold at 0 V.")
        self.zero_warning.setVisible(protocol_config.hold_negative_at_zero)

        labels = []
        for pin, button in enumerate(self.recording_buttons, start=1):
            button.setChecked(pin in protocol_config.selected_pins)
            marker = PIN_APPEARANCE[protocol_config.stimulation_role(pin)][2]
            if button.isChecked():
                marker += PIN_APPEARANCE[PinRole.RECORD][2]
            labels.append((pin, f"{pin}\n{marker or '0'}"))

        self._update_sample_rate_labels()
        self._update_record_button()
        self.plotWidget.getAxis("bottom").setTicks([labels])
        self._update_pin_bars()

    def to_config(self) -> ProtocolConfig:
        """Return the configuration currently displayed by the controls."""
        return self._protocol_config

    @property
    def sample_rate_divider(self) -> int:
        return self.ui.sampleRateDividerComboBox.currentData()

    @property
    def actual_sample_rate_hz(self) -> float | None:
        return self._protocol_config.sample_rate_hz

    def _update_sample_rate_labels(self) -> None:
        self.ui.maxSampleRateLabel.setText(
            format_sample_rate(self._protocol_config.max_sample_rate_hz)
        )
        self.ui.actualSampleRateLabel.setText(
            format_sample_rate(self.actual_sample_rate_hz)
        )

    def _update_pin_bars(self) -> None:
        """Draw a solid role highlight or a thin line for an unassigned pin."""
        line_color = self.plotWidget.getAxis("bottom").pen().color()
        for pin, (bar, segment) in enumerate(
            zip(self._pin_bars, self._recording_segments, strict=True), start=1
        ):
            role = self._protocol_config.stimulation_role(pin)
            recording = pin in self._protocol_config.selected_pins
            segment.setVisible(role != PinRole.OFF and recording)
            if role == PinRole.OFF and recording:
                role = PinRole.RECORD
            color = PIN_APPEARANCE[role][1] if role != PinRole.OFF else line_color
            width = PLOT_PIN_HIGHLIGHT_WIDTH if role != PinRole.OFF else 1
            pen = pg.mkPen(color, width=width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            bar.setPen(pen)

    def _update_pin_outline(self) -> None:
        """Outline the hovered bar with a small gap around its visible stroke."""
        for button, bar in zip(self.recording_buttons, self._pin_bars, strict=True):
            if not button.underMouse():
                continue

            # Size every outline for the wider highlight, independent of pin role.
            padding = (PLOT_PIN_HIGHLIGHT_WIDTH + self._pin_outline.pen().widthF()) / 2 + 1
            box = self.plotWidget.getViewBox()
            pin = bar.xData[0]
            bottom, top = bar.yData
            pin_top = box.mapFromViewToItem(self._pin_outline, QPointF(pin, top))
            pin_bottom = box.mapFromViewToItem(self._pin_outline, QPointF(pin, bottom))
            rect = QRectF(pin_top, pin_bottom).adjusted(
                -padding, -padding, padding, padding
            )
            path = QPainterPath()
            path.addRoundedRect(rect, padding, padding)
            self._pin_outline.setPath(path)
            self._pin_outline.show()
            return

        self._pin_outline.hide()

    def _update_record_button(self) -> None:
        recording_error = self._protocol_config.recording_error or self._capture_error
        self.ui.pushButton.setEnabled(recording_error is None)
        self.ui.pushButton.setToolTip(recording_error or "")
        self.ui.pushButton.setAccessibleDescription(recording_error or "")

    def request_run(self):
        if self.ui.pushButton.isEnabled():
            self.run_requested.emit()

    def get_selected_stim_channels(self) -> tuple[int, int] | None:
        return self._protocol_config.stimulation_pair

    def get_encoded_stim_port_values(self):
        pair = self.get_selected_stim_channels()
        if pair is None:
            raise ValueError(STIMULATION_PAIR_REQUIRED)
        return encode_stim_channel_pair(*pair)

    def set_capture_error(self, error: str | None) -> None:
        self._capture_error = error
        self._update_record_button()

    def set_nidaq_status(self, status: str, *, ready: bool = False) -> None:
        """Keep the connection state legible next to Record in both system themes."""
        label = self.ui.nidaqStatusLabel
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(status)
        label.setAccessibleName(status)
        label.setStyleSheet(
            "font-weight: bold; padding: 5px; border-left: 4px solid "
            + ("#26965c;" if ready else "#d68b21;")
        )
