"""Shared analysis choices are independent of any particular tab or recording."""

from math import isfinite
from types import MappingProxyType

from PySide6.QtCore import QObject, Signal

from app.feature.analysis.display_selection import parse_display_selection
from app.feature.analysis.stimulus_peaks import Measurement
from app.shared.constants import ANALYSIS_ZOOM_STEPS, DEFAULT_PIN_SPACING_MM
from app.shared.model_updates import Model, model_update

DEFAULT_MEASUREMENTS = {
    "io": Measurement.ABSOLUTE,
    "speed": Measurement.MAXIMUM,
    "tetanus": Measurement.MAXIMUM,
}


class AnalysisModel(Model):
    """Own shared display choices, including those of tabs that have not drawn yet."""

    selection_changed = Signal(str, str, object)
    option_changed = Signal(str, bool)
    pin_spacing_changed = Signal(float)
    zoom_changed = Signal(int)
    scale_changed = Signal()
    measurement_changed = Signal(str, object)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._selection = {"pins": "", "stimuli": ""}
        self._options = {
            "detection_bounds": True,
            "detection_lines": False,
            "stimulus_onsets": False,
            "minimum": True,
            "maximum": True,
            "clipping": False,
            "hover_cursor": True,
            "grid": False,
        }
        self._pin_spacing_mm = DEFAULT_PIN_SPACING_MM
        self._zoom_position = 0
        self._manual_scale_v: float | None = None
        self._measurements = DEFAULT_MEASUREMENTS.copy()

    def measurement(self, analysis: str) -> Measurement:
        return self._measurements[analysis]

    @model_update
    def set_measurement(self, analysis: str, measurement: Measurement) -> None:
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
    def selection(self) -> MappingProxyType[str, str]:
        return MappingProxyType(self._selection)

    @property
    def options(self) -> MappingProxyType[str, bool]:
        return MappingProxyType(self._options)

    @property
    def pin_spacing_mm(self) -> float:
        return self._pin_spacing_mm

    @model_update
    def select(self, dimension: str, text: str, *, origin: object = None) -> None:
        """Publish a validated range. Its editor already handles its own redraw."""
        if self._selection[dimension] != text:
            parse_display_selection(text, (), strict=False)
            self._selection[dimension] = text
            self.selection_changed.emit(dimension, text, origin)

    @model_update
    def set_option(self, name: str, enabled: bool) -> None:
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
