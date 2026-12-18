import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit

from app.app_controller import AppController
from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.recording_layout import StimulusResponse
from app.feature.analysis.region_selection import (
    DetectionRegionEditor,
)
from app.feature.analysis.stimulus_peaks import bounded_extrema
from app.feature.filter.filter_config import SmoothingMethod
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def qt_app():
    return QApplication.instance() or QApplication([])


def make_artifact_recording():
    """Create two traces whose large artifacts lie outside the nerve response."""
    data, payload = gen_dummy_recording(0.02, 2, 4)
    size = payload["metadata"]["samples_per_stimulus"]
    times = data["t_(s)"].to_numpy()
    for column in ("ai0_(V)", "ai1_(V)"):
        data[column] = 0.25
        for number in (1, 2):
            start = (number - 1) * size
            local_times = times[start : start + size] - times[start]
            in_region = np.flatnonzero((local_times >= 0.005) & (local_times <= 0.008))
            data.loc[data.index[start], column] = 100.0
            data.loc[data.index[start + in_region[0]], column] = -2.0
            data.loc[data.index[start + in_region[-1]], column] = 3.0
    return data.reindex(columns=["t_(s)", "ai0_(V)", "ai1_(V)"]), payload


def apply_bounds(view, lower="5", upper="8"):
    view.ui.detectionStartLineEdit.setText(lower)
    view.ui.detectionEndLineEdit.setText(upper)
    view.region_editor.apply()


def test_detection_slices_match_inclusive_masks_across_the_recording():
    rng = np.random.default_rng(42)
    for offset in (0, 0.123456, 7200):
        times = offset + np.arange(1000) / 100_000
        local_ms = (times - times[0]) * 1000
        samples = rng.normal(size=len(times))
        samples[50:100] = np.nan
        samples[250] = np.inf
        response = StimulusResponse(1, times, samples, None)

        for start, end in ((0, 0), (0.5, 0.99), (1, 3), (2, 2), (3.4, 8.9999), (12, 14)):
            valid = np.isfinite(samples)
            valid &= (local_ms >= start) | np.isclose(local_ms, start, rtol=0, atol=1e-6)
            valid &= (local_ms <= end) | np.isclose(local_ms, end, rtol=0, atol=1e-6)
            indices = np.flatnonzero(valid)
            expected = {}
            if indices.size:
                for kind, reducer in (("min", np.argmin), ("max", np.argmax)):
                    index = indices[reducer(samples[indices])]
                    expected[kind] = (times[index], samples[index])
            assert bounded_extrema(response, (start, end)) == expected


def test_detection_bounds_round_only_the_display(qt_app):
    lower, upper, error = QLineEdit(), QLineEdit(), QLabel()
    editor = DetectionRegionEditor(lower, upper, error)
    lower.setText("1.23456789")
    lower.editingFinished.emit()
    assert lower.text() == "1.235"
    assert upper.text() == ""

    assert editor.set_bound_ms("end", 5.6789123456789)
    assert upper.text() == "5.679"
    assert editor.bounds_ms == (1.23456789, 5.6789123456789)

    lower.clear()
    lower.editingFinished.emit()
    assert lower.text() == ""
    assert editor.bounds_ms == (None, 5.6789123456789)


def test_shared_region_editor_retains_last_valid_bounds_and_extrema_are_finite(qt_app):
    lower, upper, error = QLineEdit(), QLineEdit(), QLabel()
    editor = DetectionRegionEditor(lower, upper, error)
    lower.setText("3")
    upper.setText("8")
    assert editor.apply()
    lower.setText("9")
    upper.setText("8")
    assert not editor.apply()
    assert editor.bounds_ms == (3.0, 8.0)
    assert error.text()

    response = StimulusResponse(
        1,
        np.array([0.0, 0.001, 0.002, 0.003]),
        np.array([100.0, np.nan, -2.0, 3.0]),
        None,
    )
    assert bounded_extrema(response, (2.0, 3.0)) == {
        "min": (0.002, -2.0),
        "max": (0.003, 3.0),
    }
    assert bounded_extrema(response, (4.0, 5.0)) == {}
    assert (
        bounded_extrema(
            StimulusResponse(1, response.times_s, np.full(4, np.nan), None),
            (None, None),
        )
        == {}
    )


