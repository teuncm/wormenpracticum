"""Undo complete stimulus edits using immutable design snapshots."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QKeyEvent, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import QMenu, QTabWidget, QWidget

from app.app_model import AppModel
from app.feature.stimulus.stimulus_config import StimulusConfig


class _DesignEdit(QUndoCommand):
    def __init__(self, model: AppModel, before: StimulusConfig, after: StimulusConfig):
        super().__init__()
        self.model = model
        self.before = before
        self.after = after

    def undo(self) -> None:
        self.model.update_stim_config(self.before)

    def redo(self) -> None:
        self.model.update_stim_config(self.after)


class DesignHistory(QUndoStack):
    """Keep edits local to Design and combine live handle movements on release."""

    def __init__(self, model: AppModel, owner: QWidget):
        super().__init__(owner)
        self._owner = owner
        self.setUndoLimit(100)
        self.model = model
        self._drag_start: StimulusConfig | None = None

    def install_actions(self, menu: QMenu, tabs: QTabWidget) -> None:
        """Only claim the standard shortcuts while the designer is active."""
        undo = self.createUndoAction(menu)
        redo = self.createRedoAction(menu)
        undo.setShortcuts(QKeySequence.StandardKey.Undo)
        redo.setShortcuts(QKeySequence.StandardKey.Redo)
        first = menu.actions()[0]
        menu.insertActions(first, [undo, redo])
        separator = menu.insertSeparator(first)

        def update_visibility():
            page = tabs.currentWidget()
            active = page is not None and page.isAncestorOf(self._owner)
            for action in (undo, redo, separator):
                action.setVisible(active)

        tabs.currentChanged.connect(update_visibility)
        update_visibility()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Spinboxes claim standard shortcuts before the Edit menu receives them."""
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.matches(QKeySequence.StandardKey.Undo):
                self.undo()
                return True
            if event.matches(QKeySequence.StandardKey.Redo):
                self.redo()
                return True
        return False

    def begin_drag(self) -> None:
        self._drag_start = self.model.stim_config

    def finish_drag(self) -> None:
        before, self._drag_start = self._drag_start, None
        if before is not None and before != self.model.stim_config:
            # The final snapshot is already live, so Qt's initial redo is a no-op.
            self.push(_DesignEdit(self.model, before, self.model.stim_config))

    def edit(self, design: StimulusConfig) -> None:
        before = self.model.stim_config
        if before == design:
            return
        if self._drag_start is not None:
            self.model.update_stim_config(design)
        else:
            self.push(_DesignEdit(self.model, before, design))
