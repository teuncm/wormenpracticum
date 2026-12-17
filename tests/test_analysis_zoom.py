"""Check logarithmic zoom consistently across all analysis windows."""

import math
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pyqtgraph as pg
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPalette, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame

from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.hover_cursor import format_cursor_value
from app.feature.analysis.preview_view import PreviewView
from app.feature.analysis.vertical_scale import create_analysis_trace_plot
from app.shared.plot_zoom_control import LogarithmicZoomControl
from tools.worm_recording_gen import gen_dummy_recording


@pytest.mark.parametrize(
    "value, unit, expected",
    [
        (0.0, "s", "0.000 s"),
        (0.00234567, "s", "2.346 ms"),
        (1.25, "s", "1.250 s"),
        (-0.0042, "V", "-4.200 mV"),
        (0.0000123456, "V", "12.346 µV"),
    ],
)
def test_hover_cursor_formats_si_units(value, unit, expected):
    assert format_cursor_value(value, unit) == expected


@pytest.mark.parametrize(
    "view_type", [PreviewView, AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView]
)
def test_hover_cursor_tracks_recorded_samples_and_visible_pins(view_type):
    app = QApplication.instance() or QApplication([])
    view = view_type()
    data, payload = gen_dummy_recording(0.02, 3, 4)
    try:
        view.resize(1050, 720)
        view.show()
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        app.processEvents()
        panel = view.trace_panel
        cursor = panel.cursor
        assert not panel.plot.getAxis("left").grid
        rank = len(panel.stack.curves) - 1
        trace = panel.stack.curves[rank]
        times, samples = trace.getOriginalDataset()
        index = 32
        time = times[index]
        voltage = samples[index]
        position = QPointF(time + 0.1 * (times[index + 1] - time), panel.offsets[rank])
        point = cursor.lookup(position)
        assert point.x == pytest.approx(time)
        assert point.y == pytest.approx(voltage + panel.offsets[rank])
        assert format_cursor_value(time, "s") in point.text
        assert format_cursor_value(voltage, "V") in point.text
        assert f"Pin {rank + 1}" in point.text
        panel.plot.scene().sigMouseMoved.emit(panel.view_box.mapViewToScene(position))
        assert cursor.marker.isVisible()
        assert cursor.label.toPlainText() == point.text
        for line, coordinate in ((cursor.vertical, point.x), (cursor.horizontal, point.y)):
            assert line.isVisible()
            assert line.pen.style() == Qt.PenStyle.DashLine
            assert line.value() == pytest.approx(coordinate)
        panel.show_cursor.trigger()
        assert not cursor.vertical.isVisible()
        assert not cursor.horizontal.isVisible()
        assert not cursor.marker.isVisible()
        assert not cursor.label.isVisible()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def drag(viewport, button, start, end) -> None:
    """Drag like a user would, after pyqtgraph's mouse-move rate limit has passed.

    pyqtgraph drops move events that arrive within 1/mouseRateLimit seconds of the
    previous one. Simulated drags arrive microseconds apart, so without the pause a
    second drag on the same plot is silently ignored.
    """
    rate_limit = pg.getConfigOption("mouseRateLimit")
    if rate_limit > 0:
        QTest.qWait(math.ceil(1000 / rate_limit) + 5)
    QTest.mousePress(viewport, button, pos=start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, button, pos=end)


