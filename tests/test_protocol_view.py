import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QPushButton

from app.app_model import AppModel
from app.feature.acquisition.protocol_config import PinRole, ProtocolConfig
from app.feature.acquisition.protocol_controller import ProtocolController
from app.feature.acquisition.protocol_view import ProtocolView
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_cards import StimulusCards
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.shared.trace_rendering import HeldSampleTrace
from app.shared.view_helpers import active_plot_item


def test_sample_rate_dropdown_updates_rate_and_protocol():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    controller = ProtocolController(model, view)

    try:
        combo = view.ui.sampleRateDividerComboBox
        model.update_protocol_config(ProtocolConfig(0, 1, [3, 5, 7, 9], 1))
        expected_dividers = [1, 2, 4, 8, 16, 32, 64, 128]
        assert [combo.itemData(i) for i in range(combo.count())] == expected_dividers
        combo.setCurrentIndex(combo.findData(4))
        assert model.protocol_config.sample_rate_divider == 4
        assert view.ui.maxSampleRateLabel.text() == "62.5 kHz"
        assert view.ui.actualSampleRateLabel.text() == "15.625 kHz"

        model.update_protocol_config(ProtocolConfig(0, 1, [3], 200))
        assert combo.currentData() == 128
        assert view.actual_sample_rate_hz == 250_000 / 128
        assert view.ui.actualSampleRateLabel.text() == "1.95312 kHz"
        assert [combo.itemData(i) for i in range(combo.count())] == expected_dividers
        controller.update_ui_from_model()
        assert view.to_config() == model.protocol_config
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("enable_record_preview")
def test_sampled_stimulus_keeps_the_designed_time_axis_at_low_rates():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    _controller = ProtocolController(model, view)

    try:
        plot = view.sampled_stimulus_plot
        duration = model.stim_config.stim.dur_s
        combo = view.ui.sampleRateDividerComboBox

        curves = plot.listDataItems()
        assert len(curves) == model.stim_config.n_steps
        for divider in (32, 64, 128):
            combo.setCurrentIndex(combo.findData(divider))
            assert plot.listDataItems() == curves
            assert view.sampled_stimulus_zoom.isEnabled()
            assert view.sampled_stimulus_selector.isEnabled()
            edges, levels = curves[0].getOriginalDataset()
            assert edges[-1] == duration
            assert max(levels) == 0.5
            assert edges[2] - edges[1] == pytest.approx(0.0001)
            assert plot.viewRange()[0] == pytest.approx([-0.02 * duration, 1.02 * duration])
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("enable_record_preview")
def test_record_preview_zooms_and_pans_within_stimulus_duration():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    _controller = ProtocolController(model, view)
    try:
        view.resize(1000, 500)
        view.show()
        app.processEvents()
        plot = view.sampled_stimulus_plot
        box = plot.getViewBox()
        full_time, voltage = plot.viewRange()
        duration = model.stim_config.stim.dur_s
        assert full_time == pytest.approx([-0.02 * duration, 1.02 * duration])
        assert box.mouseEnabled() == [True, False]

        viewport = plot.viewport()
        center = plot.mapFromScene(box.sceneBoundingRect().center())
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
        app.sendEvent(viewport, wheel)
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

        combo = view.ui.sampleRateDividerComboBox
        combo.setCurrentIndex(combo.findData(2))
        assert plot.viewRange()[0] == pytest.approx(panned)

        box.translateBy(x=-duration)
        assert plot.viewRange()[0][0] == pytest.approx(full_time[0])
        box.translateBy(x=duration)
        assert plot.viewRange()[0][1] == pytest.approx(full_time[1])
        box.scaleBy(x=100)
        assert plot.viewRange()[0] == pytest.approx(full_time)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("enable_record_preview")
