import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.app_model import AppModel
from app.feature.analysis.analysis_controller import AnalysisController
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def tetanus_analysis(set_detection_bounds):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = AnalyzeTetanusView()
    controller = AnalysisController(model, view)
    set_detection_bounds(view)
    yield model, view, controller
    view.close()
    view.deleteLater()
    app.processEvents()


def test_tetanus_shows_one_pin_and_preserves_selection_after_filtering(tetanus_analysis):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    voltage_range = view.plot_widget.viewRange()[1]
    assert view.recording_status.isHidden()
    assert view.pin_selector.count() == 16
    assert len(view.trace_panel.stack.curves) == 1
    x, y = view.curve.getOriginalDataset()
    np.testing.assert_array_equal(x, data["t_(s)"])
    np.testing.assert_array_equal(y, data["ai0_(V)"])

    view.pin_selector.setCurrentIndex(3)
    filtered = data.copy()
    filtered["ai3_(V)"] *= 2
    model.update_filtered_data(filtered)
    assert view.pin_selector.currentIndex() == 3
    np.testing.assert_allclose(view.curve.getOriginalDataset()[1], filtered["ai3_(V)"])
    assert view.plot_widget.viewRange()[1] == pytest.approx(voltage_range)


@pytest.mark.parametrize(
    "show_min, show_max", [(True, False), (False, True), (True, True), (False, False)]
)
def test_tetanus_extrema_per_stimulus_and_pin(tetanus_analysis, show_min, show_max):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    size = payload["metadata"]["stimulus_size_samples"]
    for pin in range(16):
        data[f"ai{pin}_(V)"] = np.tile(np.resize([-0.8, -0.8, 0.4, 0.4], size), 3) * (
            pin + 1
        )
    data["t_(s)"] += 5
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.pin_selector.setCurrentIndex(2)
    curve = view.curve
    view.plot_widget.setRange(xRange=(5.001, 5.005), yRange=(-1, 1), padding=0)
    previous_range = view.plot_widget.viewRange()
    view.display_options.minimum.setChecked(show_min)
    view.display_options.maximum.setChecked(show_max)
    assert view.curve is curve
    assert view.plot_widget.viewRange() == previous_range
    points = view.peak_markers.points()
    assert len(points) == 3 * (show_min + show_max)
    for point in points:
        info = point.data()
        pin = int(info["pin"].split()[1])
        assert pin == 3
        minimum = info["kind"] == "minimum"
        sample = (info["number"] - 1) * size + (0 if minimum else 2)
        voltage = (-0.8 if minimum else 0.4) * pin
        assert point.pos().x() == data["t_(s)"].iloc[sample]
        assert point.pos().y() == pytest.approx(voltage)
        assert info["voltage_v"] == voltage
        tooltip = view._peak_tooltip(point.pos().x(), point.pos().y(), info)
        assert f"Pin {pin} · Stimulus {info['number']}" in tooltip
        assert f"Recorded {info['kind']}: {voltage:.6g} V" in tooltip


def test_tetanus_replaces_measurements_and_clears(tetanus_analysis):
    model, view, _ = tetanus_analysis
    plot = view.response_plot.plot_widget
    assert plot.viewRange()[0] == pytest.approx((0.5, 16.5))

    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert plot.viewRange()[0] == pytest.approx((0.5, 3.5))
    data, payload = gen_dummy_recording(0.01, 1, 4)
    data = data[["t_(s)", "ai15_(V)", "ai0_(V)"]]
    data["ai15_(V)"] = np.nan
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert view.pin_selector.count() == 2
    assert view.pin_selector.currentText().startswith("Pin 1:")
    assert len(view.peak_markers.points()) == 2
    assert all(point.data()["number"] == 1 for point in view.peak_markers.points())
    np.testing.assert_array_equal(view.curve.getOriginalDataset()[1], data["ai0_(V)"])
    view.pin_selector.setCurrentIndex(0)
    assert not view.peak_markers.points().size
    assert not view.response_plot.points.points().size
    model.clear_experiment_data()
    assert plot.viewRange()[0] == pytest.approx((0.5, 16.5))
    assert view.curve.getData()[0] is None
    assert view.pin_selector.count() == 0
    assert len(view.peak_markers.points()) == 0
    assert not view.response_plot.points.points().size
    assert view.display_options.minimum.isEnabled()
    assert view.display_options.maximum.isEnabled()


@pytest.mark.parametrize("metadata", [{}, {"stimulus_size_samples": 0}])
def test_tetanus_keeps_full_traces_when_boundaries_are_missing(
    tetanus_analysis, metadata
):
    model, view, _ = tetanus_analysis
    data, _ = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, metadata, {})
    np.testing.assert_array_equal(view.curve.getOriginalDataset()[1], data["ai0_(V)"])
    assert len(view.peak_markers.points()) == 0
    assert not view.response_plot.points.points().size
    assert view.display_options.minimum.isEnabled()
    assert not view.stimuli_selector.isEnabled()
    assert "Peak markers unavailable:" in view.recording_status.text()


