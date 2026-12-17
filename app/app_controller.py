import dataclasses
from functools import partial
from pathlib import Path
from typing import cast

from nidaqmx.errors import Error as NidaqError
from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QSplitter

from app.app_model import AppModel, Change
from app.app_view import AppView
from app.feature.about.about_view import AboutView
from app.feature.acquisition.protocol_controller import ProtocolController
from app.feature.acquisition.protocol_view import ProtocolView
from app.feature.analysis.analysis_controller import AnalysisController, AnalysisSession
from app.feature.analysis.analyze_view_io import AnalyzeIOView
from app.feature.analysis.analyze_view_speed import AnalyzeSpeedView
from app.feature.analysis.analyze_view_tetanus import AnalyzeTetanusView
from app.feature.analysis.preview_view import PreviewView
from app.feature.debug.debug_view import DebugView
from app.feature.filter.filter_controller import FilterController
from app.feature.filter.filter_view import FilterView
from app.feature.nidaq.nidaq_constants import (
    NI_DAQ_DISCOVERY_POLL_INTERVAL_MS,
)
from app.feature.nidaq.nidaq_controller import NidaqController
from app.feature.nidaq.nidaq_model import NidaqModel
from app.feature.preferences.preferences_view import PreferencesView
from app.feature.stimulus.stimulus_controller import StimulusController
from app.feature.stimulus.stimulus_view import StimulusView
from app.shared import data_dialog, data_io
from app.shared.constants import (
    DEFAULT_ANALYSIS_SCALE_V,
    DEFAULT_FILTER_CONFIG,
    DEFAULT_LIMIT_V,
    DEFAULT_PIN_SPACING_MM,
    DEFAULT_PROTOCOL_CONFIG,
    DEFAULT_STIMULUS_CONFIG,
    MAX_RECENT_RECORDINGS,
)
from app.shared.plot_theme import set_plot_theme
from app.shared.recording_metadata import recording_csv_filename
from app.shared.recording_schema import FileDetails, RecordingDocument
from app.shared.settings import create_app_settings
from app.shared.settings_schema import (
    SCHEMA_VERSION,
    check_version,
    decode_design,
    decode_filters,
    decode_protocol,
    encode_design,
    encode_filters,
    encode_protocol,
)
from app.shared.view_helpers import Blocker, confirmation_box, info_box, set_font_size


