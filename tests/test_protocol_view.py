import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QPushButton

from app.app_model import AppModel
from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.acquisition.protocol_controller import ProtocolController
from app.feature.acquisition.protocol_view import PinStateButton, ProtocolView
from app.feature.stimulus.stimulus_config import StimulusConfig


def test_sample_rate_dropdown_updates_rate_and_protocol():
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    controller = ProtocolController(model, view)

    try:
        combo = view.ui.sampleRateDividerComboBox
        cover = view.stimulus_deck.toggle_button
        full_rate = cover.icon().pixmap(cover.iconSize()).toImage()
        combo.setCurrentIndex(combo.findData(4))
        divided = cover.icon().pixmap(cover.iconSize()).toImage()
        assert divided != full_rate
        rate = view.actual_sample_rate_hz
        assert rate is not None
        assert not np.count_nonzero(model.stim_generator.sample_all(rate)[0])

        model.update_protocol_config(ProtocolConfig(0, 1, [3, 5, 7, 9], 1))
        expected_dividers = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024]
        assert [combo.itemData(i) for i in range(combo.count())] == expected_dividers
        combo.setCurrentIndex(combo.findData(4))
        assert model.protocol_config.sample_rate_divider == 4
        assert view.ui.maxSampleRateLabel.text() == "62500 Hz"
        assert view.ui.actualSampleRateLabel.text() == "15625 Hz"

        model.update_protocol_config(ProtocolConfig(0, 1, [3], 200))
        assert combo.currentData() == 256
        assert view.actual_sample_rate_hz == 250_000 / 256
        assert [combo.itemData(i) for i in range(combo.count())] == expected_dividers
        controller.update_ui_from_model()
        assert view.to_config() == model.protocol_config
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_stimulus_deck_retains_selection_across_expansion_and_edits(monkeypatch):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "useOpenGL", False)
    app = QApplication.instance() or QApplication([])
    model = AppModel()
    view = ProtocolView()
    _controller = ProtocolController(model, view)

    try:
        view.resize(1000, 500)
        view.show()
        app.processEvents()
        deck = view.stimulus_deck
        toggle = deck.toggle_button
        assert not deck.cards.isVisible()
        assert "Stimulus 1 of 10" in toggle.text()
        assert not toggle.icon().isNull()

        QTest.keyClick(toggle, Qt.Key.Key_Space)
        app.processEvents()
        assert deck.cards.isVisible()
        QTest.keyClick(deck.cards, Qt.Key.Key_Right)
        QTest.keyClick(deck.cards, Qt.Key.Key_Right)
        assert deck.cards.current_step == 2

        toggle.click()
        assert not deck.cards.isVisible()
        assert "Stimulus 3 of 10" in toggle.text()
        assert not toggle.icon().isNull()

        combo = view.ui.sampleRateDividerComboBox
        combo.setCurrentIndex(combo.findData(4))
        assert not deck.cards.isVisible()
        assert deck.cards.current_step == 2

        toggle.click()
        assert deck.cards.isVisible()
        assert deck.cards.current_step == 2

        config = model.stim_config
        model.update_stim_config(
            StimulusConfig(config.stim.dur_s, config.limit_v, config.stim.pulses, 2)
        )
        assert deck.cards.isVisible()
        assert deck.cards.current_step == 1
        assert "Stimulus 2 of 2" in toggle.text()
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
        assert view.to_config().selected_pins == list(range(3, 17))
        expected_colors = ["#c92a2a", "#1971c2"] + ["#2f9e44"] * 14
        for button, bar, color in zip(view.pinButtons, bars, expected_colors):
            assert button.pin_color() == color
            assert bar.opts["pen"].color() == pg.mkColor(color)

        # Cycle one pin through both polarities without changing the existing pair.
        run_requests = QSignalSpy(view.run_requested)
        extra_pin = view.pinButtons[4]
        QTest.mouseClick(extra_pin, Qt.MouseButton.LeftButton)
        assert model.protocol_config.positive_channel == [0, 4]
        assert view.get_selected_stim_channels() is None
        assert bars[4].opts["pen"].color() == pg.mkColor("#c92a2a")
        assert bars[0].opts["pen"].color() == pg.mkColor("#c92a2a")
        assert not view.ui.pushButton.isEnabled()
        view.request_run()
        assert run_requests.count() == 0

        QTest.mouseClick(extra_pin, Qt.MouseButton.LeftButton)
        assert model.protocol_config.positive_channel == 0
        assert model.protocol_config.negative_channel == [1, 4]
        assert not view.ui.pushButton.isEnabled()

        QTest.mouseClick(extra_pin, Qt.MouseButton.LeftButton)
        assert extra_pin.pin_state == PinStateButton.DEFAULT_STATE
        assert view.get_selected_stim_channels() == (1, 2)
        assert view.ui.pushButton.isEnabled()

        # Removing a stimulation pin disables Record until the pair is restored.
        QTest.mouseClick(view.pinButtons[1], Qt.MouseButton.LeftButton)
        assert model.protocol_config.negative_channel == []
        assert view.pinButtons[1].pin_state == PinStateButton.DEFAULT_STATE
        assert not view.ui.pushButton.isEnabled()
        assert view.plotWidget.listDataItems() == bars
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)

        # Select All preserves input/output colors and fills unused pins in green.
        model.update_protocol_config(ProtocolConfig(0, 1, [3], 1))
        select_all = view.findChild(QPushButton, "selectAllPinsButton")
        assert select_all is not None
        select_all.click()
        app.processEvents()
        expected_colors = ["#c92a2a", "#1971c2"] + ["#2f9e44"] * 14
        for button, bar, color in zip(view.pinButtons, bars, expected_colors):
            assert button.pin_color() == color
            assert bar.opts["pen"].color() == pg.mkColor(color)
        assert model.protocol_config.selected_pins == list(range(3, 17))
        assert view.actual_sample_rate_hz == 250_000 / 14
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)

        # Deselect All clears green pins while keeping input/output assignments.
        deselect_all = view.findChild(QPushButton, "deselectAllPinsButton")
        assert deselect_all is not None
        deselect_all.click()
        app.processEvents()
        expected_colors = ["#c92a2a", "#1971c2"] + ["gray"] * 14
        for button, bar, color in zip(view.pinButtons, bars, expected_colors):
            assert button.pin_color() == color
            assert bar.opts["pen"].color() == pg.mkColor(color)
        assert model.protocol_config.selected_pins == []
        assert view.actual_sample_rate_hz is None
        assert view.ui.actualSampleRateLabel.text() == "—"
        assert not view.ui.pushButton.isEnabled()
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)

        # Individual clicks accumulate Record pins and recalculate the per-pin rate.
        for pin, selected, rate in ((3, [3], 250_000), (7, [3, 7], 125_000)):
            button = view.pinButtons[pin - 1]
            assert button.isEnabled()
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            assert model.protocol_config.selected_pins == selected
            assert all(
                view.pinButtons[number - 1].pin_state == PinStateButton.GREEN_STATE
                for number in selected
            )
            assert view.actual_sample_rate_hz == rate
            assert view.ui.pushButton.isEnabled()

        # Model-driven refreshes must update colors as well as the buttons.
        model.update_protocol_config(ProtocolConfig(1, 0, [], 1))
        app.processEvents()
        assert bars[0].opts["pen"].color() == pg.mkColor("#1971c2")
        assert view.to_config() is controller.app_model.protocol_config
        np.testing.assert_allclose(view.plotWidget.viewRange(), original_range)
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()


def test_hover_emphasizes_only_the_matching_pin_bar(monkeypatch):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "useOpenGL", False)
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
        original_range = view.plotWidget.viewRange()
        protocol_changes = QSignalSpy(view.pin_role_requested)
        outline = view._pin_outline
        assert not outline.isVisible()

        for index in (0, 2, 3):
            button = view.pinButtons[index]
            QTest.mouseMove(button, button.rect().center())
            assert outline.isVisible()
            bounds = outline.path().boundingRect()
            np.testing.assert_allclose(bounds.center().x(), bars[index].xData[0])
            np.testing.assert_allclose(
                [bounds.top(), bounds.bottom()], bars[index].yData
            )
            assert [bar.isVisible() for bar in bars] == [i != index for i in range(16)]
            if button.isChecked():
                assert outline.brush().color() == original_pens[index].color()
            else:
                assert outline.brush().style() == Qt.BrushStyle.NoBrush
            assert [bar.opts["pen"] for bar in bars] == original_pens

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
