import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.app_model import AppModel
from app.feature.analysis.analysis_controller import AnalysisController
from app.feature.analysis.display_selection import parse_display_selection
from app.feature.analysis.preview_view import PreviewView
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def preview_recording():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = PreviewView()
    controller = AnalysisController(model, view)
    yield model, view, controller
    view.close()
    view.deleteLater()
    app.processEvents()


def test_preview_mouse_navigates_only_within_the_visible_time_span(preview_recording):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 5, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.ui.stimuliLineEdit.setText("2,4")
    view.ui.stimuliLineEdit.editingFinished.emit()
    view.resize(1000, 500)
    view.show()
    QApplication.processEvents()
    plot = view.plot_widget
    view_box = plot.getViewBox()
    assert view_box.mouseEnabled() == [True, False]
    full_time, voltage = plot.viewRange()

    viewport = plot.viewport()
    center = plot.mapFromScene(view_box.sceneBoundingRect().center())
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
    QApplication.sendEvent(viewport, wheel)
    zoomed, after_zoom = plot.viewRange()
    assert np.ptp(zoomed) < np.ptp(full_time)
    assert after_zoom == pytest.approx(voltage)

    destination = center + QPoint(40, 20)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=center)
    QTest.mouseMove(viewport, destination)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=destination)
    panned, after_pan = plot.viewRange()
    assert panned[0] < zoomed[0]
    assert np.ptp(panned) == pytest.approx(np.ptp(zoomed))
    assert after_pan == pytest.approx(voltage)

    plot.scene().setFocusItem(view_box)
    for key in (Qt.Key.Key_Plus, Qt.Key.Key_Left, Qt.Key.Key_Backspace):
        QTest.keyClick(plot, key)
        assert plot.viewRange()[0] == pytest.approx(panned)

    for pins in ("2", "3-6", "1, 8", ""):
        view.ui.pinsLineEdit.setText(pins)
        view.ui.pinsLineEdit.editingFinished.emit()
        assert plot.viewRange()[0] == pytest.approx(panned)

    duration = np.ptp(full_time)
    view_box.translateBy(x=-duration)
    assert plot.viewRange()[0][0] == pytest.approx(full_time[0])
    view_box.translateBy(x=duration)
    assert plot.viewRange()[0][1] == pytest.approx(full_time[1])
    view_box.scaleBy(x=100)
    assert plot.viewRange()[0] == pytest.approx(full_time)


def test_preview_zoom_preserves_pin_layout_and_uses_filtered_traces(
    preview_recording,
):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])

    lower, upper = view.plot_widget.viewRange()[1]
    span = upper - lower
    pin_spacing = span / 16
    assert len(view.curves) == len(view.pin_labels) == 16
    assert view.curves[0].getOriginalDataset()[1].tolist() == data["ai0_(V)"].tolist()
    assert view.curves[1].pos().y() == pytest.approx(pin_spacing)
    assert [
        (label.pos().y() - lower) / span for label in view.pin_labels
    ] == pytest.approx([(rank + 0.5) / 16 for rank in range(16)])

    curves = view.curves.copy()
    view.show_stimulus_onsets.setChecked(True)
    onsets = view.onset_lines.copy()
    times, samples = view.curves[1].getOriginalDataset()
    assert np.shares_memory(times, data["t_(s)"].to_numpy())
    assert np.shares_memory(samples, data["ai1_(V)"].to_numpy())
    view.plot_widget.setXRange(0.01, 0.03, padding=0)
    previous_x = view.plot_widget.viewRange()[0]
    view.vertical_zoom.slider.setValue(100)
    zoomed_range = (lower / 10, upper / 10)
    assert view.curves == curves
    assert view.onset_lines == onsets
    assert view.curves[1].pos().y() == pytest.approx(pin_spacing / 10)
    assert view.plot_widget.viewRange()[0] == pytest.approx(previous_x)
    assert view.plot_widget.viewRange()[1] == pytest.approx(zoomed_range)
    assert [label.pos().y() / (span / 10) for label in view.pin_labels] == pytest.approx(
        [rank / 16 for rank in range(16)]
    )

    filtered = data.copy()
    filtered.iloc[:, 1:] *= 2
    model.update_filtered_data(filtered)
    assert view.plot_widget.viewRange()[0] == pytest.approx(previous_x)
    assert view.plot_widget.viewRange()[1] == pytest.approx(zoomed_range)
    assert view.onset_lines == onsets
    assert view.curves == curves
    assert view.curves[1].getOriginalDataset()[1] == pytest.approx(
        filtered["ai1_(V)"].to_numpy()
    )
    assert view.curves[1].pos().y() == pytest.approx(pin_spacing / 10)

    model.analysis.select("stimuli", "2")
    assert view.plot_widget.viewRange()[1] == pytest.approx(zoomed_range)
    assert view.plot_widget.viewRange()[0] != pytest.approx(previous_x)


