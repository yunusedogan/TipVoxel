TipVoxel 1.0

Interactive visualization and numerical exploration of three-dimensional STM and FM-AFM data

TipVoxel is a Python application for exploring three-dimensional tunneling current and frequency shift (Δf) datasets obtained from scanning tunneling microscopy (STM) and frequency modulation atomic force microscopy (FM-AFM).

It provides interactive cross-sectional visualization, numerical queries at arbitrary spatial coordinates, combined 3D surface representations, and adjustable Gaussian noise based on experimentally determined noise profiles.

TipVoxel can be used through a graphical interface, from the command line, or as a data-access component for microscopy simulations and digital twin development. Input datasets are accessed in read-only mode.

Example figure: TipVoxel_1_0_Example.png

Example visualization of tunneling current (logarithmic scale), frequency shift, and their combined 3D representation for CoPc on Au(111) at relative Z = 0 Å, with simulated noise at the experimental standard deviation (1×; seed 2026).

Features

-   Visualization of tunneling current and frequency shift in XY, XZ, and YZ planes.
-   Numerical queries at arbitrary XYZ coordinates using spatial interpolation.
-   Combined 3D surface visualization with interchangeable height and color channels.
-   Adjustable color palettes, color ranges, and linear or logarithmic current scaling.
-   Interactive point selection, zoom, and pan.
-   Adjustable and reproducible Gaussian noise based on experimental noise profiles.
-   Individual and multi-panel PNG export with embedded metadata.
-   Command-line access and integration with external Python programs.
-   Inspection of dataset dimensions, coordinate ranges, and HDF5 metadata.

Installation

Requirements

-   Python 3.9–3.13 (recommended)
-   Tkinter for the graphical interface
-   NumPy, SciPy, h5py, and Matplotlib
-   A compatible HDF5 dataset

The required Python packages are listed in requirements.txt.

Windows

Extract the TipVoxel_1_0 folder, open PowerShell in that folder, and install the dependencies:

    py -m pip install -r requirements.txt

Launch TipVoxel by double-clicking Launch_TipVoxel_1_0.pyw or by running:

    py TipVoxel_1_0.py

If multiple Python versions are installed, a specific interpreter can be selected:

    py -3.13 -m pip install -r requirements.txt
    py -3.13 TipVoxel_1_0.py

macOS

Use a Python environment with Tkinter support. One option is Miniforge with Python 3.13.

With Miniforge installed in its default location, create and activate a dedicated environment:

    ~/miniforge3/bin/conda create -n tipvoxel python=3.13 tk pip -y
    source ~/miniforge3/bin/activate tipvoxel
    cd /path/to/TipVoxel_1_0
    python -m pip install -r requirements.txt
    python TipVoxel_1_0.py

To launch TipVoxel from Finder, make the included launcher executable:

    chmod +x Launch_TipVoxel_1_0_Mac.command

Then double-click Launch_TipVoxel_1_0_Mac.command. The launcher searches for a local virtual environment, a Conda environment named tipvoxel, or an available Python interpreter.

Linux

Install Python with Tkinter support, then run the following commands from the application directory:

    python3 -m pip install -r requirements.txt
    python3 TipVoxel_1_0.py

Experimental Dataset

The accompanying experimental dataset contains processed three-dimensional tunneling current and frequency shift data for cobalt phthalocyanine (CoPc) on Au(111).

The dataset is distributed separately from the application:

CoPc_Current_FrequencyShift_clean.h5

Obtain the dataset from the project team and place this file in the application folder for automatic loading. Other compatible datasets can be selected through Open HDF5 or specified from the command line.

  Parameter                       Value
  ------------------------------- ------------------
  Volume dimensions (Y × X × Z)   200 × 200 × 3001
  X and Y coordinate ranges       0–19.9 Å
  Relative Z range                0–30 Å
  Lateral grid spacing            0.1 Å
  Z grid spacing                  0.01 Å
  Current unit                    nA
  Frequency shift unit            Hz

These parameters describe the accompanying CoPc/Au(111) dataset rather than fixed requirements of the application.

Using TipVoxel

Image Viewer

Select an XY, XZ, or YZ plane, specify its fixed coordinate, and click Update Images. The Current, Frequency Shift, and Combined panels can be displayed individually or together.

The 2D images support independent color palettes and color limits, point selection, rectangle zoom, manual view limits, and linked zoom and pan.

Each signal supports automatic, percentile-based, and manual color ranges. Color limits can also be locked to facilitate comparison between different cross-sectional planes.

The default color palettes are magma for Current and viridis for Frequency Shift. Current can be displayed linearly in nA or as log₁₀(|I| / 1 nA). These display settings do not modify the underlying numerical data. A current value of zero has no finite logarithmic representation.

XY images retain equal spatial scaling. XZ and YZ images use automatic aspect scaling to improve the visibility of features along the Z direction.

The initial XY image is displayed at the minimum Z coordinate of the input dataset.

Combined 3D Surface

The Combined panel represents both signals on a single three-dimensional surface. One signal determines the surface height, while the other determines its color.

