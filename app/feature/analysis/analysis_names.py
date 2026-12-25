"""Names shared by the analysis model, controllers and views.

String enums compare and hash like their values, so saved settings and Qt signals
that carry plain strings keep working.
"""

from enum import StrEnum


class Analysis(StrEnum):
    """An analysis tab with its own measurement and detection bounds."""

    IO = "io"
    SPEED = "speed"
    TETANUS = "tetanus"


class Dimension(StrEnum):
    """A selection shared between all recording tabs."""

    PINS = "pins"
    STIMULI = "stimuli"


class DisplayOption(StrEnum):
    """A checkable View menu choice shared between all recording tabs."""

    DETECTION_BOUNDS = "detection_bounds"
    DETECTION_LINES = "detection_lines"
    STIMULUS_ONSETS = "stimulus_onsets"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    CLIPPING = "clipping"
    HOVER_CURSOR = "hover_cursor"
    GRID = "grid"
    UNSMOOTHED = "unsmoothed"
