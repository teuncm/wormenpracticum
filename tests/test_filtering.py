import os
from threading import Event

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
import shiboken6
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from scipy.ndimage import gaussian_filter1d
from scipy.signal import butter, sosfiltfilt

from app.app_model import AppModel
from app.feature.filter import filter_controller as filter_module
from app.feature.filter.filter_config import FilterConfig, SmoothingMethod
from app.feature.filter.filter_controller import FilterController
from app.feature.filter.filter_controls import FilterControls
from app.feature.filter.filter_view import FilterView
from app.feature.filter.filters import filter_recording, gaussian_filter, lowpass_filter


@pytest.fixture
def frequency_filters(monkeypatch):
    """Continue exercising the temporarily hidden frequency controls."""
    monkeypatch.setattr(FilterControls, "show_frequency_filters", True)


def test_gaussian_editor_disables_the_whole_parameter_row():
    app = QApplication.instance() or QApplication([])
    view = FilterView()
    controls = view.filter_controls
    try:
        view.show()
        app.processEvents()
        assert view.windowTitle() == "Filter options"
        assert controls.apply_button.text() == "Apply"
        assert controls.smoothing_enabled.text() == "Enable Gaussian smoothing"
        assert controls.subtract_smoothed.text() == "Subtract from original"
        form = controls.layout()
        assert form.indexOf(controls.subtract_smoothed) == form.indexOf(controls.smoothing_enabled) + 1
        assert controls.auto_apply.text() == "Auto"
        button = controls.apply_button.geometry()
        checkbox = controls.auto_apply.geometry()
        assert checkbox.left() > button.right()
        assert abs(checkbox.center().y() - button.center().y()) <= 1
        assert not controls.smoothing_type.isVisible()
        assert not controls.cutoff.isVisible()
        assert not controls.high_pass_enabled.isVisible()
        assert not controls.high_pass_slider.isVisible()
        assert not controls.suppress_50hz.isVisible()

        controls.set_config(FilterConfig(100, True, False, high_pass_cutoff_hz=5))
        controls.set_recording_available(True, 1000)
        assert controls.to_config() == FilterConfig(0, False, False)
        label = controls.gaussian_sigma.parentWidget().layout().labelForField(
            controls.gaussian_sigma
        )
        for enabled in (False, True, False):
            controls.smoothing_enabled.setChecked(enabled)
            for widget in (
                label,
                controls.gaussian_sigma,
                controls.gaussian_slider,
                controls.subtract_smoothed,
            ):
                assert widget.isVisible()
                assert widget.isEnabled() == enabled
            if enabled:
                controls.gaussian_slider.setValue(200)
                assert controls.to_config() == FilterConfig(0, False, False, 0.1)
                controls.subtract_smoothed.click()
                assert controls.to_config().subtract_smoothed
            else:
                assert not controls.to_config().subtract_smoothed
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("correct", [False, True])
def test_subtract_smoothed_uses_each_original_segment_before_median_correction(correct):
    raw = pd.DataFrame({
        "t_(s)": np.arange(7) / 1000,
        "pin1": [2., 2., 8., 2., 2., 2., 2.],
        "pin2": [1., 3., 1., np.nan, 7., 7., 5.],
    })
    original = raw.copy()
    config = FilterConfig(
        0, False, correct, gaussian_sigma_ms=1, invert_polarity=True, subtract_smoothed=True
    )
    result = filter_recording(raw, config, 1000)

    for pin, segments in (("pin1", [slice(None)]), ("pin2", [slice(3), slice(4, None)])):
        expected = -original[pin].to_numpy()
        for segment in segments:
            expected[segment] -= gaussian_filter1d(expected[segment], sigma=1)
        if correct:
            expected -= np.nanmedian(expected)
        np.testing.assert_allclose(result[pin], expected)

    pd.testing.assert_series_equal(result["t_(s)"], original["t_(s)"])
    pd.testing.assert_frame_equal(raw, original)


