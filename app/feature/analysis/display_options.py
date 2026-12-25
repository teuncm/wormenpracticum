from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from app.feature.analysis.analysis_names import DisplayOption


class AnalysisDisplayOptions:
    """Provide checkable plot visibility actions for an analysis tab."""

    def __init__(self, view: QWidget):
        self.detection_bounds = QAction("Show detection bound markers", view)
        self.detection_lines = QAction("Show detection bound lines", view)
        self.stimulus_onsets = QAction("Show stimulus onsets", view)
        self.minimum = QAction("Show minimum markers", view)
        self.maximum = QAction("Show maximum markers", view)

        self.minimum.setToolTip(
            "Mark the deepest trough in each detection window."
        )
        self.maximum.setToolTip(
            "Mark the tallest peak in each detection window."
        )

        self.actions = (
            self.detection_bounds,
            self.detection_lines,
            self.stimulus_onsets,
            self.minimum,
            self.maximum,
        )
        self.by_name = {
            DisplayOption.DETECTION_BOUNDS: self.detection_bounds,
            DisplayOption.DETECTION_LINES: self.detection_lines,
            DisplayOption.STIMULUS_ONSETS: self.stimulus_onsets,
            DisplayOption.MINIMUM: self.minimum,
            DisplayOption.MAXIMUM: self.maximum,
        }
        for action in self.actions:
            action.setCheckable(True)
            action.setChecked(action not in (self.stimulus_onsets, self.detection_lines))