def test_record_preview_selects_all_or_one_sampled_stimulus():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    _controller = ProtocolController(model, view)
    try:
        view.resize(1000, 500)
        view.show()
        app.processEvents()
        plot = view.sampled_stimulus_plot
        assert active_plot_item(view.plotWidget).titleLabel.text == "Pin assignments"
        assert active_plot_item(plot).titleLabel.text == "All sampled stimuli"
        assert not view.findChildren(StimulusCards)
        pin_frame = view.plotWidget.parentWidget()
        stimulus_frame = plot.parentWidget()
        assert pin_frame is not None and stimulus_frame is not None
        assert stimulus_frame.geometry().top() == view.ui.rightLayout.geometry().top()
        assert stimulus_frame.geometry().bottom() < pin_frame.geometry().top()

        selector = view.sampled_stimulus_selector
        selector_row = selector.parentWidget()
        assert selector_row is not None and selector_row.parentWidget() is stimulus_frame
        assert selector_row.geometry().top() > plot.geometry().bottom()
        assert selector_row.geometry().left() == plot.geometry().left()
        assert selector_row.width() == plot.width()
        assert selector.value() == selector.minimum() == 0
        assert selector.maximum() == model.stim_config.n_steps
        assert selector.isEnabled()

        overlays = plot.listDataItems()
        assert len(overlays) == model.stim_config.n_steps
        rate = 500_000
        for step, curve in enumerate(overlays):
            edges, samples = curve.getOriginalDataset()
            assert edges is not None and samples is not None
            expected, _ = model.stim_generator.sample_at_idx(rate, step)
            lengths = np.diff(np.rint(edges * rate).astype(int))
            np.testing.assert_array_equal(np.repeat(samples, lengths), expected)
            assert curve.opts["stepMode"] == "center"
            assert curve.opts["pen"] == overlays[0].opts["pen"]
            assert curve.opts["pen"].color().alpha() == 255

        ranges = plot.viewRange()
        QTest.keyClick(selector, Qt.Key.Key_Right)
        assert plot.listDataItems() == [overlays[0]]
        assert active_plot_item(plot).titleLabel.text == f"Sampled stimulus 1/{len(overlays)}"
        selector.setValue(selector.maximum())
        assert plot.listDataItems() == [overlays[-1]]
        assert plot.viewRange() == ranges
        QTest.keyClick(selector, Qt.Key.Key_Home)
        assert plot.listDataItems() == overlays
        assert active_plot_item(plot).titleLabel.text == "All sampled stimuli"

        combo = view.ui.sampleRateDividerComboBox
        combo.setCurrentIndex(combo.findData(4))
        overlays = plot.listDataItems()
        assert len(overlays) == model.stim_config.n_steps
        for curve in overlays:
            assert max(curve.getOriginalDataset()[1]) == 0.5

        config = model.stim_config
        selector.setValue(selector.maximum())
        model.update_stim_config(
            StimulusConfig(config.stim.dur_s, config.limit_v, config.stim.pulses, 2)
        )
        assert selector.maximum() == selector.value() == 2
        assert len(plot.listDataItems()) == 1
        assert active_plot_item(plot).titleLabel.text == "Sampled stimulus 2/2"
        selector.setValue(0)
        assert len(plot.listDataItems()) == 2
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("enable_record_preview")
def test_record_preview_shows_individual_samples_at_the_zoom_limit():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    _controller = ProtocolController(model, view)
    try:
        view.resize(1050, 550)
        view.show()
        app.processEvents()
        plot = view.sampled_stimulus_plot
        box = plot.getViewBox()
        combo = view.ui.sampleRateDividerComboBox
        selector = view.sampled_stimulus_selector
        baseline = view._sampled_stimulus_baseline
        assert baseline.isVisible()
        assert baseline.pen.style() == Qt.PenStyle.DashLine
        assert 0 < baseline.pen.color().alpha() < 255

        for divider in (1, 4):
            combo.setCurrentIndex(combo.findData(divider))
            rate = 500_000
            duration = model.stim_config.stim.dur_s
            box.setXRange(0, duration, padding=0)
            box.scaleBy(x=0.0001)
            left, right = plot.viewRange()[0]
            assert right - left == pytest.approx(20 / rate)
            for step, trace in enumerate(plot.listDataItems()):
                assert isinstance(trace, HeldSampleTrace)
                assert trace.curve.opacity() == 0
                assert trace._sample_items is not None
                stems, dots = trace._sample_items
                assert stems.isVisible() and dots.isVisible()
                times, voltages = dots.getData()
                expected, _ = model.stim_generator.sample_at_idx(rate, step)
                expected_times = np.arange(expected.size) / rate
                in_view = (left <= expected_times) & (expected_times <= right)
                assert times.size >= 20
                np.testing.assert_array_equal(times, expected_times[in_view])
                np.testing.assert_array_equal(voltages, expected[in_view])
                _, stem_voltages = stems.getData()
                assert stem_voltages is not None
                np.testing.assert_array_equal(stem_voltages[::2], 0)

            selector.setValue(2)
            [selected_trace] = plot.listDataItems()
            assert selected_trace.curve.opacity() == 0
            assert plot.viewRange()[0] == [left, right]

            box.setXRange(0, duration, padding=0)
            assert all(trace.curve.opacity() == 1 for trace in plot.listDataItems())
            selector.setValue(0)
            assert all(trace.curve.opacity() == 1 for trace in plot.listDataItems())
            assert baseline.isVisible()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