def test_preview_uses_physical_pin_order_and_trace_offsets(preview_recording):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data[["t_(s)", "ai15_(V)", "ai0_(V)"]]
    metadata = payload["metadata"] | {"pin_channels": {"ai15_(V)": 16, "ai0_(V)": 1}}
    model.update_recording(data, metadata, payload["experiment_config"])
    assert [label.toPlainText() for label in view.pin_labels] == ["1", "16"]
    assert view.curves[1].pos().y() == view.pin_labels[1].pos().y() > 0
    np.testing.assert_allclose(
        view.curves[1].getOriginalDataset()[1], data["ai15_(V)"]
    )


def test_preview_keeps_traces_without_stimulus_metadata_and_clears(preview_recording):
    model, view, _ = preview_recording
    data, _ = gen_dummy_recording(0.02, 1, 4)
    data = data[["t_(s)", "ai0_(V)"]]
    data["ai0_(V)"] = np.nan
    model.update_recording(data, {"pin_channels": []}, {})

    assert len(view.curves) == 1
    assert not view.onset_lines
    assert not view.ui.stimuliLineEdit.isEnabled()

    data, payload = gen_dummy_recording(0.02, 1, 4)
    data = data[["t_(s)", "ai0_(V)"]]
    data["ai0_(V)"] = 2.5
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    assert len(view.curves) == 1
    assert view.plot_widget.viewRange()[1] == pytest.approx((-3.0, 3.0))

    model.clear_experiment_data()
    assert not view.curves
    assert not view.pin_labels
    assert not view.onset_lines
    assert view.plot_widget.getViewBox().mouseEnabled() == [False, False]


def test_preview_selects_pins_and_stimuli_without_bridging_gaps(preview_recording):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])

    view.ui.pinsLineEdit.setText("2, 1")
    view.ui.pinsLineEdit.editingFinished.emit()
    view.ui.stimuliLineEdit.setText("3, 1")
    view.ui.stimuliLineEdit.editingFinished.emit()

    assert [label.toPlainText() for label in view.pin_labels] == ["1", "2"]
    assert len(view.curves) == 2
    trace = view.curves[0]
    xs, ys = trace.getOriginalDataset()
    size = payload["metadata"]["stimulus_size_samples"]
    assert xs[:size].tolist() == data["t_(s)"].iloc[:size].tolist()
    assert xs[size] == xs[size - 1]
    assert np.isnan(ys[size])
    assert xs[size + 1 :].tolist() == data["t_(s)"].iloc[2 * size :].tolist()
    assert np.shares_memory(xs, view.curves[1].getOriginalDataset()[0])
    path = trace.curve.getPath()
    assert path.boundingRect().right() == pytest.approx(xs[-1])
    assert [
        path.elementAt(index).x
        for index in range(path.elementCount())
        if path.elementAt(index).isMoveTo()
    ] == pytest.approx([xs[0], xs[size + 1]])


@pytest.mark.parametrize(
    "selection, first, last", [("2", 2, 2), ("2-3", 2, 3), ("1,3", 1, 3), ("", 1, 4)]
)
def test_preview_stimulus_selection_fits_selected_timespan(
    preview_recording, selection, first, last
):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 4, 4)
    data["t_(s)"] += 5.0
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    metadata = payload["metadata"]
    duration = metadata["stimulus_size_samples"] / metadata["sample_rate_hz"]
    start = 5.0 + (first - 1) * duration
    end = 5.0 + last * duration
    view.ui.stimuliLineEdit.setText(selection)
    view.ui.stimuliLineEdit.editingFinished.emit()
    lower, upper = view.plot_widget.viewRange()[0]
    assert start - (end - start) * 0.15 <= lower <= start
    assert end <= upper <= end + (end - start) * 0.05
    assert view.pin_labels[0].pos().x() == pytest.approx(start)

    filtered = data.copy()
    filtered["ai0_(V)"] *= 2
    model.update_filtered_data(filtered)
    assert view.plot_widget.viewRange()[0] == pytest.approx((lower, upper))


