"""Regression tests for coherent state publication and deferred analysis work."""

import json
import os
from dataclasses import FrozenInstanceError, replace
from threading import Event, get_ident
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QFormLayout

from app.app_controller import AppController
from app.app_model import AppModel, Change
from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filters import filter_recording
from app.feature.nidaq.capture_plan import DeviceLimits
from app.feature.nidaq.nidaq_model import NidaqModel
from app.feature.stimulus.stimulus import Stimulus
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.recorded_setup import RecordedSetup
from tests.settings_helpers import import_settings
from tools.worm_recording_gen import gen_dummy_recording


def test_preset_import_cannot_replace_recorded_settings():
    model = AppModel()
    data, payload = gen_dummy_recording(0.02, 2, 4)
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    layout = model.recording_layout()

    # Stale recording keys in a preset must never reassign channels or sample timing.
    model.import_state(protocol=model.protocol_config)
    assert model.recording_layout() is layout
    assert model.recording_metadata == payload["metadata"]
    assert model.recording_setup == RecordedSetup.coerce(payload["recording_config"])


def test_import_publishes_one_consistent_state_without_mutating_input():
    model = AppModel()
    other = AppModel()
    # Immutable settings can be shared between models without copies.
    for config in (model.stim_config, model.protocol_config, model.filter_config):
        with pytest.raises(FrozenInstanceError):
            config.sample_rate_divider = 2
    assert isinstance(model.protocol_config.selected_pins, tuple)
    assert isinstance(other.stim_config.stim.pulses, tuple)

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

    import_settings(model, state)
    assert seen == [state] * 3
    import_settings(model, state)
    assert json.dumps(state) == original

    before = len(seen)
    # An invalid design rejects the whole import, including the valid protocol.
    with pytest.raises(ValueError):
        model.import_state(
            design=StimulusConfig(0.01, 3.0, [], n_steps=0),
            protocol=replace(model.protocol_config, sample_rate_divider=16),
        )
    assert len(seen) == before
    assert model.protocol_config.sample_rate_divider == 8


