from PySide6.QtWidgets import QFileDialog

EXPERIMENT_FILTER = "Wormenpracticum experiments (*.worm)"


def _save_dialog(title: str, name_filter: str, suffix: str) -> str | None:
    """Let Qt append the suffix before asking to overwrite an existing file."""
    dialog = QFileDialog()
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setNameFilter(name_filter)
    dialog.setDefaultSuffix(suffix)
    dialog.setWindowTitle(title)

    if dialog.exec():
        return dialog.selectedFiles()[0]
    return None


def show_save_dialog() -> str | None:
    return _save_dialog("Save experiment", EXPERIMENT_FILTER, "worm")


def show_load_dialog() -> str | None:
    path, _ = QFileDialog.getOpenFileName(caption="Load experiment", filter=EXPERIMENT_FILTER)
    return path or None


def show_export_dialog() -> str | None:
    return _save_dialog("Export raw data as CSV", "CSV files (*.csv)", "csv")


def show_save_json_dialog() -> str | None:
    return _save_dialog("Save JSON file", "JSON files (*.json)", "json")


def show_load_json_dialog() -> str | None:
    """Show a load file dialog for JSON files."""
    file_path, _ = QFileDialog.getOpenFileName(
        caption="Open JSON File", filter="JSON Files (*.json)"
    )

    return file_path or None
