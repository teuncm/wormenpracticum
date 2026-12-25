import json
from datetime import datetime
from functools import partial
from math import ceil

import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QSizeF, Qt
from PySide6.QtGui import QAction

from app.feature.analysis.analysis_names import Dimension, DisplayOption
from app.feature.analysis.display_selection import (
    selected_stimulus_slices,
    slice_stimulus_trace,
)
from app.feature.analysis.range_selection_editor import (
    RangeSelectionEditor,
    bind_range_errors,
    insert_selection_form,
)
from app.feature.analysis.recording_layout import RecordingLayout
from app.feature.analysis.recording_view import RecordingView
from app.feature.analysis.trace_panel import AnalysisTracePanel
from app.shared.formatting import format_sample_rate
from app.shared.recorded_setup import RecordedSetup
from app.shared.recording_metadata import recording_duration_s
from app.shared.view_helpers import (
    plot_scene,
    set_optional_text,
    setup_ui_custom,
    sync_vertical_guides,
)
from app.ui.generated.preview_window import Ui_PreviewWindow


class PreviewView(RecordingView):
    """Preview filtered recording traces on their original timeline."""

    shows_recording_metadata = True

    def __init__(self):
        super().__init__()

        self.ui = Ui_PreviewWindow()
        self.ui.setupUi(self)
        self.show_stimulus_onsets = QAction("Show stimulus onsets", self)
        self.show_stimulus_onsets.setCheckable(True)
        self.show_all_metadata = QAction("Show all metadata", self)
        self.show_all_metadata.setCheckable(True)

        setup_ui_custom(self)
        self.trace_panel = AnalysisTracePanel(self)
        self.plot_widget = self.trace_panel.plot
        self.vertical_zoom = self.trace_panel.zoom
        self.trace_clipping = self.trace_panel.clipping
        self.ui.rightLayout.addWidget(self.trace_panel.frame)
        self.plot_widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plot_widget.installEventFilter(self)
        self._plot_scene = plot_scene(self.plot_widget)
        self._plot_scene.installEventFilter(self)
        self.curves = self.trace_panel.stack.curves
        self.pin_labels = self.trace_panel.stack.labels
        self.onset_lines: list[pg.InfiniteLine] = []
        self._layout: RecordingLayout | None = None
        self._data = None
        self._channels = []
        self._stimulus_ids = range(0)
        self._sample_interval_s = 0.0
        self._recording_metadata: dict = {}
        self._physical_pins = {}
        insert_selection_form(self.ui.leftLayout, self.ui.pinsLineEdit, self.ui.stimuliLineEdit)
        self._pin_selection = RangeSelectionEditor(self.ui.pinsLineEdit)
        self._stimulus_selection = RangeSelectionEditor(self.ui.stimuliLineEdit)
        bind_range_errors(
            self.ui.selectionErrorLabel, self._pin_selection, self._stimulus_selection,
            hide_when_empty=True,
        )
        self._pin_selection.changed.connect(partial(self._selection_changed, Dimension.PINS))
        self._stimulus_selection.changed.connect(partial(self._selection_changed, Dimension.STIMULI))
        self.show_all_metadata.toggled.connect(self._render_metadata)
        document = self.ui.recordingMetadataTextEdit.document()
        document.documentLayout().documentSizeChanged.connect(self._fit_metadata_height)
        self.show_stimulus_onsets.toggled.connect(self.update_guides)
        self.set_data(None)

    def tab_actions(self) -> dict[DisplayOption, QAction]:
        return {DisplayOption.STIMULUS_ONSETS: self.show_stimulus_onsets}

    def eventFilter(self, watched, event) -> bool:
        """Block plot keyboard navigation without affecting the input controls."""
        if event.type() == QEvent.Type.KeyPress and (
            watched is self.plot_widget or watched is self._plot_scene
        ):
            return True
        return super().eventFilter(watched, event)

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
        """Replace the recording and use saved sample boundaries for display."""
        self._data = data
        metadata = metadata or {}
        layout = layout or RecordingLayout.from_recording(data, metadata, setup)
        if layout is self._layout and preserve_range:
            self.plot_recording(preserve_range=True)
            return

        self._layout = layout
        self.set_recording_metadata(metadata if data is not None else {})
        self._channels = layout.ordered_channels
        self._physical_pins = layout.pin_numbers
        self._stimulus_ids = range(1, layout.count + 1)
        self._sample_interval_s = 1 / layout.rate if layout.rate else 0.0

        self.trace_panel.configure_recording(
            data, layout.sample_rate_hz, self._channels,
            refit_amplitude=refit_amplitude, preserve_range=preserve_range,
        )

        self._pin_selection.set_available(self._physical_pins.values())
        self._stimulus_selection.set_available(self._stimulus_ids)
        self.plot_recording(preserve_x=preserve_x, preserve_range=preserve_range)

    def set_recording_metadata(self, metadata: dict) -> None:
        """Display available recording details without rebuilding the plot."""
        self._recording_metadata = metadata.copy()
        if self._data is not None and not metadata.get("recording_file"):
            self._recording_metadata["recording_file"] = "Unsaved recording"

        if self._data is not None and self._layout is not None:
            pair = self._layout.stimulation_pair
            if pair:
                protocol = self._layout.setup.protocol
                negative = "0 V" if protocol.hold_negative_at_zero else "−"
                self._recording_metadata["stimulated_pins"] = f"{pair[0]} (+), {pair[1]} ({negative})"

            # Include every measured pin even when only a subset is on display.
            if self._layout.physical_pins:
                self._recording_metadata["measured_pins"] = ", ".join(
                    str(pin) for pin in sorted(self._layout.physical_pins)
                )

        if "sample_rate_hz" in metadata and "duration_s" not in metadata:
            sample_count = metadata.get("total_samples")
            if sample_count is None and self._data is not None:
                sample_count = len(self._data)
            if sample_count is not None:
                self._recording_metadata["duration_s"] = recording_duration_s(
                    sample_count, metadata["sample_rate_hz"]
                )

        self._render_metadata()

    def _fit_metadata_height(self, size: QSizeF) -> None:
        """Fit wrapped text while allowing the field to scroll in shorter windows."""
        editor = self.ui.recordingMetadataTextEdit
        editor.setMaximumHeight(ceil(size.height()) + 2 * editor.frameWidth())

    def _render_metadata(self) -> None:
        """Show the essentials by default and keep the original fields available."""
        metadata = self._recording_metadata
        summary_fields = {
            "recording_file": "File",
            "recorded_at": "Recording datetime",
            "recorded_by": "Recorded by",
            "device_name": "Device",
            "sample_rate_hz": "Sample rate",
            "duration_s": "Total duration",
            "stimulus_count": "Stimuli",
            "stimulated_pins": "Stimulated pins",
            "measured_pins": "Measured pins",
        }
        detail_fields = {
            "data_file": "Raw data",
            "metadata_file": "Metadata file",
            "samples_per_stimulus": "Samples per stimulus",
            "stimulation_rate_hz": "Stimulation rate",
            "output_samples_per_stimulus": "Output samples per stimulus",
            "total_samples": "Samples",
            "column_to_pin": "Pin channels",
            "saved_by": "Saved by",
            "software_version": "Software version",
            "pin_spacing_mm": "Pin spacing (mm)",
            "stimulus_peak_voltages_v": "Stimulus peak voltages (V)",
            "simulation": "Simulation",
        }
        # Older files only identify the user who last saved the recording.
        if not metadata.get("recorded_by"):
            summary_fields["saved_by"] = "Saved by"

        expanded = self.show_all_metadata.isChecked()
        labels = summary_fields | detail_fields
        keys = dict.fromkeys((*labels, *metadata)) if expanded else summary_fields
        # Keep the file timestamp in the archive, separate from the recording time.
        keys.pop("saved_at", None)
        lines = []
        for key in keys:
            if key not in metadata and key != "recorded_at":
                continue
            value = metadata.get(key)
            if value is None:
                # The file save time cannot establish when the recording ran.
                if not expanded and key != "recorded_at":
                    continue
                value = "Unknown"
            elif key == "recorded_at" and isinstance(value, str) and not expanded:
                try:
                    value = datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    # Keep non-ISO timestamps from older files readable.
                    pass
            elif key in ("sample_rate_hz", "stimulation_rate_hz") and isinstance(value, (int, float)):
                value = format_sample_rate(value)
            elif key == "duration_s" and isinstance(value, (int, float)):
                value = f"{value:g} s"
            elif isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            lines.append(f"{labels.get(key, key)} · {value}")

        editor = self.ui.recordingMetadataTextEdit
        summary = "\n".join(lines) if metadata else "No data loaded yet."
        if editor.toPlainText() != summary:
            editor.setPlainText(summary)

    def _selection_changed(self, dimension: str, text: str) -> None:
        self.display_selection_changed.emit(dimension, text)
        self.plot_recording(preserve_x=dimension == Dimension.PINS)

    def set_shared_selection(self, dimension: str, text: str) -> None:
        """Receive a selection without emitting another selection change."""
        editor = self._pin_selection if dimension == Dimension.PINS else self._stimulus_selection
        editor.receive(text)

    def plot_recording(
        self, preserve_x: bool = False, *, preserve_range: bool = False
    ) -> None:
        """Plot selected pins and stimulus segments on the original timeline."""
        displayed_pins = set(self._pin_selection.selected())
        displayed_stimuli = self._stimulus_selection.selected()
        displayed_channels = [
            column
            for column in self._channels
            if self._physical_pins.get(column) in displayed_pins
        ]
        self.vertical_zoom.setEnabled(bool(self._channels))
        data = self._data
        if data is None or not self._channels:
            self.trace_panel.stack.clear()
            self.update_guides()
            self.trace_panel.view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No recording available")
            set_optional_text(self.ui.recordingStatusLabel, "")
            return

        set_optional_text(
            self.ui.recordingStatusLabel,
            "" if displayed_channels else "No selected pins in this recording.",
        )
        if not displayed_channels:
            self.trace_panel.stack.clear()
            self.update_guides()
            self.trace_panel.view_box.clear_navigation()
            self.trace_clipping.set_plot_title("No selected pins")
            return

        times = data["t_(s)"].to_numpy()
        first_time = float(times[0])
        last_time = float(times[-1])
        layout = self._layout
        if displayed_stimuli and layout is not None:
            first_time = layout.onset(times, displayed_stimuli[0] - 1)
            end = layout.boundaries[displayed_stimuli[-1]]
            last_time = float(times[end - 1]) + self._sample_interval_s
            if layout.step_duration_s is not None:
                last_time = layout.onset(times, displayed_stimuli[-1])

        # All pins share the same selection and time array.
        slices = (
            selected_stimulus_slices(layout.boundaries, displayed_stimuli)
            if self._stimulus_ids and layout is not None
            else [slice(None)]
        )
        plot_times = slice_stimulus_trace(times, slices, repeat_last_at_gap=True)
        pins = tuple(self._physical_pins[column] for column in displayed_channels)
        self.trace_panel.stack.prepare(pins, first_time)
        for column, trace in zip(displayed_channels, self.curves, strict=True):
            samples = slice_stimulus_trace(data[column].to_numpy(), slices)
            trace.set_samples(plot_times, samples)
        self.trace_panel.stack.set_overlay_window(plot_times, displayed_channels, slices)

        self.trace_panel.update_vertical_scale(fit_axis=not preserve_range)
        self.update_guides()
        pin_summary = (
            "all pins"
            if len(displayed_channels) == len(self._channels)
            else f"{len(displayed_channels)} pins"
        )
        stimulus_summary = (
            "complete recording"
            if not self._stimulus_ids
            else f"stimuli {', '.join(map(str, displayed_stimuli)) or 'none matched'}"
        )
        self.trace_clipping.set_plot_title(f"{stimulus_summary.capitalize()} — {pin_summary}")
        if not slices:
            self.trace_panel.view_box.clear_navigation()
            return
        self.trace_panel.fit_timeline(
            first_time, last_time, preserve_x=preserve_range or preserve_x
        )

    def update_guides(self) -> None:
        """Draw optional guides at saved stimulus starts without changing the axes."""
        positions = []
        data = self._data
        layout = self._layout
        if layout is not None and data is not None and self.curves and self.show_stimulus_onsets.isChecked():
            times = data["t_(s)"].to_numpy()
            positions = [
                layout.onset(times, stimulus - 1)
                for stimulus in self._stimulus_selection.selected()
            ]
        sync_vertical_guides(
            self.plot_widget, self.onset_lines, positions, color="#888888", z_value=-10
        )
