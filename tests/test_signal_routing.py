"""Regression tests for coherent state publication and deferred analysis work."""

import json
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QFormLayout

from app.app_controller import AppController
from app.app_model import AppModel
from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filters import filter_recording
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from tools.worm_recording_gen import gen_dummy_recording


def test_import_publishes_one_consistent_state_without_mutating_input():
    model = AppModel()
    other = AppModel()
    assert model.stim_config.stim.pulses is not other.stim_config.stim.pulses
    assert (
        model.protocol_config.selected_pins is not other.protocol_config.selected_pins
    )
    assert model.filter_config is not other.filter_config

    state = model.export_state()
    state["stim_config"]["n_steps"] = 3
    state["protocol_config"]["sample_rate_divider"] = 8
    state["filter_config"]["remove_dc_offset"] = True
    original = json.dumps(state)
    seen = []

    for signal in (
        model.stim_config_changed,
        model.protocol_config_changed,
        model.filter_config_changed,
    ):
        signal.connect(lambda: seen.append(model.export_state()))

    model.import_state(state)
    assert seen == [state] * 3
    model.import_state(state)
    assert json.dumps(state) == original

    before = len(seen)
    state["protocol_config"]["sample_rate_divider"] = 16
    state["stim_config"]["pulses"] = [{"invalid": True}]
    with pytest.raises(TypeError):
        model.import_state(state)
    assert len(seen) == before
    assert model.protocol_config.sample_rate_divider == 8


@pytest.mark.parametrize(
    ("settings", "depends_on_clock"),
    [
        (FilterConfig(150, False), True),
        (FilterConfig(0, True), True),
        (FilterConfig(0, False, gaussian_sigma_ms=0.25), True),
        (FilterConfig(0, False, True), False),
    ],
)
def test_recording_notifications_and_clock_invalidation(settings, depends_on_clock):
    model = AppModel()
    recording = QSignalSpy(model.recording_changed)
    layout = QSignalSpy(model.recording_layout_changed)
    samples = QSignalSpy(model.filtered_data_changed)
    details = QSignalSpy(model.recording_metadata_changed)

    # The clock can initially come from a CSV without a sidecar.
    raw = pd.DataFrame({"t_(s)": np.arange(500) / 1000, "pin1": np.arange(500) % 7})
    model.update_recording(raw, {}, {})
    filtered = filter_recording(raw, settings, model.recording_rate_hz)
    model.update_filtered_data(filtered, applied_config=settings)
    model.mark_recording_saved({"file": "saved.csv"})
    assert [spy.count() for spy in (recording, layout, samples, details)] == [
        1,
        0,
        1,
        1,
    ]

    model.update_recording_metadata({"sample_rate_hz": 1000}, {})
    assert model.filtered_data_df is filtered
    model.update_recording_metadata({"sample_rate_hz": 2000}, {})
    assert [spy.count() for spy in (recording, layout, samples, details)] == [
        1,
        2,
        1,
        1,
    ]
    assert model.filtered_data_df is (raw if depends_on_clock else filtered)
    assert model.applied_filter_config == (None if depends_on_clock else settings)
    assert model.filter_config == settings


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    yield controller
    controller.app_view.close()
    app.processEvents()


def test_pulse_edits_draw_once_and_selection_skips_model(window, monkeypatch):
    view = window.stimulus_view
    draw = Mock(wraps=view.clear_plot)
    commit = Mock(wraps=window.app_model.update_stim_config)
    monkeypatch.setattr(view, "clear_plot", draw)
    monkeypatch.setattr(window.app_model, "update_stim_config", commit)

    view.add_segment_tab()
    assert draw.call_count == commit.call_count == 1
    view.ui.segmentTabWidget.setCurrentIndex(0)
    assert draw.call_count == 2
    assert commit.call_count == 1
    view.handle_close_tab(0)
    assert draw.call_count == 3
    assert commit.call_count == 2


