"""Save the current plot as a PNG, PDF, or SVG from its context menu."""

from pathlib import Path

import pyqtgraph as pg
from pyqtgraph.exporters import ImageExporter
from pyqtgraph.exporters.Exporter import Exporter
from PySide6.QtCore import QIODevice, QMarginsF, QRectF, QSaveFile, Qt
from PySide6.QtGui import QPageSize, QPaintDevice, QPainter, QPdfWriter
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

_FILE_FILTERS = {
    "png": "PNG Image (*.png)",
    "pdf": "PDF Document (*.pdf)",
    "svg": "SVG Image (*.svg)",
}


def install_plot_save_menu(plot: pg.PlotWidget) -> None:
    """Replace pyqtgraph's menus with the app's plot save actions."""
    plot.setMenuEnabled(False)
    plot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    menu = QMenu(plot)
    menu.addAction("Save as PNG…").triggered.connect(lambda: _save_plot(plot, "png"))
    menu.addAction("Save as PNG (HQ)…").triggered.connect(
        lambda: _save_plot(plot, "png", scale=2)
    )
    menu.addAction("Save as PDF…").triggered.connect(lambda: _save_plot(plot, "pdf"))
    menu.addAction("Save as SVG…").triggered.connect(lambda: _save_plot(plot, "svg"))
    plot.customContextMenuRequested.connect(
        lambda position: menu.popup(plot.viewport().mapToGlobal(position))
    )


def _save_plot(plot: pg.PlotWidget, suffix: str, *, scale: int = 1) -> None:
    """Choose a destination and save the plot with its current axes and overlays."""
    item = plot.getPlotItem()
    if item is None:
        return

    format_label = f"{suffix.upper()} (HQ)" if scale == 2 else suffix.upper()
    dialog = QFileDialog(plot, f"Save Plot as {format_label}")
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setNameFilter(_FILE_FILTERS[suffix])
    dialog.setDefaultSuffix(suffix)
    dialog.selectFile("plot")
    if not dialog.exec():
        return

    path = dialog.selectedFiles()[0]
    if Path(path).suffix.lower() != f".{suffix}":
        QMessageBox.warning(plot, "Plot Save Failed", f"Use a .{suffix} file extension.")
        return

    try:
        if suffix == "svg":
            saved = _save_svg(item, plot, path)
        elif suffix == "pdf":
            saved = _save_pdf(item, plot, path)
        else:
            saved = _save_png(item, path, scale)
        if saved:
            return
    except (OSError, RuntimeError, ValueError) as error:
        QMessageBox.warning(plot, "Plot Save Failed", f"Could not save the plot.\n{error}")
        return

    QMessageBox.warning(plot, "Plot Save Failed", f"Could not save the plot to {path}.")


def _save_png(item: pg.PlotItem, path: str, scale: int) -> bool:
    """Render the plot at the requested multiple of its on-screen pixel size."""
    exporter = ImageExporter(item)
    if scale != 1:
        parameters = exporter.parameters()
        width = parameters.param("width")
        height = parameters.param("height")

        # Set both dimensions explicitly to double any pixel rounding as well.
        width.setValue(width.value() * scale, blockSignal=exporter.widthChanged)
        height.setValue(height.value() * scale, blockSignal=exporter.heightChanged)

    return bool(exporter.export(path))


def _save_pdf(item: pg.PlotItem, plot: pg.PlotWidget, path: str) -> bool:
    """Render the plot into a single vector page sized to the current view."""
    exporter = Exporter(item)
    source = exporter.getSourceRect()
    if source.isEmpty():
        return False

    writer = QPdfWriter(path)
    dpi = 96
    writer.setResolution(dpi)
    writer.setPageSize(
        QPageSize(
            source.size() * (72 / dpi),
            QPageSize.Unit.Point,
            matchPolicy=QPageSize.SizeMatchPolicy.ExactMatch,
        )
    )
    writer.setPageMargins(QMarginsF())
    target = QRectF(writer.pageLayout().paintRectPixels(dpi))
    return _render_vector_plot(exporter, plot, writer, target)


def _save_svg(item: pg.PlotItem, plot: pg.PlotWidget, path: str) -> bool:
    """Render the visible plot as SVG 1.1 so its view-box clipping is preserved."""
    exporter = Exporter(item)
    size = QRectF(exporter.getSourceRect()).size().toSize()
    if size.isEmpty():
        return False

    output = QSaveFile(path)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        return False

    generator = QSvgGenerator(QSvgGenerator.SvgVersion.Svg11)
    generator.setOutputDevice(output)
    generator.setResolution(96)
    generator.setSize(size)
    target = QRectF(0, 0, size.width(), size.height())
    generator.setViewBox(target)
    return _render_vector_plot(exporter, plot, generator, target) and output.commit()


def _render_vector_plot(
    exporter: Exporter, plot: pg.PlotWidget, device: QPaintDevice, target: QRectF
) -> bool:
    """Render the plot scene onto a vector page with its current theme."""
    painter = QPainter()
    if not painter.begin(device):
        return False

    background = plot.backgroundBrush()
    try:
        painter.fillRect(target, background)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        exporter.setExportMode(
            True,
            {
                "antialias": True,
                "background": background.color(),
                "painter": painter,
                "resolutionScale": 1.0,
            },
        )
        exporter.render(painter, target, exporter.getSourceRect())
    finally:
        exporter.setExportMode(False)
        saved = painter.end()

    return saved
