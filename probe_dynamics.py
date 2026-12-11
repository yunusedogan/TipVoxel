"""Offline FM-AFM probe dynamics driven by a TipVoxel equilibrium map."""

from __future__ import annotations

import argparse
import csv
import importlib.util
import math
import sys
from dataclasses import astuple, dataclass, fields
from pathlib import Path

from scipy.integrate import solve_ivp


@dataclass(frozen=True)
class ProbeSettings:
    resonance_hz: float
    reference_amplitude_pm: float
    quality_factor: float = 3000.0
    z_settling_tau_s: float = 0.015
    pll_kp_hz_per_rad: float = 8.0
    pll_ki_hz_per_rad_s: float = 300.0
    drift_velocity_a_per_s: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self):
        mechanical = (
            self.resonance_hz, self.reference_amplitude_pm,
            self.quality_factor, self.z_settling_tau_s,
        )
        if any(not math.isfinite(value) or value <= 0 for value in mechanical):
            raise ValueError('Resonance, amplitude, Q and Z time constant must be finite and positive.')
        gains = (self.pll_kp_hz_per_rad, self.pll_ki_hz_per_rad_s)
        if any(not math.isfinite(value) or value < 0 for value in gains):
            raise ValueError('PLL gains must be finite and nonnegative.')
        velocity = tuple(self.drift_velocity_a_per_s)
        if len(velocity) != 3 or any(not math.isfinite(value) for value in velocity):
            raise ValueError('Drift velocity must contain three finite XYZ rates in Å/s.')
        object.__setattr__(self, 'drift_velocity_a_per_s', velocity)

    @classmethod
    def from_hdf5(cls, attrs, **settings):
        """Use the recorded resonance and amplitude with the chosen run settings."""
        if (attrs.get('resonance_frequency_unit') not in ('Hz', b'Hz')
                or attrs.get('oscillation_amplitude_unit') not in ('pm', b'pm')
                or 'resonance_frequency' not in attrs
                or 'oscillation_amplitude' not in attrs):
            raise ValueError('Probe dynamics requires HDF5 resonance frequency in Hz and oscillation amplitude in pm.')
        return cls(float(attrs['resonance_frequency']), float(attrs['oscillation_amplitude']), **settings)

    @property
    def amplitude_decay_rate(self):
        """Free amplitude decay rate in inverse seconds."""
        return math.pi * self.resonance_hz / self.quality_factor


@dataclass(frozen=True)
class ProbeReading:
    """End-of-dwell sample, including the actual lookup and commanded positions."""

    time_s: float
    x_a: float
    y_a: float
    command_z_a: float
    actual_z_a: float
    equilibrium_current_na: float
    equilibrium_shift_hz: float
    drive_shift_hz: float
    amplitude_pm: float
    phase_error_rad: float
    command_x_a: float
    command_y_a: float
    stage_z_a: float


