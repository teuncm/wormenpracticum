import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from app.app_model import AppModel
from app.feature.analysis.analysis_controller import AnalysisController
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.recording_layout import StimulusResponse
from app.feature.analysis.stimulus_peaks import bounded_extrema
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def speed_analysis(set_detection_bounds):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = AnalyzeSpeedView()
    controller = AnalysisController(model, view)
    set_detection_bounds(view)
    yield model, view, controller
    view.close()
    view.deleteLater()
    app.processEvents()


def test_speed_shows_one_stimulus_across_all_pins_with_total_amplitude(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    original = data.copy()
    size = payload["metadata"]["stimulus_size_samples"]
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert view.ui.stimulusComboBox.count() == 3
    assert len(view.curves) == len(view.pin_labels) == 16
    view.ui.stimulusComboBox.setCurrentIndex(1)
    voltage_range = view.plot_widget.viewRange()[1]
    pin_spacing = (voltage_range[1] - voltage_range[0]) / 16
    for pin, curve in enumerate(view.curves):
        x, y = curve.getOriginalDataset()
        segment = data.iloc[size : 2 * size]
        np.testing.assert_allclose(x, segment["t_(s)"] - segment["t_(s)"].iloc[0])
        np.testing.assert_array_equal(y, segment[f"ai{pin}_(V)"])
        assert curve.pos().y() == pytest.approx(pin * pin_spacing)
        assert view.pin_labels[pin].toPlainText() == str(pin + 1)
    assert view.ui.recordingStatusLabel.isHidden()
    assert np.array_equal(data.to_numpy(), original.to_numpy())

    filtered = data.copy()
    filtered["ai3_(V)"] *= 2
    model.update_filtered_data(filtered)
    assert view.ui.stimulusComboBox.currentIndex() == 1
    assert view.plot_widget.viewRange()[1] == pytest.approx(voltage_range)
    np.testing.assert_allclose(
        view.curves[3].getOriginalDataset()[1],
        filtered["ai3_(V)"].iloc[size : 2 * size],
    )
    assert view.curves[3].pos().y() == pytest.approx(3 * pin_spacing)


def test_speed_uses_physical_pin_order_and_saved_sample_boundaries(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.0137, 2, 4)
    data = data.reindex(columns=["t_(s)", "ai15_(V)", "ai2_(V)", "ai0_(V)"])
    data["t_(s)"] += 5
    model.update_recording(data, payload["metadata"], {})
    assert [label.toPlainText() for label in view.pin_labels] == [
        "1",
        "3",
        "16",
    ]
    view.ui.stimulusComboBox.setCurrentIndex(1)
    size = payload["metadata"]["stimulus_size_samples"]
    x, y = view.curves[0].getOriginalDataset()
    assert len(x) == size
    assert x[0] == 0
    np.testing.assert_array_equal(y, data["ai0_(V)"].iloc[size:])


def test_speed_timing_and_distance_respect_missing_and_unusable_pins(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data.reindex(columns=["t_(s)", "ai7_(V)", "ai3_(V)", "ai0_(V)"])
    for column, response_peak in (("ai0_(V)", 12), ("ai7_(V)", 16)):
        samples = np.zeros(len(data))
        samples[2] = 0.05
        samples[response_peak - 3] = 0.001
        samples[response_peak] = 0.005
        data[column] = samples
    data["ai3_(V)"] = np.nan
    metadata = payload["metadata"]
    del metadata[
        "pin_channels"
    ]  # Legacy CSV channel names still identify physical pins.
    model.update_recording(data, metadata, payload["experiment_config"])
    times_ms = data["t_(s)"].to_numpy() * 1000

    assert [label.toPlainText() for label in view.pin_labels] == [
        "1",
        "4",
        "8",
    ]
    x, y = view.timing_points.getData()
    np.testing.assert_allclose(x, [0, 0.021])
    np.testing.assert_allclose(y, times_ms[[2, 2]] / 1000)

    point = view.timing_points.points()[-1]
    tooltip = view.timing_points.opts["tip"](
        x=point.pos().x(), y=point.pos().y(), data=point.data()
    )
    assert tooltip == f"Pin 8\nDistance: 21 mm\nPeak time: {times_ms[2]:.6g} ms"

    view.pins_selector.setText("1, 8")
    view.pins_selector.editingFinished.emit()
    view.ui.detectionStartLineEdit.setText("2")
    view._apply_detection_region()
    assert [label.toPlainText() for label in view.pin_labels] == ["1", "8"]
    assert view.pin_distance.text() == "Pins 1 and 8 are 21 mm apart."
    assert not view.pin_distance.isHidden()
    x, y = view.timing_points.getData()
    np.testing.assert_allclose(x, [0, 0.021])
    np.testing.assert_allclose(y, times_ms[[12, 16]] / 1000)
    view.display_options.minimum.setChecked(False)
    np.testing.assert_allclose(view.peak_markers.getData()[0], times_ms[[12, 16]] / 1000)

    view.timing_plot.setXRange(0.005, 0.015, padding=0)
    timing_range = view.timing_plot.viewRange()
    view.vertical_zoom.slider.setValue(100)
    assert view.timing_plot.viewRange() == timing_range
    np.testing.assert_allclose(view.timing_points.getData()[0], [0, 0.021])
    np.testing.assert_allclose(view.timing_points.getData()[1], times_ms[[12, 16]] / 1000)
    np.testing.assert_allclose(
        view.peak_markers.getData()[1],
        [0.005, 0.005 + view.curves[1].pos().y()],
    )

    # Hiding both markers must leave the timing calculation intact.
    view.display_options.maximum.setChecked(False)
    assert not view.peak_markers.points().size
    view.pins_selector.setText("4, 8")
    view.pins_selector.editingFinished.emit()
    assert view.pin_distance.text() == "Pins 4 and 8 are 12 mm apart."
    np.testing.assert_allclose(view.timing_points.getData()[0], [0.021])

    view.set_pin_spacing(3.75)
    assert view.pin_distance.text() == "Pins 4 and 8 are 15 mm apart."
    np.testing.assert_allclose(view.timing_points.getData()[0], [0.02625])
    np.testing.assert_allclose(view.timing_points.getData()[1], times_ms[[16]] / 1000)

    original_range = view.timing_plot.viewRange()
    filtered = data.copy()
    filtered["ai7_(V)"] = filtered["ai7_(V)"].shift(2, fill_value=0)
    model.update_filtered_data(filtered)
    np.testing.assert_allclose(view.timing_points.getData()[1], times_ms[[18]] / 1000)
    x_range, y_range = view.timing_plot.viewRange()
    assert x_range == pytest.approx(original_range[0])
    assert np.mean(y_range) == pytest.approx(times_ms[18] / 1000)


def test_bounded_extrema_use_global_values_and_earliest_ties():
    response = StimulusResponse(
        1,
        np.arange(10) / 1000 + 1,
        np.array([0, 0.1, -0.2, np.nan, 0, 0.5, 0.5, 0, -0.3, 0]),
        None,
    )
    extrema = bounded_extrema(response, (None, None))
    assert extrema["max"] == pytest.approx((1.005, 0.5))
    assert extrema["min"] == pytest.approx((1.008, -0.3))
    assert bounded_extrema(response, (5, 5))["max"] == pytest.approx((1.005, 0.5))
    assert not bounded_extrema(response, (3, 3))


def test_speed_does_not_assign_distances_to_unlabeled_channels(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data.reindex(columns=["t_(s)", "ai7_(V)"]).rename(
        columns={"ai7_(V)": "unknown"}
    )
    data["ai7_(V)"] = data["unknown"]
    model.update_recording(data, payload["metadata"], payload["experiment_config"])

    assert len(view.curves) == 2
    np.testing.assert_allclose(view.timing_points.getData()[0], [0.021])
    assert view.pin_distance.isHidden()


@pytest.mark.parametrize(
    "metadata_change",
    [{"stimulus_size_samples": 0}, {"stimulus_count": 100}, {"sample_rate_hz": 0}],
)
def test_speed_clears_traces_for_invalid_recordings(speed_analysis, metadata_change):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    payload["metadata"].update(metadata_change)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert not view.curves
    assert not view.pin_labels
    assert not view.ui.stimulusComboBox.isEnabled()
    assert "Cannot select stimuli" in view.ui.recordingStatusLabel.text()


def test_speed_resets_selection_for_shorter_recording_and_clears(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.ui.stimulusComboBox.setCurrentIndex(2)
    data, payload = gen_dummy_recording(0.02, 1, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert view.ui.stimulusComboBox.currentIndex() == 0
    assert len(view.curves) == 16
    model.clear_experiment_data()
    assert not view.curves
    assert not view.pin_labels
    assert not view.ui.stimulusComboBox.isEnabled()


@pytest.mark.parametrize(
    "show_min, show_max", [(True, False), (False, True), (True, True), (False, False)]
)
def test_speed_extrema_checkboxes_keep_offsets_and_report_raw_voltage(
    speed_analysis, show_min, show_max
):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 2, 4)
    size = payload["metadata"]["stimulus_size_samples"]
    for pin in range(16):
        data[f"ai{pin}_(V)"] = np.concatenate(
            [
                np.resize([-0.8, -0.8, 0.4, 0.4], size),
                np.resize([0.2, 0.2, -0.6, -0.6], size),
            ]
        ) * (pin + 1)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    pin_spacing = 2.4 * 0.8 * 16
    assert view.display_options.minimum.isChecked() and view.display_options.maximum.isChecked()
    curves = list(view.curves)
    view.plot_widget.setRange(xRange=(0.001, 0.005), yRange=(-1, 1), padding=0)
    previous_range = view.plot_widget.viewRange()
    view.display_options.minimum.setChecked(show_min)
    view.display_options.maximum.setChecked(show_max)
    assert view.curves == curves
    assert view.plot_widget.viewRange() == previous_range
    for stimulus in range(2):
        view.ui.stimulusComboBox.setCurrentIndex(stimulus)
        points = view.peak_markers.points()
        assert len(points) == 16 * (show_min + show_max)
        for point in points:
            info = point.data()
            pin = int(info["pin"].split()[1])
            minimum = info["kind"] == "minimum"
            sample = (0 if minimum else 2) if stimulus == 0 else (2 if minimum else 0)
            voltage = (
                (-0.8 if minimum else 0.4)
                if stimulus == 0
                else (-0.6 if minimum else 0.2)
            )
            voltage *= pin
            expected_time = (
                data["t_(s)"].iloc[stimulus * size + sample]
                - data["t_(s)"].iloc[stimulus * size]
            )
            assert point.pos().x() == expected_time
            assert point.pos().y() == pytest.approx(voltage + (pin - 1) * pin_spacing)
            assert info["voltage_v"] == voltage
            tooltip = view._peak_tooltip(point.pos().x(), point.pos().y(), info)
            assert f"Pin {pin} · Stimulus {stimulus + 1}" in tooltip
            assert f"Recorded {info['kind']}: {voltage:.6g} V" in tooltip


def test_speed_extrema_skip_nonfinite_pins_and_clear_with_recording(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data["ai0_(V)"] = np.nan
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert len(view.peak_markers.points()) == 30
    assert all(point.data()["pin"] != "Pin 1" for point in view.peak_markers.points())
    model.clear_experiment_data()
    assert len(view.peak_markers.points()) == 0
    assert view.display_options.minimum.isEnabled()
    assert view.display_options.maximum.isEnabled()


def test_speed_amplitude_uses_total_span_and_preserves_time_zoom(speed_analysis):
    model, view, _ = speed_analysis
    data, payload = gen_dummy_recording(0.02, 2, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.plot_widget.setXRange(0.001, 0.005, padding=0)
    previous_x_range = view.plot_widget.viewRange()[0]

    minimum, maximum = view.plot_widget.viewRange()[1]
    curves = view.curves.copy()
    view.display_options.stimulus_onsets.setChecked(True)
    onsets = view.guide_lines["start"].copy()
    measurements = view._extrema
    view.vertical_zoom.slider.setValue(100)
    pin_spacing = (maximum - minimum) / 160

    assert view.plot_widget.viewRange()[0] == pytest.approx(previous_x_range)
    assert view.plot_widget.viewRange()[1] == pytest.approx((minimum / 10, maximum / 10))
    assert view.curves == curves
    assert view.guide_lines["start"] == onsets
    assert view._extrema is measurements
    for rank, curve in enumerate(curves):
        assert curve.pos().y() == pytest.approx(rank * pin_spacing)
