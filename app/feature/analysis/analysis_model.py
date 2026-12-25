"""Shared analysis choices are independent of any particular tab or recording."""

from math import isfinite
from types import MappingProxyType

from PySide6.QtCore import QObject, Signal

from app.feature.analysis.analysis_names import Analysis, Dimension, DisplayOption
from app.feature.analysis.analysis_settings import (
    DEFAULT_MEASUREMENTS,
    AnalysisSettings,
    DetectionBounds,
    DetectionSettings,
    Threshold,
)
from app.feature.analysis.display_selection import (
    focused_display_id,
    parse_display_selection,
)
from app.feature.analysis.stimulus_peaks import Measurement
from app.feature.filter.filter_config import FilterConfig
from app.shared.constants import ANALYSIS_ZOOM_STEPS, DEFAULT_PIN_SPACING_MM
from app.shared.model_updates import Model, model_update


class AnalysisModel(Model):
    """Own shared display choices, including those of tabs that have not drawn yet."""

    selection_changed = Signal(str, str, object)
    option_changed = Signal(str, bool)
    pin_spacing_changed = Signal(float)
    zoom_changed = Signal(int)
    scale_changed = Signal()
    bounds_changed = Signal(str, object)
    measurement_changed = Signal(str, object)
    threshold_changed = Signal(str, object)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._selection = {Dimension.PINS: "", Dimension.STIMULI: ""}
        self._available: dict[Dimension, tuple[int, ...] | range] = {Dimension.PINS: (), Dimension.STIMULI: ()}
        self._focus: dict[Dimension, int | None] = {Dimension.PINS: None, Dimension.STIMULI: None}
        self._options = {
            DisplayOption.DETECTION_BOUNDS: True,
            DisplayOption.DETECTION_LINES: False,
            DisplayOption.STIMULUS_ONSETS: False,
            DisplayOption.MINIMUM: True,
            DisplayOption.MAXIMUM: True,
            DisplayOption.CLIPPING: False,
            DisplayOption.HOVER_CURSOR: True,
            DisplayOption.GRID: False,
            DisplayOption.UNSMOOTHED: False,
        }
        self._pin_spacing_mm = DEFAULT_PIN_SPACING_MM
        self._zoom_position = 0
        self._manual_scale_v: float | None = None
        self._measurements = DEFAULT_MEASUREMENTS.copy()
        self._thresholds = {name: Threshold() for name in DEFAULT_MEASUREMENTS}
        self._bounds = {name: DetectionBounds() for name in DEFAULT_MEASUREMENTS}

    def set_available(self, pins: tuple[int, ...], stimulus_count: int) -> None:
        """Resolve saved focus before the parent publishes the new recording."""
        self._available = {Dimension.PINS: pins, Dimension.STIMULI: range(1, stimulus_count + 1)}
        for dimension, text in self._selection.items():
            self._focus[dimension] = focused_display_id(
                text, self._available[dimension], self._focus[dimension]
            )

    def focus(self, dimension: Dimension) -> int | None:
        return self._focus[dimension]

    @model_update
    def set_bounds(
        self, analysis: Analysis, bounds: tuple[float | None, float | None]
    ) -> None:
        value = DetectionBounds(*bounds)
        if self._bounds[analysis] != value:
            value.validate()
            self._bounds[analysis] = value
            self.bounds_changed.emit(analysis, value)

    def snapshot(self, filters: FilterConfig) -> AnalysisSettings:
        return AnalysisSettings(
            filters,
            self._selection[Dimension.PINS],
            self._selection[Dimension.STIMULI],
            {
                name: DetectionSettings(mode, *self._bounds[name], threshold=self._thresholds[name])
                for name, mode in self._measurements.items()
            },
            focused_pin=self.focus(Dimension.PINS),
            focused_stimulus=self.focus(Dimension.STIMULI),
        )

    def restore(self, settings: AnalysisSettings) -> None:
        """Stage analysis choices for the parent model's single recording notification."""
        self._selection = {Dimension.PINS: settings.pins, Dimension.STIMULI: settings.stimuli}
        self._focus = {Dimension.PINS: settings.focused_pin, Dimension.STIMULI: settings.focused_stimulus}
        for name, item in settings.detection.items():
            self._measurements[name] = item.measurement
            self._thresholds[name] = item.threshold
            self._bounds[name] = DetectionBounds(item.start_ms, item.end_ms)

    def bounds(self, analysis: Analysis) -> DetectionBounds:
        return self._bounds[analysis]

    def measurement(self, analysis: Analysis) -> Measurement:
        return self._measurements[analysis]

    def threshold(self, analysis: Analysis) -> Threshold:
        return self._thresholds[analysis]

    @model_update
    def set_threshold(self, analysis: Analysis, threshold: Threshold) -> None:
        if self._thresholds[analysis] != threshold:
            self._thresholds[analysis] = threshold
            self.threshold_changed.emit(analysis, threshold)

    @model_update
    def set_measurement(self, analysis: Analysis, measurement: Measurement) -> None:
        """Keep each analysis's measurement independent of shared display choices."""
        if self._measurements[analysis] != measurement:
            self._measurements[analysis] = measurement
            self.measurement_changed.emit(analysis, measurement)

    @property
    def manual_scale_v(self) -> float | None:
        """Return the per-pin voltage at 1×, or None for automatic fitting."""
        return self._manual_scale_v

    @model_update
    def set_manual_scale(self, voltage: float | None) -> None:
        if voltage is not None and (not isfinite(voltage) or voltage <= 0):
            raise ValueError("Analysis scale must be positive and finite.")
        if voltage != self._manual_scale_v:
            self._manual_scale_v = voltage
            self.scale_changed.emit()

    @property
    def zoom_position(self) -> int:
        return self._zoom_position

    @model_update
    def set_zoom_position(self, position: int) -> None:
        """Share magnification while each plot retains its own fitted voltage span."""
        if not 0 <= position <= ANALYSIS_ZOOM_STEPS:
            raise ValueError("Invalid vertical zoom position.")
        if position != self._zoom_position:
            self._zoom_position = position
            self.zoom_changed.emit(position)

    @property
    def selection(self) -> MappingProxyType[Dimension, str]:
        return MappingProxyType(self._selection)

    @property
    def options(self) -> MappingProxyType[DisplayOption, bool]:
        return MappingProxyType(self._options)

    @property
    def pin_spacing_mm(self) -> float:
        return self._pin_spacing_mm

    @model_update
    def select(self, dimension: Dimension, text: str, *, origin: object = None) -> None:
        """Publish a validated range. Its editor already handles its own redraw."""
        if self._selection[dimension] != text:
            parse_display_selection(text, (), strict=False)
            self._focus[dimension] = focused_display_id(
                text, self._available[dimension], self._focus[dimension]
            )
            self._selection[dimension] = text
            self.selection_changed.emit(dimension, text, origin)

    @model_update
    def set_option(self, name: DisplayOption, enabled: bool) -> None:
        if self._options[name] != enabled:
            self._options[name] = enabled
            self.option_changed.emit(name, enabled)

    @model_update
    def set_pin_spacing(self, spacing_mm: float) -> None:
        if not isfinite(spacing_mm) or spacing_mm <= 0:
            raise ValueError("Pin spacing must be positive and finite.")
        if self._pin_spacing_mm != spacing_mm:
            self._pin_spacing_mm = spacing_mm
            self.pin_spacing_changed.emit(spacing_mm)