def test_preview_selector_errors_keep_last_view_and_refresh_intersects(preview_recording):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    view.ui.pinsLineEdit.setText("1-2")
    view.ui.pinsLineEdit.editingFinished.emit()
    view.ui.stimuliLineEdit.setText("1,3")
    view.ui.stimuliLineEdit.editingFinished.emit()
    previous_curve = view.curves[0]

    view.ui.pinsLineEdit.setText("1,,2")
    view.ui.pinsLineEdit.editingFinished.emit()
    assert view.curves[0] is previous_curve
    assert view.ui.selectionErrorLabel.text()

    view.show_stimulus_onsets.setChecked(True)
    shorter, shorter_payload = gen_dummy_recording(0.02, 1, 4)
    shorter = shorter[["t_(s)", "ai0_(V)"]]
    model.update_recording(
        shorter,
        {**shorter_payload["metadata"], "pin_channels": {"ai0_(V)": 1}},
        shorter_payload["experiment_config"],
    )
    assert len(view.curves) == 1
    assert len(view.onset_lines) == 1


def test_display_selection_parser_handles_ranges_and_rejects_invalid_bounds():
    assert parse_display_selection(" 5-8, 1,3,3 ", range(1, 10)) == [1, 3, 5, 6, 7, 8]
    assert parse_display_selection("1-999999", [1, 3, 5], strict=False) == [1, 3, 5]
    with pytest.raises(ValueError, match="ascend"):
        parse_display_selection("8-5", range(1, 10))
    with pytest.raises(ValueError, match="available"):
        parse_display_selection("1,10", range(1, 10))


def test_preview_onsets_use_saved_boundaries_and_toggle_without_rescaling(
    preview_recording,
):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 3, 4)
    data["t_(s)"] += 5.0
    model.update_recording(data, payload["metadata"], {})
    size = payload["metadata"]["stimulus_size_samples"]
    view.show_stimulus_onsets.setChecked(True)
    starts = data["t_(s)"].iloc[::size].to_numpy()
    assert [line.value() for line in view.onset_lines] == pytest.approx(starts)
    assert all(line.pen.style() == Qt.PenStyle.DotLine for line in view.onset_lines)
    assert all(line.pen.color().name() == "#888888" for line in view.onset_lines)

    curves = list(view.curves)
    view.plot_widget.setRange(xRange=(5.01, 5.04), yRange=(-0.5, 0.5), padding=0)
    previous_range = np.array(view.plot_widget.viewRange())
    view.show_stimulus_onsets.setChecked(False)
    assert not view.onset_lines
    assert view.curves == curves
    np.testing.assert_allclose(view.plot_widget.viewRange(), previous_range)

    view.show_stimulus_onsets.setChecked(True)
    assert len(view.onset_lines) == 3
    np.testing.assert_allclose(view.plot_widget.viewRange(), previous_range)
    view.ui.stimuliLineEdit.setText("1,3")
    view.ui.stimuliLineEdit.editingFinished.emit()
    assert [line.value() for line in view.onset_lines] == pytest.approx(starts[[0, 2]])

    model.clear_experiment_data()
    assert not view.onset_lines


def test_preview_pin_subset_uses_lowest_displayed_pin_as_reference(preview_recording):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 2, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])

    view.ui.pinsLineEdit.setText("3-4")
    view.ui.pinsLineEdit.editingFinished.emit()

    assert [label.toPlainText() for label in view.pin_labels] == ["3", "4"]
    assert view.curves[0].getOriginalDataset()[1].tolist() == data["ai2_(V)"].tolist()
    assert view.ui.recordingStatusLabel.isHidden()
    assert view.curves[0].pos().y() == pytest.approx(0)


def test_stimulus_selection_reuses_trace_items_and_shows_new_samples(preview_recording):
    model, view, _ = preview_recording
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["experiment_config"])
    size = payload["metadata"]["stimulus_size_samples"]
    curves = list(view.curves)
    labels = list(view.pin_labels)

    view.ui.stimuliLineEdit.setText("2")
    view.ui.stimuliLineEdit.editingFinished.emit()
    assert view.curves == curves and view.pin_labels == labels
    for column, trace in zip(view._channels, view.curves, strict=True):
        times, samples = trace.getOriginalDataset()
        np.testing.assert_array_equal(times, data["t_(s)"].to_numpy()[size : 2 * size])
        np.testing.assert_array_equal(samples, data[column].to_numpy()[size : 2 * size])

    view.ui.pinsLineEdit.setText("1-2")
    view.ui.pinsLineEdit.editingFinished.emit()
    assert len(view.curves) == 2
    assert [label.toPlainText() for label in view.pin_labels] == ["1", "2"]
