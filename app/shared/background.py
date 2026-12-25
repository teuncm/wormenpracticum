"""Run blocking file and device work off the GUI thread while the window repaints."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QCursor, QWindow
from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget

# One worker keeps saves, loads and captures in the order the user started them.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="background")

# A short operation finishes before the dialog appears, so it never flashes.
BUSY_DIALOG_DELAY_MS = 300

_USER_INPUT = frozenset({
    QEvent.Type.MouseButtonPress,
    QEvent.Type.MouseButtonRelease,
    QEvent.Type.MouseButtonDblClick,
    QEvent.Type.Wheel,
    QEvent.Type.KeyPress,
    QEvent.Type.KeyRelease,
    QEvent.Type.Shortcut,
    QEvent.Type.ShortcutOverride,
    QEvent.Type.Close,
    QEvent.Type.ContextMenu,
    QEvent.Type.Drop,
})


class _BusyDialog(QProgressDialog):
    """An indeterminate progress dialog that the user cannot dismiss early."""

    def __init__(self, label: str, parent: QWidget | None):
        super().__init__(label, None, 0, 0, parent)
        self.setWindowTitle("Please wait")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.finished_work = False
        # QProgressDialog would show itself after its own delay. Only the timer shows it.
        self.setMinimumDuration(2**31 - 1)

    def reject(self) -> None:
        # Escape must not hide the dialog while the work is still running.
        if self.finished_work:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.finished_work:
            super().closeEvent(event)
        else:
            event.ignore()


class _InputBlocker(QObject):
    """Discard user input to every window except the busy dialog.

    Qt's modality only applies once the dialog is visible, and only to input from the
    window system, so filter input for the whole operation.
    """

    def __init__(self, dialog: QWidget):
        super().__init__()
        self._dialog = dialog

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() not in _USER_INPUT:
            return False
        if isinstance(watched, QWindow):
            return watched is not self._dialog.windowHandle()
        return not (
            isinstance(watched, QWidget)
            and (watched is self._dialog or self._dialog.isAncestorOf(watched))
        )


class _Completion(QObject):
    """Deliver the worker's completion to the GUI thread."""

    done = Signal()


def run_in_background[T](
    function: Callable[..., T],
    *args,
    label: str,
    parent: QWidget | None = None,
) -> T:
    """Return the function's result, re-raising its exception, without freezing the GUI.

    User input is discarded and a modal busy dialog appears while the work runs, so the
    user cannot change the recording, start another operation or close the application.
    Timers and repaints keep running. The function must not touch Qt objects or the model.
    """
    future: Future[T] = _worker.submit(function, *args)
    if future.done():
        return future.result()

    app = QApplication.instance()
    loop = QEventLoop()
    completion = _Completion()
    # Queued, so the quit cannot arrive before the loop starts running.
    completion.done.connect(loop.quit, Qt.ConnectionType.QueuedConnection)
    future.add_done_callback(lambda _future: completion.done.emit())

    dialog = _BusyDialog(label, parent)
    blocker = _InputBlocker(dialog)
    reveal = QTimer()
    reveal.setSingleShot(True)
    reveal.timeout.connect(dialog.show)
    app.installEventFilter(blocker)
    QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
    reveal.start(BUSY_DIALOG_DELAY_MS)
    try:
        if not future.done():
            loop.exec()
    finally:
        reveal.stop()
        app.removeEventFilter(blocker)
        dialog.finished_work = True
        dialog.close()
        dialog.deleteLater()
        QApplication.restoreOverrideCursor()
    return future.result()
