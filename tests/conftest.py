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


@pytest.fixture
def apply_filter():
    """Submit through the real editor and let Qt deliver success or failure."""
    from PySide6.QtTest import QTest

    def apply(controller):
        controller.controls.apply_requested.emit()
        for _ in range(500):
            if controller._pending_request is None and controller._running is None:
                return
            QTest.qWait(10)
        pytest.fail("Filter request did not finish.")

    return apply
