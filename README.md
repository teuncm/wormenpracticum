# Wormenpracticum

Python rewrite of the UvA Psychobiologie wormenpracticum.

### Recording format (schema version 1)

Save data writes the raw samples to a CSV and the recording settings to a JSON
file with the same base name. Keep both files together. Load data also accepts
a CSV alone. Load metadata can attach its matching JSON later.

The top-level `schema_version` is the integer `1`. Earlier unversioned JSON
files and unknown versions are rejected. Standalone design and protocol
presets use the same version and field definitions.

| Section | Contents |
| --- | --- |
| `file` | CSV and JSON filenames, save time, username and software version |
| `recording` | Recording time, device, timing, sample counts, pin spacing, column mapping and sampled output peaks |
| `design` | Stimulus duration, voltage limit, stimulus count, pulses and per-stimulus increments |
| `protocol` | Positive and negative stimulation pins, recording pins and sample rate divider |
| `analysis` | Applied filters, pin and stimulus selections, detection bounds and measurement method for each analysis |
| `simulation` | Generator and parameters for synthetic examples only |

Pin numbers are one-based. The CSV column `ai2_(V)` normally corresponds to
physical pin 3. `total_samples` counts CSV rows per channel, including all
stimuli. The recorded duration includes the final sample interval.
`stimulus_peak_voltages_v` contains the maximum absolute sampled command
after clipping for each stimulus. These are output commands, not measured
electrode voltages. For a bare CSV, unavailable design and protocol sections
are null and unknown recording fields may be absent.

Loading reapplies the saved filters once to the raw data. Pending filter
edits, zoom, clipping, and other display preferences are excluded. Empty
selections mean all available pins or stimuli. Detection requires both bounds
in milliseconds relative to each stimulus. Speed uses the midpoint of the
two extrema for the `peak_to_peak` measurement.

Generate a sample pair with `uv run python -m tools.io_stimulus --output data/example.csv`.

### Requirements

- [uv](http://docs.astral.sh/uv/getting-started/installation/)
- [VSCode](https://code.visualstudio.com/)

### Development

```ini
# Setup environment
uv sync

# Design UI components visually as .ui files
uv run pyside6-designer

# Convert UI components to Python
# After editing .ui files, regenerate the generated ui_*.py files.
uv run tools/ui_convert.py

# Run
uv run main.py

# Test
uv run pytest

# Tidy code
uv run ruff check . --fix
```

### Packaging

```ini
# Build (Windows)
.\tools\build.ps1

# Build (Mac/Linux)
./tools/build.sh
```
