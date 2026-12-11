# Probe Dynamics in TipVoxel 1.1 (v1.1.0)

The probe dynamics module simulates the response of an FM-AFM probe to a sequence of position commands. This guide is adapted from the original model documentation by Surya Prakash Reddy Mandalreddy and extended to describe its integration and use in TipVoxel 1.1.

## Physical model

TipVoxel provides equilibrium tunneling current and frequency shift at a position. The stateful model simulates the transient response of a microscope after a position command. It retains stage, oscillator and PLL state between dwells.

For a constant position command over a dwell, the undrifted Z stage follows first-order settling. XY commands take effect instantaneously. Actual coordinates include a constant drift velocity multiplied by total simulated time, starting at zero on reset:

$$
\frac{dz_s}{dt}=\frac{z_{\mathrm{cmd}}-z_s}{\tau_z},\qquad
(x,y,z)_{\mathrm{actual}}=(x_{\mathrm{cmd}},y_{\mathrm{cmd}},z_s)+\mathbf{v}t
$$

At this actual position, the clean map provides equilibrium Δf at the experiment's nominal oscillation amplitude and current. The normalized complex envelope `u` of a single driven damped cantilever mode evolves in the rotating drive frame. Its phase is measured relative to resonant quadrature (zero at lock). The PI phase-locked loop adjusts the drive shift:

$$
\begin{aligned}
\dot u &= [-\gamma+i2\pi(\Delta f_{\mathrm{eq}}-\Delta f_{\mathrm{drive}})]u+\gamma,\\
\gamma&=\pi f_0/Q,\\
\Delta f_{\mathrm{drive}}&=b+K_p\arg(u),\\
\dot b&=K_i\arg(u).
\end{aligned}
$$

Here `b` is the integral frequency correction in Hz. At reset `u = 1`, `b = Δf_eq`, phase is zero and the stage is at its initial position. The reported amplitude is `A_ref |u|`; the PLL frequency-shift readout is Δf_drive, the absolute resonance readout is f₀ + Δf_drive, and tracking error is Δf_drive − Δf_eq. Current is the clean equilibrium map value at the actual end-of-dwell XYZ, not a filtered amplifier signal or dwell average.

The Z trajectory is evaluated analytically and the envelope and PI state are integrated with SciPy `solve_ivp` (default RK45; relative tolerance 1e-7, absolute tolerance 1e-9). Each command returns an end-of-dwell observation. The sample interval is not the solver's internal step. Drift accumulates across moves and holds; commands or lookup paths outside the stored range are rejected.

### Parameters

| Parameter | Reference dataset / illustrative default | Meaning |
|---|---:|---|
| f₀ | 28,520 Hz | Resonance frequency from HDF5 metadata |
| A_ref | 40 pm | Nominal amplitude from HDF5 metadata |
| Q | 3,000 | Quality factor |
| τ_z | 15 ms | Z settling time constant (63.2% of a step after one τ_z) |
| Kp | 8 Hz/rad | Proportional PLL gain |
| Ki | 300 Hz/(rad·s) | Integral PLL gain |
| v_x, v_y, v_z | 0 Å/s each | Signed constant drift rates |

The free amplitude decay time Q/(πf₀) is about 33.48 ms for these defaults. Q and τ_z must be positive, gains nonnegative and drift rates finite. The four metadata attributes required for dynamics are listed in [Python API](Python_API.md). Only f₀ and nominal amplitude come from the reference dataset; Q, τ_z and PLL gains are illustrative, not fitted instrument parameters.

### Assumptions and limitations

The near-resonance model assumes a fixed drive amplitude, constant Q and an equilibrium frequency-shift map independent of transient amplitude. It models first-order Z settling, instantaneous XY commands, linear XYZ drift and one mechanical mode with PI tracking. It omits XY settling, piezo creep, scanner flyback, amplitude feedback, additional modes, loss-of-lock detection, temporal or bandwidth-dependent noise, current-amplifier response, tip failure and a microscopic force/dissipation law. It does not model an acquisition-speed/noise relationship or reconstruct force or potential energy. Z is relative, not an absolute distance for a contact model. Unlike the equilibrium viewer, Dynamics uses only clean data within stored bounds; no synthetic upper-Z extension or fitted extrapolation to zero is used.

### Numerical reproducibility

Transient readouts may differ slightly across numerical environments. In a five-dwell sequence with drift, the maximum observed difference in PLL frequency shift between Windows and macOS was approximately 1.3 × 10⁻⁶ Hz, exceeding the comparison tolerance. The underlying cause has not been established. A separate zero-drift Z-step sequence agreed within the comparison tolerances. These software comparisons do not establish physical calibration. For reproducible numerical studies, record the Python and dependency versions, input dataset, instrument parameters and command sequence, and compare values using appropriate tolerances rather than requiring byte-identical results across platforms.

## Running a measurement session

Open the **Probe Dynamics** mode next to Image Viewer and Point Query. Load an HDF5, choose initial coordinates (default: lateral center, highest measured Z), enter instrument settings, and click **Start Run** (or **Reset Run** for an existing run). Choose target XYZ and dwell in milliseconds, then **Move & Measure** or **Hold & Measure**. Settings changes require a new run; switching views does not reset the run. Opening a new valid dataset clears the old session after confirmation if measurements would be lost. Export writes a CSV and JSON containing run parameters. A zero-time initialization record is included. History displays the most recent 500 records; export includes all records.