@pytest.mark.parametrize(
    "window_type", [AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView]
)
def test_marker_preferences_before_loading_data(qt_app, window_type):
    view = window_type()
    try:
        options = view.display_options
        for action in (options.minimum, options.maximum):
            assert action.isEnabled()
            action.trigger()
            assert not action.isChecked()
            assert not view.peak_markers.points().size

        data, payload = make_artifact_recording()
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        apply_bounds(view)
        assert not view.peak_markers.points().size
        options.maximum.trigger()
        assert view.peak_markers.points().size
    finally:
        view.close()


@pytest.mark.parametrize(
    "window_type", [AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView]
)
def test_invalid_bounds_clear_peaks_until_corrected(qt_app, window_type):
    data, payload = make_artifact_recording()
    view = window_type()
    try:
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        if isinstance(view, AnalyzeSpeedView):
            results = view.timing_points
        elif isinstance(view, AnalyzeIOView):
            results = view.response_plot.response_points
        else:
            results = view.response_plot.points
        assert not view.peak_markers.points().size
        assert not results.points().size
        for lower, upper, guide in (("5", "", "lower"), ("", "8", "upper")):
            apply_bounds(view)
            assert view.peak_markers.points().size and results.points().size
            apply_bounds(view, lower, upper)
            assert view.guide_lines[guide]
            assert not view.peak_markers.points().size
            assert not results.points().size

        apply_bounds(view)
        assert view.peak_markers.points().size and results.points().size
        starts = [0] if isinstance(view, AnalyzeSpeedView) else [0, 0.02]

        apply_bounds(view, "9", "8")
        assert not view.peak_markers.points().size
        assert not results.points().size
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        assert not view.peak_markers.points().size
        assert not results.points().size
        for kind, offset in (("lower", 0.009), ("upper", 0.008)):
            guides = view.guide_lines[kind]
            assert [guide.value() for guide in guides] == pytest.approx(
                [start + offset for start in starts]
            )
            assert all(guide.currentPen.color().name() == "#ff0000" for guide in guides)

        assert view.region_editor.set_bound_ms("end", 12)
        assert view.region_editor.bounds_ms == (9, 12)
        assert view.peak_markers.points().size and results.points().size
        for kind in ("lower", "upper"):
            assert all(
                guide.currentPen.color().name() == "#000000"
                for guide in view.guide_lines[kind]
            )
        apply_bounds(view, "invalid", "12")
        assert not view.peak_markers.points().size
        assert not results.points().size
    finally:
        view.close()
        view.deleteLater()
        qt_app.processEvents()


