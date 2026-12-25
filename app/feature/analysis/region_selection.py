"""Shared peak-detection region validation, extrema, and plot guides."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QLabel, QLineEdit

from app.feature.analysis.analysis_settings import DetectionBounds
from app.feature.analysis.recording_layout import (
    StimulusResponse,
    StimulusWindow,
    stimulus_window_slice,
)
from app.shared.view_helpers import Blocker, active_plot_item, sync_vertical_guides


def create_peak_markers(
    plot: pg.PlotWidget, tooltip: Callable[[float, float, dict], str]
) -> pg.ScatterPlotItem:
    """Overlay extrema without letting marker positions or hover sizes affect zoom."""
    markers = pg.ScatterPlotItem(
        size=11,
        symbol="o",
        hoverable=True,
        hoverSize=15,
        hoverPen=pg.mkPen("k", width=2),
        tip=tooltip,
    )
    markers.setZValue(10)
    active_plot_item(plot).addItem(markers, ignoreBounds=True)
    return markers


_EXTREMUM_BRUSHES = {"min": pg.mkBrush("cyan"), "max": pg.mkBrush("orange")}
_EXTREMUM_PEN = pg.mkPen("k")


def set_extremum_markers(
    markers: pg.ScatterPlotItem,
    kinds: list[str],
    times_s: list[float],
    heights: list[float],
    data: list[dict],
) -> None:
    """Pass coordinate arrays, which pyqtgraph sets about twice as fast as per-spot dicts."""
    markers.setData(
        x=np.asarray(times_s, dtype=float),
        y=np.asarray(heights, dtype=float),
        brush=[_EXTREMUM_BRUSHES[kind] for kind in kinds],
        pen=_EXTREMUM_PEN,
        data=data,
    )


@dataclass(frozen=True)
class PinExtremum:
    rank: int
    pin: str
    stimulus: int
    kind: str
    time_s: float
    voltage_v: float


def measure_pin_extrema(
    responses: Iterable[tuple[StimulusResponse, str, int]],
    bounds_ms: tuple[float | None, float | None],
) -> list[PinExtremum]:
    """Measure extrema independently of marker visibility and pin offsets."""
    measurements = []
    windows: dict[int, tuple[np.ndarray, slice]] = {}
    for response, pin, rank in responses:
        # Stacked pins share the same stimulus timestamps. Test the bounds once.
        times = response.times_s
        cached = windows.get(response.number)
        if cached is None or cached[0] is not times:
            cached = times, stimulus_window_slice(times, bounds_ms, response.onset_s)
            windows[response.number] = cached
        for kind, (time_s, voltage_v) in response.extrema(cached[1]).items():
            measurements.append(
                PinExtremum(rank, pin, response.number, kind, time_s, voltage_v)
            )
    return measurements


def draw_pin_extrema(
    markers: pg.ScatterPlotItem,
    measurements: list[PinExtremum],
    offsets: list[float],
    *,
    show_min: bool,
    show_max: bool,
    display_voltage: Callable[[float], float],
) -> None:
    """Position visible markers while preserving the original tooltip values."""
    selected = {"min": show_min, "max": show_max}
    visible = [peak for peak in measurements if selected[peak.kind]]
    set_extremum_markers(
        markers,
        [peak.kind for peak in visible],
        [peak.time_s for peak in visible],
        [display_voltage(peak.voltage_v) + offsets[peak.rank] for peak in visible],
        [
            {
                "pin": peak.pin,
                "number": peak.stimulus,
                "kind": "minimum" if peak.kind == "min" else "maximum",
                "voltage_v": peak.voltage_v,
            }
            for peak in visible
        ],
    )


def parse_region_bound(text: str) -> float | None:
    """Parse a blank or finite, nonnegative millisecond bound."""
    if not text.strip():
        return None
    try:
        value = float(text.strip())
    except ValueError as exc:
        raise ValueError(
            "Detection bounds must be finite nonnegative milliseconds."
        ) from exc
    if not np.isfinite(value) or value < 0:
        raise ValueError("Detection bounds must be finite nonnegative milliseconds.")
    return value


class DetectionRegionEditor(QObject):
    """Own and validate the two shared detection-bound text fields."""

    bounds_edited = Signal(object)
    changed = Signal()

    def __init__(
        self, start_edit: QLineEdit, end_edit: QLineEdit, error_label: QLabel
    ) -> None:
        super().__init__(start_edit)
        self.start_edit = start_edit
        self.end_edit = end_edit
        self.error_label = error_label
        self._bounds_ms = DetectionBounds()
        self.guide_bounds_ms = self._bounds_ms
        start_edit.editingFinished.connect(self.apply)
        end_edit.editingFinished.connect(self.apply)

    @property
    def can_detect(self) -> bool:
        return self.guide_bounds_ms.can_detect

    @property
    def bounds_ms(self) -> DetectionBounds:
        """Return the last valid inclusive lower and upper bounds."""
        return self._bounds_ms

    @staticmethod
    def _read_bound(edit: QLineEdit, previous: float | None) -> float | None:
        """Keep the exact value when the other field is edited."""
        if previous is not None and not edit.isModified() and edit.text() == f"{previous:.3f}":
            return previous
        return parse_region_bound(edit.text())

    def apply(self) -> bool:
        """Publish validation changes so invalid edits also clear measured peaks."""
        self.guide_bounds_ms = DetectionBounds()
        try:
            lower = self._read_bound(self.start_edit, self._bounds_ms[0])
            upper = self._read_bound(self.end_edit, self._bounds_ms[1])
            # Reversed times still locate the arrows, but cannot define a measurement.
            self.guide_bounds_ms = DetectionBounds(lower, upper)
            if lower is not None and upper is not None and lower > upper:
                raise ValueError("Detection start must not exceed detection end.")
        except ValueError as exc:
            self.error_label.setText(str(exc))
            self.start_edit.setStyleSheet("color: #b00020")
            self.end_edit.setStyleSheet("color: #b00020")
            self.bounds_edited.emit(self.guide_bounds_ms)
            self.changed.emit()
            return False

        # A single bound can be displayed while the user sets the other one.
        self._bounds_ms = self.guide_bounds_ms
        self.error_label.clear()
        for edit, value in ((self.start_edit, lower), (self.end_edit, upper)):
            edit.setStyleSheet("")
            with Blocker(edit):
                edit.setText("" if value is None else f"{value:.3f}")

        self.bounds_edited.emit(self.guide_bounds_ms)
        self.changed.emit()
        return True

    def restore(self, bounds: tuple[float | None, float | None]) -> None:
        """Restore both fields before the recording is drawn, retaining full precision."""
        with Blocker(self, self.start_edit, self.end_edit):
            for edit, value in zip((self.start_edit, self.end_edit), bounds, strict=True):
                edit.setText("" if value is None else str(value))
                edit.setModified(True)
            self.apply()

    def set_bound_ms(self, side: str, value_ms: float) -> bool:
        """Set one bound from a plot click using round-trip sample precision."""
        if side == "start":
            edit = self.start_edit
        elif side == "end":
            edit = self.end_edit
        else:
            raise ValueError("Bound side must be 'start' or 'end'.")
        with Blocker(edit):
            edit.setText(str(value_ms))
            edit.setModified(True)
        return self.apply()

    def set_bound_from_click(
        self,
        event,
        view_box: pg.ViewBox,
        local_time_at: Callable[[float], float | None],
    ) -> None:
        """Set a bound from a plot click when the view maps it to a visible stimulus."""
        if event.button() != Qt.MouseButton.LeftButton:
            return

        position = event.scenePos()
        if not view_box.sceneBoundingRect().contains(position):
            return

        side = "end" if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else "start"
        # The full-recording and single-stimulus plots use different x coordinates.
        timestamp = float(view_box.mapSceneToView(position).x())
        local_time = local_time_at(timestamp)
        if local_time is not None:
            self.set_bound_ms(side, local_time * 1000)


def clear_region_guides(
    plot_widget: pg.PlotWidget, guides: dict[str, list[pg.InfiniteLine]]
) -> None:
    """Remove guide lines while preserving each list for legacy references."""
    for lines in guides.values():
        for line in lines:
            plot_widget.removeItem(line)
        lines.clear()


def draw_region_guides(
    plot_widget: pg.PlotWidget,
    guides: dict[str, list[pg.InfiniteLine]],
    responses: Sequence[StimulusResponse | StimulusWindow],
    bounds_ms: tuple[float | None, float | None],
    *,
    show_onsets: bool,
    show_markers: bool,
    show_lines: bool,
    sample_rate_hz: float,
    local_timeline: bool = False,
) -> None:
    """Draw onset lines and mark detection bounds at both edges of the trace plot."""
    lower_ms, upper_ms = bounds_ms
    reversed_bounds = lower_ms is not None and upper_ms is not None and lower_ms > upper_ms
    marker_color = "red" if reversed_bounds else "black"
    show_bounds = show_markers or show_lines
    boundary_style = Qt.PenStyle.DashLine if show_lines else Qt.PenStyle.NoPen
    settings = (
        ("start", 0.0, show_onsets, None),
        # The bar marks the boundary, so each triangle meets it at the tip.
        ("lower", lower_ms, show_bounds, ">|"),
        ("upper", upper_ms, show_bounds, "|<"),
    )
    for kind, bound_ms, visible, marker in settings:
        positions = []
        if visible and bound_ms is not None:
            for response in responses:
                if not response.times_s.size:
                    continue
                duration_ms = (response.duration_s or len(response.times_s) / sample_rate_hz) * 1000
                if bound_ms <= duration_ms:
                    start = 0.0 if local_timeline else response.onset_s
                    if start is None:
                        start = float(response.times_s[0])
                    positions.append(start + bound_ms / 1000)
        sync_vertical_guides(
            plot_widget,
            guides[kind],
            positions,
            color="#888888" if kind == "start" else marker_color,
            z_value=-10 if kind == "start" else 5,
            style=Qt.PenStyle.DotLine if kind == "start" else boundary_style,
            edge_marker=marker if show_markers else None,
        )
