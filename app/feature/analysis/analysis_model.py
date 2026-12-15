"""Shared analysis choices are independent of any particular tab or recording."""

from math import isfinite
from types import MappingProxyType

from PySide6.QtCore import QObject, Signal

from app.feature.analysis.display_selection import parse_display_selection
from app.shared.constants import DEFAULT_PIN_SPACING_MM
from app.shared.model_updates import Model, model_update


class AnalysisModel(Model):
    """Own shared display choices, including those of tabs that have not drawn yet."""

    selection_changed = Signal(str, str, object)
    option_changed = Signal(str, bool)
    pin_spacing_changed = Signal(float)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._selection = {"pins": "", "stimuli": ""}
        self._options = {
            "detection_bounds": True,
            "stimulus_onsets": True,
            "minimum": True,
            "maximum": True,
            "clipping": False,
        }
        self._pin_spacing_mm = DEFAULT_PIN_SPACING_MM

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
