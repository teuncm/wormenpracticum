# Base status values for NI-DAQ devices.
NI_DAQ_CHECKING_STATUS = "NI-DAQ: checking connection…"
NI_DAQ_UNAVAILABLE_STATUS = "NI-DAQ disconnected"
NI_DAQ_DISCOVERY_TIMEOUT_MS = 5000

# USB-6221 (OEM): NI-DAQmx reports 250 kS/s for both single-channel and
# aggregate multi-channel input. The recording pins share this capacity.
NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ = 250_000

# The original MATLAB protocol drives both outputs at a fixed 2 µs interval.
NI_DAQ_STIMULATION_RATE_HZ = 500_000

# Analog output range configured for each stimulation channel.
NI_DAQ_MAX_OUTPUT_V = 5.0

# Polling interval for refreshing NI-DAQ discovery status in the UI (in milliseconds).
# Allows us to get rid of the connect/disconnect buttons.
NI_DAQ_DISCOVERY_POLL_INTERVAL_MS = 1000