## Plots and independent Z-step demo

**Results** shows the latest measurement and detailed diagnostics. **History** displays target coordinates and the last 500 records; index 0 is the equilibrium initialization, not a measurement command. **Plots** shows four-panel figures: **Probe Response** (Z position, frequency shift, amplitude and phase), **Scanner & Drift** (XYZ positions and drift displacement), and **Measurement Signals** (current, Δf, absolute PLL frequency and tracking error). All recorded samples are used. Lines connect recorded values for visualization; they do not resolve the intervening trajectory. Short runs use milliseconds; longer runs use seconds. Phase is plotted in degrees and exported in radians.

**Open Z-Step Demo** opens a separate window. The default CoPc demonstration uses X=Y=10 Å, Z=1→3 Å, duration 240 ms, sample interval 1 ms (241 records including initialization). Defaults adapt if the dataset does not include these positions. The demo snapshots the current GUI instrument settings when opened, uses its own simulator session and leaves the main run unchanged. Sampling interval is the command/dwell interval, not an internal solver step. A final shorter dwell is used when needed. The maximum is 10,001 records; Cancel is checked between samples. Only completed demos may be exported; cancellation or failure preserves any previous completed result.

### Terminology

- **Target:** requested probe position. **Scanner Z (before drift):** scanner response before drift is added. **Actual:** simulated probe position including drift.
- **Equilibrium Δf (map):** clean data-map frequency shift evaluated at actual XYZ. **PLL Δf readout:** simulated phase-locked loop frequency-shift output. **PLL tracking error:** readout minus equilibrium Δf.
- **Reference amplitude:** nominal oscillation amplitude from HDF5 metadata. **Dwell time:** simulated time allowed for instrument response before recording a measurement.

## Export

**Export Results** opens a selection dialog. Choose measurement data and metadata (CSV + JSON together) and any of the three scientific figures independently. The default is data plus the selected figure; Select All creates five files. The dialog previews every filename and permits editing the filename prefix and destination. The default folder is `TipVoxel_1_1_exports/Probe_Dynamics/` beside the loaded HDF5. Demo export offers data and its Probe Response figure. The full-size plot window uses its own immutable snapshot. PNG figures always use the full recorded range, white background, 12 × 8 inches, 300 DPI (3600 × 2400 pixels), and embedded run metadata. CSV precision is unaffected by GUI rounding. Existing files are not overwritten; files created during an unsuccessful export are rolled back. For programmatic history export, use `Simulator.export_history()` (see [Python API](Python_API.md)).

## Plot navigation

Zoom Area, Pan, Fit Y, Reset View and mouse-wheel navigation operate on linked time axes and independent vertical limits. Fit Y fits the visible drawn scientific segments (including line portions between records) with 5% padding, without changing time limits or adding samples. Reference lines do not force a wider fit; empty visible intervals leave the corresponding Y limits unchanged. Markers appear when 30 or fewer samples are visible; hollow markers denote initialization. Lines between samples are only visual guides. Escape exits navigation.

Each plot type retains its viewport; new measurements update full-view bounds, while reset or a new dataset clears viewports. **Open Full-Size Plot** opens an independent snapshot. Use scrolling in short windows. Settings edits do not alter the active run until reset; the demo uses entered settings when opened, including pending values. The last successful export folder is remembered for the current dataset and application session.

## Standalone model demo

From the application directory:

```bash
python probe_dynamics.py --tipvoxel-dir . --output probe_step
python probe_dynamics.py --tipvoxel-dir . --fixed-drive --output fixed_drive
python probe_dynamics.py --tipvoxel-dir . --duration-ms 1000 --drift-a-per-s 0.50 -0.25 0.10 --output probe_drift
```

These commands produce CSV and PNG traces for the reference CoPc map (default X = Y = 10 Å, Z step 1→3 Å). Fixed drive sets both PLL gains to zero. The drift example adds (0.50, −0.25, 0.10) Å to the stage/command coordinates after one second. Use `--help` for `--data`, `--xy`, `--z-step`, `--q`, `--z-tau-ms`, `--pll-kp`, `--pll-ki`, `--duration-ms` and other options. Choose unused output names. The standalone script is separate from the stateful [Python API](Python_API.md).

## Instrument calibration

1. **Probe mechanics.** Record a ring-down at a large tip–sample separation. Fit the amplitude decay time `τ_A` and use `Q = π f₀ τ_A`.
2. **Z actuator.** Record a small commanded Z step and the realized Z or calibrated position sensor trace. Fit the stage time constant. If the actuator rings, validate a second-order stage model against the trace.
3. **Feedback.** Obtain the PLL settings or fit the simulated frequency and phase traces to a recorded transient. An amplitude-control loop would require extending the model if the measured amplitude recovery cannot be represented by the current fixed-drive-amplitude approximation.
4. **Validation.** Compare the fitted model with a different step size or a scan at a different speed. Use amplitude-dependent spectroscopy and dissipation data if the goal is to recover and simulate tip–sample forces.

## References

For the oscillator and feedback equations, see [Wagner, *Steady-state and transient behavior in dynamic atomic force microscopy*](https://arxiv.org/abs/1810.04237). For finite-amplitude force inversion from frequency-shift curves, see [Sader and Jarvis, *Accurate formulas for interaction force and energy in frequency modulation force spectroscopy*](https://doi.org/10.1063/1.1667267).
