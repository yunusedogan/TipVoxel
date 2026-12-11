"""Stateful, headless TipVoxel 1.1 measurement API. All positions in Å, times in s."""
from __future__ import annotations
import csv
import json
import math
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from TipVoxel_1_1 import CleanDataReader, DEFAULT_FILE, APP_TITLE
from probe_dynamics import ProbeDynamics, ProbeSettings

@dataclass(frozen=True)
class MeasurementResult:
    measurement_index: int
    time_s: float
    dwell_s: float
    command_x_a: float
    command_y_a: float
    command_z_a: float
    current_na: float
    frequency_shift_hz: float
    resonance_readout_hz: float
    amplitude_pm: float
    phase_error_rad: float

@dataclass(frozen=True)
class DiagnosticResult:
    measurement_index: int
    time_s: float
    actual_x_a: float
    actual_y_a: float
    actual_z_a: float
    stage_z_a: float
    equilibrium_current_na: float
    equilibrium_shift_hz: float
    drift_x_a: float
    drift_y_a: float
    drift_z_a: float
    pll_tracking_error_hz: float

class Simulator:
    """One sequential session; not thread-safe. Use one instance per worker."""
    def __init__(self, data_path=None, *, quality_factor=3000.0,
                 z_settling_tau_s=0.015, pll_kp_hz_per_rad=8.0,
                 pll_ki_hz_per_rad_s=300.0, drift_velocity_a_per_s=(0.,0.,0.)):
        self._reader=CleanDataReader(data_path if data_path is not None else Path(__file__).resolve().parent/DEFAULT_FILE)
        self._probe=None
        self._history=[]
        self._diagnostics=[]
        self._closed=False
        try:
            self._reader.__enter__()
            self._settings=ProbeSettings.from_hdf5(self._reader.h5.attrs,
                quality_factor=quality_factor, z_settling_tau_s=z_settling_tau_s,
                pll_kp_hz_per_rad=pll_kp_hz_per_rad, pll_ki_hz_per_rad_s=pll_ki_hz_per_rad_s,
                drift_velocity_a_per_s=drift_velocity_a_per_s)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        self._require_open(); return self
    def __exit__(self, *exc):
        self.close()
    def close(self):
        if not self._closed:
            self._reader.__exit__()
            self._probe=None
            self._closed=True
    def _require_open(self):
        if self._closed: raise RuntimeError('Simulator is closed.')
    def _require_ready(self):
        self._require_open()
        if self._probe is None: raise RuntimeError('Call reset(x, y, z) before measuring.')
    @property
    def is_closed(self): return self._closed
    @property
    def is_initialized(self): return not self._closed and self._probe is not None
    @property
    def elapsed_time_s(self): return self._history[-1].time_s if self._history else 0.0
    @property
    def measurement_count(self): return max(0,len(self._history)-1)
    def get_bounds(self):
        self._require_open()
        return {k:(float(v[0]),float(v[-1])) for k,v in self._reader.axes.items()}
    def get_metadata(self):
        self._require_open()
        # Only documented probe metadata, not arbitrary map attributes.
        return {'dataset_filename':self._reader.path.name,
                'resonance_frequency':self._settings.resonance_hz,'resonance_frequency_unit':'Hz',
                'oscillation_amplitude':self._settings.reference_amplitude_pm,'oscillation_amplitude_unit':'pm',
                'coordinate_unit':'angstrom','z_reference':'relative'}
    def get_settings(self):
        self._require_open(); return self._settings
    def get_history(self):
        self._require_open(); return tuple(self._history)
    def get_diagnostic_history(self):
        self._require_open(); return tuple(self._diagnostics)
    def get_diagnostics(self):
        self._require_ready(); return self._diagnostics[-1]
    @staticmethod
    def _finite(*values):
        result=tuple(float(v) for v in values)
        if not all(math.isfinite(v) for v in result): raise ValueError('Coordinates and dwell must be finite.')
        return result
    def _convert(self,r,index,dwell):
        m=MeasurementResult(index,r.time_s,dwell,r.command_x_a,r.command_y_a,r.command_z_a,
            r.equilibrium_current_na,r.drive_shift_hz,self._settings.resonance_hz+r.drive_shift_hz,
            r.amplitude_pm,r.phase_error_rad)
        d=DiagnosticResult(index,r.time_s,r.x_a,r.y_a,r.actual_z_a,r.stage_z_a,
            r.equilibrium_current_na,r.equilibrium_shift_hz,r.x_a-r.command_x_a,r.y_a-r.command_y_a,
            r.actual_z_a-r.stage_z_a,r.drive_shift_hz-r.equilibrium_shift_hz)
        # Normalize NumPy scalar outputs to ordinary Python floats for serialization.
        m=MeasurementResult(index,*(float(getattr(m,f.name)) for f in fields(m)[1:]))
        d=DiagnosticResult(index,*(float(getattr(d,f.name)) for f in fields(d)[1:]))
        if not all(math.isfinite(v) for v in (*asdict(m).values(),*asdict(d).values())):
            raise ValueError('Nonfinite simulation result.')
        return m,d
    def reset(self,x,y,z):
        self._require_open()
        x,y,z=self._finite(x,y,z)
        candidate=ProbeDynamics(self._reader,self._settings,x,y,z)
        m,d=self._convert(candidate.reading,0,0.)
        self._probe=candidate; self._history=[m]; self._diagnostics=[d]
        return m
    def measure(self,x,y,z,dwell_s):
        self._require_ready()
        x,y,z,dwell_s=self._finite(x,y,z,dwell_s)
        if dwell_s<=0: raise ValueError('Dwell duration must be positive.')
        if not math.isfinite(self.elapsed_time_s+dwell_s): raise ValueError('Elapsed time overflow.')
        # Original solver mutates only on success; also protect conversion failures.
        old_state,old_reading=self._probe._state,self._probe.reading
        try:
            r=self._probe.advance(x,y,z,dwell_s)
            m,d=self._convert(r,self.measurement_count+1,dwell_s)
        except BaseException:
            self._probe._state,self._probe.reading=old_state,old_reading
            raise
        self._history.append(m); self._diagnostics.append(d)
        return m
    def hold(self,dwell_s):
        self._require_ready()
        r=self._history[-1]
        return self.measure(r.command_x_a,r.command_y_a,r.command_z_a,dwell_s)
    def export_history(self,path,*,include_diagnostics=False):
        """Write CSV + JSON sidecar, never overwrite either. Return CSV Path."""
        self._require_ready()
        path=Path(path).expanduser().resolve()
        if path.suffix.lower()!='.csv': raise ValueError('History export requires a .csv filename.')
        sidecar=path.with_suffix('.json')
        if path.exists() or sidecar.exists(): raise FileExistsError('CSV or JSON already exists; choose a new name.')
        keys=[f.name for f in fields(MeasurementResult)]
        extra=[f.name for f in fields(DiagnosticResult) if f.name not in keys] if include_diagnostics else []
        metadata={'software':APP_TITLE, **self.get_metadata(), 'bounds':self.get_bounds(),
                  'instrument_parameters':asdict(self._settings),'measurement_count':self.measurement_count,
                  'total_simulated_time_s':self.elapsed_time_s,'noise_applied':False,
                  'sampling_method':'end-of-dwell','initialization_cost_s':0,
                  'diagnostics_included':bool(include_diagnostics)}
        created=[]
        try:
            with path.open('x',encoding='utf-8',newline='') as stream:
                created.append(path)
                w=csv.DictWriter(stream,fieldnames=keys+extra); w.writeheader()
                for m,d in zip(self._history,self._diagnostics):
                    row=asdict(m); row.update({k:getattr(d,k) for k in extra}); w.writerow(row)
            with sidecar.open('x',encoding='utf-8') as stream:
                created.append(sidecar); json.dump(metadata,stream,indent=2,allow_nan=False); stream.write('\n')
        except BaseException:
            for item in created: item.unlink(missing_ok=True)
            raise
        return path
