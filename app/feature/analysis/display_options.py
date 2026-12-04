from collections.abc import Iterable
from functools import partial

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QTabWidget, QWidget

from app.shared.deferred_tab_draw import DeferredTabDraw


class AnalysisDisplayOptions:
    """Provide checkable plot visibility actions for an analysis tab."""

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


def share_display_option(
    tabs: QTabWidget, view_actions: Iterable[tuple[QWidget, QAction]]
) -> None:
    """Share one check state and apply it when each tab becomes active."""
    view_actions = tuple(view_actions)
    checked = view_actions[0][1].isChecked()

    def apply_to_view(action: QAction) -> None:
        action.setChecked(checked)

    updates = [
        DeferredTabDraw(partial(apply_to_view, action), view.parentWidget(), tabs)
        for view, action in view_actions
    ]

    def synchronize(enabled: bool) -> None:
        # Applying a pending update can emit toggled again with the same state.
        nonlocal checked
        if enabled == checked:
            return

        checked = enabled
        for update in updates:
            update.request()

    for _, action in view_actions:
        action.toggled.connect(synchronize)