@pytest.mark.usefixtures("enable_record_preview")
def test_record_preview_uses_peak_of_the_sampled_sequence():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    _controller = ProtocolController(model, view)
    model.update_stim_config(
        StimulusConfig(
            dur_s=0.02,
            limit_v=1.5,
            n_steps=3,
            pulses=[
                Pulse(-0.1, 0.001, 0.004, step_amp_v=-0.2, is_monophasic=True),
                Pulse(1.5, 0.010, 0.0002),
            ],
        )
    )

    try:
        plot = view.sampled_stimulus_plot
        assert plot.viewRange()[1] == pytest.approx([-1.65, 1.65])
        zoom = view.sampled_stimulus_zoom
        assert zoom.isEnabled()
        assert zoom.factor == 1
        plot.getViewBox().setXRange(0.002, 0.012, padding=0)
        time_range = plot.viewRange()[0]
        zoom.slider.setValue(zoom.slider.minimum())
        assert zoom.factor == pytest.approx(0.01)
        assert plot.viewRange()[1] == pytest.approx([-0.0165, 0.0165])
        assert plot.viewRange()[0] == pytest.approx(time_range)

        # Changing the input clock leaves the short output pulse intact.
        combo = view.ui.sampleRateDividerComboBox
        combo.setCurrentIndex(combo.findData(4))
        shared_range = [-1.65, 1.65]
        assert plot.viewRange()[1] == pytest.approx([-0.0165, 0.0165])
        zoom.slider.setValue(zoom.slider.maximum())
        assert plot.viewRange()[1] == pytest.approx(shared_range)

        for step, peak in ((0, -0.1), (2, -0.5)):
            samples = plot.listDataItems()[step].getOriginalDataset()[1]
            assert samples is not None
            assert samples.min() == pytest.approx(-1.5)
            assert np.any(np.isclose(samples, peak))
            assert plot.viewRange()[1] == pytest.approx(shared_range)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_pin_colors_and_selection_keep_plot_range_stable(monkeypatch):
    # The offscreen Qt platform does not provide an OpenGL context.
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "useOpenGL", False)
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    controller = ProtocolController(model, view)

    try:
        view.show()
        app.processEvents()
        original_range = np.array(view.plotWidget.viewRange())
        bars = view.plotWidget.listDataItems()
        assert len(bars) == 16
        assert all(bar.yData[0] == original_range[1, 0] for bar in bars)
        assert view.get_selected_stim_channels() == (1, 2)
        assert view.to_config().selected_pins == tuple(range(1, 17))
        assert all(button.isChecked() for button in view.recording_buttons)
        assert view.actual_sample_rate_hz == 15_625
        expected_colors = ["#c92a2a", "#1971c2"] + ["#2f9e44"] * 14
        for bar, color in zip(bars, expected_colors):
            assert bar.opts["pen"].color() == pg.mkColor(color)

        model.update_protocol_config(ProtocolConfig(0, 1, list(range(3, 17))))

        # Moving + onto a recording pin frees its old location in one update.
        changes = QSignalSpy(model.protocol_config_changed)
        positive, negative = view.positive_pin, view.negative_pin
        for selector in (positive, negative):
            assert [selector.itemData(i) for i in range(selector.count())] == list(range(1, 17))
        assert (positive.currentData(), negative.currentData()) == (1, 2)
        positive.setCurrentText("5")
        assert changes.count() == 1
        assert model.protocol_config.stimulation_pair == (5, 2)
        assert positive.currentData() == 5
        assert view.recording_buttons[4].isChecked()
        assert view._recording_segments[4].isVisible()
        assert view.actual_sample_rate_hz == 250_000 / 14
        assert bars[4].opts["pen"].color() == pg.mkColor("#c92a2a")
        assert bars[0].opts["pen"].widthF() == 1
        assert view.ui.pushButton.isEnabled()

        # Both directions exchange the polarities of an assigned pair.
        positive.setCurrentText("2")
        assert (positive.currentData(), negative.currentData()) == (2, 5)
        assert changes.count() == 2
        assert view.get_selected_stim_channels() == (2, 5)
        assert bars[4].opts["pen"].color() == pg.mkColor("#1971c2")
        assert bars[1].opts["pen"].color() == pg.mkColor("#c92a2a")
        negative.setCurrentText("2")
        assert (positive.currentData(), negative.currentData()) == (5, 2)
        assert changes.count() == 3
        assert view.get_selected_stim_channels() == (5, 2)

        negative.setCurrentText("1")
        assert changes.count() == 4
        assert model.protocol_config.stimulation_pair == (5, 1)
        assert negative.currentData() == 1
        assert model.protocol_config.selected_pins == tuple(range(3, 17))
        assert view.ui.pushButton.isEnabled()
        assert view.plotWidget.listDataItems() == bars
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)

        view.recording_buttons[0].click()
        assert changes.count() == 5
        assert model.protocol_config.stimulation_pair == (5, 1)
        assert view._recording_segments[0].isVisible()

        # Free selects only pins without a stimulation assignment.
        select_free = view.findChild(QPushButton, "selectFreePinsButton")
        assert select_free is not None
        assert select_free.text() == "Free"
        select_free.click()
        assert changes.count() == 6
        assert model.protocol_config.stimulation_pair == (5, 1)
        assert model.protocol_config.selected_pins == (2, 3, 4, *range(6, 17))
        assert view.actual_sample_rate_hz == 250_000 / 14
        assert all(
            button.text() == str(pin)
            for pin, button in enumerate(view.recording_buttons, start=1)
        )

        select_stimulated = view.findChild(QPushButton, "selectStimulatedPinsButton")
        assert select_stimulated is not None
        assert select_stimulated.text() == "Stimulated"
        select_stimulated.click()
        assert changes.count() == 7
        assert model.protocol_config.stimulation_pair == (5, 1)
        assert model.protocol_config.selected_pins == (1, 5)
        assert view.actual_sample_rate_hz == 125_000
        assert [i for i, button in enumerate(view.recording_buttons, 1) if button.isChecked()] == [1, 5]

        # All includes the stimulated pins without changing their polarity.
        model.update_protocol_config(ProtocolConfig(0, 1, [3], 1))
        select_all = view.findChild(QPushButton, "selectAllPinsButton")
        assert select_all is not None
        assert select_all.text() == "All"
        select_all.click()
        app.processEvents()
        expected_colors = ["#c92a2a", "#1971c2"] + ["#2f9e44"] * 14
        for bar, color in zip(bars, expected_colors):
            assert bar.opts["pen"].color() == pg.mkColor(color)
        assert model.protocol_config.selected_pins == tuple(range(1, 17))
        assert all(button.isChecked() for button in view.recording_buttons)
        assert [item.isVisible() for item in view._recording_segments] == [True] * 2 + [False] * 14
        assert view.actual_sample_rate_hz == 250_000 / 16
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)

        # None clears recording pins while preserving stimulation assignments.
        deselect_all = view.findChild(QPushButton, "deselectAllPinsButton")
        assert deselect_all is not None
        assert deselect_all.text() == "None"
        actions = (select_all, select_free, select_stimulated, deselect_all)
        assert all(button.size() == select_all.size() for button in actions)
        assert select_all.width() >= max(button.sizeHint().width() for button in actions)
        deselect_all.click()
        app.processEvents()
        expected_colors = ["#c92a2a", "#1971c2"] + ["gray"] * 14
        line_color = view.plotWidget.getAxis("bottom").pen().color()
        assert not any(item.isVisible() for item in view._recording_segments)
        for bar, color in zip(bars, expected_colors):
            expected_pen_color = pg.mkColor(color) if color != "gray" else line_color
            assert bar.opts["pen"].color() == expected_pen_color
        assert model.protocol_config.selected_pins == ()
        assert view.actual_sample_rate_hz is None
        assert view.ui.actualSampleRateLabel.text() == "—"
        assert not view.ui.pushButton.isEnabled()
        assert view.ui.rightLayout.count() == 2
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)

        # Individual clicks accumulate Record pins and recalculate the per-pin rate.
        for pin, selected, rate in ((3, [3], 250_000), (7, [3, 7], 125_000)):
            button = view.recording_buttons[pin - 1]
            assert button.isEnabled()
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            assert model.protocol_config.selected_pins == tuple(selected)
            assert all(
                view.recording_buttons[number - 1].isChecked()
                for number in selected
            )
            assert view.actual_sample_rate_hz == rate
            assert view.ui.pushButton.isEnabled()

        # Model-driven refreshes must update colors as well as the buttons.
        model.update_protocol_config(ProtocolConfig(1, 0, [], 1))
        app.processEvents()
        assert bars[0].opts["pen"].color() == pg.mkColor("#1971c2")
        assert view.to_config() == controller.app_model.protocol_config
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_hover_emphasizes_only_the_matching_pin_bar(monkeypatch):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "useOpenGL", False)
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "background", "w")
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "foreground", "k")
    app = QApplication.instance() or QApplication([])
    view = ProtocolView()
    view.update_from_config(ProtocolConfig(0, 1, [3], 1))
    view.resize(900, 480)

    try:
        view.show()
        app.processEvents()
        title = view.ui.title_controls
        QTest.mouseMove(title, title.rect().center())

        bars = view.plotWidget.listDataItems()
        original_pens = [bar.opts["pen"] for bar in bars]
        assert [pen.widthF() for pen in original_pens] == [10] * 3 + [1] * 13
        assert all(bar.opts["shadowPen"] is None for bar in bars)
        original_range = view.plotWidget.viewRange()
        protocol_changes = QSignalSpy(view.stimulation_requested)
        outline = view._pin_outline
        assert outline.pen().widthF() == 2
        plot = view.plotWidget
        box = plot.getViewBox()
        assert not outline.isVisible()
        outline_widths = []

        for index in (0, 2, 3):
            button = view.recording_buttons[index]
            QTest.mouseMove(button, button.rect().center())
            assert outline.isVisible()
            bounds = outline.path().boundingRect()
            outline_widths.append(bounds.width())
            pin = bars[index].xData[0]
            bottom, top = bars[index].yData
            pin_top = box.mapFromViewToItem(outline, QPointF(pin, top))
            pin_bottom = box.mapFromViewToItem(outline, QPointF(pin, bottom))
            assert bounds.center().x() == pytest.approx(pin_top.x())
            assert bounds.top() < pin_top.y() < pin_bottom.y() < bounds.bottom()

            # Check that the bottom cap is visible below the baseline.
            cap = outline.mapToScene(QPointF(bounds.center().x(), bounds.bottom()))
            pixel = plot.mapFromScene(cap)
            image = plot.grab().toImage()
            assert min(
                image.pixelColor(pixel.x(), pixel.y() + offset).lightness()
                for offset in (-1, 0, 1)
            ) < 128

            assert all(bar.isVisible() for bar in bars)
            assert outline.brush().style() == Qt.BrushStyle.NoBrush
            assert [bar.opts["pen"] for bar in bars] == original_pens

        np.testing.assert_allclose(outline_widths, 14)

        QTest.mouseMove(title, title.rect().center())
        assert not outline.isVisible()
        assert all(bar.isVisible() for bar in bars)
        assert [bar.opts["pen"] for bar in bars] == original_pens
        assert view.plotWidget.viewRange() == original_range
        assert protocol_changes.count() == 0
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()

