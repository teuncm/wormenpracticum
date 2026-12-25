"""The measurement dropdown in the IO, Speed and Tetanus analyses."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from app.app_controller import AppController
from app.app_model import AppModel
from app.feature.analysis.analysis_controller import AnalysisController
from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.stimulus_peaks import Measurement
from tools.worm_recording_gen import gen_dummy_recording

# A biphasic response: +3 mV at 2 ms and -5 mV at 6 ms.
EXTREMA = {"max": (0.002, 0.003), "min": (0.006, -0.005)}


@pytest.mark.parametrize(
    ("measurement", "expected"),
    [
        (Measurement.MAXIMUM, (0.002, 0.003)),
        (Measurement.MINIMUM, (0.006, -0.005)),
        (Measurement.ABSOLUTE, (0.006, 0.005)),
        (Measurement.PEAK_TO_PEAK, (0.004, 0.008)),
    ],
)
def test_measurement_calculations(measurement, expected):
    assert measurement.measure(EXTREMA) == pytest.approx(expected)
    assert measurement.measure({}) is None


def test_peak_to_peak_ignores_a_baseline_offset_but_absolute_does_not():
    shifted = {kind: (time, voltage + 0.002) for kind, (time, voltage) in EXTREMA.items()}
    assert Measurement.PEAK_TO_PEAK.measure(shifted)[1] == pytest.approx(0.008)
    assert Measurement.ABSOLUTE.measure(shifted)[1] == pytest.approx(0.005)
    assert Measurement.MAXIMUM.measure(shifted)[1] == pytest.approx(0.005)
    assert Measurement.MINIMUM.measure(shifted)[1] == pytest.approx(-0.003)


def test_equal_magnitudes_use_the_earlier_sample():
    tie = {"max": (0.004, 0.002), "min": (0.001, -0.002)}
    assert Measurement.ABSOLUTE.measure(tie) == pytest.approx((0.001, 0.002))


@pytest.fixture
def analysis_view(request):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = request.param()
    controller = AnalysisController(model, view)
    yield model, view, controller
    view.close()
    view.deleteLater()
    app.processEvents()


def _biphasic_recording(positive, negative):
    """Each stimulus has an artifact at sample 0, then a peak and a trough."""
    data, payload = gen_dummy_recording(0.02, len(positive), 4)
    metadata = payload["metadata"]
    size = metadata["samples_per_stimulus"]
    samples = np.zeros((len(positive), size))
    samples[:, 0] = 8.0
    samples[:, 2] = positive
    samples[:, 3] = -np.asarray(negative)
    data["ai0_(V)"] = samples.ravel()
    return data, metadata, payload["recording_config"]


def _select_window_after_artifact(view, metadata):
    sample_ms = 1000 / metadata["sample_rate_hz"]
    view.ui.detectionStartLineEdit.setText(str(sample_ms))
    view.ui.detectionEndLineEdit.setText(str(4 * sample_ms))
    view.region_editor.apply()


POSITIVE = [0.1, 0.5, 0.2]
NEGATIVE = [0.3, 0.2, 0.4]
EXPECTED = {
    Measurement.MAXIMUM: [0.1, 0.5, 0.2],
    Measurement.MINIMUM: [-0.3, -0.2, -0.4],
    Measurement.ABSOLUTE: [0.3, 0.5, 0.4],
    Measurement.PEAK_TO_PEAK: [0.4, 0.7, 0.6],
}


@pytest.mark.parametrize("analysis_view", [AnalyzeIOView], indirect=True)
def test_io_plots_the_selected_measurement(analysis_view):
    model, view, _ = analysis_view
    data, metadata, config = _biphasic_recording(POSITIVE, NEGATIVE)
    model.update_recording(data, metadata, config)
    _select_window_after_artifact(view, metadata)
    plot = view.response_plot

    # The default keeps the previous IO behaviour.
    assert view.measurement_selector.measurement is Measurement.ABSOLUTE
    for measurement, expected in EXPECTED.items():
        view.measurement_selector.setCurrentText(measurement.value)
        np.testing.assert_allclose(plot.response_points.getData()[1], expected)
        assert plot.plot_widget.getAxis("left").labelText == (
            f"Response ({measurement.value.lower()})"
        )
        point = plot.response_points.points()[1]
        tip = plot.response_points.opts["tip"](
            x=point.pos().x(), y=point.pos().y(), data=point.data()
        )
        assert tip.endswith(f"{measurement.value}: {expected[1]:.6g} V")


@pytest.mark.parametrize("analysis_view", [AnalyzeTetanusView], indirect=True)
def test_tetanus_plots_the_selected_measurement(analysis_view):
    model, view, _ = analysis_view
    data, metadata, config = _biphasic_recording(POSITIVE, NEGATIVE)
    model.update_recording(data, metadata, config)
    _select_window_after_artifact(view, metadata)
    plot = view.response_plot
    times = data["t_(s)"].to_numpy()
    size = metadata["samples_per_stimulus"]

    # The default keeps the previous Tetanus behaviour.
    assert view.measurement_selector.measurement is Measurement.MAXIMUM
    for measurement, expected in EXPECTED.items():
        view.measurement_selector.setCurrentText(measurement.value)
        numbers, voltages = plot.points.getData()
        np.testing.assert_array_equal(numbers, [1, 2, 3])
        np.testing.assert_allclose(voltages, expected)
        point = plot.points.points()[0]
        tip = plot.points.opts["tip"](
            x=point.pos().x(), y=point.pos().y(), data=point.data()
        )
        assert f"{measurement.value}: {expected[0]:.6g} V" in tip
        if measurement is Measurement.PEAK_TO_PEAK:
            assert "Time in recording" not in tip
        else:
            # Stimulus 1 peaks at +0.1 V (sample 2) and dips to -0.3 V (sample 3).
            sample = 2 if measurement is Measurement.MAXIMUM else 3
            assert point.data() == pytest.approx(times[sample])
            assert f"Time in recording: {times[sample]:.6g} s" in tip
    assert size > 4


@pytest.mark.parametrize("analysis_view", [AnalyzeIOView, AnalyzeTetanusView], indirect=True)
def test_threshold_only_removes_secondary_points(analysis_view):
    model, view, _ = analysis_view
    data, metadata, config = _biphasic_recording(POSITIVE, NEGATIVE)
    model.update_recording(data, metadata, config)
    _select_window_after_artifact(view, metadata)

    plot = view.response_plot
    points = plot.response_points if isinstance(view, AnalyzeIOView) else plot.points
    markers = view.peak_markers.getData()
    selector = view.measurement_selector
    spin = selector.threshold_spin
    assert not spin.isEnabled()
    assert spin.value() == 0.01
    selector.threshold_enabled.click()
    spin.stepUp()
    assert spin.value() == 0.02
    spin.stepDown()
    assert spin.value() == 0.01

    for mode, threshold, expected in (
        (Measurement.MAXIMUM, 0.2, [0.5]),
        (Measurement.MINIMUM, -0.3, [-0.4]),
        (Measurement.ABSOLUTE, 0.3, [0.5, 0.4]),
        (Measurement.PEAK_TO_PEAK, 0.6, [0.7]),
    ):
        selector.setCurrentText(mode.value)
        spin.setValue(threshold)
        np.testing.assert_allclose(points.getData()[1], expected)
        np.testing.assert_array_equal(view.peak_markers.getData(), markers)

    spin.setValue(1)
    assert not points.getData()[0].size
    selector.threshold_enabled.click()
    np.testing.assert_allclose(points.getData()[1], EXPECTED[Measurement.PEAK_TO_PEAK])
    pd.testing.assert_frame_equal(model.filtered_data_df, data)
    pd.testing.assert_frame_equal(model.raw_data_df, data)


@pytest.mark.parametrize("analysis_view", [AnalyzeSpeedView], indirect=True)
def test_speed_times_the_selected_measurement(analysis_view, set_detection_bounds):
    model, view, _ = analysis_view
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data.reindex(columns=["t_(s)", "ai0_(V)", "ai7_(V)"])
    # Pin 1: peak at 12, larger trough at 20. Pin 8: larger trough at 10, peak at 16.
    for column, (peak, peak_v), (trough, trough_v) in (
        ("ai0_(V)", (12, 0.006), (20, -0.002)),
        ("ai7_(V)", (16, 0.003), (10, -0.005)),
    ):
        samples = np.zeros(len(data))
        samples[peak] = peak_v
        samples[trough] = trough_v
        data[column] = samples
    metadata = payload["metadata"]
    del metadata["column_to_pin"]
    set_detection_bounds(view)
    model.update_recording(data, metadata, payload["recording_config"])
    times_ms = data["t_(s)"].to_numpy() * 1000

    selector = view.measurement_selector
    assert [selector.itemText(i) for i in range(selector.count())] == [
        "Maximum",
        "Minimum",
        "Maximum absolute",
        "Average peak",
    ]
    # The default keeps the previous Speed behaviour.
    assert selector.measurement is Measurement.MAXIMUM
    expected = {
        Measurement.MAXIMUM: times_ms[[12, 16]],
        Measurement.MINIMUM: times_ms[[20, 10]],
        Measurement.ABSOLUTE: times_ms[[12, 10]],
        Measurement.PEAK_TO_PEAK: [
            (times_ms[12] + times_ms[20]) / 2,
            (times_ms[16] + times_ms[10]) / 2,
        ],
    }
    for index, measurement in enumerate(Measurement):
        selector.setCurrentIndex(index)
        assert selector.measurement is measurement
        distances_m, arrival_s = view.timing_points.getData()
        np.testing.assert_allclose(distances_m, [0, 0.021])
        np.testing.assert_allclose(arrival_s * 1000, expected[measurement])

    # Average peak compares the voltage span, while retaining the midpoint time.
    selector.threshold_enabled.click()
    assert not view.timing_points.getData()[0].size
    selector.threshold_spin.setValue(0)
    np.testing.assert_allclose(
        view.timing_points.getData()[1] * 1000, expected[Measurement.PEAK_TO_PEAK]
    )


@pytest.mark.parametrize(
    "analysis_view", [AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView], indirect=True
)
def test_result_menu_exports_current_points(analysis_view, monkeypatch, tmp_path):
    model, view, _ = analysis_view
    if isinstance(view, AnalyzeSpeedView):
        plot = view.timing_plot
        points = view.timing_points
        columns = ["distance_from_pin_1_m", "peak_time_s"]
    elif isinstance(view, AnalyzeIOView):
        plot = view.response_plot.plot_widget
        points = view.response_plot.response_points
        columns = ["stimulation_voltage_v", "response_v"]
    else:
        plot = view.response_plot.plot_widget
        points = view.response_plot.points
        columns = ["stimulus", "response_v"]

    path = tmp_path / "measurements.csv"
    monkeypatch.setattr("app.shared.plot_export._plot_destination", lambda *_: path)
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: messages.append(args[-1]))
    menu = plot.findChild(QMenu)
    action = next(item for item in menu.actions() if item.text() == "Export plot data as CSV…")
    action.trigger()
    assert messages and not path.exists()

    data, metadata, config = _biphasic_recording(POSITIVE, NEGATIVE)
    model.update_recording(data, metadata, config)
    _select_window_after_artifact(view, metadata)
    for index in (0, 3):
        view.measurement_selector.setCurrentIndex(index)
        action.trigger()
        exported = pd.read_csv(path, converters={name: float for name in columns})
        assert not exported.empty
        assert exported["measurement"].eq(view.measurement_selector.currentText()).all()
        assert exported[["pin", "stimulus"]].notna().all().all()
        np.testing.assert_array_equal(exported[columns].to_numpy().T, points.getData())
        if isinstance(view, AnalyzeTetanusView):
            assert ("recording_time_s" in exported) == (index == 0)


def test_each_tab_keeps_its_own_measurement():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    analysis = controller.app_model.analysis
    selectors = {
        "io": controller.analyze_io_view.measurement_selector,
        "speed": controller.analyze_speed_view.measurement_selector,
        "tetanus": controller.analyze_tetanus_view.measurement_selector,
    }
    try:
        assert {name: s.measurement for name, s in selectors.items()} == {
            "io": Measurement.ABSOLUTE,
            "speed": Measurement.MAXIMUM,
            "tetanus": Measurement.MAXIMUM,
        }

        selectors["io"].setCurrentText(Measurement.PEAK_TO_PEAK.value)
        selectors["speed"].setCurrentText("Minimum")
        assert analysis.measurement("io") is Measurement.PEAK_TO_PEAK
        assert analysis.measurement("speed") is Measurement.MINIMUM
        assert analysis.measurement("tetanus") is Measurement.MAXIMUM
        assert selectors["tetanus"].measurement is Measurement.MAXIMUM

        # A model change reaches only the matching dropdown.
        analysis.set_measurement("tetanus", Measurement.ABSOLUTE)
        assert selectors["tetanus"].measurement is Measurement.ABSOLUTE
        assert selectors["io"].measurement is Measurement.PEAK_TO_PEAK
        assert selectors["speed"].measurement is Measurement.MINIMUM
    finally:
        controller.app_view.close()
        app.processEvents()


def test_result_plots_pick_the_best_si_prefix():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        axes = [
            controller.analyze_io_view.response_plot.plot_widget.getAxis("bottom"),
            controller.analyze_io_view.response_plot.plot_widget.getAxis("left"),
            controller.analyze_speed_view.timing_plot.getAxis("bottom"),
            controller.analyze_speed_view.timing_plot.getAxis("left"),
            controller.analyze_tetanus_view.response_plot.plot_widget.getAxis("left"),
        ]
        assert [axis.labelUnits for axis in axes] == ["V", "V", "m", "s", "V"]
        assert all(axis.autoSIPrefix for axis in axes)

        speed = controller.analyze_speed_view.timing_plot
        speed.setXRange(0, 0.045, padding=0)
        speed.setYRange(0, 0.006, padding=0)
        app.processEvents()
        assert speed.getAxis("bottom").labelUnitPrefix == "m"  # millimetres
        assert speed.getAxis("left").labelUnitPrefix == "m"  # milliseconds

        io = controller.analyze_io_view.response_plot.plot_widget
        io.setYRange(0, 0.05, padding=0)
        app.processEvents()
        assert io.getAxis("left").labelUnitPrefix == "m"  # millivolts
    finally:
        controller.app_view.close()
        app.processEvents()
