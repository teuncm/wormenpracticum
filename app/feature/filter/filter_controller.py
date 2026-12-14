from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial

import pandas as pd
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QTabWidget

from app.app_model import AppModel
from app.feature.filter.filter_config import (
    DEFAULT_GAUSSIAN_SIGMA_MS,
    DEFAULT_LOW_PASS_CUTOFF_HZ,
    FilterConfig,
    SmoothingMethod,
)
from app.feature.filter.filter_controls import FilterControls
from app.feature.filter.filters import filter_recording, recording_sample_rate

# Filter jobs only receive data. Qt widgets and the model stay on the GUI thread.
_filter_workers = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="recording-filter"
)


@dataclass(frozen=True)
class _FilterRequest:
    raw: pd.DataFrame
    config: FilterConfig
    sample_rate: float | None
    method: SmoothingMethod
    controls: FilterControls
    generation: int


class FilterController(QObject):
    """Apply shared recording settings without depending on a preview widget."""

    # Emitted from the worker thread; Qt queues delivery to the GUI thread.
    _job_finished = Signal()

    def __init__(
        self,
        app_model: AppModel,
        *,
        parent: QObject | None = None,
        tabs: QTabWidget | None = None,
    ):
        super().__init__(parent or app_model)
        self.app_model = app_model
        self._recording_revision = -1
        self._has_channels = False
        self._sample_rate: float | None = None

        # Disabled filters store zero in the protocol. Remember the editor values.
        self._last_low_pass_cutoff = (
            app_model.filter_config.low_pass_cutoff_hz
            or DEFAULT_LOW_PASS_CUTOFF_HZ
        )
        self._last_gaussian_sigma = (
            app_model.filter_config.gaussian_sigma_ms or DEFAULT_GAUSSIAN_SIGMA_MS
        )
        method = app_model.filter_config.smoothing_method
        self._smoothing_method = (
            method if method is not None else SmoothingMethod.BUTTERWORTH
        )

        self._auto_apply = True
        self._editors: list[FilterControls] = []
        self._pending_request: _FilterRequest | None = None
        self._editor_with_unapplied_changes: FilterControls | None = None
        self._generation = 0
        self._running: tuple[_FilterRequest, Future[pd.DataFrame]] | None = None

        self._live_update = QTimer(self)
        self._live_update.setSingleShot(True)
        self._live_update.setInterval(30)
        self._live_update.timeout.connect(self._apply_pending_filters)
        self._job_finished.connect(self._poll_result)
        if tabs is not None:
            tabs.currentChanged.connect(self._apply_pending_filters)

        self.app_model.filter_config_changed.connect(self.update_ui_from_model)
        self.app_model.experiment_data_changed.connect(self.update_recording)
        self.update_recording()

    def register_controls(self, controls: FilterControls) -> None:
        """Connect another editor to the same recording and filter settings."""
        self._editors.append(controls)
        self._set_editor_config(controls)
        controls.set_auto_apply(self._auto_apply)
        controls.set_recording_available(self._has_channels, self._sample_rate)
        controls.show_applied_config(self.app_model.applied_filter_config)
        controls.settings_changed.connect(partial(self._editor_settings_changed, controls))
        controls.apply_requested.connect(partial(self._schedule_filter_update, controls))
        controls.auto_apply_changed.connect(self._set_auto_apply)

    def _set_auto_apply(self, enabled: bool) -> None:
        self._auto_apply = enabled
        if not enabled:
            self._cancel_pending_update()

        for controls in self._editors:
            controls.set_auto_apply(enabled)
        self._show_applied_settings()

    def update_recording(self) -> None:
        """Refresh capabilities from the raw recording and show the applied state."""
        revision = self.app_model.recording_revision
        if revision != self._recording_revision:
            self._recording_revision = revision
            self.update_ui_from_model()
            raw = self.app_model.raw_data_df
            self._has_channels = (
                raw is not None
                and not raw.empty
                and any(column != "t_(s)" for column in raw)
            )
            self._sample_rate = None
            if raw is not None and self._has_channels:
                try:
                    self._sample_rate = recording_sample_rate(
                        raw, self.app_model.experiment_metadata.get("sample_rate_hz")
                    )
                except (ValueError, TypeError):
                    # Time-independent filters also work on recordings without a clock.
                    pass
            for controls in self._editors:
                controls.set_recording_available(self._has_channels, self._sample_rate)

        self._show_applied_settings()

    def _editor_settings_changed(self, controls: FilterControls) -> None:
        controls.show_applied_config(self.app_model.applied_filter_config)
        if self._auto_apply:
            self._schedule_filter_update(controls)

    def _schedule_filter_update(self, controls: FilterControls) -> None:
        # Capture the requested settings now, even if a worker is still busy.
        request = self._prepare_request(controls)
        if request is None:
            return

        self._pending_request = request
        if not self._live_update.isActive():
            self._live_update.start()

    def _cancel_pending_update(self) -> None:
        self._live_update.stop()
        self._pending_request = None
        self._generation += 1

    def _prepare_request(self, controls: FilterControls) -> _FilterRequest | None:
        raw = self.app_model.raw_data_df
        if raw is None or not self._has_channels:
            return None

        config = controls.to_config()
        # Method selection while smoothing is off normally changes only the editor.
        if (
            config.smoothing_method is None
            and config == self.app_model.filter_config
            and controls.selected_method != self._smoothing_method
        ):
            self._smoothing_method = controls.selected_method
            self.update_ui_from_model()
            return None

        sample_rate = self._sample_rate
        if sample_rate is None:
            sample_rate = self.app_model.experiment_metadata.get("sample_rate_hz")
        return _FilterRequest(
            raw,
            config,
            sample_rate,
            controls.selected_method,
            controls,
            self._generation,
        )

    def _apply_pending_filters(self) -> None:
        if self._running is not None or self._pending_request is None:
            return

        request, self._pending_request = self._pending_request, None
        future = _filter_workers.submit(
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
        # A preset change or new recording invalidates the old result. A new
        # slider position can wait while this result updates the live preview.
        if request.generation == self._generation:
            try:
                filtered = future.result()
            except (ValueError, TypeError) as error:
                request.controls.show_status(f"Could not apply filters. {error}")
            else:
                self._publish(request, filtered, latest=self._pending_request is None)
        if not self._live_update.isActive():
            self._apply_pending_filters()

    def apply_filters(self, controls: FilterControls) -> None:
        """Apply immediately for callers that require the result before continuing."""
        self._cancel_pending_update()
        request = self._prepare_request(controls)
        if request is None:
            return

        try:
            filtered = filter_recording(
                request.raw, request.config, request.sample_rate
            )
        except (ValueError, TypeError) as error:
            controls.show_status(f"Could not apply filters. {error}")
            return

        self._publish(request, filtered)

    def _publish(
        self, request: _FilterRequest, filtered: pd.DataFrame, *, latest: bool = True
    ) -> None:
        if not latest:
            self.app_model.update_filtered_data(
                filtered, applied_config=request.config, commit_settings=False
            )
            return
        self._smoothing_method = request.method
        config_changed = self.app_model.filter_config != request.config
        if (
            request.controls.to_config() != request.config
            or request.controls.selected_method != request.method
        ):
            # Keep any edits made after clicking Apply available for the next request.
            self._editor_with_unapplied_changes = request.controls
        try:
            self.app_model.update_filtered_data(filtered, applied_config=request.config)
            if not config_changed:
                self.update_ui_from_model()
        finally:
            self._editor_with_unapplied_changes = None

        for controls in self._editors:
            controls.show_status("")

    def update_ui_from_model(self) -> None:
        """Restore preset values while keeping the applied configuration visible."""
        self._cancel_pending_update()
        config = self.app_model.filter_config
        method = config.smoothing_method
        if method is not None:
            self._smoothing_method = method
        if config.low_pass_cutoff_hz:
            self._last_low_pass_cutoff = config.low_pass_cutoff_hz
        if config.gaussian_sigma_ms:
            self._last_gaussian_sigma = config.gaussian_sigma_ms

        # Skip matching editors so they keep their slider position during a drag.
        for controls in self._editors:
            if controls is self._editor_with_unapplied_changes:
                continue

            if (
                controls.to_config() != config
                or controls.selected_method != self._smoothing_method
                or controls.cutoff.value() != self._last_low_pass_cutoff
                or controls.gaussian_sigma.value() != self._last_gaussian_sigma
            ):
                self._set_editor_config(controls)
        self._show_applied_settings()

    def _set_editor_config(self, controls: FilterControls) -> None:
        controls.set_config(
            self.app_model.filter_config,
            inactive_cutoff=self._last_low_pass_cutoff,
            inactive_gaussian_sigma=self._last_gaussian_sigma,
            inactive_method=self._smoothing_method,
        )

    def _show_applied_settings(self) -> None:
        for controls in self._editors:
            controls.show_applied_config(self.app_model.applied_filter_config)