def test_analysis_shares_layout_and_batches_deferred_overlays(window, monkeypatch):
    model = window.app_model
    activate = window.app_view.set_current_tab
    tetanus = window.analyze_tetanus_view
    io = window.analyze_io_view
    raw, saved = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(raw, saved["metadata"], saved["experiment_config"])

    calls = []
    sample = StimulusGenerator.iter_sampled_steps

    def track(generator, rate):
        calls.append(rate)
        return sample(generator, rate)

    monkeypatch.setattr(StimulusGenerator, "iter_sampled_steps", track)
    activate(window.preview_view)
    assert not calls
    activate(tetanus)
    activate(window.analyze_speed_view)
    activate(io)
    assert calls == [saved["metadata"]["sample_rate_hz"]]

    markers = Mock(wraps=tetanus.peak_markers.setData)
    monkeypatch.setattr(tetanus.peak_markers, "setData", markers)
    io.display_options.minimum.setChecked(False)
    io.trace_clipping.action.setChecked(True)
    model.update_filtered_data(raw.copy())
    assert markers.call_count == 0
    activate(tetanus)
    assert markers.call_count == 1
    assert tetanus.trace_clipping.action.isChecked()
    assert not tetanus.display_options.minimum.isChecked()

    tetanus.vertical_zoom.slider.setValue(100)
    assert markers.call_count == 2
    assert len(calls) == 1

    activate(io)
    io.display_options.minimum.setChecked(True)
    io.display_options.maximum.setChecked(False)
    activate(tetanus)
    assert markers.call_count == 3
    assert len(calls) == 1


def test_filter_refresh_keeps_selectors_and_save_details_out_of_the_plot(
    window, monkeypatch
):
    model = window.app_model
    activate = window.app_view.set_current_tab
    preview = window.preview_view
    speed = window.analyze_speed_view
    io = window.analyze_io_view
    raw, saved = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(raw, saved["metadata"], saved["experiment_config"])

    for view in (speed, io, preview):
        activate(view)

    pin_changes = QSignalSpy(io.pin_selector.model().rowsRemoved)
    stimulus_changes = QSignalSpy(speed.ui.stimulusComboBox.model().rowsRemoved)
    metadata_changes = QSignalSpy(preview.ui.recordingMetadataTextEdit.textChanged)
    plot = Mock(wraps=preview.plot_recording)
    monkeypatch.setattr(preview, "plot_recording", plot)

    model.mark_recording_saved(saved["metadata"] | {"file": "saved.csv"})
    assert "saved.csv" in preview.ui.recordingMetadataTextEdit.toPlainText()
    assert plot.call_count == 0
    updates = metadata_changes.count()

    filtered = raw.copy()
    filtered.iloc[:, 1:] *= 2
    model.update_filtered_data(filtered)
    assert plot.call_count == 1
    assert metadata_changes.count() == updates
    activate(io)
    activate(speed)
    assert pin_changes.count() == stimulus_changes.count() == 0


def test_data_tabs_keep_selection_labels_beside_their_fields(window):
    preview = window.preview_view
    assert preview.ui.recordingMetadataTextEdit.toPlainText() == "No data loaded yet."
    assert not preview.ui.recordingMetadataTextEdit.isHidden()

    window.app_view.show()
    for view in (
        preview,
        window.analyze_io_view,
        window.analyze_speed_view,
        window.analyze_tetanus_view,
    ):
        window.app_view.set_current_tab(view)
        QApplication.processEvents()
        form = view.ui.leftLayout.itemAt(1).layout()
        assert isinstance(form, QFormLayout)
        for row, text in enumerate(("Pins on display", "Stimuli on display")):
            label = form.itemAt(row, QFormLayout.ItemRole.LabelRole).widget()
            field = form.itemAt(row, QFormLayout.ItemRole.FieldRole).widget()
            assert label.text() == text
            assert label.geometry().right() < field.geometry().left()
            assert (
                field.geometry().top()
                <= label.geometry().center().y()
                <= field.geometry().bottom()
            )
