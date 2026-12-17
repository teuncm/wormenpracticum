from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QCursor, QPalette
from PySide6.QtWidgets import (
    QFrame,
    QMainWindow,
    QMenu,
    QStyle,
    QStyleOptionTab,
    QStylePainter,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.shared.constants import APP_TITLE
from app.shared.view_helpers import set_global_plot_config
from app.ui.generated.app_window import Ui_AppWindow


class VerticalTabBar(QTabBar):
    """Custom tab bar to display tabs on the left side of the window
    with the correct text rotation."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hovered_index = -1
        self.setShape(QTabBar.Shape.RoundedWest)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMouseTracking(True)

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        # Swap width/height because west tabs are normally vertical.
        return QSize(size.height(), size.width() + 50)

    def paintEvent(self, event):
        painter = QStylePainter(self)
        try:
            for index in range(self.count()):
                option = QStyleOptionTab()
                self.initStyleOption(option, index)
                if index == self._hovered_index and self.isTabEnabled(index):
                    option.state |= QStyle.StateFlag.State_MouseOver
                else:
                    option.state &= ~QStyle.StateFlag.State_MouseOver

                # Important: draw the tab as a WEST tab.
                # This makes the selected tab connect to the page on the east/right side.
                option.shape = QTabBar.Shape.RoundedWest

                painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option)

                rect = option.rect.adjusted(8, 0, -8, 0)

                painter.drawItemText(
                    rect,
                    Qt.AlignmentFlag.AlignCenter.value,
                    option.palette,
                    bool(option.state & QStyle.StateFlag.State_Enabled),
                    option.text,
                    QPalette.ColorRole.ButtonText,
                )
        finally:
            painter.end()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._set_hovered_index(self.tabAt(event.position().toPoint()))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._set_hovered_index(-1)

    def _set_hovered_index(self, index):
        if index == self._hovered_index:
            return

        previous_index = self._hovered_index
        self._hovered_index = index

        if previous_index >= 0:
            self.update(self.tabRect(previous_index))
        if index >= 0:
            self.update(self.tabRect(index))


class HorizontalTabBar(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._hovered_index = -1
        self.setShape(QTabBar.Shape.RoundedNorth)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMouseTracking(True)

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        return QSize(size.width() + 80, size.height() + 5)

    def paintEvent(self, event):
        painter = QStylePainter(self)
        try:
            for index in range(self.count()):
                option = QStyleOptionTab()
                self.initStyleOption(option, index)
                option.text = " ".join(option.text.splitlines())
                if index == self._hovered_index and self.isTabEnabled(index):
                    option.state |= QStyle.StateFlag.State_MouseOver
                else:
                    option.state &= ~QStyle.StateFlag.State_MouseOver

                option.shape = QTabBar.Shape.RoundedNorth

                painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option)

                rect = option.rect.adjusted(8, 0, -8, 0)

                painter.drawItemText(
                    rect,
                    Qt.AlignmentFlag.AlignCenter.value,
                    option.palette,
                    bool(option.state & QStyle.StateFlag.State_Enabled),
                    option.text,
                    QPalette.ColorRole.ButtonText,
                )
        finally:
            painter.end()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._set_hovered_index(self.tabAt(event.position().toPoint()))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._set_hovered_index(-1)

    def _set_hovered_index(self, index):
        if index == self._hovered_index:
            return

        previous_index = self._hovered_index
        self._hovered_index = index

        if previous_index >= 0:
            self.update(self.tabRect(previous_index))
        if index >= 0:
            self.update(self.tabRect(index))


class AppView(QMainWindow):
    new_experiment_requested = Signal()
    data_clear_requested = Signal()
    data_load_requested = Signal()
    metadata_load_requested = Signal()
    metadata_save_requested = Signal()
    data_save_requested = Signal()
    stimulus_load_requested = Signal()
    stimulus_save_requested = Signal()
    protocol_load_requested = Signal()
    protocol_save_requested = Signal()
    stimulus_reset_requested = Signal()
    protocol_reset_requested = Signal()
    debug_requested = Signal()
    filtering_requested = Signal()
    about_requested = Signal()
    preferences_requested = Signal()
    recent_recording_requested = Signal(str)
    recent_recordings_clear_requested = Signal()
    closing = Signal()

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.ui = Ui_AppWindow()
        self.ui.setupUi(self)

        set_global_plot_config()

        self._recording_name: str | None = None
        tabs = self.ui.tabWidget
        tabs.clear()
        self.set_tab_orientation(vertical=False)
        tabs.setDocumentMode(True)
        tabs.currentChanged.connect(self._update_window_title)
        self._update_window_title()

        self._tab_view_actions: dict[QWidget, tuple[QAction, ...]] = {}
        self._visible_tab_view_actions: tuple[QAction, ...] = ()
        self._tab_view_separator = self.ui.menuView.insertSeparator(self.ui.actionDebug)
        self._tab_view_separator.setVisible(False)
        self._clipping_separator = QAction(self.ui.menuView)
        self._clipping_separator.setSeparator(True)
        tabs.currentChanged.connect(self._update_view_menu)

        self.ui.menuFile.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        self.ui.actionLoad_data.triggered.connect(self.on_load_triggered)
        self.ui.actionLoad_metadata.triggered.connect(self.metadata_load_requested.emit)
        self.ui.actionSave_metadata.triggered.connect(self.metadata_save_requested.emit)
        self.ui.actionNew.triggered.connect(self.new_experiment_requested.emit)
        self.ui.actionClear_data.triggered.connect(self.data_clear_requested.emit)
        self.ui.actionSave_data.triggered.connect(self.on_save_triggered)
        self.ui.actionLoad_stimulus.triggered.connect(self.stimulus_load_requested.emit)
        self.ui.actionSave_stimulus.triggered.connect(self.stimulus_save_requested.emit)
        self.ui.actionLoad_protocol.triggered.connect(self.protocol_load_requested.emit)
        self.ui.actionSave_protocol.triggered.connect(self.protocol_save_requested.emit)
        self.ui.actionReset_stimulus.triggered.connect(
            self.stimulus_reset_requested.emit
        )
        self.ui.actionReset_protocol.triggered.connect(
            self.protocol_reset_requested.emit
        )
        self.ui.actionDebug.triggered.connect(self.debug_requested.emit)
        self.ui.actionFiltering.triggered.connect(self.filtering_requested.emit)
        self.ui.actionAbout.triggered.connect(self.about_requested.emit)
        self.ui.actionPreferences.triggered.connect(self.preferences_requested.emit)
        self.ui.actionExit.triggered.connect(self.close)

        self.recent_menu = QMenu("Recent recordings", self.ui.menuFile)
        file_actions = self.ui.menuFile.actions()
        after_new = file_actions.index(self.ui.actionNew) + 1
        self.ui.menuFile.insertMenu(file_actions[after_new], self.recent_menu)
        self.set_recent_recordings([])

    def closeEvent(self, event):
        self.closing.emit()
        super().closeEvent(event)

    def set_recent_recordings(self, paths: list[str]) -> None:
        """List recently used recordings, most recent first."""
        menu = self.recent_menu
        menu.clear()
        for number, path in enumerate(paths, start=1):
            # Escape ampersands so Qt does not read them as mnemonics.
            name = Path(path).name.replace("&", "&&")
            action = menu.addAction(f"&{number} {name}" if number < 10 else name)
            action.setToolTip(path)
            action.setStatusTip(path)
            action.triggered.connect(
                lambda _checked=False, path=path: self.recent_recording_requested.emit(path)
            )
        if paths:
            menu.addSeparator()
            menu.addAction("Clear recent recordings").triggered.connect(
                self.recent_recordings_clear_requested.emit
            )
        menu.setToolTipsVisible(True)
        menu.setEnabled(bool(paths))

    def clear_tabs(self):
        self._tab_view_actions.clear()
        self.ui.tabWidget.clear()
        self._update_window_title()

    def set_tab_orientation(self, vertical: bool):
        tabs = self.ui.tabWidget
        if vertical:
            tabs.setTabBar(VerticalTabBar())
            tabs.setTabPosition(QTabWidget.TabPosition.West)
            tabs.tabBar().setShape(QTabBar.Shape.RoundedWest)
            tabs.setDocumentMode(True)
        else:
            tabs.setTabBar(HorizontalTabBar())
            tabs.setTabPosition(QTabWidget.TabPosition.North)
            tabs.tabBar().setShape(QTabBar.Shape.RoundedNorth)
            tabs.setDocumentMode(False)

    def add_tab(self, widget: QWidget, label: str) -> int:
        index = self.ui.tabWidget.addTab(self._create_tab_page_frame(widget), label)
        self._update_window_title()
        return index

    def _create_tab_page_frame(self, widget: QWidget) -> QFrame:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        frame.setFrameShadow(QFrame.Shadow.Plain)
        frame.setAutoFillBackground(False)

        widget.setBackgroundRole(QPalette.ColorRole.Window)
        widget.setAutoFillBackground(True)

        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(widget)

        return frame

    def set_current_tab(self, widget: QWidget) -> None:
        """Select a tab by its content widget, independent of tab order."""
        # add_tab wraps each content widget in the frame owned by QTabWidget.
        page = widget.parentWidget()
        if page is not None and self.ui.tabWidget.indexOf(page) >= 0:
            self.ui.tabWidget.setCurrentWidget(page)

    def set_tab_view_actions(
        self, widget: QWidget, clipping: QAction, actions: tuple[QAction, ...]
    ) -> None:
        """Group trace clipping separately from the other display options."""
        page = widget.parentWidget()
        if page is not None and self.ui.tabWidget.indexOf(page) >= 0:
            self._tab_view_actions[page] = (clipping, self._clipping_separator, *actions)
            if self.ui.tabWidget.currentWidget() is page:
                self._update_view_menu()

    def _update_view_menu(self) -> None:
        menu = self.ui.menuView
        for action in self._visible_tab_view_actions:
            menu.removeAction(action)

        page = self.ui.tabWidget.currentWidget()
        actions = self._tab_view_actions.get(page, ()) if page is not None else ()
        menu.insertActions(self._tab_view_separator, actions)
        self._tab_view_separator.setVisible(bool(actions))
        self._visible_tab_view_actions = actions

    def _update_window_title(self, index: int | None = None):
        if index is None:
            index = self.ui.tabWidget.currentIndex()

        tab_name = ""
        if index >= 0:
            tab_name = self._format_tab_name(self.ui.tabWidget.tabText(index))

        parts = [APP_TITLE, tab_name, self._recording_name or ""]
        self.setWindowTitle(" - ".join(part for part in parts if part))

    def set_recording_name(self, name: str | None) -> None:
        """Show the loaded recording's file name after the tab name."""
        self._recording_name = name
        self._update_window_title()

    def _format_tab_name(self, label: str) -> str:
        return " ".join(label.split())

    def on_load_triggered(self, checked=False):
        self.data_load_requested.emit()

    def on_save_triggered(self, checked=False):
        self.data_save_requested.emit()
