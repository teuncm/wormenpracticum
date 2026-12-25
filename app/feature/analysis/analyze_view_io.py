from app.feature.analysis.analysis_names import Analysis
from app.feature.analysis.io_response_plot import IOResponsePlot
from app.feature.analysis.single_pin_view import SinglePinAnalysisView
from app.ui.generated.analyze_io_window import Ui_AnalyzeIOWindow


class AnalyzeIOView(SinglePinAnalysisView):
    """Compare response magnitudes with the stimulation voltage."""

    def __init__(self) -> None:
        super().__init__(Ui_AnalyzeIOWindow(), Analysis.IO)
        self.response_plot = IOResponsePlot()
        self._setup_plots(self.response_plot, "ioPlotSplitter")

    def _update_response_plot(self, *, preserve_range: bool) -> None:
        self.response_plot.set_peaks(
            self._response_peaks,
            mode=self.measurement_selector.measurement,
            threshold_v=self.measurement_selector.threshold_v,
            pin=self.selected_pin,
            has_bounds=self.region_editor.can_detect,
            preserve_range=preserve_range,
        )
