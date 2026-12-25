import pyqtgraph as pg
from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QCursor, QPainter, QPainterPath, QTransform
from PySide6.QtWidgets import (
    QDialog,
    QSizePolicy,
    QTabBar,
)

from app.feature.stimulus.pulse_tab_view import PulseTabView
from app.feature.stimulus.stimulus_cards import StimulusCards
from app.shared.constants import (
    DEFAULT_DUR_S,
    DEFAULT_LIMIT_V,
    DEFAULT_PULSE_GAP_S,
    DOUBLE_SPIN_STEP_S,
)
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.plot_zoom_control import LogarithmicZoomControl
from app.shared.trace_rendering import RecordingTrace, create_zero_baseline
from app.shared.view_helpers import (
    Blocker,
    active_plot_item,
    create_guide_line,
    create_plot_widget,
    double_spin_helper,
    setup_ui_custom,
)
from app.ui.generated.stimulus_window import Ui_StimulusWindow

DRAG_COLOR = "#002c62"


class PulseTabBar(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        return QSize(
            size.width(),
            size.height() + 15,
        )


class StimulusPreviewViewBox(HorizontalViewBox):
    """Navigate in time while keeping pulse selection and editing on the plot."""

    pulse_clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.pulse_intervals: list[tuple[float, float]] = []
        self.setAcceptHoverEvents(True)

    def _pulse_at(self, scene_position: QPointF) -> int | None:
        """Find the selectable pulse at this time, regardless of voltage."""
        time_s = self.mapSceneToView(scene_position).x()
        # Later pulses overwrite earlier ones where their samples overlap.
        for index in reversed(range(len(self.pulse_intervals))):
            start_s, end_s = self.pulse_intervals[index]
            if start_s <= time_s < end_s:
                return index
        return None

    def hoverMoveEvent(self, event):
        if self._pulse_at(event.scenePos()) is None:
            self.unsetCursor()
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        super().hoverMoveEvent(event)

    def mouseClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
            index = self._pulse_at(ev.scenePos())
            if index is not None:
                self.pulse_clicked.emit(index)
        else:
            super().mouseClickEvent(ev)


class PulseHandle(pg.TargetItem):
    """Report drag coordinates and let the preview place the handle after rounding."""

    drag_started = Signal()
    dragged = Signal(QPointF)

    def __init__(self, cursor: Qt.CursorShape, *, size: int, symbol: str):
        # Qt uses shape() for the cursor, hover and mouse grab. Disable the
        # second drag path that pyqtgraph offers beyond that shape.
        super().__init__(movable=False, size=size, symbol=symbol, pen="b", brush="w")
        # Build concentric silhouettes once in logical pixels. The thicker hover
        # outline grows inward, so the outside edge never changes during a drag.
        self._outer = self._symbol_path(symbol, size + 1)
        self._inner = self._symbol_path(symbol, size - 1)
        self._hover_inner = self._symbol_path(symbol, size - 3)
        self.setAcceptHoverEvents(True)
        self.setHoverPen(pg.mkPen(DRAG_COLOR, width=2))
        self.setHoverBrush("#48b4ff")
        self._pressed_brush = pg.mkBrush(DRAG_COLOR)
        self.setCursor(cursor)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)

    @staticmethod
    def _symbol_path(symbol: str, diameter: int) -> QPainterPath:
        path = QPainterPath()
        radius = diameter / 2
        if symbol == "o":
            path.addEllipse(QPointF(), radius, radius)
        else:
            path.addRect(-radius, -radius, diameter, diameter)
        return path

    def shape(self) -> QPainterPath:
        """Use a 24-pixel grab area at every zoom level."""
        transform = self.deviceTransform_()
        if transform is None:
            return super().shape() or QPainterPath()
        inverse, invertible = transform.inverted()
        if not invertible:
            return super().shape() or QPainterPath()
        hitbox = QPainterPath()
        hitbox.addEllipse(transform.map(QPointF()), 12, 12)
        return inverse.map(hitbox)

    def paint(self, p, *_):
        # Transform only the anchor. Extreme time-axis scaling otherwise affects
        # the rasterization of the stroke and fill differently.
        center = p.worldTransform().map(QPointF())
        p.save()
        p.setWorldTransform(QTransform.fromTranslate(center.x(), center.y()))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.moving:
            p.fillPath(self._outer, self._pressed_brush)
        else:
            p.fillPath(self._outer, self.currentPen.brush())
            inner = self._hover_inner if self.mouseHovering else self._inner
            p.fillPath(inner, self.currentBrush)
        p.restore()

    def hoverEvent(self, event):
        """Ignore pyqtgraph proximity events outside the native hitbox."""

    def hoverEnterEvent(self, event):
        self.setMouseHover(True)

    def hoverLeaveEvent(self, event):
        self.setMouseHover(False)

    def mousePressEvent(self, event):
        # Accept the press so Qt keeps delivering moves and the cursor during the drag.
        event.accept()
        self.symbolOffset = self.pos() - self.mapToView(event.pos())
        self.moving = True
        self.update()
        self.drag_started.emit()

    def mouseMoveEvent(self, event):
        if self.moving:
            self.dragged.emit(self.symbolOffset + self.mapToView(event.pos()))

    def mouseReleaseEvent(self, event):
        if self.moving:
            self.moving = False
            self.update()
            self.sigPositionChangeFinished.emit(self)