class ProbeDynamics:
    """Single driven mode with finite Z settling and a phase-based PI tracker.

    Start at equilibrium. Advance by holding each command for a specified
    duration. Drift offsets the lateral commands and instantaneous stage position
    before each lookup. Drift time starts at zero for each new simulation.
    Keep the TipVoxel reader open for the lifetime of this simulation.
    """

    def __init__(self, reader, settings: ProbeSettings, x_a, y_a, z_a):
        self.reader = reader
        self.settings = settings
        self._check_position(x_a, y_a, z_a)
        current, shift = self._lookup(x_a, y_a, z_a)
        # Unit complex amplitude in the drive frame, rotated to be real at resonance.
        self._state = (1.0, 0.0, shift)
        self.reading = ProbeReading(
            0.0, x_a, y_a, z_a, z_a, current, shift, shift,
            settings.reference_amplitude_pm, 0.0, x_a, y_a, z_a,
        )

    def _check_position(self, x, y, z):
        for axis, value in zip(('x', 'y', 'z'), (x, y, z)):
            coordinates = self.reader.axes[axis]
            if not coordinates[0] <= value <= coordinates[-1]:
                raise ValueError(f'{axis.upper()}={value} Å is outside the stored data range.')

    def _lookup(self, x, y, z):
        values = self.reader.point(x, y, z)
        current = float(values['Current'])
        shift = float(values['FrequencyShift'])
        if not (math.isfinite(current) and math.isfinite(shift)):
            raise ValueError(f'TipVoxel returned a nonfinite value at ({x}, {y}, {z}) Å.')
        return current, shift

    def advance(self, x_a, y_a, command_z_a, duration_s) -> ProbeReading:
        """Hold one command and return the reading at the end of the dwell."""
        self._check_position(x_a, y_a, command_z_a)
        if not math.isfinite(duration_s) or duration_s <= 0:
            raise ValueError('Dwell duration must be finite and positive.')

        settings = self.settings
        previous = self.reading
        z_start = previous.stage_z_a
        velocity_x, velocity_y, velocity_z = settings.drift_velocity_a_per_s
        decay_rate = settings.amplitude_decay_rate
        kp = settings.pll_kp_hz_per_rad
        ki = settings.pll_ki_hz_per_rad_s

        def stage_z(elapsed):
            displacement_fraction = -math.expm1(-elapsed / settings.z_settling_tau_s)
            return z_start + (command_z_a - z_start) * displacement_fraction

        def sample_position(elapsed):
            time_s = previous.time_s + elapsed
            return (
                x_a + velocity_x * time_s,
                y_a + velocity_y * time_s,
                stage_z(elapsed) + velocity_z * time_s,
            )

        # The undrifted stage remains in range. With positive Z drift only the
        # upper bound can be crossed, and the maximum is at a dwell endpoint.
        # With negative drift the same holds for the lower bound and minimum.
        end_position = sample_position(duration_s)
        self._check_position(*sample_position(0.0))
        self._check_position(*end_position)

        def derivative(elapsed, state):
            in_phase, quadrature, integral_hz = state
            phase = math.atan2(quadrature, in_phase)
            _, shift = self._lookup(*sample_position(elapsed))
            drive_shift = integral_hz + kp * phase
            detuning_rad_s = math.tau * (shift - drive_shift)
            envelope = complex(in_phase, quadrature)
            response = complex(-decay_rate, detuning_rad_s) * envelope + decay_rate
            return response.real, response.imag, ki * phase

        result = solve_ivp(
            derivative, (0.0, duration_s), self._state,
            t_eval=[duration_s], rtol=1e-7, atol=1e-9,
        )
        if not result.success:
            raise RuntimeError(f'Probe integration failed: {result.message}')

        in_phase, quadrature, integral_hz = result.y[:, -1]
        phase = math.atan2(quadrature, in_phase)
        actual_x, actual_y, actual_z = end_position
        current, shift = self._lookup(*end_position)
        self.reading = ProbeReading(
            previous.time_s + duration_s, actual_x, actual_y, command_z_a, actual_z, current,
            shift, integral_hz + kp * phase,
            settings.reference_amplitude_pm * math.hypot(in_phase, quadrature), phase,
            x_a, y_a, stage_z(duration_s),
        )
        self._state = (in_phase, quadrature, integral_hz)
        return self.reading


