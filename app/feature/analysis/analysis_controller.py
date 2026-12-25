"""Coordinate shared display choices and defer each tab's work as one update."""

from contextlib import nullcontext
from dataclasses import replace
from enum import Flag, auto
from functools import partial

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QTabWidget

from app.app_model import AppModel, Change
from app.feature.analysis.analysis_names import Analysis, Dimension, DisplayOption
from app.feature.analysis.analysis_settings import DetectionBounds
from app.feature.analysis.recording_view import RecordingView
from app.feature.analysis.vertical_scale import default_total_amplitude
from app.feature.filter.unsmoothed_recording import UnsmoothedRecording
from app.shared.deferred_tab_draw import DeferredTabDraw
from app.shared.view_helpers import Blocker


class DrawUpdate(Flag):
    RECORDING = auto()
    SAMPLES = auto()
    PINS = auto()
    STIMULI = auto()
    SELECTION = PINS | STIMULI
    BOUNDS = auto()
    MARKERS = auto()
    GUIDES = auto()
    CLIPPING = auto()
    SAVE_DETAILS = auto()
    ZOOM = auto()
    DISPLAY = auto()
    UNSMOOTHED = auto()


# What to redraw when a shared display choice changes.
OPTION_UPDATES = {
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


class AnalysisSession:
    """Share one layout and the user's display choices across recording tabs."""

    def __init__(self, model: AppModel):
        self.model = model
        self._controllers: list[AnalysisController] = []
        self._automatic_scale_v: float | None = None

        self._unsmoothed: UnsmoothedRecording | None = None
        model.state_changed.connect(self._model_changed)
        model.analysis.selection_changed.connect(self._selection_changed)
        model.analysis.option_changed.connect(self._option_changed)

    @property
    def automatic_scale_v(self) -> float | None:
        """Share one fitted half-span across tabs, independent of later filtering."""
        if self._automatic_scale_v is None:
            data = self.model.raw_data_df
            if data is None or data.empty:
                return None
            channels = (data[key].to_numpy(dtype=float) for key in data if key != "t_(s)")
            self._automatic_scale_v = default_total_amplitude(channels, 1) / 2
        return self._automatic_scale_v

    def unsmoothed_recording(self) -> UnsmoothedRecording | None:
        """Share corrected channels across tabs and changes to smoothing strength."""
        config = self.model.applied_filter_config
        if (
            not self.model.analysis.options[DisplayOption.UNSMOOTHED]
            or config is None
            or config.smoothing_method is None
        ):
            self._discard_overlay()
            return None

        correction = replace(
            config, gaussian_sigma_ms=0, low_pass_cutoff_hz=0, subtract_smoothed=False
        )
        if self._unsmoothed is None or self._unsmoothed.config != correction:
            raw = self.model.raw_data_df
            if raw is None:
                return None
            self._discard_overlay()
            self._unsmoothed = UnsmoothedRecording(
                raw, correction, self.model.recording_rate_hz, self.model
            )
            self._unsmoothed.ready.connect(self._overlay_ready)
        return self._unsmoothed

    def _discard_overlay(self) -> None:
        if self._unsmoothed is not None:
            self._unsmoothed.discard()
            self._unsmoothed = None

    def _overlay_ready(self, source: UnsmoothedRecording) -> None:
        """Defer hidden tabs and leave already rendered channels alone."""
        if source is self._unsmoothed:
            for controller in self._controllers:
                stack = controller.view.trace_panel.stack
                if stack.source is source and not stack.overlays:
                    controller.request(DrawUpdate.UNSMOOTHED)

    def _model_changed(self, changes: Change) -> None:
        if changes & Change.RECORDING:
            self._automatic_scale_v = None

        if changes & (Change.RECORDING | Change.LAYOUT):
            self._discard_overlay()
            update = DrawUpdate.RECORDING
        elif changes & Change.SAMPLES:
            update = DrawUpdate.SAMPLES
        elif changes & Change.SAVE_DETAILS:
            for controller in self._controllers:
                if controller.view.shows_recording_metadata:
                    controller.request(DrawUpdate.SAVE_DETAILS)
            return
        else:
            return

        for controller in self._controllers:
            if changes & Change.ANALYSIS:
                controller.restore_analysis()
            controller.request(update)

    def register(self, controller: "AnalysisController") -> None:
        self._controllers.append(controller)
        view = controller.view
        analysis = self.model.analysis
        slider = view.vertical_zoom.slider
        with Blocker(slider):
            slider.setValue(analysis.zoom_position)
        slider.valueChanged.connect(analysis.set_zoom_position)
        analysis.zoom_changed.connect(controller.sync_zoom)
        analysis.scale_changed.connect(partial(controller.request, DrawUpdate.ZOOM))

        view.display_selection_changed.connect(
            partial(analysis.select, origin=controller)
        )
        controller.restore_analysis()

        selector, editor = view.measurement_selector, view.region_editor
        if selector is not None and editor is not None:
            selector.bind(analysis)
            analysis.bounds_changed.connect(controller.sync_bounds)
            editor.bounds_edited.connect(partial(analysis.set_bounds, selector.analysis))

        analysis.pin_spacing_changed.connect(view.set_pin_spacing)
        view.set_pin_spacing(analysis.pin_spacing_mm)

        for name, (action, _) in controller.options.items():
            action.toggled.connect(partial(analysis.set_option, name))

    def _selection_changed(self, dimension: Dimension, text: str, origin: object) -> None:
        """Update the other editors now, deferring only their expensive drawings."""
        for controller in self._controllers:
            if controller is not origin:
                controller.view.set_shared_selection(dimension, text)
                controller.request(
                    DrawUpdate.PINS if dimension == Dimension.PINS else DrawUpdate.STIMULI
                )

    def _option_changed(self, name: DisplayOption, enabled: bool) -> None:
        if name == DisplayOption.UNSMOOTHED and not enabled:
            self._discard_overlay()
        for controller in self._controllers:
            if name in controller.options:
                action, update = controller.options[name]
                if update == DrawUpdate.UNSMOOTHED or action.isChecked() != enabled:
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

        self.options: dict[DisplayOption, tuple[QAction, DrawUpdate]] = {
            name: (action, OPTION_UPDATES[name])
            for name, action in view.display_actions().items()
        }

        # Each page has one activation callback, regardless of its number of options.
        page = view.parentWidget() if tabs is not None else None
        self._draw = DeferredTabDraw(self._render, page, tabs)
        self.session.register(self)
        self.request(DrawUpdate.RECORDING)

    def restore_analysis(self) -> None:
        """Synchronize editors immediately and defer plotting until tab activation."""
        view = self.view
        analysis = self.session.model.analysis
        for dimension, text in analysis.selection.items():
            view.set_shared_selection(dimension, text)
        selector, editor = view.measurement_selector, view.region_editor
        if selector is not None and editor is not None:
            name = selector.analysis
            selector.restore(analysis.measurement(name), analysis.threshold(name))
            editor.restore(analysis.bounds(name))

    def sync_bounds(self, analysis: Analysis, bounds: DetectionBounds) -> None:
        """Reflect external changes without echoing the originating editor's edit."""
        selector, editor = self.view.measurement_selector, self.view.region_editor
        if selector is None or editor is None or selector.analysis != analysis:
            return

        if editor.guide_bounds_ms != bounds:
            editor.restore(bounds)
            self.request(DrawUpdate.BOUNDS | DrawUpdate.GUIDES)

    def sync_zoom(self, position: int) -> None:
        """Mirror the slider immediately and defer hidden plots until activation."""
        slider = self.view.vertical_zoom.slider
        if slider.value() == position:
            return

        with Blocker(slider):
            slider.setValue(position)
        self.request(DrawUpdate.ZOOM)

    def request(self, update: DrawUpdate) -> None:
        self._pending |= update
        self._draw.request()

    def _render(self) -> None:
        pending, self._pending = self._pending, DrawUpdate(0)
        full = pending & (
            DrawUpdate.RECORDING | DrawUpdate.SAMPLES | DrawUpdate.SELECTION
        )
        view = self.view

        options = self.session.model.analysis.options
        # Synchronize display choices before measuring or drawing the new samples.
        for name, (action, update) in self.options.items():
            if action.isChecked() == options[name]:
                continue
            if update == DrawUpdate.DISPLAY:
                # The overlay slots only update the plot, without rebuilding traces.
                action.setChecked(options[name])
            elif update != DrawUpdate.CLIPPING:
                with Blocker(action):
                    action.setChecked(options[name])

        clipping = view.trace_clipping
        enabled = options[DisplayOption.CLIPPING]
        clip_changed = clipping.action.isChecked() != enabled
        if clip_changed:
            # A full redraw replaces every trace. Skip clipping the outgoing samples.
            with Blocker(clipping) if full else nullcontext():
                clipping.action.setChecked(enabled)

        # A filter refresh reuses the layout, so a deferred save still needs
        # its text update. A full refit already refreshes that text in set_data.
        model = self.session.model
        if pending & (DrawUpdate.RECORDING | DrawUpdate.ZOOM):
            view.trace_panel.scale_v = model.analysis.manual_scale_v or self.session.automatic_scale_v

        refit = pending & (DrawUpdate.RECORDING | DrawUpdate.SELECTION)
        if (
            view.shows_recording_metadata
            and pending & DrawUpdate.SAVE_DETAILS
            and not refit
        ):
            view.set_recording_metadata(model.recording_metadata)

        # A refit already uses the new slider position. A filter-only update
        # preserves the viewport, so it still needs the pending vertical change.
        if pending & DrawUpdate.ZOOM and not refit:
            view.trace_panel.update_vertical_scale()

        if full or pending & DrawUpdate.UNSMOOTHED:
            stack = view.trace_panel.stack
            stack.source = self.session.unsmoothed_recording()
            if not full:
                stack.refresh_overlays()

        if full:
            if view.focus_dimension is not None:
                view.set_focus(model.analysis.focus(view.focus_dimension))
            # The layout carries the typed recording facts. Only a metadata table needs a copy.
            view.set_data(
                model.filtered_data_df,
                model.recording_metadata if view.shows_recording_metadata else None,
                model.recording_setup,
                layout=model.recording_layout(),
                preserve_range=not refit,
                preserve_x=bool(pending & DrawUpdate.PINS)
                and not (pending & (DrawUpdate.STIMULI | DrawUpdate.RECORDING)),
                refit_amplitude=bool(pending & DrawUpdate.RECORDING),
            )
            return

        if pending & DrawUpdate.GUIDES:
            view.update_guides()
        # Changing clipping already moves the markers to their displayed positions.
        if pending & DrawUpdate.BOUNDS:
            view.refresh_measurements()
        elif pending & DrawUpdate.MARKERS and not clip_changed:
            view.update_peak_markers()
