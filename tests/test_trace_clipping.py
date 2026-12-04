import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.preview_view import PreviewView
from app.shared.view_helpers import active_plot_item
from tools.worm_recording_gen import gen_dummy_recording


@pytest.mark.parametrize(
    "view_type", [PreviewView, AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView]
)
def test_display_clamp_moves_markers_without_changing_measurements(view_type):
    app = QApplication.instance() or QApplication([])
    view = view_type()
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data[["t_(s)", "ai0_(V)", "ai1_(V)"]].copy()
    data.iloc[:, 1:] = 0.0
    data.iloc[5, 1:] = 1.0
    data.iloc[10, 1:] = 2.0
    data.iloc[15, 1:] = -1.5
    data.iloc[25, 1:] = np.inf
    original = data.copy(deep=True)
    timestamps = np.asarray(data["t_(s)"])

    try:
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        if isinstance(view, AnalyzeIOView):
            view.ui.detectionStartLineEdit.setText("0")
            view.ui.detectionEndLineEdit.setText("6")
            view._apply_detection_region()

        curves = [view.curve] if isinstance(view, AnalyzeIOView) else view.curves
        samples = []
        for curve in curves:
            _, voltage = curve.getOriginalDataset()
            assert voltage is not None
            samples.append(voltage.copy())
        original_ranges = np.array(view.plot_widget.viewRange())
        analysis_points = None
        if isinstance(view, AnalyzeIOView):
            analysis_points = view.response_plot.response_points
        elif isinstance(view, AnalyzeSpeedView):
            analysis_points = view.timing_points
        before_analysis = analysis_points.getData() if analysis_points is not None else None

        title = active_plot_item(view.plot_widget).titleLabel
        title_text = title.item.toPlainText()
        assert view.trace_clipping.action.text() == "Clip traces (display only)"
        assert "Display clipping on" not in title_text
        view.trace_clipping.action.trigger()
        assert view.trace_clipping.action.isChecked()
        assert title.item.toPlainText() == f"{title_text} · Display clipping on"
        assert title.toolTip() == "Peak detection and measurements use the full filtered signal."
        np.testing.assert_array_equal(view.plot_widget.viewRange(), original_ranges)
        for curve, values in zip(curves, samples, strict=True):
            np.testing.assert_array_equal(curve.getOriginalDataset()[1], values)

        view.vertical_zoom.slider.setValue(100)
        half_band = np.ptp(view.plot_widget.viewRange()[1]) / (2 * len(curves))
        assert half_band == pytest.approx(0.24)
        for curve, values in zip(curves, samples, strict=True):
            expected = values.copy()
            finite = np.isfinite(expected)
            expected[finite] = np.clip(expected[finite], -half_band, half_band)
            clipped = curve.getOriginalDataset()[1]
            assert clipped is not None
            np.testing.assert_allclose(clipped, expected)

        if not isinstance(view, PreviewView):
            markers = view.peak_markers.points()
            assert len(markers) == 2 * len(curves)
            for point in markers:
                info = point.data()
                pin = int(info["pin"].split()[-1])
                offset = curves[pin - 1].pos().y()
                maximum = info["kind"] == "maximum"
                assert point.pos().y() == pytest.approx(
                    offset + (half_band if maximum else -half_band)
                )
                assert info["voltage_v"] == (2.0 if maximum else -1.5)
                assert point.pos().x() == pytest.approx(timestamps[10 if maximum else 15])

        if analysis_points is not None:
            assert before_analysis is not None
            np.testing.assert_array_equal(analysis_points.getData(), before_analysis)
        if isinstance(view, AnalyzeSpeedView):
            _, marker_voltages = view.timing_markers.getData()
            np.testing.assert_allclose(
                marker_voltages, [half_band + curve.pos().y() for curve in curves]
            )

        view.vertical_zoom.slider.setValue(0)
        for curve, values in zip(curves, samples, strict=True):
            np.testing.assert_array_equal(curve.getOriginalDataset()[1], values)

        view.vertical_zoom.slider.setValue(100)
        view.trace_clipping.action.trigger()
        assert not view.trace_clipping.action.isChecked()
        assert title.item.toPlainText() == title_text
        assert not title.toolTip()
        for curve, values in zip(curves, samples, strict=True):
            np.testing.assert_array_equal(curve.getOriginalDataset()[1], values)
        np.testing.assert_array_equal(data.to_numpy(), original.to_numpy())
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_single_pin_clips_to_the_current_viewport():
    app = QApplication.instance() or QApplication([])
    view = AnalyzeIOView()
    data, payload = gen_dummy_recording(0.02, 1, 4)
    view.set_data(data, payload["metadata"], payload["experiment_config"])

    try:
        view.trace_clipping.action.trigger()
        view.plot_widget.getViewBox().setYRange(-0.01, 0.02, padding=0)
        voltages = view.curve.getOriginalDataset()[1]
        assert voltages is not None
        assert np.min(voltages) == pytest.approx(-0.01)
        assert np.max(voltages) == pytest.approx(0.02)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_stacked_clipping_follows_manual_zoom_without_crossing_pin_rows():
    app = QApplication.instance() or QApplication([])
    view = AnalyzeTetanusView()
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data.reindex(columns=["t_(s)", "ai0_(V)", "ai1_(V)"])
    data.iloc[10, 1:] = 2.0
    view.set_data(data, payload["metadata"], payload["experiment_config"])

    try:
        view.trace_clipping.action.trigger()
        box = view.plot_widget.getViewBox()
        box.setYRange(-0.2, 0.6, padding=0)
        assert view.trace_clipping.clip_voltage(2.0) == pytest.approx(0.2)
        assert view.trace_clipping.clip_voltage(-2.0) == pytest.approx(-0.2)

        box.setYRange(-10, 10, padding=0)
        pin_spacing = view.curves[1].pos().y() - view.curves[0].pos().y()
        assert view.trace_clipping.clip_voltage(10) == pytest.approx(pin_spacing / 2)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()