def test_filter_window_fits_visible_controls_and_wrapped_messages():
    app = QApplication.instance() or QApplication([])
    window = FilterView()
    controls = window.filter_controls
    try:
        controls.set_recording_available(True, 10_000)
        window.show()
        app.processEvents()
        compact = window.size()
        button = controls.apply_button
        bottom = button.mapTo(window, button.rect().bottomLeft())
        margin = window.layout().contentsMargins().bottom()
        assert compact.height() - bottom.y() - 1 == margin

        controls.set_recording_available(False, None)
        _wait_until(lambda: window.height() > compact.height())
        assert window.width() == compact.width()

        status = controls.status
        controls.show_status("Could not apply filters. " * 6)
        _wait_until(lambda: status.height() >= status.heightForWidth(status.width()))
        assert window.width() == compact.width()

        controls.set_recording_available(True, 10_000)
        _wait_until(lambda: window.size() == compact)
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_gaussian_slider_spans_four_decades_at_any_sample_rate():
    app = QApplication.instance() or QApplication([])
    controls = FilterControls()
    slider = controls.gaussian_slider
    try:
        for rate in (20, 15600):
            controls.set_recording_available(True, rate)
            for fraction, sigma in (
                (0, 0.001),
                (0.25, 0.01),
                (0.5, 0.1),
                (0.75, 1),
                (1, 10),
            ):
                position = round(slider.maximum() * fraction)
                slider.setValue(position)
                assert controls.gaussian_sigma.value() == sigma

                controls.gaussian_sigma.setValue(0.025)
                controls.gaussian_sigma.setValue(sigma)
                assert slider.value() == position
    finally:
        controls.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("operation", ["clear_filter", "new_recording"])
def test_all_editors_reset_cached_filter_values(operation):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    try:
        model.update_recording(pd.DataFrame({"pin1": [1.0, 3.0]}))
        model.update_filter_config(FilterConfig(0, False, False, gaussian_sigma_ms=0.5))
        controls.subtract_smoothed.click()
        getattr(model, operation)()

        assert not controller.has_unapplied_changes()
        assert not controls.smoothing_enabled.isChecked()
        assert not controls.subtract_smoothed.isChecked()
        assert controls.gaussian_sigma.value() == 0.025
        assert not controller._live_update.isActive()
    finally:
        controls.deleteLater()
        app.processEvents()


def test_enabling_auto_applies_pending_manual_edits():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    raw = pd.DataFrame({"pin1": [1.0, 3.0, 5.0]})

    try:
        model.update_recording(raw)
        controls.auto_apply.setChecked(False)
        controls.remove_dc.click()
        assert controls.apply_button.isEnabled()
        pd.testing.assert_frame_equal(model.filtered_data_df, raw)

        controls.auto_apply.setChecked(True)
        _wait_until(lambda: model.applied_filter_config == controls.to_config())
        assert not controller.has_unapplied_changes()
        pd.testing.assert_frame_equal(model.raw_data_df, raw)
        pd.testing.assert_frame_equal(model.filtered_data_df, raw - 3.0)
    finally:
        controls.deleteLater()
        app.processEvents()


def test_filter_editor_offers_apply_without_resizing_the_form(apply_filter):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    raw = pd.DataFrame({"t_(s)": np.arange(100) / 1000, "pin1": np.full(100, 2.0)})
    dc = FilterConfig(0, False, True)
    identity = FilterConfig(0, False, False)

    try:
        model.update_filter_config(dc)
        model.update_recording(raw, {}, {})
        pd.testing.assert_frame_equal(model.filtered_data_df, raw)
        assert model.applied_filter_config is None
        assert not controls.apply_button.isHidden()
        pending_size = controls.sizeHint()
        assert not controls.apply_button.isEnabled()

        controls.auto_apply.setChecked(False)
        assert controls.apply_button.isEnabled()
        controls.auto_apply.setChecked(True)
        assert not controls.apply_button.isHidden()
        assert not controls.apply_button.isEnabled()
        assert controls.sizeHint() == pending_size

        controls.auto_apply.setChecked(False)
        update = QEventLoop()
        model.filtered_data_changed.connect(update.quit)
        controls.apply_button.click()
        QTimer.singleShot(3000, update.quit)
        update.exec()
        model.filtered_data_changed.disconnect(update.quit)
        assert model.applied_filter_config == dc
        filtered = model.filtered_data_df
        assert filtered is not None
        np.testing.assert_array_equal(filtered["pin1"].to_numpy(), 0)
        assert not controls.apply_button.isHidden()
        assert not controls.apply_button.isEnabled()
        assert controls.sizeHint() == pending_size

        model.update_filter_config(identity)
        assert model.applied_filter_config == dc
        pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
        assert controls.apply_button.isEnabled()
        apply_filter(controller)
        assert model.applied_filter_config == identity
        assert model.filtered_data_df is not None and model.filtered_data_df.equals(raw)
        assert not controls.apply_button.isHidden()
        assert not controls.apply_button.isEnabled()
    finally:
        controls.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    "control_name",
    ["smoothing_enabled", "high_pass_enabled", "suppress_50hz", "remove_dc", "invert_polarity"],
)
@pytest.mark.usefixtures("frequency_filters")
def test_filter_checkboxes_wait_for_manual_apply(control_name):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)

    try:
        initial = FilterConfig(0, False, False)
        raw = pd.DataFrame({"t_(s)": np.arange(100) / 1000, "pin1": np.arange(100) % 2})
        model.update_filter_config(initial)
        model.update_recording(raw, {}, {})
        controls.auto_apply.setChecked(False)

        getattr(controls, control_name).setChecked(True)
        requested = controls.to_config()
        assert requested != initial
        assert controls.apply_button.isEnabled()

        controller._apply_pending_filters()
        assert controller._running is None
        assert model.filter_config == initial
        assert model.applied_filter_config is None
        pd.testing.assert_frame_equal(model.filtered_data_df, raw)

        controls.apply_button.click()
        controller._apply_pending_filters()
        running = controller._running
        assert running is not None
        running[1].result(timeout=3)
        controller._poll_result()

        assert model.filter_config == requested
        assert model.applied_filter_config == requested
        pd.testing.assert_frame_equal(model.filtered_data_df, filter_recording(raw, requested, 1000))
        assert not controls.apply_button.isEnabled()
    finally:
        controls.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("frequency_filters")
