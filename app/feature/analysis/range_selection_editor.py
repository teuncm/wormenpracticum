"""Qt editing state for the pin and stimulus range syntax."""

from collections.abc import Iterable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from app.feature.analysis.display_selection import parse_display_selection


def insert_selection_form(
    layout: QVBoxLayout,
    pins: QWidget,
    stimuli: QWidget,
    *,
    form: QFormLayout | None = None,
) -> QFormLayout:
    """Give range editors and single-selection dropdowns the same two-column layout."""
    # Some selectors come from Designer, others are created by the analysis view.
    for editor in (pins, stimuli):
        if layout.indexOf(editor) >= 0:
            layout.removeWidget(editor)

        # Leave room for a short range even when the plot takes most of the width.
        if isinstance(editor, QLineEdit):
            editor.setMinimumWidth(
                editor.fontMetrics().horizontalAdvance("1,3,5-8") + 16
            )

    # Analysis tabs already have detection rows. Preview only needs the selectors.
    if form is None:
        form = QFormLayout()
        layout.insertLayout(1, form)

    form.setContentsMargins(0, 0, 0, 0)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.insertRow(0, "Pins on display", pins)
    form.insertRow(1, "Stimuli on display", stimuli)
    return form


class RangeSelectionEditor(QObject):
    """Keep the last valid selection across edits and recording changes."""

    changed = Signal(str)
    error_changed = Signal()

    def __init__(self, edit: QLineEdit):
        super().__init__(edit)
        self._edit = edit
        self._available: tuple[int, ...] = ()
        self.text = ""
        self.error = ""
        edit.editingFinished.connect(self._apply)

    def set_available(self, ids: Iterable[int]) -> None:
        self._available = tuple(ids)
        self._edit.setEnabled(bool(self._available))
        if not self._available:
            self._set_error("")

    def selected(self) -> list[int]:
        """Return the available IDs that match the last accepted selection."""
        return parse_display_selection(self.text, self._available, strict=False)

    def receive(self, text: str) -> None:
        """Accept a selection from another tab without emitting an edit."""
        self.text = text
        self._edit.setText(text)
        self._set_error("")

    def _apply(self) -> None:
        if not self._available:
            return
        text = self._edit.text().strip()
        try:
            parse_display_selection(text, self._available)
        except ValueError as exc:
            self._set_error(str(exc))
            return
        self._set_error("")
        if text != self.text:
            self.text = text
            self.changed.emit(text)

    def _set_error(self, message: str) -> None:
        if self.error != message:
            self.error = message
            self.error_changed.emit()


def bind_range_errors(
    label: QLabel, *editors: RangeSelectionEditor, hide_when_empty: bool = False
) -> None:
    """Show range errors together when controls share a status label."""

    def update() -> None:
        message = " ".join(editor.error for editor in editors if editor.error)
        label.setText(message)
        if hide_when_empty:
            label.setVisible(bool(message))

    for editor in editors:
        editor.error_changed.connect(update)
    update()
