"""Serialize synchronous Qt model edits, including edits requested by a slot."""

from collections import deque
from collections.abc import Callable
from functools import partial, wraps
from typing import Concatenate

from PySide6.QtCore import QObject, QThread


class Model(QObject):
    """Keep edits on the owner thread and deliver each change to all observers."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._updates: deque[Callable[[], None]] = deque()


def model_update[M: Model, **P](
    method: Callable[Concatenate[M, P], None],
) -> Callable[Concatenate[M, P], None]:
    """Run nested requests after all slots have observed the current commit."""

    @wraps(method)
    def submit(model: M, /, *args: P.args, **kwargs: P.kwargs) -> None:
        if model.thread() != QThread.currentThread():
            raise RuntimeError("Model updates must run on the owning Qt thread.")

        # Queue the command, not a precomputed snapshot that could overwrite
        # changes committed by earlier subscribers to the same signal.
        updates = model._updates
        updates.append(partial(method, model, *args, **kwargs))
        if len(updates) > 1:
            return

        try:
            while updates:
                updates[0]()
                updates.popleft()
        finally:
            updates.clear()

    return submit
