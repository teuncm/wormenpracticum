from functools import partial
from typing import ClassVar

import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsPathItem,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.feature.acquisition.protocol_config import (
    SAMPLE_RATE_DIVIDERS,
    STIMULATION_PAIR_REQUIRED,
    PinRole,
    ProtocolConfig,
)
from app.feature.acquisition.protocol_mapping import (
    LOGICAL_CHANNEL_COUNT,
    encode_stim_channel_pair,
)
from app.feature.nidaq.nidaq_constants import NI_DAQ_UNAVAILABLE_STATUS
from app.feature.stimulus.stimulus_cards import StimulusDeck
from app.shared.constants import (
    DEFAULT_PROTOCOL_CONFIG,
    PLOT_PIN_SELECTED_PEN_WIDTH,
    PLOT_PIN_UNSELECTED_PEN_WIDTH,
)
from app.shared.view_helpers import Blocker, create_plot_widget, setup_ui_custom
from app.ui.generated.protocol_window import Ui_ProtocolWindow


class PinStateButton(QPushButton):
    stateChanged = Signal(int)
    hoverChanged = Signal()

    DEFAULT_STATE = PinRole.OFF
    GREEN_STATE = PinRole.RECORD
    RED_STATE = PinRole.POSITIVE
    BLUE_STATE = PinRole.NEGATIVE

    STATE_APPEARANCE: ClassVar[dict[int, tuple[str, str, str]]] = {
        RED_STATE: ("Stim +", "#c92a2a", "+"),
        BLUE_STATE: ("Stim -", "#1971c2", "-"),
        GREEN_STATE: ("Record (R)", "#2f9e44", "R"),
        DEFAULT_STATE: ("Off (0)", "gray", "0"),
    }

    def __init__(self, text: str):
        super().__init__(text)
        self._pin_state = self.DEFAULT_STATE
        self.setCheckable(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._refresh_state_style()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hoverChanged.emit()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hoverChanged.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_pin_state(self._pin_state + 1)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton:
            self.set_pin_state(self._pin_state - 1)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() in (
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.RightButton,
        ):
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def setChecked(self, checked: bool):
        self.set_pin_state(self.GREEN_STATE if checked else self.DEFAULT_STATE)

    def isChecked(self) -> bool:
        return self._pin_state != self.DEFAULT_STATE

    @property
    def pin_state(self) -> int:
        """Return the current pin assignment."""
        return self._pin_state

    def set_pin_state(self, state: int):
        state = PinRole(state % len(PinRole))
        if state == self._pin_state:
            return

        self._pin_state = state
        self._refresh_state_style()
        self.stateChanged.emit(self._pin_state)

    def pin_color(self) -> str:
        """Return the shared color for this pin button and its plot bar."""
        return self.STATE_APPEARANCE[self._pin_state][1]

    def role_marker(self) -> str:
        """Return the short role label that fits under the pin number."""
        return self.STATE_APPEARANCE[self._pin_state][2]

    def _refresh_state_style(self):
        style = "min-width: 0px; padding: 0px;"
        if self.isChecked():
            style += f" background-color: {self.pin_color()}; color: white;"
        self.setStyleSheet(style)


class ProtocolView(QWidget):
    run_requested = Signal()
    pin_role_requested = Signal(int, int)
    record_all_requested = Signal(bool)
    sample_rate_changed = Signal()

    def __init__(self):
        super().__init__()

        self.ui = Ui_ProtocolWindow()
        self.ui.setupUi(self)

        setup_ui_custom(self)

        self.set_nidaq_status(NI_DAQ_UNAVAILABLE_STATUS)

        for divider in SAMPLE_RATE_DIVIDERS:
            self.ui.sampleRateDividerComboBox.addItem(str(divider), divider)

        self.ui.pushButton.clicked.connect(self.request_run)
        self.ui.sampleRateDividerComboBox.currentIndexChanged.connect(
            self._on_sample_rate_divider_changed
        )
        self.setup_widgets()
        self.update_from_config(DEFAULT_PROTOCOL_CONFIG)

    def setup_widgets(self):
        """Set up the main plot and controls."""
        frame, plot = create_plot_widget(x_label="Pin number (type below)")
        plot.hideAxis("left")
        plot.showGrid(x=False, y=False)
        pin_numbers = range(1, LOGICAL_CHANNEL_COUNT + 1)
        pin_axis = plot.getAxis("bottom")
        pin_axis.setStyle(tickLength=0)

        self.ui.rightLayout.addWidget(frame)
        self.ui.rightLayout.addLayout(self._create_pin_legend())
        self.plotWidget = plot
        # Pin positions never change; selection should only change their styling.
        plot.getViewBox().setRange(
            xRange=(0.5, LOGICAL_CHANNEL_COUNT + 0.5), yRange=(0, 1.05), padding=0
        )
        self._pin_bars = [plot.plot([pin, pin], [0, 1]) for pin in pin_numbers]

        self._pin_outline = QGraphicsPathItem()
        self._pin_outline.setPen(pg.mkPen(pin_axis.pen().color(), width=2))
        self._pin_outline.hide()
        plot.getViewBox().addItem(self._pin_outline, ignoreBounds=True)

        # Create a grid of 16 buttons that cycle through the pin colors.
        pins_container = QWidget()
        pins_container_layout = QVBoxLayout(pins_container)
        pins_container_layout.setContentsMargins(0, 0, 0, 0)
        pins_container_layout.setSpacing(4)

        pins_layout = QGridLayout()
        pins_layout.setContentsMargins(0, 0, 0, 0)
        pins_layout.setSpacing(4)
        pins_container_layout.addLayout(pins_layout)

        # Keep columns even while letting pin buttons follow the available width.
        button_h = 26
        columns = 8
        for col in range(columns):
            pins_layout.setColumnMinimumWidth(col, 0)
            pins_layout.setColumnStretch(col, 1)

        # Keep the container from expanding vertically too much
        pins_container.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )

        self.pinButtons = []
        for index, pin in enumerate(pin_numbers):
            btn = PinStateButton(str(pin))
            btn.setObjectName(f"pinButton{pin}")
            btn.setMinimumSize(0, button_h)
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            row, col = divmod(index, columns)
            pins_layout.addWidget(btn, row, col)
            btn.stateChanged.connect(partial(self.pin_role_requested.emit, pin))
            btn.hoverChanged.connect(self.plot_pins)
            self.pinButtons.append(btn)

        # Add Select All / Deselect All buttons below the pin grid
        select_all_btn = QPushButton("Select All")
        deselect_all_btn = QPushButton("Deselect All")
        select_all_btn.setObjectName("selectAllPinsButton")
        deselect_all_btn.setObjectName("deselectAllPinsButton")

        select_all_btn.clicked.connect(lambda: self.record_all_requested.emit(True))
        deselect_all_btn.clicked.connect(lambda: self.record_all_requested.emit(False))

        # Keep the action buttons out of the pin grid so they do not widen columns.
        pin_actions_layout = QHBoxLayout()
        pin_actions_layout.setContentsMargins(0, 0, 0, 0)
        pin_actions_layout.setSpacing(4)
        pin_actions_layout.addStretch()
        pin_actions_layout.addWidget(select_all_btn)
        pin_actions_layout.addWidget(deselect_all_btn)
        pin_actions_layout.addStretch()
        pins_container_layout.addLayout(pin_actions_layout)

        # Keep the pin grid at the top of the left controls column.
        title_index = self.ui.leftLayout.indexOf(self.ui.title_controls)

        if title_index == -1:
            self.ui.leftLayout.addWidget(pins_container)
        else:
            self.ui.leftLayout.insertWidget(title_index + 1, pins_container)

        self.stimulus_deck = StimulusDeck()
        status_index = self.ui.leftLayout.indexOf(self.ui.nidaqStatusLabel)
        self.ui.leftLayout.insertWidget(status_index, self.stimulus_deck)

    def _create_pin_legend(self) -> QHBoxLayout:
        """Pair each pin role with the same color used in the plot."""
        legend = QHBoxLayout()
        legend.setSpacing(12)
        legend.addStretch()
        for role, color, _marker in PinStateButton.STATE_APPEARANCE.values():
            entry = QHBoxLayout()
            entry.setSpacing(5)

            swatch = QFrame()
            swatch.setFixedSize(12, 4)
            swatch.setStyleSheet(f"background-color: {color}; border-radius: 2px;")
            entry.addWidget(swatch, alignment=Qt.AlignmentFlag.AlignVCenter)
            entry.addWidget(QLabel(role))
            legend.addLayout(entry)
        legend.addStretch()
        return legend

    def update_from_config(self, protocol_config: ProtocolConfig):
        """Update protocol controls from a config object."""
        self._protocol_config = protocol_config
        with Blocker(
            self.ui.sampleRateDividerComboBox,
            *self.pinButtons,
        ):
            combo = self.ui.sampleRateDividerComboBox
            combo.setCurrentIndex(combo.findData(protocol_config.sample_rate_divider))
            for index, button in enumerate(self.pinButtons, start=1):
                button.set_pin_state(protocol_config.pin_role(index))

        self._update_sample_rate_labels()
        recording_error = protocol_config.recording_error
        self.ui.pushButton.setEnabled(recording_error is None)
        self.ui.pushButton.setToolTip(recording_error or "")
        self.ui.pushButton.setAccessibleDescription(recording_error or "")
        self.plot_pins()

    def to_config(self) -> ProtocolConfig:
        """Return the configuration currently displayed by the controls."""
        return self._protocol_config

    @property
    def sample_rate_divider(self) -> int:
        return self.ui.sampleRateDividerComboBox.currentData()

    @property
    def actual_sample_rate_hz(self) -> float | None:
        return self._protocol_config.sample_rate_hz

    def _update_sample_rate_labels(self):
        """Display both sample rates in Hz using the selected divider."""
        maximum = self._protocol_config.max_sample_rate_hz
        actual = self.actual_sample_rate_hz
        self.ui.maxSampleRateLabel.setText(
            f"{maximum:g} Hz" if maximum is not None else "—"
        )
        self.ui.actualSampleRateLabel.setText(
            f"{actual:g} Hz" if actual is not None else "—"
        )

    def _on_sample_rate_divider_changed(self, *_):
        """Publish the edit so the model can refresh the rates and preview together."""
        self.sample_rate_changed.emit()

    def plot_pins(self):
        """Match each bar to its button and emphasize the hovered pin."""
        # Keep each role under its pin number without crowding neighboring pins.
        labels = [
            (pin, f"{pin}\n{button.role_marker()}")
            for pin, button in enumerate(self.pinButtons, start=1)
        ]
        self.plotWidget.getAxis("bottom").setTicks([labels])
        self._pin_outline.hide()
        for button, bar in zip(self.pinButtons, self._pin_bars):
            hovered = button.underMouse()
            bar.setVisible(not hovered)

            width = (
                PLOT_PIN_SELECTED_PEN_WIDTH
                if button.isChecked()
                else PLOT_PIN_UNSELECTED_PEN_WIDTH
            )
            pen = pg.mkPen(button.pin_color(), width=width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            bar.setPen(pen)

            if hovered:
                pin = bar.xData[0]
                bottom, top = bar.yData

                # Use a fraction of the spacing between pins so the outline scales with the plot.
                path = QPainterPath()
                rect = QRectF(pin - 0.1, bottom, 0.2, top - bottom)
                path.addRoundedRect(rect, 100, 2.5, Qt.SizeMode.RelativeSize)
                self._pin_outline.setPath(path)
                fill = button.pin_color() if button.isChecked() else None
                self._pin_outline.setBrush(pg.mkBrush(fill))
                self._pin_outline.show()

    def request_run(self):
        if self._protocol_config.recording_error is None:
            self.run_requested.emit()

    def get_selected_stim_channels(self) -> tuple[int, int] | None:
        return self._protocol_config.stimulation_pair

    def get_encoded_stim_port_values(self):
        pair = self.get_selected_stim_channels()
        if pair is None:
            raise ValueError(STIMULATION_PAIR_REQUIRED)
        return encode_stim_channel_pair(*pair)

    def set_nidaq_status(self, status: str):
        """Set the nidaq status label in the UI."""
        self.ui.nidaqStatusLabel.setText(f"Status: {status}")
