# Base status values for NI-DAQ devices.
NI_DAQ_UNAVAILABLE_STATUS = "NI-DAQ device not found"

# Aggregate analog input rate used by the original MATLAB acquisition.
NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ = 250_000

# Analog output range configured for each stimulation channel.
NI_DAQ_MAX_OUTPUT_V = 5.0

# Polling interval for refreshing NI-DAQ discovery status in the UI (in milliseconds).
# Allows us to get rid of the connect/disconnect buttons.
NI_DAQ_DISCOVERY_POLL_INTERVAL_MS = 1000
