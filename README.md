# TipVoxel 1.1 (v1.1.0)

![TipVoxel logo](TipVoxel_1_1_brand_96.png)

**Visualization and simulation using experimental STM and FM-AFM data**

TipVoxel is a Python application for exploring three-dimensional tunneling-current (I) and frequency-shift (Δf) maps. It combines interactive equilibrium-data visualization, numerical point queries and a stateful probe dynamics simulator. Input HDF5 files are opened read-only.

![CoPc on Au(111) example](TipVoxel_1_1_Example.png)

*CoPc/Au(111), relative Z = 0 Å: logarithmic current, frequency shift and a combined 3D signal surface; simulated noise at 1× experimental standard deviation, seed 2026.*

## Features

- **Image Viewer:** XY, XZ and YZ slices, individual signal maps and a combined 3D surface, linked navigation and PNG export.
- **Point Query:** interpolated clean and optional noise-added I and Δf at specified coordinates.
- **Probe Dynamics:** stateful measurement commands, variable dwell, Z settling, XYZ drift, cantilever response and phase-locked loop (PLL) readout; measurement history, plots, independent Z-step demo and export.
- **CLI and Python API:** equilibrium-data access and programmatic dynamic measurements without the GUI.

## Getting started

1. Download the application from [GitHub Releases](https://github.com/yunusedogan/TipVoxel/releases) and extract the ZIP archive.
2. Download `CoPc_Current_FrequencyShift_clean.h5` from [Zenodo](https://doi.org/10.5281/zenodo.25105350).
3. Keep the application files together and place the HDF5 file beside `TipVoxel_1_1.py`.
4. Follow the installation instructions below for your operating system.

You can also select a compatible HDF5 file using **Open HDF5** after launching.

### Requirements

- Python 3.9–3.13 recommended.
- NumPy, SciPy, h5py and Matplotlib (see `requirements.txt`).
- Tkinter and a graphical display for the GUI.

Use the same Python environment to install dependencies and run TipVoxel.

## Installation

### Windows

Open PowerShell in the extracted application folder:

```powershell
py -m pip install -r requirements.txt
py -m pip check
py TipVoxel_1_1.py
```

Alternatively double-click `Launch_TipVoxel_1_1.pyw`. If multiple Python versions are installed, use the same explicit interpreter for every command, for example `py -3.13 -m pip install -r requirements.txt` and `py -3.13 TipVoxel_1_1.py`. Standard python.org Windows installations normally include Tkinter; use `py -m tkinter` to check.

### macOS

Miniforge provides a Python environment with Tkinter. If Miniforge is not installed, use the following commands to download the [official installer](https://github.com/conda-forge/miniforge) for your Mac architecture and install it in your home directory:

```bash
curl -fsSLo "$HOME/Miniforge3.sh" "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-MacOSX-$(uname -m).sh"
bash "$HOME/Miniforge3.sh" -b -p "$HOME/miniforge3"
```

If Miniforge is already installed, use your existing installation. Create the `tipvoxel` environment if it does not already exist, then activate it:

```bash
~/miniforge3/bin/conda create -n tipvoxel python=3.13 tk pip -y
source ~/miniforge3/bin/activate tipvoxel
```

In Terminal, enter the actual application directory (replace the example path):

```bash
cd "/path/to/TipVoxel_1_1"
python -m pip install -r requirements.txt
python -m pip check
python -m tkinter
```

Close the small Tk test window, then run:

```bash
python TipVoxel_1_1.py
```

For later sessions, activate the same environment before launching TipVoxel.

**Optional Finder launcher:** `Launch_TipVoxel_1_1_Mac.command` searches for a local `.venv`, a named `tipvoxel` Conda environment in common locations, or `python3` on PATH. If needed, run `chmod +x Launch_TipVoxel_1_1_Mac.command` in the application folder. If macOS security settings prevent Finder from opening the launcher, use the Terminal commands above.

### Linux

Install a Python 3.9–3.13 interpreter with Tkinter and an available graphical display. Use a dedicated environment if needed, especially on distributions that restrict system Python package installation:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python TipVoxel_1_1.py
```

Headless Python API and CLI operations do not require a GUI display.

## Experimental dataset

**Download:** [Zenodo - Dataset v1.0.0](https://doi.org/10.5281/zenodo.25105350)

**DOI:** `10.5281/zenodo.25105350`

**Dataset citation:**

Dogan, Y. E., Zahl, P., Altman, E. I., & Schwarz, U. D. (2026). *Three-Dimensional Scanning Tunneling Current and Frequency-Shift Dataset of CoPc on Au(111)* (Version 1.0.0) [Dataset]. Zenodo. https://doi.org/10.5281/zenodo.25105350

Please cite the dataset when using it in publications or other research outputs.

The reference dataset, `CoPc_Current_FrequencyShift_clean.h5`, contains processed equilibrium I and Δf maps of cobalt phthalocyanine (CoPc) on Au(111). It is not the raw acquisition stack, a force map, or a potential-energy map.

| Parameter | Reference dataset |
|---|---|
| Array orientation / dimensions | [y, x, z] / 200 × 200 × 3001 |
| X/Y | 0–19.9 Å, 0.1 Å spacing |
| Relative Z | 0–30 Å, 0.01 Å spacing |
| Signals | Current (nA), frequency shift (Hz); float32 volumes |
| Probe metadata | f0 = 28,520 Hz; nominal amplitude = 40 pm |
| File size | 286,240,479 bytes |

Reference SHA256:

```text
441277179fea0e882d7c50afa135e35f4babb768d755e1be87d7068359a32398
```

Check with `Get-FileHash .\CoPc_Current_FrequencyShift_clean.h5 -Algorithm SHA256` in PowerShell, `shasum -a 256 CoPc_Current_FrequencyShift_clean.h5` on macOS, or `sha256sum CoPc_Current_FrequencyShift_clean.h5` on Linux. Other compatible datasets can be selected with **Open HDF5** or `-f`. These dimensions are properties of this dataset, not hardcoded application requirements. See the [HDF5 format](#hdf5-data-format) below.

## Using TipVoxel

### Image Viewer

Select XY, XZ or YZ, enter the fixed coordinate and select **Update Images**. Show the Current, Frequency Shift and Combined panels individually or together. The initial XY plane is at the minimum Z coordinate.

Current and frequency shift have independent color palettes, automatic/percentile/manual color limits and optional locked ranges. Current can be displayed linearly in nA or as log₁₀(|I| / 1 nA); zero has no finite logarithmic value. The numerical data are unchanged. XY has equal spatial scaling; XZ/YZ use automatic aspect scaling. Use point selection, rectangle zoom, manual limits and linked zoom/pan to inspect features.

The Combined surface uses one signal for height and the other for color. Swap these channels, choose camera presets or set elevation and azimuth. The height is a signal value, not topography or potential energy. Rendering uses up to 100 samples along each image direction; numerical queries retain full resolution.

### Point Query

Enter X, Y and relative Z to obtain interpolated current and frequency shift. With noise enabled, clean and noise-added values are reported. Points can also be selected directly on the 2D images.

### Noise and equilibrium-image export

GUI noise defaults to on (1× experimental standard deviation, seed 2026); CLI noise defaults to off. Adjust the multiplier (0–3×) or select **New Realization**. The same seed, coordinate and signal channel reproduce the same realization. Noise is statistical, not a temporal instrument-noise model.

The Image Viewer exports at 300 DPI: **Export Visible PNGs**, **Export All 3 PNGs**, or **Export Visible as One PNG**. Choose **Full Image** or **Current Zoom**; the latter preserves the 2D viewport, while the combined surface retains its full spatial extent and camera. The default destination is `TipVoxel_1_1_exports` beside the input HDF5. Existing files are not overwritten. Filenames and embedded PNG metadata record the dataset, plane, coordinates, display/noise settings and camera parameters; retain these for reproducibility. Synthetic upper-Z extensions are identified as such.

### Probe Dynamics

Select **Probe Dynamics**, enter initial coordinates and instrument settings, then **Start Run**. Specify target coordinates and dwell in milliseconds and select **Move & Measure** or **Hold & Measure**. Results, History and Plots track the session. Instrument settings changes require a reset; the independent Z-step demo leaves the main session unchanged.

See [Probe Dynamics](docs/Probe_Dynamics.md) for the physical model, parameters, readout definitions, plot controls, export options and calibration guidance.

## Python API and examples

The stateful simulator uses positions in Å and dwell times in seconds. A measurement returns the end-of-dwell current and PLL frequency-shift readout, not a time average or necessarily the equilibrium Δf.

```python
from TipVoxel_API import Simulator

with Simulator() as microscope:
    microscope.reset(10.0, 10.0, 1.0)
    reading = microscope.measure(10.0, 10.0, 3.0, dwell_s=0.05)
    print(reading.current_na, reading.frequency_shift_hz, reading.time_s)
    microscope.hold(0.05)
    microscope.export_history("run.csv")
```

From the application folder, run the included examples (use unused output filenames):

```bash
python examples/01_basic_measurement.py --data CoPc_Current_FrequencyShift_clean.h5
python examples/02_sequential_measurements.py --data CoPc_Current_FrequencyShift_clean.h5 --output sequence.csv
python examples/03_raster_scan.py --data CoPc_Current_FrequencyShift_clean.h5 --output raster.csv
```

See [Python API](docs/Python_API.md) for the complete method and result definitions. For direct clean equilibrium access use the separate reader:

```python
from TipVoxel_1_1 import CleanDataReader

with CleanDataReader("CoPc_Current_FrequencyShift_clean.h5") as data:
    values = data.point(x=10.0, y=10.0, z=1.0)
    plane = data.plane("xy", 1.0)
    current, frequency_shift = plane.current, plane.df
```

## Command-line interface

Use the active Python interpreter (or `py` on Windows):

```bash
python TipVoxel_1_1.py -h
python TipVoxel_1_1.py --version
python TipVoxel_1_1.py -i
python TipVoxel_1_1.py -I
python TipVoxel_1_1.py -z 1
python TipVoxel_1_1.py -y 10
python TipVoxel_1_1.py -x 10
python TipVoxel_1_1.py -x 10 -y 10 -z 1
python TipVoxel_1_1.py -z 1 --noise --noise-multiplier 2 --seed 2026
python TipVoxel_1_1.py -z 1 --current-scale logabs
python TipVoxel_1_1.py -z 1 --surface-height FrequencyShift --surface-elevation 35 --surface-azimuth -135
```

`-i` displays dataset information; `-I` displays metadata. One coordinate selects a plane for export; three specify a point query. Use `-f` for another HDF5 and `--output-dir` for a destination. See `-h` for all options.

## HDF5 data format

TipVoxel operates on previously processed, continuous HDF5 datasets with the following structure:

| HDF5 dataset | Description |
|---|---|
| `/x` | X coordinates in Å |
| `/y` | Y coordinates in Å |
| `/z` | Relative Z coordinates in Å |
| `/Current` | Three-dimensional tunneling current volume in nA |
| `/FrequencyShift` | Three-dimensional frequency shift volume in Hz |
| `/Noise/Current/zMeasured` | Z coordinates for current-noise calibration |
| `/Noise/Current/sigmaMeasured` | Current-noise standard deviations in nA |
| `/Noise/FrequencyShift/zMeasured` | Z coordinates for frequency-shift noise calibration |
| `/Noise/FrequencyShift/sigmaMeasured` | Frequency-shift noise standard deviations in Hz |

The coordinate arrays must be finite, strictly increasing, and contain at least two points each.

Both signal volumes must contain floating-point data with the array orientation `[y, x, z]` and dimensions matching the coordinate arrays.

The HDF5 file must include an `axis_order` attribute specifying `y,x,z` and a `data_description` or `description` attribute identifying the dataset as clean.

The noise profiles are required for Gaussian noise simulation. Each profile must have at least two strictly increasing, finite Z coordinates and a matching array of finite, nonnegative standard deviations. Probe Dynamics additionally requires the resonance frequency and nominal oscillation amplitude metadata described in the [Python API](docs/Python_API.md). Input files are opened in read-only mode, and numerical data are retrieved as needed without loading the entire volume into memory.

## Scientific scope

TipVoxel reads processed continuous data rather than reconstructing raw acquisitions. Off-grid point queries use trilinear interpolation; intermediate planes use linear interpolation. When noise is enabled, independent signal standard deviations σ(Z) are interpolated with PCHIP and held at the endpoints outside the calibration range. A coordinate- and seed-dependent standard Gaussian sample ξ is added after clean interpolation: S = S_clean + mσ(Z)ξ. This does not model temporal or spatial noise correlations.

Z is relative to the experimental reference, not absolute tip–sample separation. For XY images and point queries above the stored maximum Z (and below 1000 Å), TipVoxel retains the last clean XY plane and, if noise is enabled, its boundary standard deviation. This synthetic extension is not fitted extrapolation or additional experimental data. XZ/YZ stay within the stored Z range; lateral and below-minimum-Z extrapolation are unsupported.

Probe Dynamics uses only clean data inside the stored XYZ bounds; neither the equilibrium noise option nor the synthetic Z extension applies. The model uses illustrative instrument parameters unless calibrated separately and does not reconstruct force or potential energy. See [Probe Dynamics](docs/Probe_Dynamics.md) for the equations and full model assumptions.

## Compatibility and troubleshooting

TipVoxel 1.1 has been tested with experimental CoPc/Au(111) data on Windows (Python 3.10) and Apple Silicon macOS (Python 3.13). Automated tests with synthetic data were also run on Linux/X11 using a virtual display. Not every Python, dependency or desktop configuration has been tested.

- If the application does not start, check that the required packages and Tkinter are installed in the active Python environment. Run `python -m pip check` and `python -m tkinter` (or use `py` on Windows).
- If the dataset is not found, select it using **Open HDF5** or pass its path with `-f` on the command line.
- If a launcher is blocked, start the application directly from PowerShell or Terminal.
- On macOS, some navigation labels and coordinate-step buttons may appear cramped. If a plot window opens with black margins in full-screen mode, resize the window. A Matplotlib font-weight fallback warning does not by itself indicate a calculation error.

For numerical reproducibility and physical assumptions of the simulator, see [Probe Dynamics](docs/Probe_Dynamics.md).

## Documentation

- [Probe Dynamics](docs/Probe_Dynamics.md) — physical model, instrument parameters, GUI and calibration.
- [Python API](docs/Python_API.md) — programmatic measurements and data export.
- [Changelog](CHANGELOG.md) — version history.

## License

The TipVoxel software is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE).

The experimental dataset is distributed separately under the [Creative Commons Attribution-NonCommercial 4.0 International License (CC BY-NC 4.0)](https://creativecommons.org/licenses/by-nc/4.0/).

For commercial use beyond the permissions granted by these licenses, please contact the respective rights holders.

## Credits and Acknowledgments

TipVoxel was developed by Yunus E. Dogan at Yale University under the supervision of Eric I. Altman and Udo D. Schwarz. The accompanying CoPc/Au(111) experimental data were acquired by Percy Zahl at the Center for Functional Nanomaterials, Brookhaven National Laboratory, and processed by Yunus E. Dogan at Yale University.

Eric I. Altman provided the initial Python prototype and valuable suggestions during the development of TipVoxel. Bugrahan Guner and Xinzhe Wang are acknowledged for their contributions to the research project and helpful scientific discussions.

The probe dynamics model was developed by Surya Prakash Reddy Mandalreddy (Prof. Sergei V. Kalinin's research group, University of Tennessee, Knoxville) and integrated into TipVoxel 1.1 by Yunus E. Dogan.

**Contact:** yunus.dogan@yale.edu