@pytest.mark.parametrize(
    "view_type", [PreviewView, AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView]
)
def test_recording_trace_zoom_stops_at_twenty_sample_periods(view_type):
    app = QApplication.instance() or QApplication([])
    view = view_type()
    data, payload = gen_dummy_recording(0.02, 2, 4)
    metadata = payload["metadata"]
    try:
        view.set_data(data, metadata, payload["experiment_config"])
        box = view.plot_widget.getViewBox()
        assert box.mouseEnabled() == [True, False]
        box.scaleBy(x=0.0001)
        lower, upper = box.viewRange()[0]
        assert upper - lower == pytest.approx(20 / metadata["sample_rate_hz"])

        trace = view.curve if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)) else view.curves[0]
        times, _ = trace.getOriginalDataset()
        assert times is not None
        assert np.count_nonzero((lower <= times) & (times <= upper)) >= 20
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_voltage_ticks_change_units_without_moving_the_trace_plot():
    app = QApplication.instance() or QApplication([])
    frame, plot, _ = create_analysis_trace_plot()
    try:
        frame.resize(700, 400)
        frame.show()
        axis = plot.getAxis("left")
        box = plot.getViewBox()
        box.setXRange(0, 0.02, padding=0)
        box.setYRange(-0.2, 0.2, padding=0)
        app.processEvents()
        frame.grab()
        original_geometry = box.geometry()
        original_label_x = axis.label.scenePos().x()
        assert axis.labelUnitPrefix == "m"

        box.setXRange(0, 0.000002, padding=0)
        box.setYRange(-2e-7, 2e-7, padding=0)
        app.processEvents()
        frame.grab()

        assert axis.labelUnitPrefix == "n"
        assert axis.label.scenePos().x() == original_label_x
        assert axis.tickStrings([1e-7], axis.autoSIPrefixScale, 1e-7) == ["100"]
        assert box.geometry() == original_geometry

        # A tight range away from zero needs extra digits in the tick labels.
        box.setYRange(0.7812, 0.7815, padding=0)
        app.processEvents()
        frame.grab()
        assert axis.labelUnitPrefix == "m"
        assert box.geometry() == original_geometry
        assert axis.label.scenePos().x() == original_label_x
    finally:
        frame.close()
        frame.deleteLater()
        app.processEvents()


def test_zoom_controls_share_the_same_width_and_slider_position():
    app = QApplication.instance() or QApplication([])
    stimulus = LogarithmicZoomControl(0.01, 1)
    analysis = LogarithmicZoomControl(1, 1000)
    for size in (7, 11, 16):
        for control in (stimulus, analysis):
            font = control.font()
            font.setPointSize(size)
            control.setFont(font)
            control.resize(control.sizeHint())
            control.show()
        app.processEvents()
        assert stimulus.width() == analysis.width()
        assert stimulus.slider.x() == analysis.slider.x()
    stimulus.close()
    analysis.close()


