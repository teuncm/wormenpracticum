import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QContextMenuEvent, QImage, QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QToolButton

from app.shared.view_helpers import active_plot_item, create_plot_widget


@pytest.mark.parametrize(
    ("label", "suffix", "scale"),
    [
        ("PNG", "png", 1),
        ("PNG (HQ)", "png", 2),
        ("PDF", "pdf", 1),
        ("SVG", "svg", 1),
    ],
)
def test_plot_context_menu_saves_the_selected_format(monkeypatch, tmp_path, label, suffix, scale):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / f"trace.{suffix}"
    warnings = []

    class SaveDialog(QFileDialog):
        def exec(self):
            [file_filter] = self.nameFilters()
            assert file_filter.endswith(f"(*.{suffix})")
            self.setDirectory(str(tmp_path))
            self.selectFile("trace")
            assert Path(self.selectedFiles()[0]) == path
            return self.DialogCode.Accepted

    monkeypatch.setattr("app.shared.plot_export.QFileDialog", SaveDialog)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message)
    )
    frame, plot = create_plot_widget(title="Example trace", x_label="Time", y_label="Voltage")
    try:
        plot.plot([0, 1, 2], [0, 1, 0])
        plot.setYRange(-0.2, 0.6)
        frame.resize(480, 300)
        frame.show()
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
            "Save as SVG…",
        ]
        item = active_plot_item(plot)
        assert not item.menuEnabled()
        assert not plot.getViewBox().menuEnabled()

        menu.close()
        actions[f"Save as {label}…"].trigger()
        assert not warnings
        if suffix == "pdf":
            document = QPdfDocument(plot)
            assert document.load(str(path)) == QPdfDocument.Error.None_
            assert document.pageCount() == 1
            image = document.render(0, document.pagePointSize(0).toSize())
            document.close()
        elif suffix == "svg":
            renderer = QSvgRenderer(str(path))
            assert renderer.isValid()
            assert "clip-path=" in path.read_text(encoding="utf-8")
            image = QImage(renderer.defaultSize(), QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            with QPainter(image) as painter:
                renderer.render(painter)
        else:
            image = QImage(str(path))
            bounds = item.mapRectToDevice(item.boundingRect())
            assert bounds is not None
            assert image.width() == int(bounds.width()) * scale
            assert image.height() == int(bounds.height()) * scale
        assert not image.isNull()
        assert image.width() / image.height() == pytest.approx(480 / 300, rel=0.01)
        assert any(
            image.pixel(x, image.height() // 2) != image.pixel(0, 0)
            for x in range(image.width())
        )
    finally:
        frame.close()
        frame.deleteLater()
        app.processEvents()
