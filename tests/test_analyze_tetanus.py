import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QComboBox

from app.app_model import AppModel
from app.feature.analysis.analysis_controller import AnalysisController
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def tetanus_analysis():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = AnalyzeTetanusView()
    controller = AnalysisController(model, view)
    yield model, view, controller
    view.close()
    view.deleteLater()
    app.processEvents()


def test_tetanus_shows_all_samples_and_pins_without_selectors(tetanus_analysis):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    voltage_range = view.plot_widget.viewRange()[1]
    pin_spacing = (voltage_range[1] - voltage_range[0]) / 16
    assert view.ui.recordingStatusLabel.isHidden()
    assert not view.findChildren(QComboBox)
    assert len(view.curves) == len(view.pin_labels) == 16
    for pin, curve in enumerate(view.curves):
        x, y = curve.getOriginalDataset()
        np.testing.assert_array_equal(x, data["t_(s)"])
        np.testing.assert_array_equal(y, data[f"ai{pin}_(V)"])
        assert curve.pos().y() == pytest.approx(pin * pin_spacing)
        assert view.pin_labels[pin].toPlainText() == f"Pin {pin + 1}"
    filtered = data.copy()
    filtered["ai3_(V)"] *= 2
    model.update_filtered_data(filtered)
    np.testing.assert_allclose(
        view.curves[3].getOriginalDataset()[1], filtered["ai3_(V)"]
    )
    assert view.curves[3].pos().y() == pytest.approx(3 * pin_spacing)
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
    pin_spacing = 2.4 * 0.8 * 16
    curves = list(view.curves)
    view.plot_widget.setRange(xRange=(5.001, 5.005), yRange=(-1, 1), padding=0)
    previous_range = view.plot_widget.viewRange()
    view.display_options.minimum.setChecked(show_min)
    view.display_options.maximum.setChecked(show_max)
    assert view.curves == curves
    assert view.plot_widget.viewRange() == previous_range
    points = view.peak_markers.points()
    assert len(points) == 16 * 3 * (show_min + show_max)
    for point in points:
        info = point.data()
        pin = int(info["pin"].split()[1])
        minimum = info["kind"] == "minimum"
        sample = (info["number"] - 1) * size + (0 if minimum else 2)
        voltage = (-0.8 if minimum else 0.4) * pin
        assert point.pos().x() == data["t_(s)"].iloc[sample]
        assert point.pos().y() == pytest.approx(voltage + (pin - 1) * pin_spacing)
        assert info["voltage_v"] == voltage
        tooltip = view._peak_tooltip(point.pos().x(), point.pos().y(), info)
        assert f"Pin {pin} · Stimulus {info['number']}" in tooltip
        assert f"Recorded {info['kind']}: {voltage:.6g} V" in tooltip


def test_tetanus_replaces_measurements_and_clears(tetanus_analysis):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    old_curves = list(view.curves)
    data, payload = gen_dummy_recording(0.01, 1, 4)
    data = data[["t_(s)", "ai15_(V)", "ai0_(V)"]]
    data["ai15_(V)"] = np.nan
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert [label.toPlainText() for label in view.pin_labels] == ["Pin 1", "Pin 16"]
    assert len(view.peak_markers.points()) == 2
    assert all(point.data()["number"] == 1 for point in view.peak_markers.points())
    assert all(curve not in view.plot_widget.listDataItems() for curve in old_curves)
    np.testing.assert_array_equal(
        view.curves[0].getOriginalDataset()[1], data["ai0_(V)"]
    )
    model.clear_experiment_data()
    assert not view.curves
    assert not view.pin_labels
    assert len(view.peak_markers.points()) == 0
    assert not view.response_plot.points.points().size
    assert not view.response_plot._curves
    assert not view.display_options.minimum.isEnabled()
    assert not view.display_options.maximum.isEnabled()


