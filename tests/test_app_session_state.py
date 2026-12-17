"""Recent recordings, remembered layout, and quiet cancellation."""

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QSplitter

from app.app_controller import AppController
from app.shared import data_dialog
from app.shared.constants import MAX_RECENT_RECORDINGS


@pytest.fixture
def messages(monkeypatch):
    shown = []

    def record(dialog):
        shown.append((dialog.windowTitle(), dialog.text()))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "exec", record)
    return shown


def _write_recording(path):
    pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]}).to_csv(path, index=False)
    return path


def _recent_paths(controller):
    return [action.toolTip() for action in controller.app_view.recent_menu.actions()[:-2]]


def test_loading_recordings_lists_them_most_recent_first(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    first = _write_recording(tmp_path / "first.csv")
    second = _write_recording(tmp_path / "second.csv")
    controller = AppController()
    try:
        view = controller.app_view
        actions = view.ui.menuFile.actions()
        assert actions[:2] == [view.ui.actionNew, view.recent_menu.menuAction()]
        assert actions[2].isSeparator()
        load_metadata = actions.index(view.ui.actionLoad_metadata)
        assert actions[load_metadata - 1].isSeparator()
        assert actions[load_metadata + 1] == view.ui.actionSave_metadata
        assert actions[load_metadata + 2].isSeparator()
        assert not view.recent_menu.isEnabled()
        controller.load_experiment_data(str(first))
        controller.load_experiment_data(str(second))
        controller.load_experiment_data(str(first))

        assert _recent_paths(controller) == [str(first.absolute()), str(second.absolute())]
        assert controller.app_view.recent_menu.isEnabled()

        # Choosing an entry loads that recording.
        controller.app_view.recent_menu.actions()[1].trigger()
        assert controller.app_model.experiment_metadata == {}
        assert _recent_paths(controller)[0] == str(second.absolute())

        # A fresh controller reads the same list back from settings.
        restored = AppController()
        try:
            assert _recent_paths(restored) == _recent_paths(controller)
        finally:
            restored.app_view.close()
        assert messages == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_recent_list_is_capped_and_can_be_cleared(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        for index in range(MAX_RECENT_RECORDINGS + 2):
            controller.load_experiment_data(str(_write_recording(tmp_path / f"r{index}.csv")))
        assert len(_recent_paths(controller)) == MAX_RECENT_RECORDINGS

        controller.app_view.recent_menu.actions()[-1].trigger()
        assert controller.app_view.recent_menu.actions() == []
        assert not controller.app_view.recent_menu.isEnabled()
    finally:
        controller.app_view.close()
        app.processEvents()


def test_missing_recent_recording_is_reported_and_removed(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    path = _write_recording(tmp_path / "moved.csv")
    controller = AppController()
    try:
        controller.load_experiment_data(str(path))
        path.unlink()
        controller.app_view.recent_menu.actions()[0].trigger()

        assert messages and messages[0][0] == "Load data"
        assert controller.app_view.recent_menu.actions() == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_analysis_tabs_share_plot_divider():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    window = controller.app_view
    views = (
        controller.analyze_io_view,
        controller.analyze_speed_view,
        controller.analyze_tetanus_view,
    )
    try:
        window.show()
        for view in views:
            window.set_current_tab(view)
            app.processEvents()
            top, bottom = view.plot_splitter.sizes()
            assert abs(top - bottom) <= 1

        splitter = views[-1].plot_splitter
        splitter.moveSplitter(top - 50, 1)
        expected = splitter.sizes()
        assert expected[0] < expected[1]
        for view in views:
            window.set_current_tab(view)
            app.processEvents()
            assert view.plot_splitter.sizes() == expected
    finally:
        window.close()
        app.processEvents()


def test_layout_is_restored_after_restart():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    controller.app_view.set_current_tab(controller.analyze_speed_view)
    splitter = controller.app_view.findChild(QSplitter, "speedPlotSplitter")
    assert splitter is not None
    controller.app_view.show()
    # Stay inside the 800x800 virtual screen used by the offscreen test platform.
    controller.app_view.setGeometry(20, 40, 700, 600)
    app.processEvents()
    geometry = controller.app_view.geometry()
    splitter.setSizes([100, 300])
    sizes = splitter.sizes()
    controller.app_view.close()
    app.processEvents()

    restored = AppController()
    try:
        tabs = restored.app_view.ui.tabWidget
        assert tabs.tabText(tabs.currentIndex()) == "4b. Speed"
        restored.app_view.show()
        app.processEvents()
        assert restored.app_view.geometry() == geometry
        restored_splitter = restored.app_view.findChild(QSplitter, "speedPlotSplitter")
        assert restored_splitter.sizes() == sizes
        restored.app_view.set_current_tab(restored.analyze_io_view)
        app.processEvents()
        assert restored.analyze_io_view.plot_splitter.sizes() == sizes
    finally:
        restored.app_view.close()
        app.processEvents()


@pytest.mark.parametrize(
    ("method", "chooser"),
    [
        ("save_stimulus_state", "show_save_json_dialog"),
        ("load_stimulus_state", "show_load_json_dialog"),
        ("save_protocol_state", "show_save_json_dialog"),
        ("load_protocol_state", "show_load_json_dialog"),
    ],
)
def test_cancelling_a_settings_file_dialog_shows_nothing(monkeypatch, messages, method, chooser):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    monkeypatch.setattr(data_dialog, chooser, lambda: None)
    try:
        getattr(controller, method)()
        assert messages == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_window_title_names_the_loaded_recording(tmp_path, monkeypatch, messages):
    app = QApplication.instance() or QApplication([])
    path = _write_recording(tmp_path / "worm 3.csv")
    controller = AppController()
    view = controller.app_view
    model = controller.app_model
    tabs = view.ui.tabWidget

    def tab(widget):
        return tabs.tabText(tabs.indexOf(widget.parentWidget()))

    try:
        view.set_current_tab(controller.stimulus_view)
        assert view.windowTitle() == f"Wormenpracticum - {tab(controller.stimulus_view)}"

        controller.load_experiment_data(str(path))
        assert view.windowTitle() == f"Wormenpracticum - {tab(controller.preview_view)} - worm 3.csv"
        view.set_current_tab(controller.analyze_io_view)
        io = f"Wormenpracticum - {tab(controller.analyze_io_view)}"
        assert view.windowTitle() == f"{io} - worm 3.csv"

        # Filtering keeps the same recording, so the name stays.
        data = model.raw_data_df
        filtered = data.copy()
        filtered["pin1"] *= 2
        model.update_filtered_data(filtered)
        assert view.windowTitle().endswith(" - worm 3.csv")

        # Saving under another name renames the recording.
        saved = tmp_path / "renamed.csv"
        monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(saved))
        controller.save_experiment_data()
        assert view.windowTitle() == f"{io} - renamed.csv"

        # A new recording from the DAQ has no file yet.
        model.update_recording(data.copy(), {}, {})
        assert view.windowTitle() == f"{io} - Unsaved recording"

        model.clear_experiment_data()
        assert view.windowTitle() == io
    finally:
        view.close()
        app.processEvents()


def test_secondary_plot_markers_share_one_style():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        items = [
            controller.analyze_io_view.response_plot.response_points,
            controller.analyze_speed_view.timing_points,
            controller.analyze_tetanus_view.response_plot.points,
        ]
        keys = ("symbol", "size", "hoverable", "hoverSize")
        styles = [
            (
                *(item.opts[key] for key in keys),
                item.opts["pen"].color().name(),
                item.opts["brush"].color().name(),
                item.zValue(),
            )
            for item in items
        ]
        assert styles[0] == ("o", 9, True, 12, "#234f77", "#397db4", 10)
        assert styles[1:] == [styles[0], styles[0]]
    finally:
        controller.app_view.close()
        app.processEvents()