def test_filter_controls_keep_slider_and_checkbox_positions():
    app = QApplication.instance() or QApplication([])
    window = FilterView()
    controls = window.filter_controls
    config = FilterConfig(100, False, False)
    controls.set_config(config)
    controls.set_recording_available(True, 1000)
    controls.show_applied_config(None)
    widgets = (
        controls.cutoff_slider,
        controls.high_pass_slider,
        controls.invert_polarity,
        controls.suppress_50hz,
        controls.remove_dc,
        controls.auto_apply,
    )

    try:
        window.show()
        app.processEvents()
        original_positions = [
            widget.mapToGlobal(widget.rect().topLeft()) for widget in widgets
        ]
        original_width = controls.width()
        for applied, error in (
            (config, ""),
            (None, "Could not apply filters. Try a lower cutoff."),
            (None, ""),
        ):
            controls.show_applied_config(applied)
            controls.show_status(error)
            QTest.qWait(20)
            assert controls.width() == original_width
            assert [
                widget.mapToGlobal(widget.rect().topLeft()) for widget in widgets
            ] == original_positions
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("clear_filter", [False, True])
def test_live_filter_discards_result_after_replacement_or_clear(monkeypatch, clear_filter):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    model.update_filter_config(FilterConfig(0, False, True))
    started, release = Event(), Event()

    def filter_after_release(raw, config, sample_rate):
        started.set()
        assert release.wait(5)
        return filter_recording(raw, config, sample_rate)

    monkeypatch.setattr(filter_module, "filter_recording", filter_after_release)
    try:
        model.update_recording(pd.DataFrame({"pin1": [2.0, 3.0]}), {}, {})
        controls.auto_apply.setChecked(False)
        controls.apply_button.click()
        controller._apply_pending_filters()
        assert started.wait(3)
        running = controller._running
        assert running is not None

        if clear_filter:
            replacement = model.raw_data_df
            controller.clear_filter()
        else:
            replacement = pd.DataFrame({"pin1": [4.0, 5.0]})
            model.update_recording(replacement, {}, {})
        release.set()
        running[1].result(timeout=3)
        controller._poll_result()
        pd.testing.assert_frame_equal(model.filtered_data_df, replacement)
        assert model.applied_filter_config is None
    finally:
        release.set()
        controls.deleteLater()
        app.processEvents()


def test_invert_all_pins_without_a_clock_preserves_gaps_and_raw_data():
    raw = pd.DataFrame({
        "pin1": [2, -3, 0, 1],
        "pin2": [np.nan, 0.25, np.inf, -np.inf],
    })
    original = raw.copy()
    config = FilterConfig(0, False, False, invert_polarity=True)
    filtered = filter_recording(raw, config, None)

    np.testing.assert_array_equal(filtered["pin1"], [-2, 3, 0, -1])
    np.testing.assert_array_equal(filtered["pin2"], [np.nan, -0.25, np.inf, -np.inf])
    pd.testing.assert_frame_equal(raw, original)


