from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget


class AnalysisDisplayOptions:
    """Keep plot visibility choices independent for each analysis tab."""

    def __init__(self, view: QWidget):
        self.detection_bounds = QAction("Show detection bounds", view)
        self.stimulus_onsets = QAction("Show stimulus onsets", view)
        self.minimum = QAction("Show minimum markers", view)
        self.maximum = QAction("Show maximum markers", view)

        self.minimum.setToolTip(
            "Mark the first occurrence of the minimum voltage in each stimulus."
        )
        self.maximum.setToolTip(
            "Mark the first occurrence of the maximum voltage in each stimulus."
        )

        self.actions = (
            self.detection_bounds,
            self.stimulus_onsets,
            self.minimum,
            self.maximum,
        )
        for action in self.actions:
            action.setCheckable(True)
            action.setChecked(True)
