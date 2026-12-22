from collections.abc import Callable

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QSpinBox,
    QTabBar,
    QWidget,
)

from app.shared.constants import (
    DOUBLE_SPIN_NUM_DECIMALS,
    LEFT_LAYOUT_STRETCH,
    PLOT_GRID_ALPHA_DEFAULT,
    RIGHT_LAYOUT_STRETCH,
    TITLE_LABEL_POINT_SIZE_INCREASE,
    VIEW_MARGIN_DEFAULT,
    VIEW_SPACING_DEFAULT,
)
from app.shared.plot_axis import PlotAxis
from app.shared.plot_export import install_plot_save_menu
from app.shared.plot_theme import style_plot_controls


def set_global_plot_config() -> None:
    """Configure the plot style globally."""
    # Headless Qt platforms can paint plots without creating an OpenGL context.
    use_opengl = QApplication.platformName() not in {"minimal", "offscreen"}
    pg.setConfigOptions(background="w", foreground="k", antialias=True, useOpenGL=use_opengl)


def create_plot_widget(
    title=None,
    x_label=None,
    x_units=None,
    y_label=None,
    y_units=None,
    frame: QFrame | None = None,
    view_box: pg.ViewBox | None = None,
    *,
    left_widget: QWidget | None = None,
    bottom_widget: QWidget | None = None,
    axis_items: dict[str, pg.AxisItem] | None = None,
    export_name: str | None = None,
    csv_data: Callable[[], pd.DataFrame] | None = None,
) -> tuple[QFrame, pg.PlotWidget]:
    """Create a plot frame with optional controls to the left and directly below the plot."""
    if frame is None:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)

    layout = QGridLayout(frame)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.setRowStretch(0, 1)
    layout.setColumnStretch(1, 1)

    axes = dict(axis_items or {})
    for orientation in ("bottom", "left"):
        if orientation not in axes:
            axes[orientation] = PlotAxis(orientation)
    plot = pg.PlotWidget(viewBox=view_box, axisItems=axes)
    install_plot_save_menu(plot, export_name or title or "Traces", csv_data)

    plot.showGrid(x=True, y=True, alpha=PLOT_GRID_ALPHA_DEFAULT)
    plot.setMouseEnabled(x=False, y=False)
    plot.setClipToView(True)
    plot.setDownsampling(auto=False)
    plot.hideButtons()

    if title:
        plot.setTitle(title)
    if x_label:
        plot.setLabel("bottom", x_label, units=x_units)
    if y_label:
        plot.setLabel("left", y_label, units=y_units)

    if left_widget is not None:
        layout.addWidget(left_widget, 0, 0)
    layout.addWidget(plot, 0, 1)
    if bottom_widget is not None:
        layout.addWidget(bottom_widget, 1, 1)

    if left_widget is not None or bottom_widget is not None:
        style_plot_controls(frame)

    return frame, plot


def create_result_points(tip) -> pg.ScatterPlotItem:
    """Create the markers shared by every secondary (result) plot."""
    points = pg.ScatterPlotItem(
        symbol="o",
        size=9,
        pen=pg.mkPen("#234f77"),
        brush=pg.mkBrush("#397db4"),
        hoverable=True,
        hoverSize=12,
        tip=tip,
    )
    points.setZValue(10)
    return points


def active_plot_item(plot: pg.PlotWidget) -> pg.PlotItem:
    """Return the plot item while its widget is open."""
    item = plot.getPlotItem()
    if item is None:
        raise RuntimeError("The plot widget is closed.")
    return item


def plot_scene(plot: pg.PlotWidget) -> pg.GraphicsScene:
    """Return the pyqtgraph scene that provides the plot mouse signals."""
    scene = plot.scene()
    if not isinstance(scene, pg.GraphicsScene):
        raise TypeError("The plot widget has no pyqtgraph scene.")
    return scene


def multichannel_plot(plot: pg.PlotWidget, data: pd.DataFrame) -> None:
    """Given multiple data channels, plot them on the same plot widget with the same color.
    The plot should follow NME plot format: every channel is plotted at an offset. The axis is
    drawn only for the first channel and is equal for all other channels."""
    n_channels = data.shape[0]
    offsets = np.arange(n_channels) * 100  # Offset each channel by 100 units
    for i in range(n_channels):
        plot.plot(data.iloc[i] + offsets[i], pen=pg.mkPen(color="b", width=1))


def create_guide_line(
    position, angle, color="b", width=1, style=Qt.PenStyle.DotLine, alpha=255, zValue=0
) -> pg.InfiniteLine:

    c = pg.mkColor(color)
    c.setAlpha(alpha)

    guide_line = pg.InfiniteLine(
        pos=position,
        angle=angle,
        pen=pg.mkPen(
            color=c,
            width=width,
            style=style,
        ),
    )

    guide_line.setZValue(zValue)

    return guide_line


def sync_vertical_guides(
    plot: pg.PlotWidget,
    lines: list[pg.InfiniteLine],
    positions: list[float],
    *,
    color: str,
    z_value: int,
    style: Qt.PenStyle = Qt.PenStyle.DotLine,
    edge_marker: str | None = None,
) -> None:
    """Reuse guide graphics when positions or the validation color change."""
    # Marker size affects the cached bounding rectangle of an InfiniteLine.
    if lines and bool(lines[0].markers) != bool(edge_marker):
        for line in lines:
            plot.removeItem(line)
        lines.clear()

    if lines and (lines[0].pen.style() != style or lines[0].pen.color() != pg.mkColor(color)):
        pen = pg.mkPen(color, style=style)
        for line in lines:
            line.setPen(pen)

    for line, position in zip(lines, positions):
        if line.value() != position:
            line.setValue(position)

    count = len(positions)
    if len(lines) > count:
        for line in lines[count:]:
            plot.removeItem(line)
        del lines[count:]
    elif len(lines) < count:
        plot_item = active_plot_item(plot)
        for position in positions[len(lines) :]:
            if edge_marker:
                # Both markers share one time coordinate and track the viewport edges.
                inset = 0.044
                line = pg.InfiniteLine(
                    pos=position,
                    angle=90,
                    pen=pg.mkPen(color, style=style),
                    markers=[(edge_marker, inset, 14), (edge_marker, 1 - inset, 14)],
                )
                line.setZValue(z_value)
            else:
                line = create_guide_line(position, 90, color=color, style=style, zValue=z_value)
            plot_item.addItem(line, ignoreBounds=True)
            lines.append(line)