def load_tipvoxel(directory):
    source = directory / 'TipVoxel_1_0.py'
    if not source.is_file():
        raise ValueError(f'Expected TipVoxel_1_0.py in {directory}.')
    spec = importlib.util.spec_from_file_location('tipvoxel_source', source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def save_demo(traces, output, fixed_drive):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    with output.with_suffix('.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(field.name for field in fields(ProbeReading))
        writer.writerows(astuple(reading) for reading in traces)

    fig = Figure(figsize=(9.0, 6.15), layout='constrained')
    FigureCanvasAgg(fig)
    axes = fig.subplots(2, 2, sharex=True)
    time_ms = [reading.time_s * 1000.0 for reading in traces]
    z, frequency, amplitude, phase = axes.flat
    z.step(time_ms, [row.command_z_a for row in traces], where='pre',
           color='#62666b', linestyle='--', label='Command')
    z.plot(time_ms, [row.stage_z_a for row in traces], color='#106b9f', label='Stage')
    if any(row.actual_z_a != row.stage_z_a for row in traces):
        z.plot(time_ms, [row.actual_z_a for row in traces], color='#138477', label='With drift')
    z.set_ylabel('Relative Z (Å)')
    z.legend(loc='lower right', frameon=False)
    frequency.plot(time_ms, [row.equilibrium_shift_hz for row in traces],
                   color='#62666b', linestyle='--', label='Equilibrium map')
    frequency.plot(time_ms, [row.drive_shift_hz for row in traces], color='#a34125',
                   label='Fixed drive' if fixed_drive else 'PLL readout')
    frequency.set_ylabel('Frequency shift (Hz)')
    frequency.legend(loc='lower right', frameon=False)
    amplitude.plot(time_ms, [row.amplitude_pm for row in traces], color='#106b9f')
    amplitude.set_ylabel('Oscillation amplitude (pm)')
    phase.plot(time_ms, [math.degrees(row.phase_error_rad) for row in traces], color='#a34125')
    phase.set_ylabel('Phase error (°)')
    for ax in axes.flat:
        ax.grid(alpha=0.2)
        ax.spines[['top', 'right']].set_visible(False)
    for ax in axes[-1]:
        ax.set_xlabel('Time after Z command (ms)')
    fig.suptitle('TipVoxel  •  simulated probe response to a Z step', fontsize=15)
    fig.savefig(output.with_suffix('.png'), dpi=180)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tipvoxel-dir', type=Path, required=True, help='Original TipVoxel folder.')
    parser.add_argument('--data', type=Path, help='HDF5 path. Defaults to the bundled CoPc scan.')
    parser.add_argument('--xy', type=float, nargs=2, default=(10.0, 10.0), metavar=('X', 'Y'))
    parser.add_argument('--z-step', type=float, nargs=2, default=(1.0, 3.0), metavar=('FROM', 'TO'))
    parser.add_argument('--q', type=float, default=ProbeSettings.quality_factor)
    parser.add_argument('--z-tau-ms', type=float, default=ProbeSettings.z_settling_tau_s * 1000)
    parser.add_argument('--pll-kp', type=float, default=ProbeSettings.pll_kp_hz_per_rad)
    parser.add_argument('--pll-ki', type=float, default=ProbeSettings.pll_ki_hz_per_rad_s)
    parser.add_argument('--drift-a-per-s', type=float, nargs=3, metavar=('VX', 'VY', 'VZ'),
                        default=ProbeSettings.drift_velocity_a_per_s,
                        help='Constant drift in X, Y and Z in Å/s. Defaults to zero.')
    parser.add_argument('--fixed-drive', action='store_true', help='Hold drive frequency at its initial value.')
    parser.add_argument('--duration-ms', type=float, default=240.0)
    parser.add_argument('--output', type=Path, default=Path('probe_step'), help='Base path for CSV and PNG.')
    args = parser.parse_args()
    if not math.isfinite(args.duration_ms) or args.duration_ms <= 0:
        parser.error('--duration-ms must be finite and positive.')

    try:
        module = load_tipvoxel(args.tipvoxel_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')

    try:
        dataset = args.data or args.tipvoxel_dir / module.DEFAULT_FILE
        x, y = args.xy
        start_z, end_z = args.z_step
        with module.CleanDataReader(dataset) as reader:
            settings = ProbeSettings.from_hdf5(
                reader.h5.attrs,
                quality_factor=args.q, z_settling_tau_s=args.z_tau_ms / 1000,
                pll_kp_hz_per_rad=0.0 if args.fixed_drive else args.pll_kp,
                pll_ki_hz_per_rad_s=0.0 if args.fixed_drive else args.pll_ki,
                drift_velocity_a_per_s=tuple(args.drift_a_per_s),
            )
            probe = ProbeDynamics(reader, settings, x, y, start_z)
            traces = [probe.reading]
            count = math.ceil(args.duration_ms)
            dwell_s = args.duration_ms / count / 1000
            for _ in range(count):
                traces.append(probe.advance(x, y, end_z, dwell_s))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fixed_drive = settings.pll_kp_hz_per_rad == settings.pll_ki_hz_per_rad_s == 0
        save_demo(traces, args.output, fixed_drive)
    except (module.DataToolError, KeyError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')

    print(f'Resonance {settings.resonance_hz:g} Hz, reference amplitude {settings.reference_amplitude_pm:g} pm')
    print(f'Q={settings.quality_factor:g}, free amplitude decay time={1000 / settings.amplitude_decay_rate:.2f} ms')
    print(f'Wrote {args.output.with_suffix(".csv")} and {args.output.with_suffix(".png")}')


if __name__ == '__main__':
    main()
