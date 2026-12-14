"""Coordinate shared display choices and defer each tab's work as one update."""

from contextlib import nullcontext
from enum import Flag, auto
from functools import partial

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QTabWidget

from app.app_model import AppModel
from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.preview_view import PreviewView
from app.feature.analysis.recording_layout import RecordingLayout
from app.shared.deferred_tab_draw import DeferredTabDraw
from app.shared.view_helpers import Blocker

RecordingView = PreviewView | AnalyzeIOView | AnalyzeSpeedView | AnalyzeTetanusView


class DrawUpdate(Flag):
    RECORDING = auto()
    SAMPLES = auto()
    SELECTION = auto()
    MARKERS = auto()
    GUIDES = auto()
    CLIPPING = auto()


class AnalysisSession:
    """Share one layout and the user's display choices across recording tabs."""

    def __init__(self, model: AppModel):
        self.model = model
        self._layout: RecordingLayout | None = None
        self._schema: tuple[int, tuple] | None = None
        self._controllers: list[AnalysisController] = []
        self._selection: dict[str, str] = {}
        self.options: dict[str, bool] = {}

        model.recording_changed.connect(self._recording_changed)
        model.recording_layout_changed.connect(self._recording_changed)
        model.filtered_data_changed.connect(self._samples_changed)

    def _recording_changed(self) -> None:
        self._layout = None
        for controller in self._controllers:
            controller.request(DrawUpdate.RECORDING)

    def _samples_changed(self) -> None:
        for controller in self._controllers:
            controller.request(DrawUpdate.SAMPLES)

    def recording_layout(self) -> RecordingLayout:
        """Share the layout until the recording, metadata or channel set changes."""
        data = self.model.filtered_data_df
        schema = (len(data), tuple(data.columns)) if data is not None else None
        if self._layout is None or self._schema != schema:
            self._layout = RecordingLayout.from_recording(
                data, self.model.experiment_metadata, self.model.experiment_config
            )
            self._schema = schema
        return self._layout

    def register(self, controller: "AnalysisController") -> None:
        self._controllers.append(controller)
        view = controller.view
        view.display_selection_changed.connect(partial(self._select, controller))
        for dimension, text in self._selection.items():
            view.set_shared_selection(dimension, text)

        for name, (action, update) in controller.options.items():
            self.options.setdefault(name, action.isChecked())
            action.toggled.connect(partial(self._toggle, controller, name, update))

    def _select(self, source: "AnalysisController", dimension: str, text: str) -> None:
        """Mirror text immediately so a hidden editor always has the latest selection."""
        self._selection[dimension] = text
        for controller in self._controllers:
            if controller is not source:
                controller.view.set_shared_selection(dimension, text)
                controller.request_selection_draw()

    def _toggle(
        self, source: "AnalysisController", name: str, update: DrawUpdate, enabled: bool
    ) -> None:
        if self.options[name] == enabled:
            return

        self.options[name] = enabled
        for controller in self._controllers:
            if controller is not source and name in controller.options:
                controller.request(update)


class AnalysisController:
    """Render the latest recording, selection and overlays together on activation."""

    def __init__(
        self,
        source: AppModel | AnalysisSession,
        view: RecordingView,
        *,
        tabs: QTabWidget | None = None,
    ):
        self.view = view
        self.session = (
            source if isinstance(source, AnalysisSession) else AnalysisSession(source)
        )
        self._pending = DrawUpdate(0)

        self.options: dict[str, tuple[QAction, DrawUpdate]] = {}
        if isinstance(view, PreviewView):
            self.options["stimulus_onsets"] = (
                view.show_stimulus_onsets,
                DrawUpdate.GUIDES,
            )
        else:
            options = view.display_options
            self.options.update(
                detection_bounds=(options.detection_bounds, DrawUpdate.GUIDES),
                stimulus_onsets=(options.stimulus_onsets, DrawUpdate.GUIDES),
                minimum=(options.minimum, DrawUpdate.MARKERS),
                maximum=(options.maximum, DrawUpdate.MARKERS),
            )
        self.options["clipping"] = (view.trace_clipping.action, DrawUpdate.CLIPPING)

        # Each page has one activation callback, regardless of its number of options.
        page = view.parentWidget() if tabs is not None else None
        self._draw = DeferredTabDraw(self._render, page, tabs)
        self.session.register(self)
        self.request(DrawUpdate.RECORDING)

    def request_selection_draw(self) -> None:
        self.request(DrawUpdate.SELECTION)

    def request(self, update: DrawUpdate) -> None:
        self._pending |= update
        self._draw.request()

    def _render(self) -> None:
        pending, self._pending = self._pending, DrawUpdate(0)
        full = pending & (
            DrawUpdate.RECORDING | DrawUpdate.SAMPLES | DrawUpdate.SELECTION
        )
        view = self.view

        # Synchronize actions silently before measuring or drawing the new samples.
        for name, (action, update) in self.options.items():
            if (
                update != DrawUpdate.CLIPPING
                and action.isChecked() != self.session.options[name]
            ):
                with Blocker(action):
                    action.setChecked(self.session.options[name])

        clipping = view.trace_clipping
        enabled = self.session.options["clipping"]
        clip_changed = clipping.action.isChecked() != enabled
        if clip_changed:
            # A full redraw replaces every trace. Skip clipping the outgoing samples.
            with Blocker(clipping) if full else nullcontext():
                clipping.action.setChecked(enabled)

        if full:
            model = self.session.model
            refit = pending & (DrawUpdate.RECORDING | DrawUpdate.SELECTION)
            view.set_data(
                model.filtered_data_df,
                model.experiment_metadata,
                model.experiment_config,
                layout=self.session.recording_layout(),
                preserve_range=not refit,
                refit_amplitude=bool(pending & DrawUpdate.RECORDING),
            )
            return

        if isinstance(view, PreviewView):
            if pending & DrawUpdate.GUIDES:
                view.update_stimulus_onsets()
        else:
            if pending & DrawUpdate.GUIDES:
                view.update_guide_lines()
            # Changing clipping already moves the markers to their displayed positions.
            if pending & DrawUpdate.MARKERS and not clip_changed:
                view.update_peak_markers()
