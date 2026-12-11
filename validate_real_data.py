"""Read-only dataset compatibility and numerical checks; optional trace comparison."""
import argparse, csv, json, math, time
from pathlib import Path
import numpy as np
from TipVoxel_API import Simulator
from TipVoxel_1_1 import CleanDataReader

p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,required=True);p.add_argument('--reference',type=Path,help='Original Surya probe_step.csv (default parameters)');p.add_argument('--benchmark',type=int,default=100);a=p.parse_args()
if a.benchmark<0:p.error('--benchmark must be nonnegative')
with Simulator(a.data) as s, CleanDataReader(a.data) as r:
    b=s.get_bounds();x,y,z=[sum(b[k])/2 for k in 'xyz'];print(json.dumps({'metadata':s.get_metadata(),'bounds':b},indent=2))
    m=s.reset(x,y,z);v=r.point(x,y,z);assert m.current_na==v['Current'];assert m.frequency_shift_hz==v['FrequencyShift']
    z2=b['z'][0]+.75*(b['z'][1]-b['z'][0]);m=s.measure(x,y,z2,.05);d=s.get_diagnostics();assert math.isclose(d.stage_z_a,z2+(z-z2)*math.exp(-.05/.015),abs_tol=1e-10)
    m=s.hold(.05);print('PASS: initial equilibrium, Z step, hold; read-only map access')
    s.reset(x,y,z);t=time.perf_counter()
    for i in range(a.benchmark):s.measure(x,y,z if i%2 else z2,.05)
    print('Benchmark:',a.benchmark,'measurements;',time.perf_counter()-t,'wall-clock s;',s.elapsed_time_s,'simulated s')
    if a.reference:
        s.reset(10,10,1);trace=[s.get_history()[0]]
        for _ in range(240):trace.append(s.measure(10,10,3,.001))
        with a.reference.open() as f:rows=list(csv.DictReader(f))
        if len(rows)!=241:raise ValueError('Expected 241 rows in reference probe_step.csv')
        for field,key in [('frequency_shift_hz','drive_shift_hz'),('amplitude_pm','amplitude_pm'),('phase_error_rad','phase_error_rad'),('current_na','equilibrium_current_na')]:
            observed=np.array([getattr(v,field) for v in trace]);expected=np.array([float(v[key]) for v in rows]);err=np.max(np.abs(observed-expected));print(field,'max absolute deviation:',err)
            np.testing.assert_allclose(observed,expected,rtol=1e-6,atol=1e-5)
        print('PASS: Surya reference trace comparison')
