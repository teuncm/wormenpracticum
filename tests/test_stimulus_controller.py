import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QIcon, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.app_model import AppModel
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.pulse_tab_view import PulseTabView
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_controller import StimulusController
from app.feature.stimulus.stimulus_view import StimulusView
from app.shared.view_helpers import active_plot_item


@pytest.mark.parametrize(("saved_limit", "user_limit"), [(0.5, 1.5), (2.0, 1.5), (0.5, 1.25)])
def test_loaded_stimulus_uses_preferred_voltage_limit(saved_limit, user_limit):
    model = AppModel()
    model.set_stimulus_voltage_limit(user_limit)
    config = StimulusConfig(
        dur_s=0.01,
        limit_v=saved_limit,
        pulses=[Pulse(amp_v=2.0, start_s=0.0, dur_s=0.002)],
    )

    model.import_state({"stim_config": config.to_dict()})

    samples, _ = model.stim_generator.sample_at_idx(10000, 0)
    assert model.stim_config.limit_v == user_limit
    assert samples.min() == -user_limit
    assert samples.max() == user_limit
    assert model.export_state()["stim_config"]["limit_v"] == user_limit


def test_added_pulses_follow_latest_end_with_two_millisecond_gap(monkeypatch):
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: errors.append(error))
    model = AppModel()
    model.update_stim_config(
        StimulusConfig(
            dur_s=0.1,
            limit_v=1.0,
            pulses=[
                Pulse(amp_v=0.5, start_s=0.01, dur_s=0.003),
                Pulse(amp_v=0.5, start_s=0.001, dur_s=0.002),
            ],
        )
    )
    view = StimulusView()
    controller = StimulusController(model, view)

    try:
        # Append in time even when the final tab is an earlier pulse.
        for expected_start in (0.015, 0.0172):
            view.ui.add_pulse_button.click()
            app.processEvents()
            assert model.stim_config.stim.pulses[-1].dur_s == pytest.approx(0.0002)
            assert model.stim_config.stim.pulses[-1].start_s == pytest.approx(
                expected_start
            )
            controller.update_ui_from_model()
            tabs = view.ui.segmentTabWidget
            editor = tabs.widget(tabs.count() - 1)
            assert isinstance(editor, PulseTabView)
            assert editor.spinboxes["start_s"].value() == pytest.approx(expected_start)
        assert errors == []
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_delete_all_pulses_and_add_again(monkeypatch):
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: errors.append(error))
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)

    try:
        tabs = view.ui.segmentTabWidget
        editor = tabs.currentWidget()
        assert isinstance(editor, PulseTabView)
        for amplitude in (0.5, 0.75, 1.0):
            editor.spinboxes["amp_v"].setValue(amplitude)
            assert tabs.currentWidget() is editor
        assert len(view.findChildren(PulseTabView)) == tabs.count()

        view.ui.add_pulse_button.click()
        while tabs.count():
            tabs.tabCloseRequested.emit(tabs.count() - 1)
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()

        assert view.findChildren(PulseTabView) == []
        assert not model.stim_config.stim.pulses
        assert model.get_y_bounds() == (0.0, 0.0)
        controller.update_plot()
        curves = view.plotWidget.listDataItems()
        assert len(curves) == 1
        np.testing.assert_array_equal(curves[0].yData, 0.0)
        plot = active_plot_item(view.plotWidget)
        assert {
            line.pos().y() for line in plot.items if isinstance(line, pg.InfiniteLine)
        } == {-1.5, 0.0, 1.5}
        assert not view.start_handle.isVisible()
        assert not view.end_handle.isVisible()

        view.ui.nSpinBox.setValue(3)
        view.stimulus_cards.select_step(2)
        app.processEvents()
        controller.update_plot()

        view.ui.add_pulse_button.click()
        app.processEvents()
        assert tabs.count() == 1
        assert len(model.stim_config.stim.pulses) == 1
        controller.update_plot()
        assert len(view.plotWidget.listDataItems()) == 2
        view.stimulus_cards.select_step(0)
        assert view.start_handle.isVisible()
        assert view.end_handle.isVisible()
        assert errors == []
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_stimulus_cards_show_hover_and_press_without_a_scrollbar():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)
    cards = controller.stimulus_view.stimulus_cards
    model.update_stim_config(
        StimulusConfig(dur_s=0.01, limit_v=1.5, n_steps=1, pulses=[Pulse(0.3, 0.001, 0.002)])
    )

    try:
        view.resize(1000, 620)
        view.show()
        app.processEvents()
        assert not cards.horizontalScrollBar().isVisible()
        viewport = cards.viewport()
        rect = cards.visualRect(cards.model().index(0))
        point = rect.center()

        def thumbnail():
            return viewport.grab(rect).toImage()

        QTest.mouseMove(viewport, cards.visualRect(cards.currentIndex()).center())
        idle = thumbnail()
        QTest.mouseMove(viewport, point)
        assert viewport.cursor().shape() == Qt.CursorShape.PointingHandCursor
        assert thumbnail() != idle
        assert cards.current_step == 0

        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=point)
        pressed = thumbnail()
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=point)
        assert thumbnail() != pressed
        assert cards.current_step == -1

        QTest.mouseMove(viewport, QPoint(viewport.width() - 2, point.y()))
        assert viewport.cursor().shape() != Qt.CursorShape.PointingHandCursor
        assert view.amplitude_slider.slider.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_preview_keeps_sequence_scale_and_clamps_step_when_sequence_shrinks():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)

    def configure_steps(count):
        controller.app_model.update_stim_config(
            StimulusConfig(
                dur_s=0.01,
                limit_v=1.5,
                n_steps=count,
                pulses=[Pulse(amp_v=0.2, start_s=0.001, dur_s=0.002, step_amp_v=0.3)],
            )
        )

    try:
        view.resize(1000, 620)
        view.show()
        configure_steps(10)
        app.processEvents()
        cards = view.stimulus_cards
        frame = view.plotWidget.parentWidget()
        assert cards.parentWidget() is frame
        assert view.amplitude_slider.parentWidget() is frame
        assert cards.geometry().top() > view.plotWidget.geometry().bottom()
        assert cards.geometry().left() == view.plotWidget.geometry().left()
        assert cards.width() == view.plotWidget.width()

        scrollbar = cards.horizontalScrollBar()
        assert scrollbar.isVisible()
        scrollable_height = cards.height()
        title = active_plot_item(view.plotWidget).titleLabel
        assert title.text == "Stimulus 1/10"

        configure_steps(3)
        start_range = view.plotWidget.viewRange()[1]
        assert start_range == pytest.approx([-1.575, 1.575])
        assert not cards.isHidden()
        assert cards.model().rowCount() == 4
        assert cards.currentIndex().row() == 1
        assert title.text == "Stimulus 1/3"

        cards.setCurrentIndex(cards.model().index(2, 0))
        assert cards.current_step == 1

        view.stimulus_cards.select_step(2)
        assert cards.currentIndex().row() == 3
        assert title.text == "Stimulus 3/3"
        assert view.plotWidget.viewRange()[1] == pytest.approx(start_range)

        configure_steps(1)
        assert cards.current_step == 0
        assert cards.model().rowCount() == 2
        assert title.text == "Stimulus 1/1"
        assert cards.currentIndex().row() == 1
        assert view.plotWidget.viewRange()[1] == pytest.approx(start_range)
        app.processEvents()
        assert not scrollbar.isVisible()
        assert cards.height() == scrollable_height - scrollbar.sizeHint().height()
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_stimulus_preview_uses_amplitude_slider_and_horizontal_navigation():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    _controller = StimulusController(model, view)
    try:
        view.resize(1050, 620)
        view.show()
        app.processEvents()
        plot = view.plotWidget
        box = view.preview_view_box
        control = view.amplitude_slider
        slider = control.slider
        full_time = plot.viewRange()[0]
        duration = model.stim_config.stim.dur_s
        assert full_time == pytest.approx([-0.02 * duration, 1.02 * duration])
        assert slider.value() == slider.maximum()
        assert plot.viewRange()[1] == pytest.approx([-1.575, 1.575])
        assert box.mouseEnabled() == [True, False]

        slider.setValue(slider.maximum() // 2)
        assert control.factor == pytest.approx(0.1)
        mid_voltage = [-0.1575, 0.1575]
        assert plot.viewRange()[1] == pytest.approx(mid_voltage)
        assert plot.viewRange()[0] == pytest.approx(full_time)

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
        zoomed_time = plot.viewRange()[0]
        assert np.ptp(zoomed_time) < np.ptp(full_time)
        assert plot.viewRange()[1] == pytest.approx(mid_voltage)

        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=center)
        QTest.mouseMove(viewport, center + QPoint(40, 20))
        QTest.mouseRelease(
            viewport, Qt.MouseButton.LeftButton, pos=center + QPoint(40, 20)
        )
        panned_time = plot.viewRange()[0]
        assert panned_time[0] < zoomed_time[0]
        assert np.ptp(panned_time) == pytest.approx(np.ptp(zoomed_time))
        assert plot.viewRange()[1] == pytest.approx(mid_voltage)

        slider.setValue(slider.minimum())
        assert control.factor == pytest.approx(0.01)
        min_voltage = [-0.01575, 0.01575]
        assert plot.viewRange()[1] == pytest.approx(min_voltage)
        assert plot.viewRange()[0] == pytest.approx(panned_time)
        view.ui.durSpinBox.setValue(0.03)
        assert plot.viewRange()[0] == pytest.approx([-0.0006, 0.0306])
        assert plot.viewRange()[1] == pytest.approx(min_voltage)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_stimulus_cards_share_the_sequence_peak_without_rescaling_the_plot():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)
    cards = view.stimulus_cards

    def card_image(step: int):
        icon = cards.model().index(step + 1, 0).data(Qt.ItemDataRole.DecorationRole)
        assert isinstance(icon, QIcon)
        return icon.pixmap(cards.iconSize()).toImage()

    def set_increment(voltage: float) -> None:
        pulse = Pulse(0.3, 0.001, 0.004, step_amp_v=voltage)
        controller.app_model.update_stim_config(
            StimulusConfig(dur_s=0.01, limit_v=1.5, pulses=[pulse], n_steps=3)
        )

    try:
        set_increment(0.1)
        plot_range = view.plotWidget.viewRange()
        first_card = card_image(0)
        third_card = card_image(2)
        times = view.plotWidget.listDataItems()[0].getOriginalDataset()[0]
        np.testing.assert_allclose(times, np.arange(500) / 50_000)
        assert first_card != third_card

        # The largest waveform still fills its card. The first now looks smaller.
        set_increment(0.4)
        smaller = card_image(0)
        assert smaller != first_card
        assert card_image(2) == third_card

        # A negative peak of the same magnitude gives the same scale.
        set_increment(-0.7)
        assert card_image(0) == smaller
        assert view.plotWidget.viewRange() == plot_range
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_design_history_groups_live_drags_and_restores_pulse_list():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)
    history = controller.history
    try:
        original = model.stim_config
        view.ui.add_pulse_button.click()
        added = model.stim_config
        handle = view.start_handle
        handle.moving = True
        handle.drag_started.emit()
        for value in (0.3, 0.1, -0.5):
            handle.dragged.emit(QPointF(handle.pos().x(), value))
            assert model.stim_config.stim.pulses[-1].amp_v == value
        handle.moving = False
        handle.sigPositionChangeFinished.emit(handle)
        dragged = model.stim_config
        assert history.count() == 2
        history.undo()
        assert model.stim_config == added
        history.undo()
        assert model.stim_config == original
        assert view.ui.segmentTabWidget.count() == len(original.stim.pulses)
        history.redo()
        history.redo()
        assert model.stim_config == dragged
        view.handle_close_tab(0)
        history.undo()
        assert model.stim_config == dragged
        view.ui.nSpinBox.setValue(7)
        assert not history.canRedo()
        history.undo()
        assert model.stim_config == dragged
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_pulse_handles_only_edit_the_first_stimulus():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)
    try:
        controller.app_model.update_stim_config(
            StimulusConfig(
                dur_s=0.02,
                limit_v=1.5,
                n_steps=3,
                pulses=[
                    Pulse(
                        amp_v=-0.4,
                        start_s=0.003,
                        dur_s=0.003,
                        step_amp_v=-0.1,
                        step_start_s=0.001,
                        step_dur_s=0.001,
                    )
                ],
            )
        )
        original = model.stim_config
        cards = view.stimulus_cards
        overview = cards.model().index(0, 0)
        assert overview.data() == "All"
        cards.setCurrentIndex(overview)
        assert active_plot_item(view.plotWidget).titleLabel.text == "All stimuli"
        curves = view.plotWidget.listDataItems()
        assert len(curves) == 3
        for step, curve in enumerate(curves):
            samples = curve.getOriginalDataset()[1]
            assert min(samples) == pytest.approx(-0.4 - step * 0.1)
        assert not view.preview_view_box.pulse_intervals
        assert not view.start_handle.isVisible() and not view.end_handle.isVisible()
        view.start_handle.dragged.emit(QPointF(0.007, 0.8))
        view.end_handle.dragged.emit(QPointF(0.015, 0.4))
        assert model.stim_config == original

        for step in (1, 2):
            view.stimulus_cards.select_step(step)
            assert not view.start_handle.isVisible()
            assert not view.end_handle.isVisible()
            assert len(view.plotWidget.listDataItems()) == 2
            view.start_handle.dragged.emit(QPointF(0.007, 0.8))
            view.end_handle.dragged.emit(QPointF(0.015, 0.4))
            assert model.stim_config == original

        view.stimulus_cards.select_step(0)
        assert view.start_handle.isVisible() and view.end_handle.isVisible()
        assert view.start_handle.pos().y() == pytest.approx(-0.4)
        assert view.end_handle.pos().y() == pytest.approx(0.0)

        # A manual zoom must survive both the drag update and its release.
        view.preview_view_box.setYRange(-0.9, 0.9, padding=0)
        original_range = view.plotWidget.viewRange()
        tab = view.ui.segmentTabWidget.currentWidget()
        assert isinstance(tab, PulseTabView)

        view.start_handle.moving = True
        for voltage in (0.8, 0.0, -0.8):
            view.start_handle.dragged.emit(QPointF(0.007, voltage))
            assert view.start_handle.pos().y() == pytest.approx(voltage)
            waveform, _ = model.stim_generator.sample_at_idx(10000, 0, 0)
            assert waveform[0] == pytest.approx(voltage)
            assert waveform[-1] == pytest.approx(-voltage)

        assert view.ui.segmentTabWidget.currentWidget() is tab
        assert view.plotWidget.viewRange() == original_range
        view.start_handle.moving = False
        view.start_handle.sigPositionChangeFinished.emit(view.start_handle)
        assert view.plotWidget.viewRange() == original_range

        view.end_handle.dragged.emit(QPointF(0.015, 0.4))
        pulse = model.stim_config.stim.pulses[0]
        assert (pulse.start_s, pulse.amp_v, pulse.dur_s) == pytest.approx(
            (0.007, -0.8, 0.008)
        )
        assert (pulse.step_start_s, pulse.step_amp_v, pulse.step_dur_s) == (
            0.001,
            -0.1,
            0.001,
        )
        assert tab.spinboxes["dur_s"].value() == 0.008

        tab.spinboxes["dur_s"].setValue(0)
        assert not view.start_handle.isVisible()
        assert view.end_handle.isVisible()
        assert view.end_handle.pos() == QPointF(0.007, 0.0)
        tab.spinboxes["step_dur_s"].setValue(0)
        view.stimulus_cards.select_step(1)
        assert not view.end_handle.isVisible()
        view.stimulus_cards.select_step(0)
        view.end_handle.dragged.emit(QPointF(0.009, 0.0))
        assert model.stim_config.stim.pulses[0].dur_s == pytest.approx(0.002)
        assert view.start_handle.isVisible()

        tab.monophasic_checkbox.setChecked(True)
        assert view.end_handle.isVisible()
        assert view.end_handle.pos().y() == 0.0
        assert view.start_handle.pos().y() < 0.0
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_vertical_drag_keeps_the_time_of_a_quantized_pulse(monkeypatch):
    # At 50 kHz every 0.1 ms editor step is an exact multiple of five samples.
    # Use a non-aligned clock to exercise the drag offset.
    monkeypatch.setattr("app.feature.stimulus.stimulus_controller.DESIGN_PREVIEW_RATE_HZ", 49_000)
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    _controller = StimulusController(model, view)
    try:
        model.update_stim_config(
            StimulusConfig(
                1.0,
                1.5,
                [Pulse(0.1, 0.0005, 0.004, is_monophasic=True)],
                n_steps=2,
            )
        )
        handle = view.start_handle
        assert handle.pos().x() == pytest.approx(24 / 49_000)
        end_before = view.end_handle.pos().x()

        handle.moving = True
        handle.drag_started.emit()
        handle.dragged.emit(QPointF(handle.pos().x(), 0.3))
        handle.moving = False
        handle.sigPositionChangeFinished.emit(handle)

        pulse = model.stim_generator.stims[0].pulses[0]
        assert pulse.start_s == pytest.approx(0.0005)
        assert pulse.amp_v == pytest.approx(0.3)
        assert view.end_handle.pos().x() == pytest.approx(end_before)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_toggling_monophasic_redraws_the_pulse_without_refitting_the_plot():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = StimulusView()
    controller = StimulusController(model, view)
    controller.app_model.update_stim_config(
        StimulusConfig(
            dur_s=0.02,
            limit_v=1.5,
            pulses=[Pulse(amp_v=-0.8, start_s=0.003, dur_s=0.004)],
        )
    )

    try:
        view.preview_view_box.setXRange(0.002, 0.009, padding=0)
        view.preview_view_box.setYRange(-0.3, 0.3, padding=0)
        original_range = view.plotWidget.viewRange()

        tab = view.ui.segmentTabWidget.currentWidget()
        assert isinstance(tab, PulseTabView)
        for monophasic, expected_peak in ((True, 0.0), (False, 0.8)):
            tab.monophasic_checkbox.click()
            assert model.stim_config.stim.pulses[0].is_monophasic == monophasic
            waveform = view.plotWidget.listDataItems()[0]
            assert np.max(waveform.yData) == pytest.approx(expected_peak)
            assert view.plotWidget.viewRange() == original_range
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_preview_cursors_follow_pulse_selection_and_drag_handles():
    app = QApplication.instance() or QApplication([])
    view = StimulusView()
    controller = StimulusController(AppModel(), view)
    controller.app_model.update_stim_config(
        StimulusConfig(
            dur_s=0.05,
            limit_v=1.5,
            pulses=[
                Pulse(0.8, 0.005, 0.015),
                Pulse(-0.6, 0.03, 0.015, is_monophasic=True),
            ],
        )
    )
    view.resize(1200, 600)
    view.show()
    app.processEvents()

    plot = view.plotWidget
    viewport = plot.viewport()
    view_box = plot.getViewBox()

    def check_cursor(time_s, voltage_v, expected):
        position = plot.mapFromScene(
            view_box.mapViewToScene(QPointF(time_s, voltage_v))
        )
        QTest.mouseMove(viewport, position)
        app.processEvents()
        assert viewport.cursor().shape() == expected
        return position

    try:
        for voltage_v in (0.6, 0.0, -0.6):
            check_cursor(0.011, voltage_v, Qt.CursorShape.PointingHandCursor)
        check_cursor(0.005, 0.8, Qt.CursorShape.SizeAllCursor)
        check_cursor(0.02, 0.0, Qt.CursorShape.SizeHorCursor)
        check_cursor(0.026, -0.3, Qt.CursorShape.ArrowCursor)

        # A pulse remains selectable above and below its drawn waveform.
        position = check_cursor(0.038, 0.5, Qt.CursorShape.PointingHandCursor)
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=position)
        app.processEvents()
        assert view.ui.segmentTabWidget.currentIndex() == 1
        check_cursor(0.03, -0.6, Qt.CursorShape.SizeAllCursor)

        position = check_cursor(0.045, 0.0, Qt.CursorShape.SizeHorCursor)
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=position)
        drag_end = check_cursor(0.047, 0.3, Qt.CursorShape.SizeHorCursor)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=drag_end)

        check_cursor(0.038, 0.15, Qt.CursorShape.PointingHandCursor)
        view_box.setYRange(-0.2, 0.2, padding=0)
        check_cursor(0.038, 0.15, Qt.CursorShape.PointingHandCursor)
        check_cursor(0.026, 0.15, Qt.CursorShape.ArrowCursor)

        position = check_cursor(0.011, 0.15, Qt.CursorShape.PointingHandCursor)
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=position)
        assert view.ui.segmentTabWidget.currentIndex() == 0
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()
