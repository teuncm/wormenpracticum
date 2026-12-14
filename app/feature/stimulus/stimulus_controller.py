from PySide6.QtCore import QPointF

from app.app_model import AppModel
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.pulse_tab_view import PulseTabView
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_view import StimulusView
from app.shared.constants import (
    TARGET_N_SAMPLES_PULSE_PLOT,
)
from app.shared.view_helpers import Blocker


class StimulusController:
    def __init__(self, app_model: AppModel, stimulus_view: StimulusView):
        self.app_model = app_model
        self.stimulus_view = stimulus_view
        self._preview_time_bounds: tuple[float, float] | None = None
        self._timing_drag_offset_s = 0.0

        self.connect_data_signals()
        self._on_model_stim_config_changed()

    def connect_data_signals(self):
        """Data signals are owned by feature controllers."""
        self.stimulus_view.stimulus_edited.connect(self._on_view_stim_config_changed)
        self.app_model.stim_config_changed.connect(self._on_model_stim_config_changed)
        self.stimulus_view.stimulus_selection_changed.connect(self.update_plot)
        self.stimulus_view.pulse_selection_changed.connect(self.update_plot)
        self.stimulus_view.plotWidget.colors_changed.connect(self.update_plot)
        self.stimulus_view.previewPulseClicked.connect(
            self.stimulus_view.ui.segmentTabWidget.setCurrentIndex
        )
        self.stimulus_view.start_handle.dragged.connect(self._drag_pulse_start)
        self.stimulus_view.end_handle.dragged.connect(self._drag_pulse_end)
        self.stimulus_view.start_handle.drag_started.connect(self._begin_pulse_drag)
        self.stimulus_view.end_handle.drag_started.connect(
            lambda: self._begin_pulse_drag(duration_handle=True)
        )
        for handle in (self.stimulus_view.start_handle, self.stimulus_view.end_handle):
            handle.sigPositionChangeFinished.connect(self._finish_pulse_drag)

    def _finish_pulse_drag(self, *_):
        """Refresh handle visibility without changing the user's view on release."""
        self._timing_drag_offset_s = 0.0
        self.update_plot()

    def _begin_pulse_drag(self, *, duration_handle: bool = False) -> None:
        """Anchor horizontal movement to the pulse timing before clipping or sampling."""
        tab = self.stimulus_view.ui.segmentTabWidget.currentWidget()
        if not isinstance(tab, PulseTabView):
            return
        step = self.stimulus_view.stimulus_cards.current_step
        pulse = tab.to_pulse()
        pulse_time = pulse.start_s + step * pulse.step_start_s
        handle = self.stimulus_view.start_handle
        if duration_handle:
            pulse_time += max(0.0, pulse.dur_s + step * pulse.step_dur_s)
            handle = self.stimulus_view.end_handle
        self._timing_drag_offset_s = pulse_time - handle.pos().x()

    def _on_model_stim_config_changed(self):
        """Redraw the stimulus and refit only when its duration changes."""
        # Drag edits already update the open tab. Keep the axes still under the pointer.
        dragging = (
            self.stimulus_view.start_handle.moving
            or self.stimulus_view.end_handle.moving
        )
        if not dragging:
            self.update_ui_from_model()

        self.stimulus_view.set_voltage_limit(self.app_model.stim_config.limit_v)
        self.stimulus_view.stimulus_cards.set_sequence(self.app_model.stim_generator)
        self.update_plot()

        time_bounds = self.app_model.get_x_bounds()
        if not dragging and time_bounds != self._preview_time_bounds:
            self.stimulus_view.preview_view_box.fit_x(*time_bounds)
            self._preview_time_bounds = time_bounds

    def _drag_pulse_start(self, position: QPointF) -> None:
        tab = self.stimulus_view.ui.segmentTabWidget.currentWidget()
        if not isinstance(tab, PulseTabView):
            return
        step = self.stimulus_view.stimulus_cards.current_step
        pulse = tab.to_pulse()
        limit = self.app_model.stim_generator.config.limit_v
        height = max(-limit, min(position.y(), limit))
        if not pulse.is_monophasic:
            # A biphasic pulse has a positive top even if its first phase is negative.
            first_phase = pulse.amp_v + step * pulse.step_amp_v
            height = max(0.0, height) * (-1 if first_phase < 0 else 1)
        tab.update_fields(
            start_s=position.x()
            + self._timing_drag_offset_s
            - step * pulse.step_start_s,
            amp_v=height - step * pulse.step_amp_v,
        )

    def _drag_pulse_end(self, position: QPointF) -> None:
        tab = self.stimulus_view.ui.segmentTabWidget.currentWidget()
        if not isinstance(tab, PulseTabView):
            return
        step = self.stimulus_view.stimulus_cards.current_step
        pulse = tab.to_pulse()
        # Convert the dragged endpoint at this step back to the base duration.
        start_s = pulse.start_s + step * pulse.step_start_s
        tab.update_fields(
            dur_s=position.x()
            + self._timing_drag_offset_s
            - start_s
            - step * pulse.step_dur_s,
        )

    def _on_view_stim_config_changed(self):
        """Publish the complete design after a parameter or pulse list edit."""
        tabs = self.stimulus_view.ui.segmentTabWidget
        pulses = []
        for index in range(tabs.count()):
            editor = tabs.widget(index)
            if isinstance(editor, PulseTabView):
                pulses.append(editor.to_pulse())

        stim_config = StimulusConfig(
            pulses=pulses,
            n_steps=self.stimulus_view.ui.nSpinBox.value(),
            dur_s=self.stimulus_view.ui.durSpinBox.value(),
            limit_v=self.app_model.stim_config.limit_v,
        )

        self.app_model.update_stim_config(stim_config)

    def update_ui_from_model(self):
        """Update stimulus view parameter fields from the stimulus model."""
        stim_config = self.app_model.stim_generator.config
        tab_widget = self.stimulus_view.ui.segmentTabWidget
        prev_index = tab_widget.currentIndex()

        with Blocker(self.stimulus_view, tab_widget):
            self.stimulus_view.ui.durSpinBox.setValue(stim_config.stim.dur_s)
            self.stimulus_view.ui.nSpinBox.setValue(stim_config.n_steps)

            # Reuse pulse editors during ordinary edits to preserve focus and widget lifetime.
            pulse_count = len(stim_config.stim.pulses)
            while tab_widget.count() > pulse_count:
                self.stimulus_view.remove_pulse_tab(tab_widget.count() - 1)
            while tab_widget.count() < pulse_count:
                self.stimulus_view.add_segment_tab()

            for i, pulse in enumerate(stim_config.stim.pulses):
                widget = tab_widget.widget(i)
                if not isinstance(widget, PulseTabView):
                    continue

                widget.set_pulse(pulse)

            if tab_widget.count() > 0:
                restore_index = min(max(prev_index, 0), tab_widget.count() - 1)
                tab_widget.setCurrentIndex(restore_index)

    def update_plot(self, *_):
        """Draw the selected step without changing the preview axes."""
        self.stimulus_view.clear_plot()
        self.stimulus_view.hide_pulse_handles()
        self.stimulus_view.draw_zero_line()

        config = self.app_model.stim_generator.config
        self.stimulus_view.draw_voltage_limit(config.limit_v)

        target_dur = config.stim.dur_s
        train_plot_sr = TARGET_N_SAMPLES_PULSE_PLOT / target_dur

        cur_step = self.stimulus_view.stimulus_cards.current_step
        self.stimulus_view.plotWidget.setTitle(
            f"Stimulus {cur_step + 1}/{config.n_steps}"
        )
        y, t = self.app_model.stim_generator.sample_at_idx(train_plot_sr, cur_step)
        color = self.stimulus_view.plotWidget.getAxis("left").textPen().color()
        self.stimulus_view.update_train_plot((t, y), color=color, width=1)
        stimulus = self.app_model.stim_generator.stims[cur_step]
        intervals = []
        for pulse in stimulus.pulses:
            _, start, count = stimulus.pulse_overlap(pulse, train_plot_sr)
            intervals.append((start / train_plot_sr, (start + count) / train_plot_sr))
        self.stimulus_view.preview_view_box.pulse_intervals = intervals

        cur_tab = self.stimulus_view.ui.segmentTabWidget.currentIndex()
        pulses = stimulus.pulses
        if 0 <= cur_tab < len(pulses):
            pulse = pulses[cur_tab]
            if pulse.dur_s <= 0:
                if 0 <= pulse.start_s <= target_dur:
                    # A collapsed pulse has only an endpoint at its configured start.
                    self.stimulus_view.start_handle.hide()
                    self.stimulus_view.show_duration_handle(pulse.start_s)
            else:
                self._plot_highlighted_pulse(pulse, train_plot_sr, cur_step, cur_tab)

    def _plot_highlighted_pulse(
        self, pulse: Pulse, sample_rate: float, step: int, tab: int
    ) -> None:
        """Draw the visible pulse samples and their editing controls."""
        generator = self.app_model.stim_generator
        y, t = generator.sample_at_idx(sample_rate, step, tab)
        self.stimulus_view.update_train_plot((t, y), color="#228be6", width=2)
        if not t.size:
            return

        # The end boundary is one sample interval beyond the last visible sample.
        end_s = t[-1] + 1 / sample_rate
        self.stimulus_view.draw_segment_bounds(t[0], end_s)
        limit = generator.config.limit_v
        level = max(-limit, min(pulse.amp_v, limit))
        top_v = level if pulse.is_monophasic else abs(level)
        self.stimulus_view.position_pulse_handles(t[0], end_s, top_v)