@pytest.mark.parametrize("low_pass", [0, 200])
def test_high_pass_uses_one_fourth_order_forward_backward_pass(low_pass):
    times = np.arange(600) / 1000
    first = np.sin(2 * np.pi * 5 * times) + np.sin(2 * np.pi * 90 * times)
    second = first.copy()
    second[251:254] = np.nan
    raw = pd.DataFrame({"t_(s)": times, "pin1": first, "pin2": second})
    config = FilterConfig(low_pass, False, False, high_pass_cutoff_hz=20)
    result = filter_recording(raw, config, None)

    sections = butter(4, 20, btype="highpass", fs=1000, output="sos")
    if low_pass:
        sections = np.vstack([sections, butter(4, low_pass, fs=1000, output="sos")])
    np.testing.assert_allclose(
        result["pin1"], sosfiltfilt(sections, first, padtype=None), atol=1e-12
    )
    for run in (slice(0, 251), slice(254, None)):
        np.testing.assert_allclose(
            result["pin2"].iloc[run], sosfiltfilt(sections, second[run], padtype=None),
            atol=1e-12,
        )
    assert result["pin2"].iloc[251:254].isna().all()
    np.testing.assert_array_equal(result["t_(s)"], times)


@pytest.mark.usefixtures("frequency_filters")
def test_high_pass_and_inversion_apply_across_stimulus_boundaries(apply_filter):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    times = np.arange(600) / 1000
    raw = pd.DataFrame({"t_(s)": times, "pin1": times, "pin2": -times})
    raw.loc[299, "pin1"] += 1
    metadata = {"sample_rate_hz": 1000, "stimulus_count": 2, "samples_per_stimulus": 300}
    try:
        assert not controls.high_pass_enabled.isEnabled()
        assert not controls.invert_polarity.isEnabled()
        model.update_recording(raw, metadata, {})
        assert not controls.high_pass_enabled.isChecked()
        assert not controls.high_pass_slider.isEnabled()
        assert not controls.invert_polarity.isChecked()

        controls.high_pass_enabled.setChecked(True)
        controls.high_pass_slider.setValue(30)
        assert controls.high_pass_cutoff.value() == pytest.approx(49.91)
        controls.high_pass_cutoff.setValue(20)
        controls.invert_polarity.setChecked(True)
        _wait_until(lambda: model.applied_filter_config == controls.to_config())

        sos = butter(4, 20, btype="highpass", fs=1000, output="sos")
        expected = -sosfiltfilt(sos, raw[["pin1", "pin2"]].to_numpy(), axis=0, padtype=None)
        for _ in range(2):
            filtered = model.filtered_data_df
            assert filtered is not None
            np.testing.assert_allclose(filtered[["pin1", "pin2"]], expected)
            np.testing.assert_array_equal(filtered["t_(s)"], times)
            apply_filter(controller)

        saved = model.export_state()
        assert saved["filter_config"]["high_pass_cutoff_hz"] == 20
        assert saved["filter_config"]["invert_polarity"]
        controls.high_pass_cutoff.setValue(500)
        apply_filter(controller)
        assert "below 500 Hz" in controls.status.text()
        assert model.export_state() == saved
        pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
        pd.testing.assert_frame_equal(model.raw_data_df, raw)
    finally:
        controls.deleteLater()
        app.processEvents()


def test_high_pass_must_be_below_low_pass():
    raw = pd.DataFrame({"pin1": [0.0, 1.0, 0.0]})
    with pytest.raises(ValueError, match="below the low-pass cutoff"):
        filter_recording(raw, FilterConfig(100, False, False, high_pass_cutoff_hz=100), 1000)


def test_gaussian_smoothing_is_centered_and_respects_recording_gaps():
    impulse = np.zeros(15)
    impulse[7] = 1.0
    raw = pd.DataFrame(
        {
            "t_(s)": np.arange(20) / 1000,
            "pin1": np.r_[impulse, np.nan, np.full(4, 3.0)],
            "pin2": np.full(20, 2.0),
        }
    )
    original = raw.copy()
    config = FilterConfig(0, False, False, gaussian_sigma_ms=1.0)
    filtered = filter_recording(raw, config, None)

    samples = filtered["pin1"].to_numpy()
    np.testing.assert_allclose(samples[:15], gaussian_filter(1000, 0.001)(impulse))
    np.testing.assert_allclose(samples[:15], samples[:15][::-1])
    assert samples[:15].argmax() == 7
    assert 0.39 < samples[7] < 0.41
    assert np.isnan(samples[15])
    np.testing.assert_allclose(samples[16:], 3.0)
    np.testing.assert_allclose(filtered["pin2"], 2.0)
    np.testing.assert_array_equal(filtered["t_(s)"], raw["t_(s)"])
    pd.testing.assert_frame_equal(raw, original)

    butterworth = filter_recording(raw, FilterConfig(100, False, False), None)
    np.testing.assert_allclose(
        butterworth["pin1"].iloc[:15], lowpass_filter(1000, 100)(impulse)
    )

    # Protocols from the version that supported both now use Gaussian alone.
    old_config = FilterConfig(100, False, False, gaussian_sigma_ms=1.0)
    assert old_config.low_pass_cutoff_hz == 0
    pd.testing.assert_frame_equal(filter_recording(raw, old_config, None), filtered)