class AppController:
    def __init__(self):
        self.settings = create_app_settings()
        set_plot_theme(self._dark_plots_preference())

        self.init_mvc()
        self.connect_data_signals()

        self.restore_preferences()
        self.restore_layout()
        self.app_view.set_recent_recordings(self._recent_recordings())

    def init_mvc(self):
        """Initialize mvc components."""
        self.app_model = AppModel()

        self.nidaq_model = NidaqModel()
        self.nidaq_controller = NidaqController(self.nidaq_model, self.app_model)

        self.app_view = AppView()

        self.stimulus_view = StimulusView()
        self.protocol_view = ProtocolView()
        self.filter_view = FilterView()
        self.about_view = AboutView()

        self.analyze_io_view = AnalyzeIOView()
        self.analyze_speed_view = AnalyzeSpeedView()
        self.analyze_tetanus_view = AnalyzeTetanusView()
        self._analysis_splitters = (
            self.analyze_io_view.plot_splitter,
            self.analyze_speed_view.plot_splitter,
            self.analyze_tetanus_view.plot_splitter,
        )
        for splitter in self._analysis_splitters:
            splitter.splitterMoved.connect(partial(self._sync_plot_split, splitter))

        self.preview_view = PreviewView()
        self.debug_view = DebugView(self.app_model)
        self.preferences_view = PreferencesView()

        # Keep these views as separate windows while tying their lifetime to the main window.
        for window in (self.about_view, self.debug_view, self.preferences_view, self.filter_view):
            window.setParent(self.app_view, window.windowFlags() | Qt.WindowType.Window)

        self.app_view.clear_tabs()
        self.app_view.add_tab(self.stimulus_view, "1. Design")
        self.app_view.add_tab(self.protocol_view, "2. Record")
        self.app_view.add_tab(self.preview_view, "3. Preview")
        self.app_view.add_tab(self.analyze_io_view, "4a. IO")
        self.app_view.add_tab(self.analyze_speed_view, "4b. Speed")
        self.app_view.add_tab(self.analyze_tetanus_view, "4c. Tetanus")

        tabs = self.app_view.ui.tabWidget
        self.app_view.set_current_tab(self.stimulus_view)

        self.stimulus_controller = StimulusController(
            self.app_model, self.stimulus_view
        )
        self.stimulus_controller.history.install_actions(self.app_view.ui.menuEdit, tabs)
        self.protocol_controller = ProtocolController(
            self.app_model, self.protocol_view, tabs=tabs
        )
        self.filter_controller = FilterController(
            self.app_model, self.filter_view.filter_controls, parent=self.app_view
        )

        self.analysis_session = AnalysisSession(self.app_model)

        def connect_analysis(view, *local_actions):
            controller = AnalysisController(self.analysis_session, view, tabs=tabs)
            clipping = view.trace_clipping.action
            shared_actions = tuple(
                action for action, _ in controller.options.values() if action is not clipping
            )
            self.app_view.set_tab_view_actions(view, clipping, shared_actions + local_actions)
            return controller

        self.analyze_io_controller = connect_analysis(self.analyze_io_view)
        self.analyze_speed_controller = connect_analysis(self.analyze_speed_view)
        self.analyze_tetanus_controller = connect_analysis(self.analyze_tetanus_view)
        self.preview_controller = connect_analysis(
            self.preview_view, self.preview_view.show_all_metadata
        )

    def restore_preferences(self):
        point_size = cast(int, self.settings.value("ui/font_size", 10, int))
        self.preferences_view.set_font_size(point_size)
        self._apply_font_size(self.preferences_view.font_size())
        dark_plots = self._dark_plots_preference()
        self.preferences_view.set_dark_plots(dark_plots)
        set_plot_theme(dark_plots, root=self.app_view)

        sample_rate_si = bool(self.settings.value("ui/sample_rate_si", True, bool))
        self.preferences_view.set_sample_rate_si(sample_rate_si)
        self.protocol_view.set_sample_rate_si(sample_rate_si)
        self.preview_view.set_sample_rate_si(sample_rate_si)

        auto = bool(self.settings.value("ui/analysis_scale_auto", True, bool))
        voltage = cast(float, self.settings.value("ui/analysis_scale_v", DEFAULT_ANALYSIS_SCALE_V, float))
        self.preferences_view.set_analysis_scale(voltage, auto)
        self.app_model.analysis.set_manual_scale(
            None if auto else self.preferences_view.analysis_scale_spin.value()
        )
        self._show_automatic_scale()

        spacing_mm = cast(
            float, self.settings.value("hardware/pin_spacing_mm", DEFAULT_PIN_SPACING_MM, float)
        )
        limit_v = cast(
            float, self.settings.value("hardware/stimulus_voltage_limit_v", DEFAULT_LIMIT_V, float)
        )
        self.preferences_view.set_hardware_preferences(spacing_mm, limit_v)
        self.app_model.analysis.set_pin_spacing(self.preferences_view.pin_spacing_spin.value())
        self.app_model.set_stimulus_voltage_limit(
            self.preferences_view.stimulus_voltage_limit_spin.value()
        )

    def _sync_plot_split(self, source: QSplitter, *_args) -> None:
        """Mirror the proportions even when hidden tabs have a different height."""
        sizes = source.sizes()
        for splitter in self._analysis_splitters:
            if splitter is not source:
                splitter.setSizes(sizes)

    def restore_layout(self) -> None:
        """Restore the window geometry, plot splitters, and last workflow tab."""
        geometry = self.settings.value("layout/geometry")
        if isinstance(geometry, QByteArray) and not geometry.isEmpty():
            self.app_view.restoreGeometry(geometry)

        # Migrate the former IO layout to one shared divider position.
        state = self.settings.value("layout/splitters/analysis")
        if state is None:
            state = self.settings.value("layout/splitters/ioPlotSplitter")
        if isinstance(state, QByteArray) and not state.isEmpty():
            for splitter in self._analysis_splitters:
                splitter.restoreState(state)

        tab_name = self.settings.value("layout/tab")
        # Accept the previous tab labels with a bullet or a plain space.
        if isinstance(tab_name, str):
            tab_name = tab_name.replace(" • ", ". ", 1)
            if ". " not in tab_name:
                tab_name = tab_name.replace(" ", ". ", 1)
            if tab_name == "1. Stimulus":
                tab_name = "1. Design"
        tabs = self.app_view.ui.tabWidget
        for index in range(tabs.count()):
            if tabs.tabText(index) == tab_name and tabs.isTabVisible(index):
                tabs.setCurrentIndex(index)
                break

    def save_layout(self) -> None:
        """Remember the window geometry, plot splitters, and current tab."""
        self.settings.setValue("layout/geometry", self.app_view.saveGeometry())
        splitter = next(
            (item for item in self._analysis_splitters if item.isVisible()),
            self.analyze_io_view.plot_splitter,
        )
        self.settings.setValue("layout/splitters/analysis", splitter.saveState())
        tabs = self.app_view.ui.tabWidget
        if tabs.currentIndex() >= 0:
            self.settings.setValue("layout/tab", tabs.tabText(tabs.currentIndex()))

    def _recent_recordings(self) -> list[str]:
        stored = self.settings.value("files/recent_recordings", [])
        if isinstance(stored, str):
            # Some QSettings backends return a single-item list as a plain string.
            stored = [stored] if stored else []
        if not isinstance(stored, list):
            return []
        return [path for path in stored if isinstance(path, str) and path][
            :MAX_RECENT_RECORDINGS
        ]

    def _set_recent_recordings(self, paths: list[str]) -> None:
        paths = paths[:MAX_RECENT_RECORDINGS]
        self.settings.setValue("files/recent_recordings", paths)
        self.app_view.set_recent_recordings(paths)

    def _remember_recording(self, path: Path) -> None:
        """Move a loaded or saved recording to the top of the recent list."""
        entry = str(path)
        key = Path(entry)
        others = [p for p in self._recent_recordings() if Path(p) != key]
        self._set_recent_recordings([entry, *others])

    def _forget_recording(self, path: str) -> None:
        key = Path(path)
        self._set_recent_recordings(
            [p for p in self._recent_recordings() if Path(p) != key]
        )

    def clear_recent_recordings(self) -> None:
        self._set_recent_recordings([])

    def open_recent_recording(self, path: str) -> None:
        """Load a recent recording, dropping it from the list if it has moved."""
        if not Path(path).is_file():
            self._forget_recording(path)
            self._show_file_error(
                "Load data", "The recording no longer exists at this location.", path
            )
            return
        self.load_experiment_data(path)

    def _set_recording_title(self, name: str) -> None:
        """Name the current recording in the window title."""
        self.app_view.set_recording_name(name)

    def _update_recording_title(self) -> None:
        """Keep the CSV name when only its metadata is replaced."""
        if self.app_model.has_unsaved_recording:
            self.app_view.set_recording_name("Unsaved recording")
        elif self.app_model.raw_data_df is None:
            self.app_view.set_recording_name(None)

    def _dark_plots_preference(self) -> bool:
        return bool(self.settings.value("ui/dark_plots", False, bool))

    def update_plot_theme_preference(self, dark: bool) -> None:
        self.settings.setValue("ui/dark_plots", dark)
        set_plot_theme(dark, root=self.app_view)

    def update_sample_rate_si_preference(self, enabled: bool) -> None:
        self.settings.setValue("ui/sample_rate_si", enabled)
        self.protocol_view.set_sample_rate_si(enabled)
        self.preview_view.set_sample_rate_si(enabled)

    def _show_automatic_scale(self) -> None:
        if self.app_model.analysis.manual_scale_v is None:
            voltage = self.analysis_session.automatic_scale_v or DEFAULT_ANALYSIS_SCALE_V
            self.preferences_view.set_analysis_scale(voltage, True)

    def update_analysis_scale_preference(self, voltage: float, auto: bool) -> None:
        self.settings.setValue("ui/analysis_scale_auto", auto)
        if not auto:
            self.settings.setValue("ui/analysis_scale_v", voltage)
        self.app_model.analysis.set_manual_scale(None if auto else voltage)
        self._show_automatic_scale()

    def update_pin_spacing_preference(self, spacing_mm: float) -> None:
        self.app_model.analysis.set_pin_spacing(spacing_mm)
        self.settings.setValue("hardware/pin_spacing_mm", spacing_mm)

    def update_stimulus_voltage_limit_preference(self, limit_v: float) -> None:
        self.app_model.set_stimulus_voltage_limit(limit_v)
        self.settings.setValue("hardware/stimulus_voltage_limit_v", limit_v)

    def update_font_size_preference(self, point_size: int):
        self.settings.setValue("ui/font_size", point_size)
        self._apply_font_size(point_size)

    def _apply_font_size(self, point_size: int) -> None:
        set_font_size(point_size)
        self.debug_view.set_snapshot_font_size(point_size)

    def connect_data_signals(self):
        """Connect menu actions, recording controls, and device status updates."""
        self.app_view.data_load_requested.connect(self.load_experiment_data)
        self.app_view.data_save_requested.connect(self.save_experiment_data)
        self.app_view.recent_recording_requested.connect(self.open_recent_recording)
        self.app_view.recent_recordings_clear_requested.connect(
            self.clear_recent_recordings
        )
        self.app_view.close_requested.connect(self._confirm_close)
        self.app_view.closing.connect(self.save_layout)
        self.app_model.recording_changed.connect(self._update_recording_title)
        self.app_view.metadata_load_requested.connect(self.load_experiment_metadata)
        self.app_view.metadata_save_requested.connect(self.save_recording_metadata)

        self.app_view.new_experiment_requested.connect(self.new_experiment)
        self.app_view.data_clear_requested.connect(self.clear_experiment_data)
        self.app_view.stimulus_load_requested.connect(self.load_stimulus_state)
        self.app_view.stimulus_save_requested.connect(self.save_stimulus_state)
        self.app_view.protocol_load_requested.connect(self.load_protocol_state)
        self.app_view.protocol_save_requested.connect(self.save_protocol_state)
        self.app_view.stimulus_reset_requested.connect(self.reset_stimulus_state)
        self.app_view.protocol_reset_requested.connect(self.reset_protocol_state)

        self.app_view.debug_requested.connect(self.show_debug_view)
        self.app_view.filtering_requested.connect(self.show_filter_view)
        self.app_view.about_requested.connect(self.show_about_view)
        self.app_view.preferences_requested.connect(self.show_preferences_view)
        self.preferences_view.font_size_changed.connect(
            self.update_font_size_preference
        )
        self.preferences_view.dark_plots_changed.connect(self.update_plot_theme_preference)
        self.preferences_view.sample_rate_si_changed.connect(
            self.update_sample_rate_si_preference
        )
        self.preferences_view.pin_spacing_changed.connect(self.update_pin_spacing_preference)
        self.preferences_view.analysis_scale_changed.connect(self.update_analysis_scale_preference)
        self.app_model.recording_changed.connect(self._show_automatic_scale)
        self.preferences_view.stimulus_voltage_limit_changed.connect(
            self.update_stimulus_voltage_limit_preference
        )

        self.protocol_view.run_requested.connect(self.run_protocol)
        self.nidaq_model.discovery_state_changed.connect(self.update_nidaq_label)

    def run_protocol(self):
        """Send the configured sequence and report recording errors to the student."""
        try:
            self.nidaq_controller.run()
        except (NidaqError, RuntimeError, ValueError, OSError) as exc:
            info_box(
                message=f"Recording failed: {exc}", title="Recording failed"
            ).exec()

    def init_nidaq(self):
        """Initialize NI-DAQ connection polling."""
        self.nidaq_status_timer = QTimer(self.app_view)
        self.nidaq_status_timer.setInterval(NI_DAQ_DISCOVERY_POLL_INTERVAL_MS)
        self.nidaq_status_timer.timeout.connect(self.discover_nidaq_device)
        self.nidaq_status_timer.start()

    def start(self):
        """Start the application by showing the main view."""
        self.app_view.show()

    def discover_nidaq_device(self):
        """Refresh the nidaq discovery status."""
        self.nidaq_controller.discover()

    def update_nidaq_label(self):
        """Update the nidaq status label in the app view."""
        self.protocol_view.set_nidaq_status(self.nidaq_model.device_status)

    def show_filter_view(self) -> None:
        """Open the shared filter editor alongside the current workflow tab."""
        self.filter_view.show()
        self.filter_view.raise_()
        self.filter_view.activateWindow()

    def show_debug_view(self):
        """Open the Debug window with the last manually captured snapshot."""
        self.debug_view.show()
        self.debug_view.raise_()
        self.debug_view.activateWindow()

    def show_preferences_view(self):
        """Show the preferences window."""
        self.preferences_view.show()
        self.preferences_view.raise_()
        self.preferences_view.activateWindow()

    def show_about_view(self):
        """Show the app credits and filter information in a separate window."""
        self.about_view.show()
        self.about_view.raise_()
        self.about_view.activateWindow()

    @staticmethod
    def _show_file_error(
        operation: str, reason: str, path: str | Path | None = None
    ) -> None:
        """Report which file operation failed and show its underlying error."""
        dialog = info_box(
            title=operation, message=f"Could not {operation.lower()}.\n\n{reason}"
        )
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        if path is not None:
            dialog.setDetailedText(str(path))
        dialog.exec()

    def save_experiment_data(self):
        """Save the raw recording and its metadata beside one another."""
        filename = data_dialog.show_save_dialog()
        if filename is None:
            return

        raw = self.app_model.raw_data_df
        if raw is None:
            self._show_file_error("Save data", "There is no recording to save.", filename)
            return

        data_path = Path(filename).absolute()
        metadata_path = data_path.with_suffix(".json")
        locations = f"Data (CSV)\n{data_path}\n\nMetadata (JSON)\n{metadata_path}"
        try:
            payload = self._recording_metadata_payload(data_path.name, metadata_path.name)
        except (OSError, TypeError, KeyError, ValueError, OverflowError) as error:
            self._show_file_error("Save data", f"Could not prepare metadata. {error}", locations)
            return

        msg = data_io.write_recording(data_path, raw, payload.to_dict())
        if msg:
            self._show_file_error("Save data", msg, locations)
            return

        self.app_model.mark_recording_saved(payload.metadata)
        self._remember_recording(data_path)
        self._set_recording_title(data_path.name)
        QApplication.clipboard().setText(str(data_path))

        dialog = info_box(title="Recording saved", message=locations)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        dialog.exec()

    def load_experiment_data(self, filename: str | None = None):
        """Load a recording and its JSON sidecar, then open Preview."""
        if filename is None:
            filename = data_dialog.show_load_dialog()
        if filename is None:
            return

        df = data_io.read_data(filename)
        if isinstance(df, str):
            self._show_file_error("Load data", df, filename)
            return

        data_path = Path(filename).absolute()
        metadata_path = data_path.with_suffix(".json")
        if not self._restore_recording(df, metadata_path if metadata_path.exists() else None):
            return

        self._remember_recording(data_path)
        self._set_recording_title(data_path.name)
        self.app_view.set_current_tab(self.preview_view)

    def load_experiment_metadata(self):
        """Attach selected recording JSON to the current data and refresh analysis."""
        data = self.app_model.raw_data_df
        if data is None:
            self._show_file_error("Load metadata", "Load the recording data first.")
            return
        filename = data_dialog.show_load_json_dialog()
        if filename is None:
            return
        self._restore_recording(data, Path(filename), metadata_only=True)

    def _restore_recording(
        self, data, path: Path | None, *, metadata_only: bool = False
    ) -> bool:
        """Validate the selected file before asking to replace the current work."""
        operation = "Load metadata" if metadata_only else "Load data"
        document = None
        if path is not None:
            document = data_io.read_recording_metadata(path, row_count=len(data))
            if isinstance(document, str):
                self._show_file_error(operation, document, path)
                return False

        # Loading a recording leaves the editable design and protocol intact.
        affected = Change.FILTER | Change.ANALYSIS
        if not metadata_only:
            affected |= Change.RECORDING
        message = (
            "Load the selected metadata and replace the current analysis settings?"
            if metadata_only else "Load the selected recording?"
        )
        if not self._confirm_discard(operation, message, affected=affected):
            return False

        if document is None:
            self.app_model.update_recording(data, {}, {}, from_file=True)
            return True

        try:
            self.app_model.restore_recording(data, document, metadata_only=metadata_only)
        except (ValueError, TypeError, OverflowError) as error:
            self._show_file_error(operation, f"Could not restore recording. {error}", path)
            return False
        return True

    def save_recording_metadata(self):
        """Save metadata separately using the same JSON structure as CSV sidecars."""
        if self.app_model.raw_data_df is None:
            self._show_file_error("Save metadata", "There is no recording to save.")
            return
        filename = data_dialog.show_save_json_dialog()
        if filename is not None:
            self.save_experiment_metadata(filename)

    def save_stimulus_state(self):
        self.save_named_state("design", {"design": encode_design(self.app_model.stim_config)})

    def load_stimulus_state(self):
        self.load_named_state("design")

    def save_protocol_state(self):
        self.save_named_state("protocol", {
            "protocol": encode_protocol(self.app_model.protocol_config),
            "filters": encode_filters(self.app_model.filter_config),
        })

    def load_protocol_state(self):
        self.load_named_state("protocol")

    def _confirm_discard(
        self, title: str, message: str, *, affected: Change | None = None, always: bool = False
    ) -> bool:
        """Use a single warning for the experiment and the filter editor draft."""
        changes = self.app_model.unsaved_changes()
        if affected is not None:
            changes &= affected
        sections = (
            (Change.RECORDING, "Recording data"),
            (Change.STIMULUS, "Stimulus design"),
            (Change.PROTOCOL, "Recording protocol"),
            (Change.FILTER, "Filter settings"),
            (Change.ANALYSIS, "Analysis settings"),
        )
        unsaved = [name for flag, name in sections if changes & flag]
        if self.filter_controller.has_unapplied_changes():
            unsaved.append("Unapplied filter edits")

        if not always and not unsaved:
            return True

        if unsaved:
            message += "\n\nThe following unsaved changes will be lost.\n"
            message += "\n".join(f"• {name}" for name in unsaved)

        dialog = confirmation_box(message=message, title=title, parent=self.app_view)
        return dialog.exec() == QMessageBox.StandardButton.Yes

    def _confirm_close(self, event: QCloseEvent) -> None:
        # Only an explicit confirmation may allow Qt to destroy a dirty window.
        event.ignore()
        if self._confirm_discard("Close application", "Close the application?"):
            event.accept()

    def new_experiment(self):
        """Start a fresh experiment after the user confirms discarding current state."""
        if not self._confirm_discard(
            "New experiment",
            "Start a new experiment? This will clear the recording and reset "
            "the design, protocol and filter settings.",
            always=True,
        ):
            return

        # The model reset will draw the first card with the new design.
        with Blocker(self.stimulus_view.stimulus_cards):
            self.stimulus_view.stimulus_cards.select_step(0)
        self.app_model.new_experiment()
        self.stimulus_controller.history.clear()
        self.app_view.set_current_tab(self.stimulus_view)

    def reset_stimulus_state(self):
        """Restore the default stimulus after confirmation."""
        if (
            confirmation_box(
                message="Clear the current design and restore the default design?",
                title="Clear design",
                parent=self.app_view,
            ).exec()
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.stimulus_view.stimulus_cards.select_step(0)
        self.stimulus_controller.history.edit(DEFAULT_STIMULUS_CONFIG)

    def reset_protocol_state(self):
        """Restore the default protocol and filter settings."""
        if (
            confirmation_box(
                message="Clear the current protocol and restore the default protocol and filter settings?",
                title="Clear protocol",
                parent=self.app_view,
            ).exec()
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.app_model.import_state(
            {
                "protocol_config": dataclasses.asdict(DEFAULT_PROTOCOL_CONFIG),
                "filter_config": dataclasses.asdict(DEFAULT_FILTER_CONFIG),
            }
        )

    def clear_experiment_data(self):
        """Clear the loaded recording only after confirmation."""
        if (
            confirmation_box(
                message="Clear currently loaded data and recording metadata? Unsaved data will be lost.",
                title="Clear data",
                parent=self.app_view,
            ).exec()
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.app_model.clear_experiment_data()

    def save_named_state(self, state_name: str, sections: dict):
        """Use the same versioned sections for presets and recorded settings."""
        filename = data_dialog.show_save_json_dialog()
        if filename is None:
            return

        filename = self._state_filename(filename, state_name)
        msg = data_io.write_metadata(filename, {"schema_version": SCHEMA_VERSION, **sections})
        if msg:
            self._show_file_error(f"Save {state_name}", msg, filename)
        elif state_name == "design":
            self.app_model.mark_design_saved()
        else:
            self.app_model.mark_protocol_saved()

    def load_named_state(self, state_name: str):
        filename = data_dialog.show_load_json_dialog()
        if filename is None:
            return
        operation = f"Load {state_name}"
        state = data_io.read_metadata(filename)
        if isinstance(state, str):
            self._show_file_error(operation, state, filename)
            return

        try:
            check_version(state)
            if state_name == "design":
                design = decode_design(state["design"])
                self.app_model.import_state({"stim_config": design.to_dict()})
                self.app_model.mark_design_saved()
                self.stimulus_controller.history.clear()
            else:
                self.app_model.import_state({
                    "protocol_config": dataclasses.asdict(decode_protocol(state["protocol"])),
                    "filter_config": dataclasses.asdict(decode_filters(state["filters"])),
                })
                self.app_model.mark_protocol_saved()
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            self._show_file_error(operation, f"Invalid settings. {error}", filename)

    def _state_filename(self, filename: str, state_name: str) -> str:
        # Keep the existing file extension for designs saved under the new menu name.
        if state_name == "design":
            state_name = "stimulus"

        path = Path(filename)
        base_path = path.with_suffix("")
        for suffix in (".stimulus", ".protocol", ".filter"):
            if base_path.name.endswith(suffix):
                base_path = base_path.with_name(base_path.name[: -len(suffix)])
                break

        return str(base_path.with_name(f"{base_path.name}.{state_name}.json"))

    def save_experiment_metadata(self, filename):
        """Save the recording metadata on its own."""
        metadata_filename = Path(filename).with_suffix(".json")
        recorded_name = self.app_model.experiment_metadata.get("data_file")
        csv_filename = (
            recording_csv_filename(recorded_name)
            if isinstance(recorded_name, str) and recorded_name
            else metadata_filename.with_suffix(".csv").name
        )
        try:
            payload = self._recording_metadata_payload(csv_filename, metadata_filename.name)
        except (OSError, TypeError, KeyError, ValueError, OverflowError) as error:
            msg = f"Could not prepare metadata. {error}"
            self._show_file_error("Save metadata", msg, metadata_filename)
            return msg

        msg = data_io.write_metadata(metadata_filename, payload.to_dict())
        if msg:
            self._show_file_error("Save metadata", msg, metadata_filename)
        else:
            self.app_model.mark_recording_saved(payload.metadata, metadata_only=True)
        return msg

    def _recording_metadata_payload(self, csv_filename: str, metadata_filename: str) -> RecordingDocument:
        """Save the settings behind the plotted result, excluding pending filter edits."""
        model = self.app_model
        raw = model.raw_data_df
        if raw is None:
            raise ValueError("There is no recording to save.")
        return RecordingDocument.capture(
            FileDetails.current(csv_filename, metadata_filename),
            model.experiment_metadata, model.recording_layout(),
            model.recording_settings(),
            len(raw), model.recording_rate_hz,
        )
