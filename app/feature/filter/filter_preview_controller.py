"""Connect the standalone filter preview to the shared recording state."""

import numpy as np

from app.app_model import AppModel
from app.feature.filter.filter_view import FilterView
from app.feature.filter.filters import recording_sample_rate
from app.shared.recording_metadata import recording_pin_channels


class FilterPreviewController:
    """Keep the optional preview synchronized without taking part in filtering."""

    def __init__(self, model: AppModel, view: FilterView):
        self.model = model
        self.view = view
        self._recording_revision = -1
        view.shown.connect(self._update_preview)
        view.channel_changed.connect(self._update_preview)
        model.experiment_data_changed.connect(self.update_recording)
        self.update_recording()

    def update_recording(self) -> None:
        if self._recording_revision != self.model.recording_revision:
            self._recording_revision = self.model.recording_revision
            raw = self.model.raw_data_df
            channels = []
            if raw is not None and not raw.empty:
                mapping = recording_pin_channels(self.model.experiment_metadata)
                for column in raw:
                    if column != "t_(s)":
                        pin = mapping.get(column)
                        channels.append(
                            (column, f"Pin {pin}: {column}" if pin else column)
                        )
            self.view.set_channels(channels)

        if self.view.isVisible():
            self._update_preview()

    def _update_preview(self) -> None:
        data = self.model.filtered_data_df
        column = self.view.channel_selector.currentData()
        if data is None or column not in data:
            self.view.clear_preview()
            return

        try:
            samples = data[column].to_numpy(dtype=float)
            if "t_(s)" in data:
                x = data["t_(s)"].to_numpy(dtype=float)
                has_time = True
            else:
                x = np.arange(len(data), dtype=float)
                has_time = False
                try:
                    rate = recording_sample_rate(
                        data, self.model.experiment_metadata.get("sample_rate_hz")
                    )
                except (ValueError, TypeError):
                    pass
                else:
                    x /= rate
                    has_time = True
        except (ValueError, TypeError):
            self.view.clear_preview()
            return

        self.view.show_preview(x, samples, has_time=has_time)
