"""The recorded design and protocol are typed and immutable from the boundary inward."""

import json
from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from app.app_model import AppModel, Change
from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.analysis.recording_layout import RecordingLayout
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.shared.recorded_setup import RecordedSetup
from app.shared.settings_schema import decode_protocol, encode_protocol
from tools.worm_recording_gen import gen_dummy_recording


def _setup():
    return RecordedSetup(
        StimulusConfig(0.01, 3.0, [Pulse(0.5, 0.001, 0.0002)], n_steps=3),
        ProtocolConfig([0, 4], [], [2, 1, 2], sample_rate_divider=4),
    )


def test_json_form_round_trips_and_stays_plain_json():
    setup = _setup()
    encoded = setup.to_dict()
    assert json.loads(json.dumps(encoded)) == encoded
    assert encoded["protocol_config"]["selected_pins"] == [1, 2]
    assert encoded["protocol_config"]["positive_channel"] == [0, 4]
    assert RecordedSetup.from_dict(encoded) == setup
    assert RecordedSetup.coerce(encoded) == setup
    assert RecordedSetup.coerce(setup) is setup
    assert RecordedSetup.coerce(None) == RecordedSetup() == RecordedSetup.from_dict({})
    assert RecordedSetup().to_dict() == {}


@pytest.mark.parametrize(
    ("value", "error"),
    [
        ({"stim_config": None, "extra": 1}, ValueError),
        ([("stim_config", None)], TypeError),
        ({"protocol_config": {"positive_channel": 0}}, TypeError),
    ],
)
def test_invalid_json_form_is_rejected_at_the_boundary(value, error):
    with pytest.raises(error):
        RecordedSetup.coerce(value)
    model = AppModel()
    data, payload = gen_dummy_recording(0.02, 2, 4)
    with pytest.raises(error):
        model.update_recording(data, payload["metadata"], value)
    assert model.raw_data_df is None


def test_wrong_types_are_rejected():
    with pytest.raises(TypeError):
        RecordedSetup(design={"dur_s": 1})
    with pytest.raises(TypeError):
        RecordedSetup(protocol={"selected_pins": [1]})


def test_settings_are_immutable_and_pins_are_tuples():
    setup = _setup()
    with pytest.raises(FrozenInstanceError):
        setup.design = None
    with pytest.raises(FrozenInstanceError):
        setup.protocol.selected_pins = (1,)
    assert setup.protocol.selected_pins == (1, 2)
    assert setup.protocol.positive_channel == (0, 4)
    # Protocol presets keep their JSON lists.
    encoded = encode_protocol(setup.protocol)
    assert encoded["recording_pins"] == [1, 2]
    assert encoded["positive_pin"] == [1, 5]
    assert decode_protocol(json.loads(json.dumps(encoded))) == setup.protocol


def test_layout_reads_the_typed_setup_and_recorded_facts():
    data, payload = gen_dummy_recording(0.02, 3, 4)
    metadata = payload["metadata"] | {"pin_spacing_mm": 3.5}
    from_dict = RecordingLayout.from_recording(data, metadata, payload["recording_config"])
    typed = RecordingLayout.from_recording(
        data, metadata, RecordedSetup.from_dict(payload["recording_config"])
    )
    assert from_dict.setup == typed.setup
    assert typed.voltages == from_dict.voltages
    assert typed.stimulation_pair == typed.setup.protocol.stimulation_pair
    assert typed.sample_rate_hz == metadata["sample_rate_hz"]
    assert typed.pin_spacing_mm == 3.5

    bare = RecordingLayout.from_recording(data, payload["metadata"])
    assert bare.stimulation_pair is None
    assert bare.voltages == (None,) * bare.count
    assert bare.pin_spacing_mm is None


def test_model_shares_the_setup_and_detects_saved_design_by_value():
    data, payload = gen_dummy_recording(0.02, 3, 4)
    setup = RecordedSetup.from_dict(payload["recording_config"])
    model = AppModel()
    model.update_recording(data, payload["metadata"], setup)
    assert model.recording_setup is setup
    assert model.recording_layout().setup is setup

    # Saving marks the design saved only when the recorded design matches the editor.
    model.update_stim_config(setup.design)
    model.update_protocol_config(setup.protocol)
    assert model.stim_config == setup.design
    model.mark_recording_saved({})
    assert not model.unsaved_changes() & (Change.STIMULUS | Change.PROTOCOL)

    edited = StimulusConfig(
        setup.design.stim.dur_s, setup.design.limit_v, setup.design.stim.pulses, n_steps=1
    )
    model.update_stim_config(edited)
    model.mark_recording_saved({})
    assert model.unsaved_changes() & Change.STIMULUS


def test_import_state_keeps_the_voltage_limit_preference():
    model = AppModel()
    model.set_stimulus_voltage_limit(1.5)
    design = StimulusConfig(0.01, 4.5, [Pulse(2.0, 0.0, 0.002)], n_steps=2)
    model.import_state(design=design)
    assert model.stim_config.limit_v == 1.5
    assert model.stim_config.n_steps == 2
    samples, _ = model.stim_generator.sample_at_idx(10000, 0)
    assert np.abs(samples).max() == 1.5


def test_protocol_save_point_compares_the_recorded_protocol():
    data, payload = gen_dummy_recording(0.02, 3, 4)
    setup = RecordedSetup.from_dict(payload["recording_config"])
    model = AppModel()
    model.update_recording(data, payload["metadata"], setup)
    model.update_protocol_config(setup.protocol)
    model.mark_recording_saved({})
    assert not model.unsaved_changes() & Change.PROTOCOL

    model.update_protocol_config(setup.protocol.with_recording_pin(16, False))
    model.mark_recording_saved({})
    assert model.unsaved_changes() & Change.PROTOCOL


def test_recorded_pin_spacing_wins_over_the_preference():
    from PySide6.QtWidgets import QApplication

    from app.feature.analysis.analysis_controller import AnalysisController
    from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView

    _app = QApplication.instance() or QApplication([])
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model = AppModel()
    view = AnalyzeSpeedView()
    AnalysisController(model, view)
    model.update_recording(data, payload["metadata"] | {"pin_spacing_mm": 3.5}, payload["recording_config"])
    distances = view.timing_points.getData()[0].copy()
    model.analysis.set_pin_spacing(9.0)
    assert view._pin_spacing_mm == 3.5
    np.testing.assert_array_equal(view.timing_points.getData()[0], distances)

    # Without a recorded spacing, the preference applies immediately.
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    assert view._pin_spacing_mm == 9.0
    model.analysis.set_pin_spacing(4.5)
    np.testing.assert_allclose(view.timing_points.getData()[0], distances * 4.5 / 3.5)
