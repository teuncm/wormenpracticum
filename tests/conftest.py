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
def set_detection_bounds():
    """Select a complete detection window for tests that exercise measurements."""
    def apply(view, start_ms=0, end_ms=20):
        view.ui.detectionStartLineEdit.setText(str(start_ms))
        view.ui.detectionEndLineEdit.setText(str(end_ms))
        view.region_editor.apply()

    return apply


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


@pytest.fixture
def enable_record_preview(monkeypatch):
    """Keep the optional waveform preview covered while it is disabled in the app."""
    monkeypatch.setattr(
        "app.feature.acquisition.protocol_view.ProtocolView.stimulus_preview_enabled", True
    )