@pytest.mark.parametrize("remove_dc", [False, True])
def test_filtered_frame_is_independent_and_dc_preserves_gaps(remove_dc):
    raw = pd.DataFrame(
        {
            "t_(s)": np.arange(6) / 1000,
            "pin1": [2, 2, 2, 2, 2, 120],
            "pin2": [-1.0, np.inf, np.nan, -1.0, 50.0, -np.inf],
        },
        index=range(3, 9),
    )
    original = raw.copy()
    filtered = filter_recording(raw, FilterConfig(0, False, remove_dc), None)

    assert filtered.index.equals(raw.index)
    if remove_dc:
        np.testing.assert_array_equal(filtered["pin1"], [0, 0, 0, 0, 0, 118])
        np.testing.assert_array_equal(filtered["pin2"], [0, np.inf, np.nan, 0, 51, -np.inf])
    else:
        pd.testing.assert_frame_equal(filtered, original)

    filtered.loc[3, ["t_(s)", "pin1"]] = [0.5, 100]
    pd.testing.assert_frame_equal(raw, original)
    raw.loc[4, "t_(s)"] = 0.6
    assert filtered.loc[4, "t_(s)"] == original.loc[4, "t_(s)"]


@pytest.mark.usefixtures("frequency_filters")
def test_gaussian_slider_syncs_standard_deviation_and_bypasses_at_zero(apply_filter):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = FilterView()
    FilterController(model, view.filter_controls, parent=view)
    view.show()
    controls = view.filter_controls
    peer = FilterControls()
    peer_controller = FilterController(model, peer)

    try:
        impulse = np.zeros(31)
        impulse[15] = 1.0
        raw = pd.DataFrame({"t_(s)": np.arange(31) / 1000, "pin1": impulse})
        model.update_recording(raw, {}, {})
        assert controls.selected_method == SmoothingMethod.BUTTERWORTH
        assert not controls.smoothing_enabled.isChecked()
        assert controls.gaussian_sigma.value() == 0.025
        assert not controls.gaussian_slider.isEnabled()
        assert not controls.smoothing_type.isEnabled()

        controls.smoothing_enabled.setChecked(True)
        assert controls.smoothing_type.isEnabled()
        controls.smoothing_type.setCurrentIndex(SmoothingMethod.GAUSSIAN)
        controls.gaussian_slider.setSliderDown(True)
        update = QEventLoop()
        model.filtered_data_changed.connect(update.quit)
        controls.gaussian_slider.setSliderPosition(300)
        QTimer.singleShot(3000, update.quit)
        update.exec()
        model.filtered_data_changed.disconnect(update.quit)

        assert controls.gaussian_slider.isSliderDown()
        assert model.filter_config.gaussian_sigma_ms == 1.0
        assert model.filter_config.low_pass_cutoff_hz == 0
        assert peer.selected_method == SmoothingMethod.GAUSSIAN
        assert peer.smoothing_enabled.isChecked()
        assert not peer.cutoff_slider.isEnabled()
        assert peer.gaussian_sigma.value() == 1.0
        assert model.filtered_data_df is not None
        assert np.max(model.filtered_data_df["pin1"].to_numpy()) < 0.5
        controls.gaussian_slider.setSliderDown(False)

        peer.smoothing_enabled.setChecked(False)
        apply_filter(peer_controller)
        assert model.filter_config.gaussian_sigma_ms == 0
        assert not controls.smoothing_enabled.isChecked()
        assert not controls.smoothing_type.isEnabled()
        assert controls.smoothing_enabled.isEnabled()
        assert controls.selected_method == SmoothingMethod.GAUSSIAN
        assert controls.gaussian_sigma.value() == 1.0
        assert model.filtered_data_df is not None
        pd.testing.assert_frame_equal(model.filtered_data_df, raw)

        controls.smoothing_type.setCurrentIndex(SmoothingMethod.BUTTERWORTH)
        assert controls.selected_method == SmoothingMethod.BUTTERWORTH
        assert not controls.smoothing_enabled.isChecked()

        controls.set_sample_rate(20)
        controls.gaussian_slider.setValue(controls.gaussian_slider.maximum())
        assert controls.gaussian_sigma.value() == 10.0
    finally:
        peer.deleteLater()
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("frequency_filters")
def test_filter_tab_reprocesses_raw_recording_and_can_restore_it(apply_filter):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = FilterView()
    controller = FilterController(model, view.filter_controls, parent=view)
    view.show()
    controls = view.filter_controls
    try:
        assert not controls.smoothing_enabled.isEnabled()
        assert not controls.suppress_50hz.isChecked()
        assert not controls.remove_dc.isChecked()
        assert controls.remove_dc.text() == "Baseline correction (median)"
        times = np.arange(2000) / 1000
        raw = pd.DataFrame(
            {
                "t_(s)": times,
                "pin1": 2
                + np.sin(2 * np.pi * 10 * times)
                + np.sin(2 * np.pi * 50 * times)
                + np.sin(2 * np.pi * 200 * times),
            }
        )
        controller.app_model.update_recording(raw, {"sample_rate_hz": 1000}, {})
        assert controls.smoothing_enabled.isEnabled()
        assert not controls.smoothing_enabled.isChecked()
        original = raw.copy()
        controls.smoothing_enabled.setChecked(True)
        controls.cutoff.setValue(100)
        controls.suppress_50hz.setChecked(True)
        controls.remove_dc.setChecked(True)
        apply_filter(controller)
        assert model.filtered_data_df is not None
        first_result = model.filtered_data_df.copy()
        assert model.raw_data_df is not None
        pd.testing.assert_frame_equal(model.raw_data_df, original)
        np.testing.assert_array_equal(first_result["t_(s)"], times)
        assert abs(np.median(first_result["pin1"].to_numpy())) < 1e-10
        for frequency in (50, 200):
            tone = np.sin(2 * np.pi * frequency * times)
            assert abs(first_result["pin1"].to_numpy() @ tone) < 0.2 * (
                raw["pin1"].to_numpy() @ tone
            )

        apply_filter(controller)
        assert model.filtered_data_df is not None
        pd.testing.assert_frame_equal(model.filtered_data_df, first_result)
        controls.cutoff.setValue(600)
        apply_filter(controller)
        assert "below 500 Hz" in controls.status.text()
        assert model.filtered_data_df is not None
        pd.testing.assert_frame_equal(model.filtered_data_df, first_result)

        controls.smoothing_enabled.setChecked(False)
        controls.suppress_50hz.setChecked(False)
        controls.remove_dc.setChecked(False)
        apply_filter(controller)
        assert model.filtered_data_df is not None
        pd.testing.assert_frame_equal(model.filtered_data_df, original)
        assert model.filter_config.low_pass_cutoff_hz == 0
        assert controls.cutoff.value() == 100
        assert not controls.cutoff_slider.isEnabled()

        controls.smoothing_enabled.setChecked(True)
        apply_filter(controller)
        assert model.filter_config.low_pass_cutoff_hz == 100
        assert controls.cutoff_slider.isEnabled()
        assert model.filtered_data_df is not None
        assert not model.filtered_data_df.equals(original)

        model.clear_recording()
        assert not controls.smoothing_enabled.isEnabled()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("frequency_filters")