def double_spin_helper(
    spinbox: QDoubleSpinBox,
    default_val: float,
    min_val: float,
    max_val: float,
    step: float,
    decimals: int = DOUBLE_SPIN_NUM_DECIMALS,
):
    spinbox.setDecimals(decimals)
    spinbox.setRange(min_val, max_val)
    spinbox.setSingleStep(step)
    spinbox.setValue(default_val)


def spin_helper(
    spinbox: QSpinBox,
    default_val: int,
    min_val: int,
    max_val: int,
    step: int,
):
    spinbox.setRange(min_val, max_val)
    spinbox.setSingleStep(step)
    spinbox.setValue(default_val)


def style_label(label: QLabel, bold=False, point_size_increase=0) -> QLabel:
    label.setProperty("title_point_size_increase", point_size_increase)
    label.setProperty("title_bold", bold)
    apply_title_label_font(label)

    return label


def set_optional_text(label: QLabel, text: str) -> None:
    """Keep empty messages from reserving space in the layout."""
    label.setText(text)
    label.setVisible(bool(text))


def setup_ui_custom(parent_widget) -> None:
    """Apply custom UI setup for a widget. This is called in the __init__ of each view after setupUi."""
    style_title_labels(parent_widget)
    adjust_layout_flow(parent_widget)


def style_title_labels(parent_widget) -> None:
    """Automatically style all QLabel widgets with "title" in their object name as section titles."""
    for widget in parent_widget.findChildren(QLabel):
        if "title" in widget.objectName():
            style_label(
                widget,
                point_size_increase=TITLE_LABEL_POINT_SIZE_INCREASE,
                bold=False,
            )


def adjust_layout_flow(parent_widget) -> None:
    """Set stretch factors for the main layout to control how space is allocated.
    This is constant through the whole application to maintain consistency."""
    flow_layout = parent_widget.layout()

    if flow_layout is None:
        flow_layout = parent_widget.findChild(QHBoxLayout, "flowLayout")

    if flow_layout is not None:
        flow_layout.setStretch(0, LEFT_LAYOUT_STRETCH)
        flow_layout.setStretch(1, RIGHT_LAYOUT_STRETCH)

        spacer(
            flow_layout,
            margin_left=8,
            margin_top=8,
            margin_right=8,
            margin_bottom=8,
            spacing=12,
        )


def spacer(
    layout,
    margin=None,
    margin_left=VIEW_MARGIN_DEFAULT,
    margin_top=VIEW_MARGIN_DEFAULT,
    margin_right=VIEW_MARGIN_DEFAULT,
    margin_bottom=VIEW_MARGIN_DEFAULT,
    spacing=VIEW_SPACING_DEFAULT,
) -> QBoxLayout:
    """Set margins and spacing for a layout."""
    if margin is not None:
        margin_left = margin_top = margin_right = margin_bottom = margin

    layout.setContentsMargins(margin_left, margin_top, margin_right, margin_bottom)
    layout.setSpacing(spacing)

    return layout


def info_box(
    message="This is an info message.",
    title="Info",
) -> QMessageBox:
    """Create an information message box and return it."""
    msg_box = QMessageBox()
    msg_box.setIcon(QMessageBox.Icon.Information)
    msg_box.setWindowTitle(title)
    msg_box.setText(message)

    return msg_box


def confirmation_box(message: str, title: str, parent=None) -> QMessageBox:
    """Create a confirmation dialog that cancels unless the user chooses Yes."""
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Question)
    dialog.setWindowTitle(title)
    dialog.setText(message)
    dialog.setStandardButtons(
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
    )
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return dialog


def set_font_size(point_size: int):
    app = QApplication.instance()

    if not isinstance(app, QApplication):
        return

    font = app.font()
    font.setPointSize(point_size)
    app.setFont(font)
    refresh_widget_fonts(app)


def refresh_widget_fonts(app: QApplication) -> None:
    """Refresh widgets that use explicit fonts or custom painting."""
    for widget in app.allWidgets():
        if (
            isinstance(widget, QLabel)
            and widget.property("title_point_size_increase") is not None
        ):
            apply_title_label_font(widget)

        if isinstance(widget, QTabBar):
            widget.setFont(app.font())
            widget.updateGeometry()
            widget.update()


def apply_title_label_font(label: QLabel) -> None:
    app = QApplication.instance()
    base_font = app.font() if isinstance(app, QApplication) else label.font()
    font = QFont(base_font)
    point_size_increase = int(label.property("title_point_size_increase") or 0)
    font.setPointSize(base_font.pointSize() + point_size_increase)
    font.setBold(bool(label.property("title_bold")))
    label.setFont(font)


class Blocker:
    """Context manager to block signals for multiple widgets.
    Useful when updating view components from the model.
    Usage:
        with Blocker(widget1, widget2, ...):
            # Signals from these widgets are blocked in this block
            ...
    """

    def __init__(self, *widgets):
        self._blocker = [QSignalBlocker(widget) for widget in widgets]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        del self._blocker
