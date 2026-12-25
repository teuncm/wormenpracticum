"""The controller drives every tab through the RecordingView interface and named enums."""

import json

import pytest
from PySide6.QtWidgets import QApplication

from app.app_model import AppModel
from app.feature.analysis.analysis_controller import (
    OPTION_UPDATES,
    AnalysisController,
    DrawUpdate,
)
from app.feature.analysis.analysis_names import Analysis, Dimension, DisplayOption
from app.feature.analysis.analysis_settings import AnalysisSettings
from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.preview_view import PreviewView
from app.feature.analysis.recording_view import RecordingView
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.constants import ANALYSIS_ZOOM_STEPS
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


class MinimalView(RecordingView):
    """Only the required parts. The controller must not need anything else."""

    focus_dimension = Dimension.STIMULI

    def __init__(self):
        super().__init__()
        self.trace_panel = AnalysisTracePanel(self)
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping
        self.calls = []

    def set_data(self, data, metadata=None, config=None, **kwargs):
        self.calls.append(("set_data", None if data is None else len(data)))

    def set_shared_selection(self, dimension, text):
        self.calls.append(("selection", dimension, text))

    def set_focus(self, number):
        self.calls.append(("focus", number))

    def update_guides(self):
        self.calls.append(("guides",))


def test_any_recording_view_works_with_the_controller(app):
    model = AppModel()
    view = MinimalView()
    controller = AnalysisController(model, view)
    data, payload = gen_dummy_recording(0.02, 3, 4)
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    # Without a tab widget, each request draws immediately.
    assert ("set_data", len(data)) in view.calls
    view.calls.clear()
    model.analysis.select(Dimension.STIMULI, "2-3", origin=None)

    # Only the trace panel's choices exist, and no measurement hooks are needed.
    assert list(controller.options) == [
        DisplayOption.CLIPPING,
        DisplayOption.HOVER_CURSOR,
        DisplayOption.GRID,
        DisplayOption.UNSMOOTHED,
    ]
    # The focus follows the selection before the tab redraws its data.
    assert view.calls == [
        ("selection", "stimuli", "2-3"), ("focus", 2), ("set_data", len(data))
    ]

    view.calls.clear()
    controller.request(DrawUpdate.GUIDES)
    assert view.calls == [("guides",)]


@pytest.mark.parametrize(
    ("view_type", "focus", "local"),
    [
        (PreviewView, None, [DisplayOption.STIMULUS_ONSETS]),
        (AnalyzeIOView, Dimension.PINS, list(DisplayOption)[:5]),
        (AnalyzeTetanusView, Dimension.PINS, list(DisplayOption)[:5]),
        (AnalyzeSpeedView, Dimension.STIMULI, list(DisplayOption)[:5]),
    ],
)
def test_each_tab_declares_its_parts(app, view_type, focus, local):
    view = view_type()
    controller = AnalysisController(AppModel(), view)
    assert view.focus_dimension == focus
    shared = [
        DisplayOption.CLIPPING,
        DisplayOption.HOVER_CURSOR,
        DisplayOption.GRID,
        DisplayOption.UNSMOOTHED,
    ]
    assert list(controller.options) == local + shared
    for name, (action, update) in controller.options.items():
        assert update is OPTION_UPDATES[name]
        assert action is view.display_actions()[name]
    measures = view.measurement_selector is not None
    assert measures == (view_type is not PreviewView)
    assert (view.region_editor is not None) == measures
    assert view.shows_recording_metadata == (view_type is PreviewView)


def test_option_updates_redraw_the_right_parts():
    assert OPTION_UPDATES == {
        DisplayOption.DETECTION_BOUNDS: DrawUpdate.GUIDES,
        DisplayOption.DETECTION_LINES: DrawUpdate.GUIDES,
        DisplayOption.STIMULUS_ONSETS: DrawUpdate.GUIDES,
        DisplayOption.MINIMUM: DrawUpdate.MARKERS,
        DisplayOption.MAXIMUM: DrawUpdate.MARKERS,
        DisplayOption.CLIPPING: DrawUpdate.CLIPPING,
        DisplayOption.HOVER_CURSOR: DrawUpdate.DISPLAY,
        DisplayOption.GRID: DrawUpdate.DISPLAY,
        DisplayOption.UNSMOOTHED: DrawUpdate.UNSMOOTHED,
    }


def test_enum_names_keep_the_saved_file_format():
    settings = AnalysisSettings()
    encoded = json.loads(json.dumps(settings.to_dict()))
    assert list(encoded["detection"]) == ["io", "speed", "tetanus"]
    decoded = AnalysisSettings.from_dict(encoded)
    assert decoded == settings
    assert list(decoded.detection) == list(Analysis)
    # Plain strings from older code and Qt signals still find the same entries.
    assert decoded.detection["speed"] is decoded.detection[Analysis.SPEED]
    model = AppModel()
    assert model.analysis.options["grid"] is model.analysis.options[DisplayOption.GRID]
    assert model.analysis.selection["pins"] == model.analysis.selection[Dimension.PINS]


@pytest.mark.parametrize("view_type", [AnalyzeIOView, AnalyzeSpeedView])
@pytest.mark.parametrize("clipping", [False, True])
def test_peak_markers_keep_position_colour_and_tooltip_data(app, view_type, clipping):
    model = AppModel()
    view = view_type()
    AnalysisController(model, view)
    data, payload = gen_dummy_recording(0.05, 6, 4)
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    model.analysis.set_bounds(view.measurement_selector.analysis, (0.0, 3.0))
    model.analysis.set_option(DisplayOption.CLIPPING, clipping)
    # Zoom in far enough that clipping moves some markers to the row edge.
    model.analysis.set_zoom_position(ANALYSIS_ZOOM_STEPS)
    clipped = 0
    for show_min, show_max in ((True, True), (True, False), (False, True)):
        model.analysis.set_option(DisplayOption.MINIMUM, show_min)
        model.analysis.set_option(DisplayOption.MAXIMUM, show_max)
        shown = {"min": show_min, "max": show_max}
        clip = view.trace_clipping.clip_voltage
        if view_type is AnalyzeIOView:
            expected = [
                (kind, t, clip(v), v, m.response.number)
                for m in view._response_peaks
                for kind, (t, v) in m.extrema.items()
                if shown[kind]
            ]
        else:
            offsets = view.trace_panel.offsets
            expected = [
                (p.kind, p.time_s, clip(p.voltage_v) + offsets[p.rank], p.voltage_v, p.stimulus)
                for p in view._extrema
                if shown[p.kind]
            ]
        points = view.peak_markers.points()
        assert len(points) == len(expected) > 0
        for point, (kind, time_s, height, voltage, number) in zip(points, expected, strict=True):
            assert (point.pos().x(), point.pos().y()) == (time_s, height)
            assert point.brush().color().name() == ("#00ffff" if kind == "min" else "#ffa500")
            assert point.pen().color().name() == "#000000"
            assert point.data()["kind"] == ("minimum" if kind == "min" else "maximum")
            assert (point.data()["voltage_v"], point.data()["number"]) == (voltage, number)
            clipped += clip(voltage) != voltage
    assert (clipped > 0) == clipping
