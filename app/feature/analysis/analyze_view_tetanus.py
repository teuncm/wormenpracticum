from app.feature.analysis.analysis_names import Analysis
from app.feature.analysis.single_pin_view import SinglePinAnalysisView
from app.feature.analysis.tetanus_response_plot import TetanusResponsePlot
from app.ui.generated.analyze_tetanus_window import Ui_AnalyzeTetanusWindow


class AnalyzeTetanusView(SinglePinAnalysisView):
    """Track peak voltage over successive stimuli on one pin."""

    def __init__(self) -> None:
        super().__init__(Ui_AnalyzeTetanusWindow(), Analysis.TETANUS)
        self.response_plot = TetanusResponsePlot()
        self._setup_plots(self.response_plot, "tetanusPlotSplitter")

    def _update_response_plot(self, *, preserve_range: bool) -> None:
        self.response_plot.set_peaks(
            self._response_peaks,
            mode=self.measurement_selector.measurement,
            threshold_v=self.measurement_selector.threshold_v,
            pin=self.selected_pin,
            recording_loaded=self._data is not None,
            preserve_range=preserve_range,
        )
