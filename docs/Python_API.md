# TipVoxel 1.1 Python API

The `Simulator` class provides stateful, headless probe dynamics measurements. Import it from `TipVoxel_API` with the application directory on the Python import path. Coordinates are in Å (relative Z), and times are in seconds. The HDF5 is opened read-only. Use a separate instance for each worker; a simulator instance is not thread-safe.

```python
from TipVoxel_API import Simulator
with Simulator() as microscope:
    b = microscope.get_bounds()
    x, y, z = (sum(b[k])/2 for k in 'xyz')
    microscope.reset(x, y, b['z'][1])
    reading = microscope.measure(x, y, z, dwell_s=0.05)
    print(reading.current_na, reading.frequency_shift_hz, reading.time_s)
    microscope.hold(0.1)
    microscope.export_history('run.csv')
```

## Constructor

```python
Simulator(
    data_path=None,
    *,
    quality_factor=3000.0,
    z_settling_tau_s=0.015,
    pll_kp_hz_per_rad=8.0,
    pll_ki_hz_per_rad_s=300.0,
    drift_velocity_a_per_s=(0.0, 0.0, 0.0),
)
```

The default dataset is `CoPc_Current_FrequencyShift_clean.h5` beside the application. Pass `data_path` (a string or `Path`) to use another compatible file. In addition to the [HDF5 data format](../README.md#hdf5-data-format), the root attributes `resonance_frequency`, `resonance_frequency_unit` (`Hz`), `oscillation_amplitude` and `oscillation_amplitude_unit` (`pm`) are required. Instrument settings are immutable per instance; create a new simulator to change them. See [Probe Dynamics](Probe_Dynamics.md) for the parameter definitions.

## Methods

| Operation | Contract |
|---|---|
| `reset(x,y,z)` | Initialize at equilibrium, clear history and return index 0; no acquisition cost |
| `measure(x,y,z,dwell_s)` | Advance state, return one end-of-dwell reading; dwell must be positive and finite |
| `hold(dwell_s)` | Repeat last commanded XYZ, not actual XYZ |
| `get_bounds()` | Measured X/Y/Z limits as dictionary of pairs |
| `get_metadata()` | Probe frequency, amplitude, units, dataset filename |
| `get_settings()` | Immutable ProbeSettings |
| `get_history()` | Immutable tuple of measurement results including index 0 |
| `get_diagnostics()` / `get_diagnostic_history()` | Last diagnostic or all diagnostics |
| `export_history(path, *, include_diagnostics=False)` | Write a `.csv` file and a `.json` sidecar; refuse overwrite of either; return the CSV `Path` |
| `close()` | Release file resources; idempotent |

## Session state

Read-only properties: `elapsed_time_s`, `measurement_count`, `is_initialized`, `is_closed`. Measurement count excludes initialization. Call `reset()` before measuring or exporting a session. Invalid commands and failed integrations preserve the previous valid state and history. Coordinates, including drifted lookup positions, must stay within the stored dataset bounds. Simulated acquisition time is cumulative dwell, not wall-clock computation time. No scanner flyback, approach or slice overhead is included.

## Result types

Both result classes are immutable dataclasses. Use `dataclasses.asdict()` to convert a result to a dictionary.

`MeasurementResult`: `measurement_index`, `time_s`, `dwell_s`, `command_x_a`, `command_y_a`, `command_z_a`, `current_na`, `frequency_shift_hz`, `resonance_readout_hz`, `amplitude_pm`, `phase_error_rad`. The frequency-shift result is the PLL drive shift; the absolute readout is f0 + drive shift. Current is the equilibrium current at actual XYZ, not a filtered amplifier signal. Neither signal is averaged over the dwell.

`DiagnosticResult`: `measurement_index`, `time_s`, `actual_x_a`, `actual_y_a`, `actual_z_a`, `stage_z_a`, `equilibrium_current_na`, `equilibrium_shift_hz`, `drift_x_a`, `drift_y_a`, `drift_z_a`, `pll_tracking_error_hz` (drive minus equilibrium shift).

Diagnostics expose internal simulated coordinates and equilibrium signals separately from the ordinary observation. Direct equilibrium queries are also available through `CleanDataReader`; see the [main README](../README.md).

For model equations, settings and assumptions see [Probe Dynamics](Probe_Dynamics.md).