@pytest.mark.parametrize("metadata", [{}, {"stimulus_size_samples": 0}])
def test_tetanus_keeps_full_traces_when_boundaries_are_missing(
    tetanus_analysis, metadata
):
    model, view, _ = tetanus_analysis
    data, _ = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, metadata, {})
    assert len(view.curves) == 16
    assert len(view.peak_markers.points()) == 0
    assert not view.response_plot.points.points().size
    assert not view.display_options.minimum.isEnabled()
    assert "Min/max detection unavailable" in view.ui.recordingStatusLabel.text()


def test_tetanus_tracks_bounded_peak_amplitudes_on_the_recording_timeline(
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
    np.testing.assert_array_equal(trend.points.getData()[1], [8] * 4 + [4] * 4)

    view.ui.detectionStartLineEdit.setText(str(sample_ms))
    view.ui.detectionEndLineEdit.setText(str(4 * sample_ms))
    view._apply_detection_region()

    times = np.asarray(data["t_(s)"])[[3, size + 2, 2 * size + 3, 3 * size + 2]]
    np.testing.assert_array_equal(trend._curves[0].getOriginalDataset()[0], times)
    np.testing.assert_array_equal(
        trend.points.getData()[1], [1.0, 0.6, 0.4, 0.1, 0.5, 0.2, 0.05]
    )
    np.testing.assert_array_equal(trend._curves[1].opts["connect"], [False, True, False])

    # Display clipping and marker visibility only affect the upper plot.
    view.trace_clipping.action.setChecked(True)
    view.display_options.minimum.setChecked(False)
    view.display_options.maximum.setChecked(False)
    assert not view.peak_markers.points().size
    assert trend.points.getData()[1][0] == 1.0
    point = trend.points.points()[0]
    tooltip = trend.points.opts["tip"](
        x=point.pos().x(), y=point.pos().y(), data=point.data()
    )
    assert "Pin 1 · Stimulus 1" in tooltip
    assert "Peak amplitude: 1 V (-1 V recorded)" in tooltip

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
    assert trend.plot_widget.viewRange() == previous_range
    np.testing.assert_array_equal(
        trend.points.getData()[1], [0.5, 0.3, 0.2, 0.05, 0.5, 0.2, 0.05]
    )

    view.pins_selector.setText("2")
    view.pins_selector.editingFinished.emit()
    view.stimuli_selector.setText("1, 4")
    view.stimuli_selector.editingFinished.emit()
    assert len(trend._curves) == 1
    assert [point.data().stimulus for point in trend.points.points()] == [1, 4]
    np.testing.assert_array_equal(trend._curves[0].opts["connect"], [False, False])

    view.ui.detectionStartLineEdit.setText("30")
    view.ui.detectionEndLineEdit.clear()
    view._apply_detection_region()
    assert not trend.points.points().size
    assert not trend._curves


def test_tetanus_amplitude_uses_total_span_and_preserves_time_zoom(tetanus_analysis):
    model, view, _ = tetanus_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.plot_widget.setXRange(0.001, 0.005, padding=0)
    previous_x_range = view.plot_widget.viewRange()[0]

    minimum, maximum = view.plot_widget.viewRange()[1]
    curves = view.curves.copy()
    guides = view.guide_lines["start"].copy()
    measurements = view._extrema
    view.vertical_zoom.slider.setValue(100)
    pin_spacing = (maximum - minimum) / 160

    assert view.plot_widget.viewRange()[0] == pytest.approx(previous_x_range)
    assert view.plot_widget.viewRange()[1] == pytest.approx((minimum / 10, maximum / 10))
    assert view.curves == curves
    assert view.guide_lines["start"] == guides
    assert view._extrema is measurements
    for rank, curve in enumerate(curves):
        assert curve.pos().y() == pytest.approx(rank * pin_spacing)
    for point in view.peak_markers.points():
        measurement = point.data()
        rank = int(measurement["pin"].split()[1]) - 1
        assert point.pos().y() == pytest.approx(
            measurement["voltage_v"] + rank * pin_spacing
        )
