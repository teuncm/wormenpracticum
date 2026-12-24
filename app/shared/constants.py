from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.acquisition.protocol_mapping import LOGICAL_CHANNEL_COUNT
from app.feature.filter.filter_config import FilterConfig
from app.feature.nidaq.nidaq_constants import NI_DAQ_STIMULATION_RATE_HZ
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig

# :)
APP_ORG = "UvA"
APP_TITLE = "Wormenpracticum"

# Number of recordings listed under File > Recent recordings
MAX_RECENT_RECORDINGS = 8

# Preserve slider sensitivity as the analysis range grows by powers of ten.
ZOOM_STEPS_PER_DECADE = 100
ANALYSIS_ZOOM_DECADES = 3
ANALYSIS_ZOOM_STEPS = ANALYSIS_ZOOM_DECADES * ZOOM_STEPS_PER_DECADE
ANALYSIS_MAX_ZOOM = 10 ** ANALYSIS_ZOOM_DECADES
DEFAULT_ANALYSIS_SCALE_V = 1.0

# Margin and spacing for layouts
VIEW_MARGIN_DEFAULT = 20
VIEW_SPACING_DEFAULT = 18
LEFT_LAYOUT_STRETCH = 1
RIGHT_LAYOUT_STRETCH = 2

# Plot grid
PLOT_GRID_ALPHA_DEFAULT = 0.07
PLOT_HORIZONTAL_PADDING = 0.02
PLOT_PIN_HIGHLIGHT_WIDTH = 10

# View title labels
TITLE_LABEL_POINT_SIZE_INCREASE = 5

# The stimulus ceiling is independent of the DAQ output range.
MAX_STIMULUS_VOLTAGE_V = 1.5
DEFAULT_LIMIT_V = MAX_STIMULUS_VOLTAGE_V
DEFAULT_DUR_S = 0.01

# Adjacent pin distance used by the original MATLAB speed calculation.
DEFAULT_PIN_SPACING_MM = 3.0

# Default pulse duration (0.2 ms).
DEFAULT_PULSE_DUR_S = 0.0002

# Gap between newly added pulses (2 ms).
DEFAULT_PULSE_GAP_S = 0.002

# Segment parameter precision
DOUBLE_SPIN_NUM_DECIMALS = 4
DOUBLE_SPIN_PARSE_ROUND_DECIMALS = 7

# Use the output clock for both the designer waveform and its thumbnails.
DESIGN_PREVIEW_RATE_HZ = NI_DAQ_STIMULATION_RATE_HZ

# Voltage and second magnitudes for pulse segment parameters
DOUBLE_SPIN_STEP_S = 0.0001
DOUBLE_SPIN_STEP_V = 0.1
DOUBLE_SPIN_MAX_S = 1.0

# Segment highlighting


# Default configs moved from model.config
DEFAULT_PROTOCOL_CONFIG = ProtocolConfig(
    positive_channel=0,
    negative_channel=1,
    selected_pins=list(range(1, LOGICAL_CHANNEL_COUNT + 1)),
    sample_rate_divider=1,
)

DEFAULT_FILTER_CONFIG = FilterConfig(
    low_pass_cutoff_hz=0.0,
    suppress_50hz=False,
    remove_dc_offset=False,
)

DEFAULT_STIMULUS_CONFIG = StimulusConfig(
    dur_s=0.02,
    limit_v=DEFAULT_LIMIT_V,
    n_steps=10,
    pulses=[
        Pulse(
            amp_v=1.5,
            start_s=0.001,
            step_start_s=0.0001,
            dur_s=DEFAULT_PULSE_DUR_S,
        ),
        Pulse(
            amp_v=1.5,
            start_s=0.006,
            dur_s=DEFAULT_PULSE_DUR_S,
        ),
    ],
)