def test_cutoff_slider_maps_linear_steps_to_frequency():
    app = QApplication.instance() or QApplication([])
    controls = FilterControls()
    controls.set_sample_rate(1000)
    slider = controls.cutoff_slider

    try:
        for position, cutoff in ((100, 166.34), (200, 332.67), (300, 499), (0, 0.01)):
            slider.setValue(position)
            assert controls.cutoff.value() == cutoff

        controls.cutoff.setValue(332.67)
        assert slider.value() == 200
    finally:
        controls.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("auto_apply", [True, False])
@pytest.mark.usefixtures("frequency_filters")
def test_cutoff_drag_respects_auto_apply(auto_apply, apply_filter):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = FilterView()
    controller = FilterController(model, view.filter_controls, parent=view)
    view.show()
    controls = view.filter_controls
    try:
        times = np.arange(1000) / 1000
        raw = pd.DataFrame(
            {"t_(s)": times, "pin1": np.sin(2 * np.pi * 150 * times), "pin2": times}
        )
        original = raw.copy()
        controller.app_model.update_recording(raw, {}, {})
        controls.suppress_50hz.setChecked(False)
        controls.remove_dc.setChecked(False)
        controls.auto_apply.setChecked(auto_apply)
        controls.smoothing_enabled.setChecked(True)
        controls.cutoff_slider.setSliderDown(True)

        update = QEventLoop()
        model.filtered_data_changed.connect(update.quit)
        controls.cutoff_slider.setSliderPosition(30)
        assert controls.cutoff.value() == pytest.approx(49.91)
        if not auto_apply:
            # Neither dragging nor releasing should commit a manual edit.
            QTest.qWait(80)
            pd.testing.assert_frame_equal(model.filtered_data_df, raw)
            controls.cutoff_slider.setSliderDown(False)
            QTest.qWait(80)
            pd.testing.assert_frame_equal(model.filtered_data_df, raw)
            assert model.applied_filter_config is None
            assert controls.apply_button.isEnabled()
            controls.apply_button.click()

        QTimer.singleShot(3000, update.quit)
        update.exec()
        model.filtered_data_changed.disconnect(update.quit)

        assert controls.cutoff_slider.isSliderDown() == auto_apply
        assert controls.status.isHidden()
        assert model.applied_filter_config is not None
        filtered = model.filtered_data_df
        assert filtered is not None
        assert filtered["pin1"].to_numpy().std() < raw["pin1"].to_numpy().std() / 5

        controls.cutoff_slider.setValue(0)
        apply_filter(controller)
        assert controls.smoothing_enabled.isChecked()
        assert controls.cutoff_slider.isEnabled()
        assert model.filter_config.low_pass_cutoff_hz == controls.cutoff.minimum()

        filtered = model.filtered_data_df
        assert filtered is not None
        assert model.raw_data_df is not None
        pd.testing.assert_frame_equal(model.raw_data_df, original)
        model.clear_recording()
        assert not controls.cutoff_slider.isEnabled()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_manual_gaussian_apply_keeps_edits_made_after_clicking_apply():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    peer = FilterControls()
    controller = FilterController(model, controls)
    FilterController(model, peer)

    try:
        initial = FilterConfig(0, False, False, gaussian_sigma_ms=0.25)
        model.update_filter_config(initial)
        raw = pd.DataFrame({"t_(s)": np.arange(30) / 1000, "pin1": np.arange(30) % 2})
        model.update_recording(raw, {}, {})
        controls.auto_apply.setChecked(False)

        slider = controls.gaussian_slider
        slider.setSliderDown(True)
        slider.setSliderPosition(100)
        assert controls.gaussian_sigma.value() == 0.01
        assert peer.gaussian_sigma.value() == 0.25
        assert model.filter_config == initial

        slider.setSliderDown(False)
        controls.apply_button.click()
        slider.setValue(200)
        controller._apply_pending_filters()
        running = controller._running
        assert running is not None
        running[1].result(timeout=3)
        controller._poll_result()

        assert model.filter_config.gaussian_sigma_ms == 0.01
        assert model.applied_filter_config == model.filter_config
        assert peer.gaussian_sigma.value() == 0.01
        assert controls.gaussian_sigma.value() == 0.1
        assert controls.apply_button.isEnabled()
    finally:
        controls.deleteLater()
        peer.deleteLater()
        app.processEvents()