Two representations are available:

-   Height: Current; Color: Frequency Shift
-   Height: Frequency Shift; Color: Current

The viewing direction, elevation, and azimuth can be adjusted using camera presets or manually specified angles. The surface updates automatically when the relevant visualization settings are changed.

The surface height represents a signal value, not physical topography. For interactive performance, surface rendering uses up to 100 samples along each image direction. Numerical queries retain access to the full dataset resolution.

Point Query

Enter X, Y, and relative Z coordinates to obtain the corresponding tunneling current and frequency shift values.

Values between grid points are calculated through spatial interpolation. When Gaussian noise is enabled, both clean and noise-added values are reported.

Numerical values can also be inspected by selecting points directly on the 2D images.

Gaussian Noise

TipVoxel simulates measurement noise using experimentally determined, Z-dependent standard deviations for Current and Frequency Shift.

The noise multiplier ranges from 0 to 3×, where 1× corresponds to the experimental noise standard deviation. Each signal retains its own noise profile.

The random seed controls the noise pattern. The same seed, spatial coordinates, and signal channel reproduce the same Gaussian noise realization. Changing the multiplier scales the noise amplitude without changing the underlying pattern.

Select New Realization to generate a different noise pattern.

Noise is enabled by default in the graphical interface, with a multiplier of 1× and a seed of 2026. Command-line operations use clean data unless --noise is specified.

PNG Export

Figures can be exported at 300 DPI using three options:

-   Export Visible PNGs: Save each selected panel as a separate PNG.
-   Export All 3 PNGs: Save all three panels as separate PNGs.
-   Export Visible as One PNG: Save the selected panels together in a single figure.

The export scope can be set to Full Image or Current Zoom. The latter preserves the visible regions of the 2D panels. The 3D surface retains its full spatial extent and selected camera orientation.

Exported figures include the applied noise settings. Images generated beyond the upper Z limit of the dataset are identified as synthetic extensions.

Example filenames:

    Current_XY_Z0_NoNoise.png
    FrequencyShift_XZ_Y10_N1.00_S2026.png
    3D_XY_Z0_N1.00_S2026_HCurrent_El35_Az-135.png
    Current_FrequencyShift_3D_XY_Z0_N1.00_S2026_HCurrent_El35_Az-135.png

The filename identifies the included panels, selected plane, fixed coordinate, noise multiplier (N), random seed (S), and, where applicable, the 3D height channel (H), elevation (El), and azimuth (Az).

The default export directory is TipVoxel_1_0_exports, located alongside the input dataset. Existing files are not overwritten.

Exported PNG files also contain embedded metadata recording the software version, creation time, source dataset, coordinates, applied noise settings, color scales, axis limits, and 3D rendering parameters.

The metadata can be inspected using Python:

    import json
    from PIL import Image

    with Image.open("Current_XY_Z0_NoNoise.png") as image:
        print(image.info["Software"])
        print(json.dumps(json.loads(image.info["Description"]), indent=2))

Retain the original dataset and exported figures for reproducibility, as external image editors may remove embedded metadata.

Command-Line Interface

TipVoxel supports numerical queries and figure generation without launching the graphical interface.

Run the following commands from the application directory:

    # Display available options
    py TipVoxel_1_0.py -h

    # Display the software version
    py TipVoxel_1_0.py --version

    # Display dataset information
    py TipVoxel_1_0.py -i

    # Display HDF5 metadata
    py TipVoxel_1_0.py -I

    # Export XY images at Z = 1 Å
    py TipVoxel_1_0.py -z 1

    # Export XZ images at Y = 10 Å
    py TipVoxel_1_0.py -y 10

    # Export YZ images at X = 10 Å
    py TipVoxel_1_0.py -x 10

    # Query Current and Frequency Shift at a specified point
    py TipVoxel_1_0.py -x 10 -y 10 -z 1

    # Export images with experimental noise
    py TipVoxel_1_0.py -z 1 --noise

    # Specify the noise multiplier and seed
    py TipVoxel_1_0.py -z 1 --noise --noise-multiplier 2 --seed 2026

    # Display Current on a logarithmic scale
    py TipVoxel_1_0.py -z 1 --current-scale logabs

    # Configure the combined 3D surface
    py TipVoxel_1_0.py -z 1 --surface-height FrequencyShift --surface-elevation 35 --surface-azimuth -135

On macOS and Linux, replace py with the Python interpreter used in your environment.

Use -f to specify an alternative input dataset and --output-dir to specify an export directory. Run -h for the complete list of available options.

Python Integration

The data reader can be imported directly into other Python programs, allowing TipVoxel to be used as a data-access component for numerical analysis and microscopy simulations.

Query a point

    from TipVoxel_1_0 import CleanDataReader

    with CleanDataReader("CoPc_Current_FrequencyShift_clean.h5") as data:
        values = data.point(x=10.0, y=10.0, z=1.0)

        print("Current (nA):", values["Current"])
        print("Frequency shift (Hz):", values["FrequencyShift"])