@pytest.mark.parametrize(
    "window_type", [AnalyzeIOView, AnalyzeSpeedView, AnalyzeTetanusView]
)
def test_all_analysis_windows_bound_peaks_and_keep_region_on_refresh(
    qt_app, window_type
):
    data, payload = make_artifact_recording()
    metadata = {
        **payload["metadata"],
        "column_to_pin": {"ai0_(V)": 1, "ai1_(V)": 2},
    }
    view = window_type()
    try:
        view.set_data(data, metadata, payload["experiment_config"])
        if isinstance(view, AnalyzeSpeedView):
            view.ui.stimulusComboBox.setCurrentIndex(1)
        if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)):
            view.pin_selector.setCurrentIndex(1)
        apply_bounds(view)

        points = view.peak_markers.points()
        assert len(points) == 4
        assert {point.data().get("voltage_v", point.pos().y()) for point in points} == {
            -2.0,
            3.0,
        }
        assert all(
            point.data().get("voltage_v", point.pos().y()) != 100.0 for point in points
        )
        view.display_options.stimulus_onsets.setChecked(True)
        assert len(view.guide_lines["start"]) == (
            1 if isinstance(view, AnalyzeSpeedView) else 2
        )
        starts = [line.value() for line in view.guide_lines["start"]]
        for kind, offset in (("lower", 0.005), ("upper", 0.008)):
            guides = view.guide_lines[kind]
            assert [guide.value() for guide in guides] == pytest.approx(
                [start + offset for start in starts]
            )
            for guide in guides:
                assert guide.pen.style() == Qt.PenStyle.NoPen
                assert guide.pen.color().name() == "#000000"
                bottom, top = guide.markers
                assert 0 < bottom[1] < 0.1
                assert top[1] == pytest.approx(1 - bottom[1])
                for path, _, _ in guide.markers:
                    # In marker coordinates, y is the distance from the guide.
                    base = -0.5 if kind == "lower" else 0.5
                    assert [path.elementAt(i).y for i in range(3)] == [base, 0, base]
        view.display_options.detection_lines.setChecked(True)
        for kind in ("lower", "upper"):
            assert view.guide_lines[kind]
            for guide in view.guide_lines[kind]:
                assert guide.pen.style() == Qt.PenStyle.DashLine
                assert len(guide.markers) == 2

        view.display_options.detection_bounds.setChecked(False)
        for kind in ("lower", "upper"):
            assert view.guide_lines[kind]
            for guide in view.guide_lines[kind]:
                assert guide.pen.style() == Qt.PenStyle.DashLine
                assert not guide.markers

        view.display_options.detection_lines.setChecked(False)
        assert not view.guide_lines["lower"] and not view.guide_lines["upper"]
        assert view.guide_lines["start"]
        view.display_options.detection_bounds.setChecked(True)
        if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)):
            view.pin_selector.setCurrentIndex(0)
            assert view.region_editor.bounds_ms == (5.0, 8.0)
            view.pin_selector.setCurrentIndex(1)
        elif isinstance(view, AnalyzeSpeedView):
            view.ui.stimulusComboBox.setCurrentIndex(0)
            assert view.region_editor.bounds_ms == (5.0, 8.0)
            view.ui.stimulusComboBox.setCurrentIndex(1)

        before = np.array(view.plot_widget.viewRange())
        curves = [view.curve] if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)) else list(view.curves)
        apply_bounds(view, "100", "101")
        assert len(view.peak_markers.points()) == 0
        assert np.array_equal(view.plot_widget.viewRange(), before)
        assert curves == (
            [view.curve] if isinstance(view, (AnalyzeIOView, AnalyzeTetanusView)) else list(view.curves)
        )

        apply_bounds(view, "5", "8")
        filtered = data.copy()
        view.set_data(filtered, metadata, payload["experiment_config"])
        assert view.region_editor.bounds_ms == (5.0, 8.0)
        assert {
            point.data().get("voltage_v", point.pos().y())
            for point in view.peak_markers.points()
        } == {
            -2.0,
            3.0,
        }
    finally:
        view.close()
        view.deleteLater()
        qt_app.processEvents()


