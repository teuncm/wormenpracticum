import json
from dataclasses import asdict
from datetime import datetime
from functools import cache

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QWidget,
)

from app.app_model import AppModel
from app.feature.debug.debug_text import DebugTextEdit
from app.shared.resource_path import resource_path
from app.shared.view_helpers import setup_ui_custom
from app.ui.generated.debug_window import Ui_DebugWindow


@cache
def _debug_font_family() -> str:
    """Register the bundled font once for the lifetime of the app."""
    font_id = QFontDatabase.addApplicationFont(resource_path("app/ui/fonts/CascadiaMono.ttf"))
    if font_id >= 0:
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            return families[0]

    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


class DebugView(QWidget):
    _sections = (
        ("stim_config", "Stimulus"),
        ("protocol_config", "Protocol"),
        ("filter_config", "Filter"),
        ("experiment_config", "Experiment config"),
        ("experiment_metadata", "Metadata"),
    )

    def __init__(self, app_model: AppModel):
        super().__init__()

        self.app_model = app_model
        self.ui = Ui_DebugWindow()
        self.ui.setupUi(self)

        setup_ui_custom(self)

        self.resize(800, 660)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        self.setup_widgets()

    def setup_widgets(self):
        toolbar = QHBoxLayout()

        self.searchLineEdit = QLineEdit()
        self.searchLineEdit.setPlaceholderText("Search")
        self.searchLineEdit.textChanged.connect(self._highlight_search_matches)
        self.searchLineEdit.returnPressed.connect(self.find_next)
        toolbar.addWidget(self.searchLineEdit)

        previous_button = QPushButton("Previous")
        previous_button.clicked.connect(self.find_previous)
        toolbar.addWidget(previous_button)

        next_button = QPushButton("Next")
        next_button.clicked.connect(self.find_next)
        toolbar.addWidget(next_button)

        self.searchResultLabel = QLabel()
        toolbar.addWidget(self.searchResultLabel)

        toolbar.addStretch()

        self.last_refresh_label = QLabel()
        toolbar.addWidget(self.last_refresh_label)

        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(refresh_button)

        self.ui.verticalLayout.addLayout(toolbar)

        sections = QHBoxLayout()
        self.section_buttons: dict[str, QPushButton] = {}

        for key, label in self._sections:
            button = QPushButton(label)
            button.setEnabled(False)
            button.clicked.connect(lambda _checked, key=key: self._search_section(key))
            self.section_buttons[key] = button
            sections.addWidget(button)

        sections.addStretch()
        self.ui.verticalLayout.addLayout(sections)

        self.debugTextEdit = DebugTextEdit()
        self.debugTextEdit.setPlaceholderText("Click Refresh to load the app state.")
        self.set_snapshot_font_size(self.font().pointSize())
        self.ui.verticalLayout.addWidget(self.debugTextEdit)

    def set_snapshot_font_size(self, point_size: int) -> None:
        """Set the font size for the snapshot and its line numbers."""
        self.debugTextEdit.setFont(QFont(_debug_font_family(), point_size))

    def refresh(self):
        """Capture and timestamp the app state when the user clicks Refresh."""
        cursor = self.debugTextEdit.textCursor()
        cursor_position = cursor.position()
        vertical_scroll = self.debugTextEdit.verticalScrollBar().value()
        horizontal_scroll = self.debugTextEdit.horizontalScrollBar().value()

        snapshot = self._app_model_snapshot()
        self.debugTextEdit.setPlainText(json.dumps(snapshot, indent=2, default=str))

        for key, button in self.section_buttons.items():
            button.setEnabled(key in snapshot)

        # Replacing the document resets the cursor and scrollbars.
        cursor = QTextCursor(self.debugTextEdit.document())
        cursor.setPosition(min(cursor_position, len(self.debugTextEdit.toPlainText())))
        self.debugTextEdit.setTextCursor(cursor)
        self.debugTextEdit.verticalScrollBar().setValue(vertical_scroll)
        self.debugTextEdit.horizontalScrollBar().setValue(horizontal_scroll)
        self._highlight_search_matches()

        refreshed_at = datetime.now().strftime("%H:%M:%S")
        self.last_refresh_label.setText(f"Last refresh: {refreshed_at}")

    def _search_section(self, key: str) -> None:
        """Fill the search box and jump directly to the top-level JSON key."""
        self.searchLineEdit.setText(key)

        # The snapshot uses two-space indentation, so nested keys cannot match.
        key_pattern = QRegularExpression.escape(json.dumps(key))
        cursor = self.debugTextEdit.document().find(
            QRegularExpression(f"^  {key_pattern}:")
        )

        if not cursor.isNull():
            self.debugTextEdit.setTextCursor(cursor)
            self.debugTextEdit.centerCursor()

    def find_next(self):
        self._find_search_text()

    def find_previous(self):
        self._find_search_text(QTextDocument.FindFlag.FindBackward)

    def _find_search_text(self, flags=None):
        if flags is None:
            flags = QTextDocument.FindFlag(0)
        search_text = self.searchLineEdit.text()
        if not search_text:
            return

        if self.debugTextEdit.find(search_text, flags):
            return

        cursor = self.debugTextEdit.textCursor()
        if flags & QTextDocument.FindFlag.FindBackward:
            cursor.movePosition(QTextCursor.MoveOperation.End)
        else:
            cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.debugTextEdit.setTextCursor(cursor)
        self.debugTextEdit.find(search_text, flags)

    def _highlight_search_matches(self):
        search_text = self.searchLineEdit.text()
        if not search_text:
            self.debugTextEdit.setExtraSelections([])
            self.searchResultLabel.setText("")
            return

        selections = []
        cursor = QTextCursor(self.debugTextEdit.document())
        match_format = QTextCharFormat()
        match_format.setBackground(QColor("#fff59d"))
        match_count = 0

        while True:
            cursor = self.debugTextEdit.document().find(search_text, cursor)
            if cursor.isNull():
                break

            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = match_format
            selections.append(selection)
            match_count += 1

        self.debugTextEdit.setExtraSelections(selections)
        self.searchResultLabel.setText(f"{match_count} match(es)")

    def _app_model_snapshot(self) -> dict:
        return {
            "stim_config": asdict(self.app_model.stim_config),
            "protocol_config": asdict(self.app_model.protocol_config),
            "filter_config": asdict(self.app_model.filter_config),
            "experiment_config": self.app_model.experiment_config,
            "experiment_metadata": self.app_model.experiment_metadata,
        }
