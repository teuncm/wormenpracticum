from concurrent.futures import Future
from dataclasses import dataclass

import pandas as pd
from PySide6.QtCore import QObject, Qt, QTimer, Signal

from app.app_model import AppModel, Change
from app.feature.filter.filter_config import (
    DEFAULT_GAUSSIAN_SIGMA_MS,
    DEFAULT_HIGH_PASS_CUTOFF_HZ,
    DEFAULT_LOW_PASS_CUTOFF_HZ,
    FilterConfig,
    SmoothingMethod,
)
from app.feature.filter.filter_controls import FilterControls
from app.feature.filter.filters import filter_recording, filter_worker


@dataclass(frozen=True)
class _FilterRequest:
    raw: pd.DataFrame
    config: FilterConfig
    sample_rate: float | None
    method: SmoothingMethod
    draft_revision: int
    generation: int


class FilterController(QObject):
    """Apply shared recording settings without depending on a preview widget."""

    # Emitted from the worker thread; Qt queues delivery to the GUI thread.
    _job_finished = Signal()

    def __init__(
        self,
        app_model: AppModel,
        controls: FilterControls,
        *,
        parent: QObject | None = None,
    ):
        super().__init__(parent or controls)
        self.app_model = app_model
        self.controls = controls
        self._has_channels = False
        self._publishing: FilterConfig | None = None
        self._draft_revision = 0

        self._initial_method = controls.selected_method
        self._reset_parameters()

        self._pending_request: _FilterRequest | None = None
        self._generation = 0
        self._running: tuple[_FilterRequest, Future[pd.DataFrame]] | None = None

        self._live_update = QTimer(self)
        self._live_update.setSingleShot(True)
        # Windows rounds coarse timers up to its ~16 ms clock, turning 30 ms into 47.
        self._live_update.setTimerType(Qt.TimerType.PreciseTimer)
        self._live_update.setInterval(30)
        self._live_update.timeout.connect(self._apply_pending_filters)
        # A very short job may finish before add_done_callback returns.
        self._job_finished.connect(
            self._poll_result, Qt.ConnectionType.QueuedConnection
        )

        controls.settings_changed.connect(self._editor_settings_changed)
        controls.apply_requested.connect(self._schedule_filter_update)
        controls.auto_apply_changed.connect(self._set_auto_apply)
        controls.set_auto_apply(controls.auto_apply.isChecked())

        app_model.state_changed.connect(self._model_changed)
        self.update_recording()

    def _reset_parameters(self) -> None:
        """Restore the editor values that disabled filters omit from the model."""
        self._last_low_pass_cutoff = DEFAULT_LOW_PASS_CUTOFF_HZ
        self._last_high_pass_cutoff = DEFAULT_HIGH_PASS_CUTOFF_HZ
        self._last_gaussian_sigma = DEFAULT_GAUSSIAN_SIGMA_MS
        self._smoothing_method = self._initial_method

    def clear_filter(self) -> None:
        """Reset the editor and let the filter change invalidate outstanding jobs."""
        self._reset_parameters()
        if self._has_channels:
            self.controls.show_status("")
        self.app_model.clear_filter()

    def has_unapplied_changes(self) -> bool:
        """Compare with the editor's visible settings, including any queued edit."""
        return self.controls.to_config() != self._editor_baseline

    def _model_changed(self, changes: Change) -> None:
        """Handle the most complete refresh once per operation."""
        if changes & (Change.RECORDING | Change.LAYOUT):
            self.update_recording()
        elif (
            changes & Change.FILTER
            and self.app_model.filter_config is not self._publishing
        ):
            self.update_ui_from_model()
        elif changes & Change.SAMPLES:
            self._show_applied_settings()

    def _set_auto_apply(self, enabled: bool) -> None:
        if not enabled:
            self._cancel_pending_update()
        elif self.has_unapplied_changes():
            # Auto disables Apply, so pick up edits made while it was off.
            self._schedule_filter_update()

        self.controls.set_auto_apply(enabled)
        self._show_applied_settings()

    def update_recording(self) -> None:
        """Refresh filter capabilities and invalidate results for the previous layout."""
        raw = self.app_model.raw_data_df
        self._has_channels = (
            raw is not None
            and not raw.empty
            and any(column != "t_(s)" for column in raw)
        )
        self.controls.set_recording_available(
            self._has_channels, self.app_model.recording_rate_hz
        )
        self.update_ui_from_model()

    def _editor_settings_changed(self) -> None:
        self._draft_revision += 1
        self._show_applied_settings()
        if self.controls.auto_apply.isChecked():
            self._schedule_filter_update()

    def _schedule_filter_update(self) -> None:
        """Capture a draft now, replacing any request still waiting to run."""
        raw = self.app_model.raw_data_df
        if raw is None or not self._has_channels:
            return

        config = self.controls.to_config()
        method = self.controls.selected_method

        # A manual Apply may already be processing this draft when Auto is enabled.
        if self._running is not None and self._pending_request is None:
            request, _ = self._running
            if request.generation == self._generation and request.draft_revision == self._draft_revision:
                return

        if (
            config.smoothing_method is None
            and config == self.app_model.filter_config
            and method != self._smoothing_method
            and self._pending_request is None
            and self._running is None
        ):
            # Choosing an inactive method alone does not change the signal.
            self._smoothing_method = method
            return

        self._pending_request = _FilterRequest(
            raw,
            config,
            self.app_model.recording_rate_hz,
            method,
            self._draft_revision,
            self._generation,
        )
        if not self._live_update.isActive():
            self._live_update.start()

    def _cancel_pending_update(self) -> None:
        self._live_update.stop()
        self._pending_request = None
        self._generation += 1

    def _apply_pending_filters(self) -> None:
        if self._running is not None or self._pending_request is None:
            return

        request, self._pending_request = self._pending_request, None
        future = filter_worker.submit(
            filter_recording, request.raw, request.config, request.sample_rate
        )
        self._running = request, future
        future.add_done_callback(self._notify_job_finished)

    def _notify_job_finished(self, _future: Future) -> None:
        try:
            self._job_finished.emit()
        except RuntimeError:
            # The controller was destroyed while the worker was still filtering.
            pass

    def _poll_result(self) -> None:
        if self._running is None:
            return
        request, future = self._running
        if not future.done():
            return

        self._running = None
        # Show each finished result, even while a newer edit waits: otherwise a
        # recording that takes longer to filter than the slider takes to move
        # never updates during a drag. The newest request runs next and wins.
        # Skip only results for a replaced recording or preset, and errors.
        if request.generation == self._generation:
            try:
                self._publish(request, future.result())
            except (ValueError, TypeError) as error:
                self.controls.show_status(f"Could not apply filters. {error}")
        if not self._live_update.isActive():
            self._apply_pending_filters()

    def _publish(self, request: _FilterRequest, filtered: pd.DataFrame) -> None:
        """Publish the computed samples without overwriting a newer editor draft."""
        self._publishing = request.config
        try:
            self.app_model.update_filtered_data(filtered, applied_config=request.config)
        finally:
            self._publishing = None

        # A subscriber may have requested a replacement recording or preset.
        if request.generation != self._generation:
            return

        self._smoothing_method = request.method
        self._remember_settings(request.config)
        if request.draft_revision == self._draft_revision:
            self._restore_editor()
        else:
            self._editor_baseline = request.config
        self.controls.show_status("")

    def update_ui_from_model(self) -> None:
        """A loaded preset replaces the draft and invalidates outstanding work."""
        self._cancel_pending_update()
        self._remember_settings(self.app_model.filter_config)
        self._restore_editor()
        self._show_applied_settings()

    def _remember_settings(self, config: FilterConfig) -> None:
        if self.controls.show_frequency_filters and config.smoothing_method is not None:
            self._smoothing_method = config.smoothing_method
        if config.low_pass_cutoff_hz:
            self._last_low_pass_cutoff = config.low_pass_cutoff_hz
        if config.high_pass_cutoff_hz:
            self._last_high_pass_cutoff = config.high_pass_cutoff_hz
        if config.gaussian_sigma_ms:
            self._last_gaussian_sigma = config.gaussian_sigma_ms

    def _restore_editor(self) -> None:
        controls = self.controls
        config = self.app_model.filter_config
        # Avoid snapping the slider back to a rounded spinbox value during a drag.
        if (
            controls.to_config() == config
            and controls.subtract_smoothed.isChecked() == config.subtract_smoothed
            and controls.selected_method == self._smoothing_method
            and controls.cutoff.value() == self._last_low_pass_cutoff
            and controls.high_pass_cutoff.value() == self._last_high_pass_cutoff
            and controls.gaussian_sigma.value() == self._last_gaussian_sigma
        ):
            self._editor_baseline = config
            return

        controls.set_config(
            config,
            inactive_cutoff=self._last_low_pass_cutoff,
            inactive_high_pass=self._last_high_pass_cutoff,
            inactive_gaussian_sigma=self._last_gaussian_sigma,
            inactive_method=self._smoothing_method,
        )
        # Hidden filter stages and spinbox rounding can differ from the preset.
        self._editor_baseline = controls.to_config()

    def _show_applied_settings(self) -> None:
        self.controls.show_applied_config(self.app_model.applied_filter_config)
