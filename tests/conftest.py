import pytest
from PySide6.QtCore import QSettings


@pytest.fixture(autouse=True)
def isolated_app_settings(monkeypatch, tmp_path):
    """Keep tests from reading or writing the user's real preferences."""
    path = tmp_path / "settings.ini"
    monkeypatch.setattr(
        "app.app_controller.create_app_settings",
        lambda: QSettings(str(path), QSettings.Format.IniFormat),
    )