def test_tetanus_tracks_bounded_peak_voltages_by_stimulus_number(
    tetanus_analysis,
):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 4, 4)
    metadata = payload["metadata"]
    size = metadata["stimulus_size_samples"]
    sample_ms = 1000 / metadata["sample_rate_hz"]
    data = data[["t_(s)", "ai0_(V)", "ai1_(V)"]].copy()
    data["t_(s)"] += 5

    # A large early artifact precedes a smaller, fading biphasic response.
    pin_1 = np.zeros((4, size))
    pin_1[:, 0] = 8
    pin_1[:, 2] = [0.8, 0.6, 0.3, 0.1]
    pin_1[:, 3] = [-1.0, -0.5, -0.4, -0.05]
    pin_2 = pin_1 / 2
    pin_2[1, 1:5] = np.nan
    data["ai0_(V)"] = pin_1.ravel()
    data["ai1_(V)"] = pin_2.ravel()
    model.update_recording(data, metadata, payload["experiment_config"])

    trend = view.response_plot
    np.testing.assert_array_equal(trend.points.getData()[1], [8] * 4)

    view.ui.detectionStartLineEdit.setText(str(sample_ms))
    view.ui.detectionEndLineEdit.setText(str(4 * sample_ms))
    view._apply_detection_region()

    assert trend.plot_widget.getAxis("bottom").labelText == "Stimulus number"
    assert trend.plot_widget.listDataItems() == [trend.points]
    np.testing.assert_array_equal(trend.points.getData()[0], [1, 2, 3, 4])
    np.testing.assert_array_equal(trend.points.getData()[1], [0.8, 0.6, 0.3, 0.1])

    # Display clipping and marker visibility only affect the upper plot.
    view.trace_clipping.action.setChecked(True)
    view.display_options.minimum.setChecked(False)
    view.display_options.maximum.setChecked(False)
    assert not view.peak_markers.points().size
    assert trend.points.getData()[1][0] == 0.8
    point = trend.points.points()[0]
    tooltip = trend.points.opts["tip"](
        x=point.pos().x(), y=point.pos().y(), data=point.data()
    )
    assert "Stimulus 1" in tooltip
    assert "Maximum: 0.8 V" in tooltip
    assert point.data() == data["t_(s)"].iloc[2]

    box = trend.plot_widget.getViewBox()
    full_x, original_y = box.viewRange()
    assert box.mouseEnabled() == [True, False]
    box.scaleBy(x=0.5)
    assert np.ptp(box.viewRange()[0]) < np.ptp(full_x)
    box.translateBy(x=1)
    assert box.viewRange()[0][1] == pytest.approx(full_x[1])
    assert box.viewRange()[1] == original_y

    previous_range = trend.plot_widget.viewRange()
    filtered = data.copy()
    filtered["ai0_(V)"] *= 0.5
    model.update_filtered_data(filtered)
    x_range, y_range = trend.plot_widget.viewRange()
    assert x_range == pytest.approx(previous_range[0])
    assert y_range[0] < 0.05 and y_range[1] > 0.4
    assert np.ptp(y_range) == pytest.approx(np.ptp(previous_range[1]) / 2)
    np.testing.assert_array_equal(
        trend.points.getData()[1], [0.4, 0.3, 0.15, 0.05]
    )

    view.pin_selector.setCurrentIndex(1)
    np.testing.assert_array_equal(trend.points.getData()[0], [1, 3, 4])
    np.testing.assert_array_equal(trend.points.getData()[1], [0.4, 0.15, 0.05])

    view.stimuli_selector.setText("1, 4")
    view.stimuli_selector.editingFinished.emit()
    np.testing.assert_array_equal(trend.points.getData()[0], [1, 4])

    view.ui.detectionStartLineEdit.setText("30")
    view.ui.detectionEndLineEdit.clear()
    view._apply_detection_region()
    assert not trend.points.points().size


def test_tetanus_amplitude_uses_total_span_and_preserves_time_zoom(tetanus_analysis):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.plot_widget.setXRange(0.001, 0.005, padding=0)
    previous_x_range = view.plot_widget.viewRange()[0]

    minimum, maximum = view.plot_widget.viewRange()[1]
    curve = view.curve
    view.display_options.stimulus_onsets.setChecked(True)
    guides = view.guide_lines["start"].copy()
    measurements = view._response_peaks
    view.vertical_zoom.slider.setValue(100)

    assert view.plot_widget.viewRange()[0] == pytest.approx(previous_x_range)
    assert view.plot_widget.viewRange()[1] == pytest.approx((minimum / 10, maximum / 10))
    assert view.curve is curve
    assert view.guide_lines["start"] == guides
    assert view._response_peaks is measurements
    for point in view.peak_markers.points():
        assert point.pos().y() == pytest.approx(point.data()["voltage_v"])