def test_filtering_refits_only_visible_results_and_preserves_traces(
    qt_app, apply_filter, monkeypatch
):
    controller = AppController()
    window = controller.app_view
    model = controller.app_model
    views = (
        controller.analyze_io_view,
        controller.analyze_speed_view,
        controller.analyze_tetanus_view,
    )
    data, payload = make_artifact_recording()
    metadata = payload["metadata"]
    config = payload["experiment_config"]
    ranges = []
    markers = []
    plot_items = []
    result_fits = []

    def peak_positions(view):
        return [
            (point.pos().x(), point.pos().y()) for point in view.peak_markers.points()
        ]

    try:
        model.update_recording(data, metadata, config)
        for view in views:
            window.set_current_tab(view)
            apply_bounds(view)
            plot = (
                view.timing_plot
                if isinstance(view, AnalyzeSpeedView)
                else view.response_plot.plot_widget
            )
            box = plot.getViewBox()
            fit = Mock(wraps=box.fit_y)
            monkeypatch.setattr(box, "fit_y", fit)
            result_fits.append(fit)
            view.plot_widget.getViewBox().setRange(
                xRange=(0.001, 0.012), yRange=(-5, 5), padding=0
            )
            ranges.append(np.array(view.plot_widget.viewRange()))
            markers.append(peak_positions(view))
            plot_items.append(tuple(view.plot_widget.listDataItems()))

        # Apply a filter while only Tetanus is active, then open the deferred views.
        controls = controller.filter_view.filter_controls
        controls.smoothing_type.setCurrentIndex(SmoothingMethod.GAUSSIAN)
        controls.smoothing_enabled.setChecked(True)
        controls.gaussian_sigma.setValue(0.6)
        apply_filter(controller.filter_controller)
        assert model.filtered_data_df is not data
        assert [fit.call_count for fit in result_fits] == [0, 0, 1]
        for view, expected_range, old_markers, old_plot_items in zip(
            views, ranges, markers, plot_items, strict=True
        ):
            window.set_current_tab(view)
            assert old_markers and peak_positions(view) != old_markers
            np.testing.assert_array_equal(view.plot_widget.viewRange(), expected_range)
            assert tuple(view.plot_widget.listDataItems()) == old_plot_items
        assert [fit.call_count for fit in result_fits] == [1, 1, 1]

        # A newly loaded recording still gets fitted even if it is filtered before drawing.
        window.set_current_tab(controller.protocol_view)
        model.update_recording(data.copy(), metadata, config)
        apply_filter(controller.filter_controller)
        for view, old_range in zip(views, ranges, strict=True):
            window.set_current_tab(view)
            assert not np.array_equal(view.plot_widget.viewRange(), old_range)
    finally:
        window.deleteLater()
        qt_app.processEvents()


def test_region_clicks_map_full_and_local_plot_times(qt_app):
    data, payload = make_artifact_recording()
    size = payload["metadata"]["samples_per_stimulus"]
    metadata = {
        **payload["metadata"],
        "column_to_pin": {"ai0_(V)": 1, "ai1_(V)": 2},
    }

    class Click:
        def __init__(self, view, button, x, modifiers=Qt.KeyboardModifier.NoModifier):
            self.view, self._button, self.x = view, button, x
            self._modifiers = modifiers

        def button(self):
            return self._button

        def modifiers(self):
            return self._modifiers

        def scenePos(self):
            box = self.view.plot_widget.getPlotItem().getViewBox()
            return box.mapViewToScene(QPointF(self.x, 0.0))

    for view_type, timestamp in (
        (AnalyzeIOView, float(data["t_(s)"].iloc[size] + 0.006)),
        (AnalyzeTetanusView, float(data["t_(s)"].iloc[size] + 0.006)),
        (AnalyzeSpeedView, 0.006),
    ):
        view = view_type()
        try:
            view.set_data(data, metadata, payload["experiment_config"])
            if isinstance(view, AnalyzeSpeedView):
                view.ui.stimulusComboBox.setCurrentIndex(1)
            view.show()
            qt_app.processEvents()
            click = Click(view, Qt.MouseButton.LeftButton, timestamp)
            view._set_region_from_click(click)
            assert view.ui.detectionStartLineEdit.text() == "6.000"
            assert view.region_editor.bounds_ms[0] == pytest.approx(6.0)
            assert view._local_stimulus_time(timestamp) == pytest.approx(0.006)

            view._set_region_from_click(Click(view, Qt.MouseButton.RightButton, timestamp))
            assert view.region_editor.bounds_ms[1] is None

            end_click = Click(
                view, Qt.MouseButton.LeftButton, timestamp + 0.001, Qt.KeyboardModifier.ShiftModifier
            )
            view._set_region_from_click(end_click)
            assert view.ui.detectionEndLineEdit.text() == "7.000"
            assert view.region_editor.bounds_ms[1] == pytest.approx(7.0)
        finally:
            view.close()
            view.deleteLater()
            qt_app.processEvents()