@pytest.mark.parametrize("window_type", [AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView])
def test_analysis_plot_navigation_is_horizontal_and_bounded(window_type):
    app = QApplication.instance() or QApplication([])
    view = window_type()
    data, payload = gen_dummy_recording(0.02, 3, 4)
    view.set_data(data, payload["metadata"], payload["experiment_config"])
    if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)):
        view.ui.detectionStartLineEdit.setText("1")
        view.ui.detectionEndLineEdit.setText("15")
        view._apply_detection_region()
        secondary = view.response_plot.plot_widget
    else:
        secondary = view.timing_plot

    try:
        view.resize(1050, 620)
        view.show()
        app.processEvents()
        for plot in (view.plot_widget, secondary):
            box = plot.getViewBox()
            assert box.mouseEnabled() == [True, False]
            full_x, original_y = plot.viewRange()
            span = full_x[1] - full_x[0]
            viewport = plot.viewport()
            center = plot.mapFromScene(box.sceneBoundingRect().center())

            wheel = QWheelEvent(
                QPointF(center),
                QPointF(viewport.mapToGlobal(center)),
                QPoint(),
                QPoint(0, 120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            app.sendEvent(viewport, wheel)
            zoomed_x, y_range = plot.viewRange()
            assert zoomed_x[1] - zoomed_x[0] < span
            assert y_range == pytest.approx(original_y)

            drag(viewport, Qt.MouseButton.RightButton, center, center + QPoint(40, 20))
            assert plot.viewRange()[0] == pytest.approx(zoomed_x)
            assert plot.viewRange()[1] == pytest.approx(original_y)

            drag(viewport, Qt.MouseButton.LeftButton, center, center + QPoint(40, 20))
            assert plot.viewRange()[0][0] < zoomed_x[0]
            assert plot.viewRange()[1] == pytest.approx(original_y)

            # Pan and zoom requests well beyond the data are clamped at both edges.
            box.translateBy(x=-10 * span)
            assert plot.viewRange()[0][0] == pytest.approx(full_x[0])
            box.translateBy(x=10 * span)
            assert plot.viewRange()[0][1] == pytest.approx(full_x[1])
            box.scaleBy(x=100)
            assert plot.viewRange()[0] == pytest.approx(full_x)
            assert plot.viewRange()[1] == pytest.approx(original_y)

            plot.setFocus()
            box.setFocus()
            QTest.keyClick(viewport, Qt.Key.Key_Plus)
            assert np.ptp(plot.viewRange()[0]) < span
            QTest.keyClick(viewport, Qt.Key.Key_Backspace)
            assert plot.viewRange()[0] == pytest.approx(full_x)
            assert plot.viewRange()[1] == pytest.approx(original_y)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    "window_type",
    [AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView, PreviewView],
)
def test_zoom_is_logarithmic_and_preserves_pin_positions_and_recording(window_type):
    app = QApplication.instance() or QApplication([])
    view = window_type()
    try:
        frame = view.plot_widget.parentWidget()
        assert isinstance(frame, QFrame)
        assert view.vertical_zoom.parentWidget() is frame
        assert not view.vertical_zoom.autoFillBackground()
        palette = frame.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#202124"))
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#f0f0f0"))
        frame.setPalette(palette)
        inherited = view.vertical_zoom.palette()
        assert inherited.color(QPalette.ColorRole.Window) == QColor("#202124")
        assert inherited.color(QPalette.ColorRole.WindowText) == QColor("#f0f0f0")
        assert not view.vertical_zoom.isEnabled()

        data, payload = gen_dummy_recording(0.02, 2, 4)
        original = data.copy(deep=True)
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        view.plot_widget.setXRange(0.002, 0.008, padding=0)
        time_range = view.plot_widget.viewRange()[0]
        count = 1 if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)) else 16
        base_span = 2.4 * data.drop(columns="t_(s)").abs().max().max() * count
        assert view.vertical_zoom.isEnabled()

        for position in (0, 50, 100, 150, 200, 250, 300, 0):
            view.vertical_zoom.slider.setValue(position)
            factor = 10 ** (position / 100)
            assert view.vertical_zoom.factor == pytest.approx(factor)
            lower, upper = view.plot_widget.viewRange()[1]
            span = base_span / factor
            assert upper - lower == pytest.approx(span)
            assert view.plot_widget.viewRange()[0] == pytest.approx(time_range)
            if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)):
                assert (lower, upper) == pytest.approx((-span / 2, span / 2))
                np.testing.assert_array_equal(
                    view.curve.getOriginalDataset()[1], data["ai0_(V)"]
                )
            else:
                for rank, label in enumerate(view.pin_labels):
                    assert (label.pos().y() - lower) / span == pytest.approx(
                        (rank + 0.5) / count
                    )
                if isinstance(view, PreviewView):
                    np.testing.assert_array_equal(
                        view.curves[0].getOriginalDataset()[1], data["ai0_(V)"]
                    )
                else:
                    # Zoom never scales measured voltage stored in marker tooltips.
                    assert all(
                        np.isfinite(point.data()["voltage_v"])
                        for point in view.peak_markers.points()
                    )

        view.vertical_zoom.slider.setValue(200)
        smaller = data.copy()
        smaller.iloc[:, 1:] *= 0.5
        view.set_data(smaller, payload["metadata"], payload["experiment_config"])
        assert view.vertical_zoom.factor == 100.0
        assert np.ptp(view.plot_widget.viewRange()[1]) == pytest.approx(base_span / 200)
        pd.testing.assert_frame_equal(data, original)

        view.set_data(None)
        assert not view.vertical_zoom.isEnabled()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()
