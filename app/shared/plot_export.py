"""Save plot images and export analysis points from the plot context menu."""

import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyqtgraph as pg
from pyqtgraph.exporters import ImageExporter
from pyqtgraph.exporters.Exporter import Exporter
from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox, QTabWidget

from app.shared.data_io import export_csv

_FILE_FILTERS = {
    "csv": "CSV Data (*.csv)",
    "png": "PNG Image (*.png)",
    "pdf": "PDF Document (*.pdf)",
}
_SAVE_TIMESTAMP_FORMAT = "%y%m%d-%H%M%S"


def install_plot_save_menu(
    plot: pg.PlotWidget, name: str, csv_data: Callable[[], pd.DataFrame] | None = None
) -> None:
    """Replace pyqtgraph's menus with the app's plot save actions."""
    plot.setMenuEnabled(False)
    plot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    menu = QMenu(plot)
    menu.addAction("Save as PNG…").triggered.connect(lambda: _save_plot(plot, name, "png"))
    menu.addAction("Save as PNG (HQ)…").triggered.connect(
        lambda: _save_plot(plot, name, "png", scale=2)
    )
    menu.addAction("Save as PDF…").triggered.connect(lambda: _save_plot(plot, name, "pdf"))
    if csv_data is not None:
        menu.addSeparator()
        menu.addAction("Export plot data as CSV…").triggered.connect(
            lambda: _export_points(plot, name, csv_data())
        )

    plot.customContextMenuRequested.connect(
        lambda position: menu.popup(plot.viewport().mapToGlobal(position))
    )


def _plot_filename_stem(plot: pg.PlotWidget, name: str) -> str:
    """Combine the plot name with its tab label, omitting the tab's step number."""
    plot_name = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "plot"
    parent = plot.parentWidget()
    while parent is not None:
        if isinstance(parent, QTabWidget):
            for index in range(parent.count()):
                page = parent.widget(index)
                if page is not None and page.isAncestorOf(plot):
                    label = re.sub(r"^\d+[a-z]?\.?\s+(?:•\s+)?", "", parent.tabText(index).lower())
                    tab_name = re.sub(r"[^a-z0-9]+", "-", label).strip("-")
                    if tab_name and tab_name != plot_name:
                        return f"{tab_name}-{plot_name}"
                    return plot_name
        parent = parent.parentWidget()
    return plot_name


def _export_points(plot: pg.PlotWidget, name: str, data: pd.DataFrame) -> None:
    """Snapshot all plotted points before opening the modal save dialog."""
    if data.empty:
        QMessageBox.information(plot, "Export Plot Data", "There are no points to export.")
        return

    destination = _plot_destination(plot, name, "csv")
    if destination is not None:
        error = export_csv(destination, data)
        if error:
            QMessageBox.warning(plot, "Plot Export Failed", f"Could not export plot data.\n{error}")


def _plot_destination(
    plot: pg.PlotWidget, name: str, suffix: str, scale: int = 1
) -> Path | None:
    """Use the same timestamp and overwrite rules for plot images and data."""
    format_label = f"{suffix.upper()} (HQ)" if scale == 2 else suffix.upper()
    dialog = QFileDialog(plot, f"Save Plot as {format_label}")
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setNameFilter(_FILE_FILTERS[suffix])
    dialog.setDefaultSuffix(suffix)
    # Confirm replacement against the final timestamped path after the dialog closes.
    dialog.setOption(QFileDialog.Option.DontConfirmOverwrite)
    suggested_stem = _plot_filename_stem(plot, name)
    timestamp = datetime.now().strftime(_SAVE_TIMESTAMP_FORMAT)
    dialog.selectFile(f"{suggested_stem}_{timestamp}")
    if not dialog.exec():
        return None

    selected = Path(dialog.selectedFiles()[0])
    if selected.suffix.lower() != f".{suffix}":
        QMessageBox.warning(plot, "Plot Save Failed", f"Use a .{suffix} file extension.")
        return None

    stem = re.sub(r"_\d{6}-\d{6}$", "", selected.stem) or suggested_stem
    timestamp = datetime.now().strftime(_SAVE_TIMESTAMP_FORMAT)
    destination = selected.with_name(f"{stem}_{timestamp}{selected.suffix}")
    if destination.exists() and QMessageBox.question(
        plot, "Replace Plot", f"Replace the existing file {destination.name}?",
        defaultButton=QMessageBox.StandardButton.No,
    ) != QMessageBox.StandardButton.Yes:
        return None

    return destination


def _save_plot(plot: pg.PlotWidget, name: str, suffix: str, *, scale: int = 1) -> None:
    """Choose a destination and save the plot with its current axes and overlays."""
    item = plot.getPlotItem()
    if item is None:
        return

    destination = _plot_destination(plot, name, suffix, scale)
    if destination is None:
        return

    path = str(destination)
    try:
        if suffix == "pdf":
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

    painter = QPainter()
    if not painter.begin(writer):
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
        exporter.render(painter, target, source)
    finally:
        exporter.setExportMode(False)
        saved = painter.end()

    return saved
