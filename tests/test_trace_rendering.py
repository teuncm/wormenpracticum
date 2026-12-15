import os
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.feature.analysis.preview_view import PreviewView
from app.shared.trace_rendering import trace_render_indices
from tools.worm_recording_gen import gen_dummy_recording


def test_render_blocks_keep_samples_at_extrema_gaps_and_endpoints():
    samples = np.zeros(26)
    samples[3], samples[5], samples[10], samples[20] = -3, 5, np.nan, -2
    kept = trace_render_indices(samples, 8)

    np.testing.assert_array_equal(
        kept, [0, 3, 5, 7, *range(8, 16), 16, 20, 23, 24, 25]
    )


@pytest.mark.parametrize("value", [np.inf, -np.inf, np.nan])
def test_render_blocks_keep_every_sample_around_nonfinite_values(value):
    samples = np.zeros(24)
    samples[2], samples[12] = -1, value
    kept = trace_render_indices(samples, 8)

    np.testing.assert_array_equal(kept, [0, 2, 7, *range(8, 16), 16, 23])


def test_zoom_reuses_nearby_samples_and_refreshes_when_panning():
    app = QApplication.instance() or QApplication([])
    view = PreviewView()
    data, payload = gen_dummy_recording(0.5, 10)
    data = data.reindex(columns=["t_(s)", "ai0_(V)"])
    try:
        view.resize(1050, 550)
        view.show()
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        app.processEvents()
        box = view.plot_widget.getViewBox()
        trace = view.curves[0]

        box.setXRange(1, 1.01, padding=0)
        cached = trace._render_samples
        assert cached is not None
        assert len(cached[0]) < 300
        box.setXRange(1.001, 1.011, padding=0)
        assert trace._render_samples is cached

        box.setXRange(4, 4.01, padding=0)
        times, samples = trace.getData()
        assert times is not None and samples is not None
        assert times[0] <= 4 and times[-1] >= 4.01
        expected = data.loc[data["t_(s)"].between(4, 4.01), "ai0_(V)"]
        np.testing.assert_array_equal(samples[(times >= 4) & (times <= 4.01)], expected)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_dense_preview_preserves_peaks_and_gaps_and_recovers_all_zoomed_samples(monkeypatch):
    app = QApplication.instance() or QApplication([])
    view = PreviewView()
    data, payload = gen_dummy_recording(0.5, 3)
    data = data.reindex(columns=["t_(s)", "ai0_(V)", "ai1_(V)"])
    size = payload["metadata"]["stimulus_size_samples"]
    first_peak = 305
    later_peak = 2 * size + 311
    data.iloc[first_peak, 1] = -5
    data.iloc[later_peak, 1] = 9
    data.iloc[later_peak + 1, 1] = np.nan

    try:
        view.resize(1050, 550)
        view.set_data(data, payload["metadata"], payload["experiment_config"])
        view.ui.stimuliLineEdit.setText("1,3")
        view.ui.stimuliLineEdit.editingFinished.emit()
        view.show()
        app.processEvents()

        trace = view.curves[0]
        baseline = trace.baseline
        assert baseline is not None
        assert baseline.isVisible()
        assert baseline.pen.style() == Qt.PenStyle.DashLine
        assert 0 < baseline.pen.color().alpha() < 255
        full_times, full_samples = trace.getOriginalDataset()
        times, voltages = trace.getData()
        assert full_times is not None and full_samples is not None
        assert times is not None and voltages is not None
        assert times.size < full_times.size / 2
        assert np.count_nonzero(np.isnan(voltages)) == 2
        assert times[np.nanargmin(voltages)] == full_times[first_peak]
        assert times[np.nanargmax(voltages)] == full_times[-size + 311]

        later = full_times[-size:]
        view.vertical_zoom.slider.setValue(100)
        view.trace_clipping.action.trigger()
        upper = -view.plot_widget.viewRange()[1][0]
        times, voltages = trace.getData()
        assert times is not None and voltages is not None
        assert voltages[times == later[311]].tolist() == pytest.approx([upper])

        view.plot_widget.getViewBox().setXRange(
            float(later[300]), float(later[320]), padding=0
        )
        times, voltages = trace.getData()
        assert times is not None and voltages is not None
        visible = (times >= later[300]) & (times <= later[320])
        np.testing.assert_array_equal(times[visible], later[300:321])

        assert trace._sample_items is not None
        stems, dots = trace._sample_items
        assert trace.curve.opacity() == 0
        assert stems.isVisible() and dots.isVisible()
        assert baseline.isVisible()
        dot_times, dot_voltages = dots.getData()
        np.testing.assert_array_equal(dot_times, np.delete(later[300:321], 12))
        assert dot_voltages[dot_times == later[311]].tolist() == pytest.approx([upper])
        stem_times, stem_voltages = stems.getData()
        assert stem_times is not None and stem_voltages is not None
        np.testing.assert_array_equal(stem_times, np.repeat(dot_times, 2))
        np.testing.assert_array_equal(stem_voltages[::2], 0)
        np.testing.assert_array_equal(stem_voltages[1::2], dot_voltages)

        other = view.curves[1]
        assert other._sample_items is not None
        other_stems, _ = other._sample_items
        other_baseline = other.baseline
        assert other_baseline is not None
        assert other_stems.parentItem() is other
        assert other_stems.mapToScene(0, 0).y() == pytest.approx(
            other.mapToScene(0, 0).y()
        )
        assert other.pos().y() > 0
        assert other_baseline.mapToScene(0, 0).y() == pytest.approx(
            other.mapToScene(0, 0).y()
        )

        set_stems = MagicMock(wraps=stems.setData)
        set_dots = MagicMock(wraps=dots.setData)
        set_connected = MagicMock(wraps=trace.curve.setData)
        monkeypatch.setattr(stems, "setData", set_stems)
        monkeypatch.setattr(dots, "setData", set_dots)
        monkeypatch.setattr(trace.curve, "setData", set_connected)
        box = view.plot_widget.getViewBox()
        period = float(later[301] - later[300])
        box.setXRange(
            float(later[300]) - period / 4, float(later[320]) + period / 4, padding=0
        )
        set_stems.assert_not_called()
        set_dots.assert_not_called()
        set_connected.assert_not_called()

        view.trace_clipping.action.trigger()
        set_stems.assert_called_once()
        set_dots.assert_called_once()
        set_connected.assert_not_called()
        dot_times, dot_voltages = dots.getData()
        assert dot_voltages[dot_times == later[311]].tolist() == [9]

        view.plot_widget.getViewBox().setXRange(0, float(later[-1]), padding=0)
        assert trace.curve.opacity() == 1
        assert set_connected.called
        assert not stems.isVisible() and not dots.isVisible()
        assert baseline.isVisible()
        trace.clear()
        assert not baseline.isVisible()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()