@pytest.mark.parametrize(
    ("settings", "depends_on_clock"),
    [
        (FilterConfig(150, False), True),
        (FilterConfig(0, False, False, high_pass_cutoff_hz=10), True),
        (FilterConfig(0, False, False, invert_polarity=True), False),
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

    # The recording clock can initially be inferred from timestamps.
    raw = pd.DataFrame({"t_(s)": np.arange(500) / 1000, "pin1": np.arange(500) % 7})
    model.update_recording(raw, {}, {})
    filtered = filter_recording(raw, settings, model.recording_rate_hz)
    model.update_filtered_data(filtered, applied_config=settings)
    model.mark_recording_saved({"recording_file": "saved.worm"})
    assert [spy.count() for spy in (recording, layout, samples, details)] == [
        1,
        0,
        1,
        1,
    ]

    model.update_recording_metadata({"sample_rate_hz": 1000}, {})
    pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
    model.update_recording_metadata({"sample_rate_hz": 2000}, {})
    assert [spy.count() for spy in (recording, layout, samples, details)] == [
        1,
        2,
        1,
        1,
    ]
    pd.testing.assert_frame_equal(
        model.filtered_data_df, raw if depends_on_clock else filtered
    )
    assert model.applied_filter_config == (None if depends_on_clock else settings)
    assert model.filter_config == settings


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    yield controller
    controller.app_view.deleteLater()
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
    model.update_recording(raw, saved["metadata"], saved["recording_config"])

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
    model.update_recording(raw, saved["metadata"], saved["recording_config"])

    for view in (speed, io, preview):
        activate(view)

    pin_changes = QSignalSpy(io.pin_selector.model().rowsRemoved)
    stimulus_changes = QSignalSpy(speed.ui.stimulusComboBox.model().rowsRemoved)
    metadata_changes = QSignalSpy(preview.ui.recordingMetadataTextEdit.textChanged)
    plot = Mock(wraps=preview.plot_recording)
    monkeypatch.setattr(preview, "plot_recording", plot)

    model.mark_recording_saved(saved["metadata"] | {"recording_file": "saved.worm"})
    assert "saved.worm" in preview.ui.recordingMetadataTextEdit.toPlainText()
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


def test_preview_metadata_fits_wrapped_text_and_scrolls_on_overflow(window):
    preview = window.preview_view
    window.app_view.resize(1000, 800)
    window.app_view.show()
    window.app_view.set_current_tab(preview)
    QApplication.processEvents()
    editor = preview.ui.recordingMetadataTextEdit
    empty_height = editor.height()

    preview.set_recording_metadata({
        "recording_file": "recording.worm",
        "measured_pins": ", ".join(map(str, range(1, 17))),
        "simulation": "long metadata " * 200,
    })
    QApplication.processEvents()
    summary_height = editor.height()
    assert summary_height > empty_height
    assert editor.viewport().height() == pytest.approx(editor.document().size().height(), abs=1)
    assert editor.verticalScrollBar().maximum() == 0

    preview.show_all_metadata.setChecked(True)
    QApplication.processEvents()
    assert editor.height() > summary_height
    assert editor.verticalScrollBar().maximum() > 0

    preview.show_all_metadata.setChecked(False)
    QApplication.processEvents()
    assert editor.height() == summary_height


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
        if view is preview:
            editor = preview.ui.recordingMetadataTextEdit
            assert editor.height() <= editor.sizeHint().height()

        form = view.ui.leftLayout.itemAt(1).layout()
        assert isinstance(form, QFormLayout)
        if view is not preview:
            for field in (view.ui.detectionStartLineEdit, view.ui.detectionEndLineEdit):
                label = form.labelForField(field)
                assert label is not None
                assert label.geometry().right() < field.x()
                assert (
                    field.geometry().top()
                    <= label.geometry().center().y()
                    <= field.geometry().bottom()
                )
                assert (
                    field.x()
                    == form.itemAt(0, QFormLayout.ItemRole.FieldRole).widget().x()
                )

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


def test_new_recording_subscribers_never_observe_a_partial_reset(window):
    model = window.app_model
    model.set_stimulus_voltage_limit(1.25)
    model.update_protocol_config(ProtocolConfig(1, 2, [4], 16))
    model.update_recording(pd.DataFrame({"a": [1.0, 3.0]}), {"run": 5}, {})
    model.update_filtered_data(
        pd.DataFrame({"a": [-1.0, 1.0]}), applied_config=FilterConfig(0, False)
    )
    expected = AppModel()
    expected.set_stimulus_voltage_limit(1.25)

    events = []
    observed = []

    def observe():
        observed.append(
            (
                model.export_state(),
                model.recording_metadata,
                model.raw_data_df,
                model.filtered_data_df,
                model.applied_filter_config,
            )
        )

    model.state_changed.connect(events.append)
    for signal in (
        model.stim_config_changed,
        model.protocol_config_changed,
        model.filter_config_changed,
        model.recording_changed,
    ):
        signal.connect(observe)

    model.new_recording()
    assert events == [
        Change.STIMULUS | Change.PROTOCOL | Change.FILTER | Change.RECORDING | Change.ANALYSIS
    ]
    assert observed == [(expected.export_state(), {}, None, None, None)] * 4


def test_model_bounds_and_inferred_pins_reach_the_plotted_and_exported_data(window):
    model = window.app_model
    data, payload = gen_dummy_recording(0.02, 3, 4)
    metadata = payload["metadata"]
    metadata.pop("column_to_pin")
    model.update_recording(data[["t_(s)", "ai7_(V)"]], metadata, payload["recording_config"])
    layout = model.recording_layout()
    assert layout.pin_channels == {"ai7_(V)": 8}
    assert not layout.recorded_pins

    spy = QSignalSpy(model.analysis.bounds_changed)
    for name, view in (("io", window.analyze_io_view), ("tetanus", window.analyze_tetanus_view)):
        model.analysis.set_bounds(name, (1.234567, 12))
        window.app_view.set_current_tab(view)
        assert view.ui.detectionStartLineEdit.text() == "1.235"
        assert view.selected_pin == 8
        assert view.response_plot._csv_data()["pin"].tolist() == [8, 8, 8]
        model.analysis.set_bounds(name, (14, 12))
        assert view.response_plot._csv_data().empty
        assert view.region_editor.error_label.text()
    assert spy.count() == 4


def test_reentrant_slot_edits_follow_the_complete_current_notification():
    model = AppModel()
    observed = []
    filters = FilterConfig(0, False, True)
    protocol = ProtocolConfig(0, 1, [5], 8)

    def follow_up(changes):
        if changes == Change.STIMULUS:
            model.update_filter_config(filters)
            model.update_protocol_config(protocol)

    model.state_changed.connect(follow_up)
    model.state_changed.connect(
        lambda change: observed.append(
            (change, model.filter_config, model.protocol_config)
        )
    )
    initial = model.filter_config, model.protocol_config
    model.set_stimulus_voltage_limit(1.25)

    assert observed == [
        (Change.STIMULUS, *initial),
        (Change.FILTER, filters, initial[1]),
        (Change.PROTOCOL, filters, protocol),
    ]


def test_recording_and_analysis_share_one_notification_order():
    model = AppModel()
    model.update_recording(pd.DataFrame({"a": [1.0]}))
    observed = []

    def select_after_clear(change):
        if change & Change.RECORDING:
            model.analysis.select("pins", "3")

    model.state_changed.connect(select_after_clear)
    model.recording_changed.connect(
        lambda: observed.append(("cleared", model.analysis.selection["pins"]))
    )
    model.analysis.selection_changed.connect(
        lambda *_: observed.append(("selected", model.analysis.selection["pins"]))
    )
    model.clear_recording()
    assert observed == [("cleared", ""), ("selected", "3")]

    # A reset requested by the first analysis subscriber must also wait for the rest.
    model.analysis.selection_changed.connect(lambda *_: model.new_recording())
    model.analysis.selection_changed.connect(
        lambda *_: observed.append(("before reset", model.analysis.selection["pins"]))
    )
    model.state_changed.disconnect(select_after_clear)
    model.analysis.select("pins", "4")
    assert observed[-2:] == [("before reset", "4"), ("cleared", "")]


def test_failed_layout_does_not_change_the_recording_save_point():
    model = AppModel()
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin": [1.0, 2.0]})
    model.update_recording(raw)
    model.mark_recording_saved({})
    layout = model.recording_layout()
    events = QSignalSpy(model.state_changed)

    with pytest.raises(TypeError):
        model.update_recording(raw, {"stimulus_peak_voltages_v": 1.0})

    assert model.recording_layout() is layout
    assert not model.unsaved_changes()
    assert events.count() == 0


@pytest.mark.usefixtures("enable_record_preview")
def test_record_preview_samples_once_per_design_independent_of_input_clock(window, monkeypatch):
    model = window.app_model
    view = window.protocol_view
    calls = []
    original = Stimulus.sample

    def counted(stimulus, sr_hz):
        calls.append(sr_hz)
        return original(stimulus, sr_hz)

    monkeypatch.setattr(Stimulus, "sample", counted)
    window.app_view.set_current_tab(view)
    expected = [500_000] * model.stim_config.n_steps
    assert calls == expected
    traces = tuple(view._sampled_stimulus_traces)

    # Reversing the stimulation pair leaves the recording clock unchanged.
    config = model.protocol_config
    model.update_protocol_config(ProtocolConfig(
        config.negative_channel, config.positive_channel,
        config.selected_pins, config.sample_rate_divider,
    ))
    assert calls == expected
    assert tuple(view._sampled_stimulus_traces) == traces
    view.ui.sampleRateDividerComboBox.setCurrentIndex(2)
    assert calls == expected


def test_overlay_worker_ignores_outdated_corrections(window, monkeypatch):
    model = window.app_model
    view = window.preview_view
    stack = view.trace_panel.stack
    data, payload = gen_dummy_recording(0.02, 2, 4)
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    model.analysis.select("pins", "3")
    window.app_view.set_current_tab(view)

    started = Event()
    release = Event()
    calls = []

    def blocked(raw, config, rate):
        calls.append((get_ident(), tuple(raw.columns)))
        started.set()
        release.wait(5)
        return filter_recording(raw, config, rate)

    def smooth(invert):
        config = FilterConfig(0, False, True, gaussian_sigma_ms=0.1, invert_polarity=invert)
        result = filter_recording(data, config, model.recording_rate_hz)
        model.update_filtered_data(result, applied_config=config)

    monkeypatch.setattr("app.feature.filter.unsmoothed_recording.filter_recording", blocked)
    smooth(False)
    try:
        view.trace_panel.show_unsmoothed.trigger()
        assert started.wait(2)
        assert not stack.overlays
        assert calls[0][0] != get_ident()

        model.analysis.select("pins", "8")
        smooth(True)
    finally:
        release.set()

    for _ in range(500):
        QTest.qWait(10)
        if stack.overlays:
            break

    assert [columns for _, columns in calls] == [("t_(s)", "ai2_(V)"), ("t_(s)", "ai7_(V)")]
    assert len(stack.overlays) == 1
    expected = data["ai7_(V)"].median() - data["ai7_(V)"].to_numpy()
    np.testing.assert_array_equal(stack.overlays[0].getOriginalDataset()[1], expected)


@pytest.mark.usefixtures("enable_record_preview")
def test_combined_import_draws_record_preview_once_using_the_output_clock(
    window, monkeypatch
):
    model = window.app_model
    window.app_view.set_current_tab(window.protocol_view)
    draw = Mock(wraps=window.protocol_view.show_sampled_stimuli)
    monkeypatch.setattr(window.protocol_view, "show_sampled_stimuli", draw)

    state = model.export_state()
    state["stim_config"]["n_steps"] = 2
    state["protocol_config"]["sample_rate_divider"] = 4
    import_settings(model, state)

    draw.assert_called_once()
    assert draw.call_args.args[1] == 500_000


def test_recording_and_settings_are_isolated_without_copying_sample_buffers():
    model = AppModel()
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin": [1.0, 2.0]})
    metadata = {"column_to_pin": {"pin": 1}}
    setup = RecordedSetup(protocol=ProtocolConfig(0, 1, [1]))
    model.update_recording(raw, metadata, setup)
    samples = model.filtered_data_df
    assert samples is not None
    assert np.shares_memory(raw["pin"].to_numpy(), samples["pin"].to_numpy())

    # Writes through either side of the model boundary must detach on write.
    raw.loc[0, "pin"] = 9.0
    samples.loc[1, "pin"] = 4.0
    metadata["column_to_pin"]["pin"] = 3
    model.recording_metadata["column_to_pin"]["pin"] = 5
    # Settings are immutable, so the model can share them without copying.
    with pytest.raises(FrozenInstanceError):
        model.recording_setup.protocol.selected_pins = ()
    with pytest.raises(AttributeError):
        model.protocol_config.selected_pins.clear()
    assert model.raw_data_df is not None and model.filtered_data_df is not None
    assert model.raw_data_df["pin"].tolist() == [1, 2]
    pd.testing.assert_frame_equal(model.filtered_data_df, model.raw_data_df)
    assert model.recording_metadata["column_to_pin"] == {"pin": 1}
    assert model.recording_setup is setup
    assert model.protocol_config.selected_pins


def test_invalid_recording_or_filter_result_keeps_previous_snapshot():
    model = AppModel()
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin": [1.0, 2.0]})
    model.update_recording(raw, {"sample_rate_hz": 1000}, {})
    layout = model.recording_layout()
    events = QSignalSpy(model.state_changed)
    settings = model.export_state()

    with pytest.raises(TypeError):
        model.update_recording(raw.iloc[:1], {}, [])
    with pytest.raises(ValueError):
        model.update_filtered_data(raw.iloc[:1], applied_config=FilterConfig(0, False))
    with pytest.raises(ValueError):
        model.update_filtered_data(raw.assign(**{"t_(s)": [0.0, 0.02]}))
    with pytest.raises(ValueError):
        import_settings(model, {"stim_config": settings["stim_config"] | {"n_steps": 0}})
    with pytest.raises(ValueError, match="Unknown recording configuration"):
        model.update_recording(raw, {}, {"run": [1]})
    with pytest.raises(ValueError):
        model.mark_recording_saved({"sample_rate_hz": 2000})

    assert events.count() == 0
    assert model.export_state() == settings
    assert model.recording_layout() is layout
    pd.testing.assert_frame_equal(model.filtered_data_df, raw)


def test_filter_subscribers_observe_matching_samples_and_settings():
    model = AppModel()
    raw = pd.DataFrame({"pin": [1.0, 2.0]})
    model.update_recording(raw)
    config = FilterConfig(0, False, True)
    filtered = filter_recording(raw, config, None)
    observed = []
    events = []
    model.state_changed.connect(events.append)
    for signal in (model.filter_config_changed, model.filtered_data_changed):
        signal.connect(
            lambda: observed.append(
                (
                    model.applied_filter_config,
                    model.filter_config,
                    model.filtered_data_df,
                )
            )
        )

    model.update_filtered_data(filtered, applied_config=config)
    model.update_filtered_data(filtered.copy(), applied_config=config)
    assert events == [Change.FILTER | Change.SAMPLES]
    assert len(observed) == 2
    for applied, preset, samples in observed:
        assert applied == preset == config
        pd.testing.assert_frame_equal(samples, filtered)


def test_analysis_model_drives_hidden_tabs_and_prevents_feedback(window):
    model = window.app_model
    raw, saved = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(raw, saved["metadata"], saved["recording_config"])
    analysis = model.analysis
    changes = QSignalSpy(analysis.selection_changed)
    toggles = QSignalSpy(analysis.option_changed)
    analysis.select("pins", "3,5")
    analysis.select("stimuli", "2")
    analysis.set_option("clipping", True)
    analysis.set_option("maximum", False)
    analysis.set_pin_spacing(4.0)

    for view in (
        window.analyze_speed_view,
        window.analyze_io_view,
        window.analyze_tetanus_view,
    ):
        window.app_view.set_current_tab(view)
        assert not view.display_options.maximum.isChecked()
        assert view.trace_clipping.action.isChecked()
    assert window.analyze_tetanus_view.pin_selector.currentText().startswith("Pin 3:")
    # Pins 3 and 5 are two intervals apart at the configured 4 mm spacing.
    assert window.analyze_speed_view.pin_distance.text() == "Pins 3 and 5 are 8 mm apart."
    assert changes.count() == toggles.count() == 2

    window.analyze_tetanus_view.pin_selector.setCurrentIndex(4)
    assert analysis.selection["pins"] == "5"
    assert changes.count() == 3


def test_pin_changes_keep_zoom_but_stimulus_ranges_refit(window):
    data, saved = gen_dummy_recording(0.02, 4, 4)
    window.app_model.update_recording(data, saved["metadata"], saved["recording_config"])
    activate = window.app_view.set_current_tab
    preview = window.preview_view
    speed = window.analyze_speed_view
    io = window.analyze_io_view
    tetanus = window.analyze_tetanus_view
    zoom = (0.004, 0.012)
    for view in (preview, speed, io, tetanus):
        activate(view)
        view.plot_widget.setXRange(*zoom, padding=0)

    tetanus.pin_selector.setCurrentIndex(1)
    for view in (tetanus, io, preview, speed):
        activate(view)
        assert view.plot_widget.viewRange()[0] == pytest.approx(zoom)

    speed.pins_selector.setText("2-8")
    speed.pins_selector.editingFinished.emit()
    speed.timing_plot.setXRange(0.008, 0.018, padding=0)
    speed.ui.stimulusComboBox.setCurrentIndex(1)
    assert speed.plot_widget.viewRange()[0] == pytest.approx(zoom)
    assert speed.timing_plot.viewRange()[0] == pytest.approx((0.008, 0.018))

    activate(preview)
    preview.plot_widget.setXRange(0.024, 0.032, padding=0)
    preview.ui.stimuliLineEdit.setText("1, 4")
    preview.ui.stimuliLineEdit.editingFinished.emit()
    preview.ui.pinsLineEdit.setText("3-6")
    preview.ui.pinsLineEdit.editingFinished.emit()
    for view in (preview, io, tetanus):
        activate(view)
        left, right = view.plot_widget.viewRange()[0]
        assert left <= 0 and right >= 0.08


def test_vertical_zoom_tracks_all_data_tabs_without_changing_time_ranges(window):
    model = window.app_model
    data, saved = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, saved["metadata"], saved["recording_config"])
    activate = window.app_view.set_current_tab
    views = (
        window.analyze_io_view,
        window.analyze_speed_view,
        window.analyze_tetanus_view,
        window.preview_view,
    )
    ranges = []
    for view in views:
        activate(view)
        view.plot_widget.setXRange(0.002, 0.008, padding=0)
        ranges.append(view.plot_widget.viewRange())

    changes = QSignalSpy(model.analysis.zoom_changed)
    window.preview_view.vertical_zoom.slider.setValue(100)
    assert all(view.vertical_zoom.factor == pytest.approx(10) for view in views)
    assert views[0].plot_widget.viewRange() == ranges[0]
    model.update_filtered_data(data.copy())
    for view, (times, volts) in zip(views, ranges, strict=True):
        activate(view)
        x, y = view.plot_widget.viewRange()
        assert x == pytest.approx(times)
        assert np.ptp(y) == pytest.approx(np.ptp(volts) / 10)

    activate(window.analyze_speed_view)
    slider = window.analyze_speed_view.vertical_zoom.slider
    slider.setValue(slider.maximum())
    assert all(view.vertical_zoom.factor == pytest.approx(1000) for view in views)
    slider.setValue(50)
    assert all(view.vertical_zoom.slider.value() == 50 for view in views)
    assert changes.count() == 3


def test_duplicate_device_discovery_is_silent():
    device = NidaqModel()
    observed = []
    device.discovery_state_changed.connect(
        lambda: observed.append((device.device_name, device.device_status))
    )
    device.set_discovery_state("Dev1", "Ready")
    device.set_discovery_state("Dev1", "Ready")
    device.set_discovery_state(None, "Disconnected")
    assert observed == [("Dev1", "Ready"), (None, "Disconnected")]


def test_save_and_filter_while_preview_hidden_refresh_metadata_once(
    window, monkeypatch
):
    model = window.app_model
    preview = window.preview_view
    activate = window.app_view.set_current_tab
    raw, saved = gen_dummy_recording(0.02, 2, 4)
    model.update_recording(raw, saved["metadata"], saved["recording_config"])
    activate(preview)
    activate(window.analyze_io_view)
    draw = Mock(wraps=preview.plot_recording)
    monkeypatch.setattr(preview, "plot_recording", draw)
    model.mark_recording_saved({"recording_file": "updated.worm"})
    model.update_filtered_data(raw.copy())
    draw.assert_not_called()

    activate(preview)
    draw.assert_called_once()
    assert "updated.worm" in preview.ui.recordingMetadataTextEdit.toPlainText()


def test_model_rejects_worker_writes_without_publishing():
    from concurrent.futures import ThreadPoolExecutor

    model = AppModel()
    observed = QSignalSpy(model.state_changed)
    before = model.export_state()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(model.set_stimulus_voltage_limit, 1.25)
        with pytest.raises(RuntimeError, match="owning Qt thread"):
            future.result(timeout=3)
    assert observed.count() == 0
    assert model.export_state() == before


def test_live_status_polls_on_start_and_recovers_after_disconnect(window, monkeypatch):
    ready = ("Dev9", "USB-6221 (OEM) (Dev9)", DeviceLimits(250000, 250000, 0, 833333, 0))
    probe = Mock(return_value=ready)
    monkeypatch.setattr("app.feature.nidaq.device_polling.discover_device", probe)
    poller = window.device_poller
    poller._timer.setInterval(30)

    def wait_for(expected):
        for _ in range(200):
            if window.app_view.statusBar().currentMessage() == expected:
                break
            QTest.qWait(10)
        assert window.protocol_view.ui.nidaqStatusLabel.text().startswith(expected)
        assert window.app_view.statusBar().currentMessage() == expected

    window.start()
    wait_for(f"NI-DAQ ready: {ready[1]}")
    probe.return_value = None, "NI-DAQ disconnected", None
    wait_for("NI-DAQ disconnected")
    assert not window.protocol_view.ui.pushButton.isEnabled()
    assert window.nidaq_model.device_name is None
    probe.return_value = ready
    wait_for(f"NI-DAQ ready: {ready[1]}")
    assert window.nidaq_model.device_name == "Dev9"
    window.app_view.close()


def test_stalled_probe_never_overlaps_or_leaves_ready_status(window, monkeypatch):
    started, release = Event(), Event()

    def blocked():
        started.set()
        release.wait(5)
        return None, "NI-DAQ disconnected", None

    probe = Mock(side_effect=blocked)
    monkeypatch.setattr("app.feature.nidaq.device_polling.discover_device", probe)
    monkeypatch.setattr("app.feature.nidaq.device_polling.NI_DAQ_DISCOVERY_TIMEOUT_MS", 0)
    window.nidaq_model.set_discovery_state("Dev9", "Ready")
    poller = window.device_poller
    poller.start()
    try:
        assert started.wait(2)
        poller._poll()
        assert "not responding" in window.nidaq_model.device_status
        assert window.nidaq_model.device_name is None
        probe.assert_called_once()
    finally:
        poller.stop()
        release.set()

def test_record_status_rechecks_rate_on_divider_change(window):
    ui = window.protocol_view.ui
    limits = DeviceLimits(125000, 125000, 0, 833333, 0)
    window.nidaq_model.set_discovery_state("Dev9", "USB-6221 (Dev9)", limits)
    assert not ui.pushButton.isEnabled()
    assert "input limit" in ui.nidaqStatusLabel.text()

    ui.sampleRateDividerComboBox.setCurrentIndex(1)
    assert ui.pushButton.isEnabled()
    assert "NI-DAQ ready" in ui.nidaqStatusLabel.text()
    assert "samples/channel" in ui.nidaqStatusLabel.text()


def test_all_views_use_real_onsets_between_input_scans(window):
    # Three 2.5 ms stimuli at 1 kHz occupy 3, 2 and 3 input scans.
    data = pd.DataFrame({"t_(s)": np.arange(8) / 1000, "ai2_(V)": np.arange(8) / 10})
    metadata = {
        "sample_rate_hz": 1000,
        "stimulation_rate_hz": 500_000,
        "output_samples_per_stimulus": 1250,
        "samples_per_stimulus": [3, 2, 3],
        "stimulus_count": 3,
        "stimulus_peak_voltages_v": [0.1, 0.2, 0.3],
        "column_to_pin": {"ai2_(V)": 3},
    }
    window.app_model.update_recording(data, metadata, {})
    activate = window.app_view.set_current_tab
    preview = window.preview_view
    activate(preview)
    preview.ui.stimuliLineEdit.setText("2")
    preview.ui.stimuliLineEdit.editingFinished.emit()
    np.testing.assert_allclose(preview.curves[0].getOriginalDataset()[1], [0.3, 0.4])

    for view in (window.analyze_io_view, window.analyze_tetanus_view):
        activate(view)
        np.testing.assert_allclose(view.curve.getOriginalDataset()[1], [0.3, 0.4])
        assert view._local_stimulus_time(0.003) == pytest.approx(0.0005)

    speed = window.analyze_speed_view
    activate(speed)
    speed.ui.stimulusComboBox.setCurrentIndex(1)
    times, samples = speed.curves[0].getOriginalDataset()
    np.testing.assert_allclose(times, [0.0005, 0.0015])
    np.testing.assert_allclose(samples, [0.3, 0.4])


def test_record_tab_reserves_lower_half_without_sampling(window, monkeypatch):
    view = window.protocol_view
    sample = Mock()
    monkeypatch.setattr(StimulusGenerator, "iter_sampled_steps", sample)
    window.app_view.set_current_tab(view)
    view.resize(1000, 600)
    view.layout().activate()
    layout = view.ui.rightLayout
    frame = layout.itemAt(0).widget()
    assert frame is view.plotWidget.parentWidget()
    assert frame.height() == pytest.approx(layout.geometry().height() / 2, abs=1)
    assert layout.itemAt(1).spacerItem() is not None

    state = window.app_model.export_state()
    state["stim_config"]["n_steps"] = 2
    import_settings(window.app_model, state)
    sample.assert_not_called()