def _wait_until(condition, timeout_ms=5000):
    """Run the Qt event loop until the condition holds or the timeout expires."""
    app = QApplication.instance()
    for _ in range(timeout_ms // 10):
        app.processEvents()
        if condition():
            return
        QTest.qWait(10)
    raise AssertionError("Timed out waiting for the condition.")


@pytest.mark.usefixtures("frequency_filters")
def test_background_result_arrives_without_polling_and_last_edit_wins(monkeypatch):
    """Each finished result is shown at once; the queued newest edit runs afterwards."""
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    started, release = Event(), Event()
    calls = []
    published = []
    model.filtered_data_changed.connect(lambda: published.append(model.applied_filter_config))

    def slow_first_call(raw, config, sample_rate):
        calls.append(config)
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
        return filter_recording(raw, config, sample_rate)

    monkeypatch.setattr(filter_module, "filter_recording", slow_first_call)
    raw = pd.DataFrame({"t_(s)": np.arange(200) / 1000, "pin1": np.full(200, 3.0)})
    try:
        model.update_filter_config(FilterConfig(0, False, False))
        model.update_recording(raw, {}, {})
        controls.auto_apply.setChecked(True)

        controls.remove_dc.setChecked(True)
        # Auto apply starts after a short debounce timer on the event loop.
        _wait_until(started.is_set)
        # Further edits while the worker is busy must wait, then the newest one runs.
        controls.remove_dc.setChecked(False)
        controls.suppress_50hz.setChecked(True)
        app.processEvents()
        release.set()

        first, final = FilterConfig(0, False, True), FilterConfig(0, True, False)
        _wait_until(lambda: controller._running is None and len(calls) >= 2)
        _wait_until(lambda: model.applied_filter_config == final)
        assert calls == [first, final]
        assert model.filter_config == final
        # The superseded result is shown while the newest edit is filtered.
        assert published == [first, final]
        # Showing it did not reset the editor to the older settings.
        assert controls.to_config() == final
        pd.testing.assert_frame_equal(model.filtered_data_df, filter_recording(raw, final, 1000))
    finally:
        release.set()
        controls.deleteLater()
        app.processEvents()


def test_destroying_the_controller_during_filtering_is_harmless(monkeypatch):
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    started, release = Event(), Event()

    def blocked(raw, config, sample_rate):
        started.set()
        assert release.wait(5)
        return filter_recording(raw, config, sample_rate)

    monkeypatch.setattr(filter_module, "filter_recording", blocked)
    errors = []
    monkeypatch.setattr(
        "concurrent.futures._base.LOGGER.exception",
        lambda *args, **kwargs: errors.append(args),
    )
    model.update_recording(
        pd.DataFrame({"t_(s)": np.arange(10) / 1000, "pin1": np.ones(10)}), {}, {}
    )
    controls.auto_apply.setChecked(False)
    controls.remove_dc.setChecked(not controls.remove_dc.isChecked())
    controls.apply_button.click()
    controller._apply_pending_filters()
    running = controller._running
    assert running is not None and started.wait(5)

    # Destroy the editor and its child controller while the worker is still busy.
    shiboken6.delete(controls)
    assert not shiboken6.isValid(controller)
    release.set()
    running[1].result(timeout=5)
    app.processEvents()
    assert errors == []


@pytest.mark.parametrize(
    "config",
    [
        FilterConfig(0, True, True, gaussian_sigma_ms=0.1),
        FilterConfig(2000, True, True),
        FilterConfig(2000, False, False, high_pass_cutoff_hz=1, invert_polarity=True),
        FilterConfig(0, False, True),
    ],
)
def test_parallel_channel_filtering_matches_one_pass(monkeypatch, config):
    from app.feature.filter import filters

    rng = np.random.default_rng(7)
    times = np.arange(2_000) / 10_000
    raw = pd.DataFrame(
        {"t_(s)": times}
        | {f"pin{pin}": rng.normal(pin, 0.01, times.size) for pin in range(1, 12)}
    )
    raw.loc[[50, 51, 900], "pin4"] = np.nan

    monkeypatch.setattr(filters, "_PARALLEL_MIN_SAMPLES", np.inf)
    expected = filter_recording(raw, config, 10_000)

    calls = []
    real_map = filters._channel_pool.map

    def record(function, chunks):
        chunks = list(chunks)
        calls.append(len(chunks))
        return real_map(function, chunks)

    monkeypatch.setattr(filters, "_PARALLEL_MIN_SAMPLES", 0)
    monkeypatch.setattr(filters, "_CHANNEL_WORKERS", 4)
    monkeypatch.setattr(filters._channel_pool, "map", record)
    parallel = filter_recording(raw, config, 10_000)

    # The complete channels are split into several groups for every stage.
    assert calls and all(count == 4 for count in calls)
    pd.testing.assert_frame_equal(parallel, expected, check_exact=True)


def test_live_filter_keeps_updating_while_the_slider_moves(monkeypatch):
    """A filter slower than the slider still shows results during a drag."""
    import time

    from PySide6.QtCore import Qt

    app = QApplication.instance() or QApplication([])
    model = AppModel()
    controls = FilterControls()
    controller = FilterController(model, controls)
    assert controller._live_update.timerType() == Qt.TimerType.PreciseTimer

    def slow(raw, config, sample_rate):
        time.sleep(0.04)
        return filter_recording(raw, config, sample_rate)

    monkeypatch.setattr(filter_module, "filter_recording", slow)
    published = []
    model.filtered_data_changed.connect(
        lambda: published.append(model.applied_filter_config)
    )
    raw = pd.DataFrame({"t_(s)": np.arange(500) / 1000, "pin1": np.sin(np.arange(500))})
    try:
        model.update_filter_config(FilterConfig(0, False, False, gaussian_sigma_ms=0.25))
        model.update_recording(raw, {}, {})
        controls.auto_apply.setChecked(True)
        slider = controls.gaussian_slider
        slider.setSliderDown(True)
        # Move the slider every 10 ms, faster than one filter run, for 0.6 s.
        for position in range(230, 290):
            slider.setSliderPosition(position)
            QTest.qWait(10)
        during_drag = len(published)
        slider.setSliderDown(False)

        final = controls.to_config()
        _wait_until(lambda: model.applied_filter_config == final)
        assert during_drag >= 3
        assert published[-1] == final
        assert controls.to_config() == final
        pd.testing.assert_frame_equal(
            model.filtered_data_df, filter_recording(raw, final, 1000)
        )
    finally:
        controls.deleteLater()
        app.processEvents()
