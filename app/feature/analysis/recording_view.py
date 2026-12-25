"""The interface the analysis controller uses for every recording tab."""

from typing import TYPE_CHECKING

import pandas as pd
from PySide6.QtCore import Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from app.feature.analysis.analysis_names import Dimension, DisplayOption
from app.feature.analysis.recording_layout import RecordingLayout
from app.shared.recorded_setup import RecordedSetup

if TYPE_CHECKING:
    from app.feature.analysis.measurement_selector import MeasurementSelector
    from app.feature.analysis.region_selection import DetectionRegionEditor
    from app.feature.analysis.trace_panel import AnalysisTracePanel


class RecordingView(QWidget):
    """A tab that draws the recording. Optional parts default to doing nothing.

    Subclasses create trace_panel and implement set_data and set_shared_selection.
    Tabs that measure peaks also set measurement_selector and region_editor.
    """

    # Emits the Dimension and the edited selection text.
    display_selection_changed = Signal(str, str)

    trace_panel: "AnalysisTracePanel"
    # The shared selection whose focus this tab follows, such as the visible pin.
    focus_dimension: Dimension | None = None
    measurement_selector: "MeasurementSelector | None" = None
    region_editor: "DetectionRegionEditor | None" = None
    # Whether set_recording_metadata displays anything.
    shows_recording_metadata = False

    def tab_actions(self) -> dict[DisplayOption, QAction]:
        """Return the display choices specific to this tab."""
        return {}

    def display_actions(self) -> dict[DisplayOption, QAction]:
        """Return every shared display choice, in View menu order."""
        panel = self.trace_panel
        return {
            **self.tab_actions(),
            DisplayOption.CLIPPING: panel.clipping.action,
            DisplayOption.HOVER_CURSOR: panel.show_cursor,
            DisplayOption.GRID: panel.show_grid,
            DisplayOption.UNSMOOTHED: panel.show_unsmoothed,
        }

    def set_data(
        self,
        data: pd.DataFrame | None,
        metadata: dict | None = None,
        setup: RecordedSetup | dict | None = None,
        *,
        preserve_range: bool = False,
        preserve_x: bool = False,
        refit_amplitude: bool = True,
        layout: RecordingLayout | None = None,
    ) -> None:
        raise NotImplementedError

    def set_shared_selection(self, dimension: str, text: str) -> None:
        raise NotImplementedError

    def set_focus(self, number: int | None) -> None:
        """Show this pin or stimulus number of focus_dimension on the next set_data."""

    def set_recording_metadata(self, metadata: dict) -> None:
        """Display new save details without redrawing the traces."""

    def set_pin_spacing(self, spacing_mm: float) -> None:
        """Use the preferred pin spacing for recordings that did not save one."""

    def update_guides(self) -> None:
        """Redraw guide lines after a display choice or bound changes."""

    def update_peak_markers(self) -> None:
        """Redraw the measured peaks after a marker choice changes."""

    def refresh_measurements(self) -> None:
        """Remeasure the peaks after the detection bounds change."""