class StimulusView(QDialog):
    stimulus_edited = Signal()
    pulse_selection_changed = Signal(int)
    stimulus_selection_changed = Signal(int)
    previewPulseClicked = Signal(int)

    def __init__(self):
        super().__init__()

        self.ui = Ui_StimulusWindow()
        self.ui.setupUi(self)

        setup_ui_custom(self)

        self.setup_tabs()
        self.setup_widgets()
        self.connect_data_signals()

    def connect_data_signals(self):
        self.ui.nSpinBox.valueChanged.connect(self.stimulus_edited)
        self.stimulus_cards.step_selected.connect(self.stimulus_selection_changed)
        self.ui.durSpinBox.valueChanged.connect(self.stimulus_edited)

    def setup_widgets(self):
        self.stimulus_cards = StimulusCards()

        self.preview_view_box = StimulusPreviewViewBox()
        self.preview_view_box.pulse_clicked.connect(self.previewPulseClicked)
        self._preview_limit_v = 0.0
        self.amplitude_slider = LogarithmicZoomControl()
        self.amplitude_slider.slider.setAccessibleName("Stimulus voltage zoom")
        frame, plot = create_plot_widget(
            title="Stimulus",
            x_label="Time",
            x_units="ms",
            y_label="Voltage",
            y_units="V",
            view_box=self.preview_view_box,
            left_widget=self.amplitude_slider,
            bottom_widget=self.stimulus_cards,
        )
        self.amplitude_slider.zoomChanged.connect(self._set_preview_amplitude)
        self.set_voltage_limit(DEFAULT_LIMIT_V)

        # Display milliseconds while keeping waveform coordinates in seconds.
        time_axis = plot.getAxis("bottom")
        time_axis.enableAutoSIPrefix(False)
        time_axis.setScale(1000)

        self.ui.rightLayout.addWidget(frame, 1)
        self.plotWidget = plot
        self.start_handle = PulseHandle(
            Qt.CursorShape.SizeAllCursor, size=13, symbol="o"
        )
        self.end_handle = PulseHandle(
            Qt.CursorShape.SizeHorCursor, size=12, symbol="s"
        )
        for handle, tooltip in (
            (self.start_handle, "Drag to change pulse start and amplitude"),
            (self.end_handle, "Drag left or right to change pulse duration"),
        ):
            handle.setToolTip(tooltip)
            handle.setZValue(10)
            active_plot_item(plot).addItem(handle, ignoreBounds=True)
            handle.hide()

        double_spin_helper(
            self.ui.durSpinBox,
            default_val=DEFAULT_DUR_S * 1000,
            min_val=0.1,
            max_val=1000,
            step=DOUBLE_SPIN_STEP_S * 1000,
            decimals=1,
        )

    @property
    def duration_s(self) -> float:
        """Keep the editor's millisecond display local to the view."""
        return self.ui.durSpinBox.value() / 1000

    @duration_s.setter
    def duration_s(self, seconds: float) -> None:
        self.ui.durSpinBox.setValue(seconds * 1000)

    def set_voltage_limit(self, limit_v: float) -> None:
        """Fit the vertical scale to the output limit with room for its guides."""
        preview_limit_v = limit_v * 1.05
        if self._preview_limit_v == preview_limit_v:
            return

        self._preview_limit_v = preview_limit_v
        self.amplitude_slider.setToolTip(f"1× shows the ±{limit_v:g} V stimulus limits.")
        self.preview_view_box.setLimits(yMin=-preview_limit_v, yMax=preview_limit_v)
        self._set_preview_amplitude(self.amplitude_slider.factor)

    def _set_preview_amplitude(self, factor: float) -> None:
        """Set the visible voltage around zero without changing the time window."""
        limit = self._preview_limit_v / factor
        self.preview_view_box.setYRange(-limit, limit, padding=0)

    def setup_tabs(self):
        self.ui.segmentTabWidget.setTabBar(PulseTabBar())
        self.ui.segmentTabWidget.setTabsClosable(True)
        self.ui.segmentTabWidget.tabCloseRequested.connect(self.handle_close_tab)
        self.ui.segmentTabWidget.setMovable(True)
        tab_bar = self.ui.segmentTabWidget.tabBar()
        tab_bar.setUsesScrollButtons(True)
        tab_bar.tabMoved.connect(self._pulse_list_changed)
        self.ui.segmentTabWidget.currentChanged.connect(self.pulse_selection_changed)

        # Add base segment tab.
        self.add_segment_tab()

        self.ui.add_pulse_button.clicked.connect(self.add_segment_tab)

        self.ui.segmentTabWidget.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )

    def _pulse_list_changed(self, *_):
        """Renumber the editors and publish a single structural edit."""
        for i in range(self.ui.segmentTabWidget.count()):
            self.ui.segmentTabWidget.setTabText(i, f"Pulse {i + 1}")

        self.stimulus_edited.emit()

    def handle_close_tab(self, index):
        with Blocker(self.ui.segmentTabWidget):
            self.remove_pulse_tab(index)
        self._pulse_list_changed()

    def remove_pulse_tab(self, index: int) -> None:
        """Remove the tab and dispose of the pulse editor owned by it."""
        tabs = self.ui.segmentTabWidget
        editor = tabs.widget(index)
        if editor is None:
            return
        tabs.removeTab(index)
        editor.deleteLater()

    def add_segment_tab(self):
        """Add a pulse after the latest endpoint, keeping a gap between pulses."""
        segment = PulseTabView()

        tabs = self.ui.segmentTabWidget
        if tabs.count():
            # Tabs can be reordered, so find the last pulse in time.
            latest_end_s = 0.0
            for i in range(tabs.count()):
                widget = tabs.widget(i)
                if not isinstance(widget, PulseTabView):
                    continue
                pulse = widget.to_pulse()
                latest_end_s = max(latest_end_s, pulse.start_s + pulse.dur_s)

            segment.update_fields(start_s=latest_end_s + DEFAULT_PULSE_GAP_S)

        # Adding a tab also selects it. Only the completed edit should redraw.
        with Blocker(tabs):
            index = tabs.addTab(segment, "")
            tabs.setCurrentIndex(index)

        segment.segmentChanged.connect(self.stimulus_edited)
        self._pulse_list_changed()

    def clear_plot(self):
        # Keep the handle items attached so the scene can finish an active drag.
        for item in list(active_plot_item(self.plotWidget).items):
            if item not in (self.start_handle, self.end_handle):
                self.plotWidget.removeItem(item)

    def position_pulse_handles(
        self, start_s: float, end_s: float, first_phase_v: float
    ) -> None:
        """Place the amplitude handle at the pulse level and the duration handle at zero."""
        self.start_handle.setPos(start_s, first_phase_v)
        self.start_handle.show()
        self.show_duration_handle(end_s)

    def show_duration_handle(self, end_s: float) -> None:
        """Expose the pulse endpoint on the baseline, even for a collapsed pulse."""
        self.end_handle.setPos(end_s, 0.0)
        self.end_handle.show()

    def hide_pulse_handles(self) -> None:
        for handle in (self.start_handle, self.end_handle):
            if not handle.moving:
                handle.hide()

    def draw_zero_line(self):
        self.plotWidget.addItem(create_zero_baseline(), ignoreBounds=True)

    def update_train_plot(self, plot_data, color, width=1):
        """Share one baseline across all stimuli and the selected pulse overlay."""
        trace = RecordingTrace(pen=pg.mkPen(color=color, width=width), show_baseline=False)
        self.plotWidget.addItem(trace)
        trace.set_samples(*plot_data)

    def draw_segment_bounds(self, start_s: float, end_s: float) -> None:
        """Mark the highlighted pulse's visible start and end."""
        for boundary in (start_s, end_s):
            self.plotWidget.addItem(create_guide_line(boundary, 90, color="#228be6"))

    def draw_voltage_limit(self, limit_v):
        self.plotWidget.addItem(
            create_guide_line(
                limit_v, 0, color="r", style=Qt.PenStyle.DashLine, alpha=150
            )
        )
        self.plotWidget.addItem(
            create_guide_line(
                -limit_v,
                0,
                color="r",
                style=Qt.PenStyle.DashLine,
                alpha=150,
            )
        )
