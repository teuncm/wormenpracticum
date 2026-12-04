import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QContextMenuEvent, QImage
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QMenu,
    QMessageBox,
    QTabWidget,
    QToolButton,
)

from app.shared.view_helpers import active_plot_item, create_plot_widget


@pytest.mark.parametrize(
    ("label", "suffix", "scale"),
    [
        ("PNG", "png", 1),
        ("PNG (HQ)", "png", 2),
        ("PDF", "pdf", 1),
    ],
)
def test_plot_context_menu_saves_the_selected_format(monkeypatch, tmp_path, label, suffix, scale):
    app = QApplication.instance() or QApplication([])
    suggested_stem = "record-pin-assignments"
    saved_stem = "trace" if scale == 2 else suggested_stem
    path = tmp_path / f"{saved_stem}_261205-103029.{suffix}"
    times = iter((datetime(2026, 12, 5, 10, 30, 20), datetime(2026, 12, 5, 10, 30, 29)))
    warnings = []
    replacements = []

    class SaveDialog(QFileDialog):
        def exec(self):
            [file_filter] = self.nameFilters()
            assert file_filter.endswith(f"(*.{suffix})")
            self.setDirectory(str(tmp_path))
            assert Path(self.selectedFiles()[0]).name == f"{suggested_stem}_261205-103020.{suffix}"
            if scale == 2:
                self.selectFile("trace")
            return self.DialogCode.Accepted

    monkeypatch.setattr("app.shared.plot_export.QFileDialog", SaveDialog)
    monkeypatch.setattr("app.shared.plot_export.datetime", SimpleNamespace(now=lambda: next(times)))
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )

    def confirm_replacement(_parent, _title, message, **_kwargs):
        replacements.append(message)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm_replacement)
    if scale == 2:
        path.write_bytes(b"Previous export")

    frame, plot = create_plot_widget(title="Pin assignments", x_label="Time", y_label="Voltage")
    tabs = QTabWidget()
    tabs.addTab(frame, "2. Record")
    try:
        plot.plot([0, 1, 2], [0, 1, 0])
        plot.setYRange(-0.2, 0.6)
        tabs.resize(480, 330)
        tabs.show()
        app.processEvents()

        viewport = plot.viewport()
        position = viewport.rect().center()
        event = QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, position, viewport.mapToGlobal(position)
        )
        QApplication.sendEvent(viewport, event)
        menu = plot.findChild(QMenu)
        assert menu is not None and menu.isVisible()
        assert frame.findChild(QToolButton) is None
        actions = {action.text(): action for action in menu.actions()}
        assert list(actions) == [
            "Save as PNG…",
            "Save as PNG (HQ)…",
            "Save as PDF…",
        ]
        item = active_plot_item(plot)
        assert not item.menuEnabled()
        assert not plot.getViewBox().menuEnabled()

        menu.close()
        actions[f"Save as {label}…"].trigger()
        assert not warnings
        assert replacements == ([f"Replace the existing file {path.name}?"] if scale == 2 else [])
        if suffix == "pdf":
            document = QPdfDocument(plot)
            assert document.load(str(path)) == QPdfDocument.Error.None_
            assert document.pageCount() == 1
            image = document.render(0, document.pagePointSize(0).toSize())
            document.close()
        else:
            image = QImage(str(path))
            bounds = item.mapRectToDevice(item.boundingRect())
            assert bounds is not None
            assert image.width() == int(bounds.width()) * scale
            assert image.height() == int(bounds.height()) * scale
        assert not image.isNull()
        assert image.width() / image.height() == pytest.approx(
            plot.width() / plot.height(), rel=0.01
        )
        assert any(
            image.pixel(x, image.height() // 2) != image.pixel(0, 0)
            for x in range(image.width())
        )
    finally:
        tabs.close()
        tabs.deleteLater()
        app.processEvents()