Extract a cross-sectional plane

    from TipVoxel_1_0 import CleanDataReader

    with CleanDataReader("CoPc_Current_FrequencyShift_clean.h5") as data:
        plane = data.plane("xy", 1.0)

        current = plane.current
        frequency_shift = plane.df

These examples return clean interpolated signals without adding simulated noise.

HDF5 Data Format

TipVoxel operates on previously processed, continuous HDF5 datasets with the following structure:

  HDF5 dataset                          Description
  ------------------------------------- -----------------------------------------------------
  /x                                    X coordinates in Å
  /y                                    Y coordinates in Å
  /z                                    Relative Z coordinates in Å
  /Current                              Three-dimensional tunneling current volume in nA
  /FrequencyShift                       Three-dimensional frequency shift volume in Hz
  /Noise/Current/zMeasured              Z coordinates for current-noise calibration
  /Noise/Current/sigmaMeasured          Current-noise standard deviations in nA
  /Noise/FrequencyShift/zMeasured       Z coordinates for frequency-shift noise calibration
  /Noise/FrequencyShift/sigmaMeasured   Frequency-shift noise standard deviations in Hz

The coordinate arrays must be finite, strictly increasing, and contain at least two points each.

Both signal volumes must contain floating-point data with the array orientation [y, x, z] and dimensions matching the coordinate arrays.

The HDF5 file must include an axis_order attribute specifying y,x,z and a data_description or description attribute identifying the dataset as clean.

The noise profiles are required only when Gaussian noise simulation is enabled. Input files are opened in read-only mode, and numerical data are retrieved as needed without loading the entire volume into memory.

Scientific and Technical Notes

Spatial Interpolation

TipVoxel uses previously processed continuous datasets rather than reconstructing volumetric data from raw experimental measurements.

Off-grid point queries use trilinear interpolation, while cross-sectional planes between grid coordinates are obtained through linear interpolation between adjacent planes.

Experimentally determined noise standard deviations are interpolated using piecewise cubic Hermite interpolation (PCHIP), with the noise standard deviation held at the corresponding endpoint outside the calibration range.

Gaussian Noise Model

Noise is added after clean signal interpolation. The simulated signal is calculated as:

S_simulated = S_clean + m × σ(Z) × ξ

where:

-   S_clean is the clean interpolated signal.
-   m is the user-defined noise multiplier.
-   σ(Z) is the experimentally determined noise standard deviation at the specified Z coordinate.
-   ξ is a reproducible standard Gaussian sample determined by the random seed, spatial coordinates, and signal channel.

The model represents statistical measurement noise and does not explicitly reproduce temporal or spatial noise correlations.

Relative Z and Synthetic Extension

The Z coordinate is relative to the reference established during experimental data processing and does not represent an absolute tip–sample separation.

For XY images and point queries above the upper Z limit of the dataset, TipVoxel retains the final clean XY plane of each signal. When noise is enabled, its standard deviation is held at the value corresponding to the upper Z limit, while the noise realization remains coordinate-dependent.

This is a synthetic extension based on the boundary condition of the processed dataset, not an extrapolation of fitted signal curves or an additional experimental measurement.

XZ and YZ images remain within the available Z range. Coordinates outside the lateral boundaries or below the minimum Z coordinate are not supported. Extended Z inputs must remain below 1000 Å.

Model Scope

TipVoxel provides experimentally derived signal retrieval, visualization, and statistical noise simulation.

The application does not explicitly model microscope feedback, measurement bandwidth, piezo creep, drift, or other instrument dynamics. These effects can be incorporated through external simulation and control models using the numerical data provided by TipVoxel.

Troubleshooting

-   If the launcher does not open the application, run TipVoxel_1_0.py directly from a terminal.
-   Ensure that the required packages are installed in the same Python environment used to launch TipVoxel.
-   If the graphical interface cannot be initialized, verify that Tkinter and a graphical display are available.
-   If the dataset is not loaded automatically, select it manually through Open HDF5.
-   If dependency installation fails with a newer Python version, use one of the recommended Python versions.

Testing

An automated test suite is included in TipVoxel_1_0_tests.py. It covers data access, interpolation, noise generation, visualization, and figure export using synthetic HDF5 datasets.

Run the test suite with:

    py TipVoxel_1_0_tests.py

Additional graphical interface tests are available through the test script's command-line options and require a graphical display.

Credits and Acknowledgments

TipVoxel was developed by Yunus E. Dogan at Yale University under the supervision of Eric I. Altman and Udo D. Schwarz.

The accompanying CoPc/Au(111) experimental data were acquired by Percy Zahl at the Center for Functional Nanomaterials, Brookhaven National Laboratory, and processed by Yunus E. Dogan at Yale University.

Eric I. Altman provided the initial Python prototype and valuable suggestions during the development of TipVoxel. Bugrahan Guner and Xinzhe Wang are acknowledged for their contributions to the research project and helpful scientific discussions.

Contact: yunus.dogan@yale.edu