def test_zero_voltage_reference_follows_the_negative_selector():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    controller = ProtocolController(model, view)

    try:
        assert view.zero_warning.isHidden()
        view.hold_negative_at_zero.click()
        assert model.protocol_config.hold_negative_at_zero
        assert not view.zero_warning.isHidden()
        assert "Pin 2" in view.zero_warning.text()
        assert view.ui.pushButton.isEnabled()

        view.negative_pin.setCurrentText("6")
        assert model.protocol_config.stimulation_pair == (1, 6)
        assert "Pin 6" in view.zero_warning.text()
        assert model.protocol_config.hold_negative_at_zero

        view.hold_negative_at_zero.click()
        assert view.zero_warning.isHidden()
        assert not model.protocol_config.hold_negative_at_zero
        assert controller.app_model.protocol_config.stimulation_pair == (1, 6)
    finally:
        view.deleteLater()
        app.processEvents()


def test_stimulation_swap_can_repair_a_saved_draft():
    draft = ProtocolConfig([0, 4], [], [1, 2, 5], 4)
    restored = draft.with_stimulation_role(5, PinRole.NEGATIVE)
    assert restored.stimulation_pair == (1, 5)
    assert restored.selected_pins == draft.selected_pins
    assert restored.sample_rate_divider == 4
    assert draft.stimulation_pair is None
