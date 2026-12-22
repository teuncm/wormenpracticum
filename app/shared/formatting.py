"""Display formatting for measured quantities."""

import pyqtgraph as pg


def format_sample_rate(rate_hz: float | None) -> str:
    """Scale rates for display while keeping stored values in hertz."""
    if rate_hz is None:
        return "—"
    return pg.siFormat(rate_hz, precision=6, suffix="Hz")
