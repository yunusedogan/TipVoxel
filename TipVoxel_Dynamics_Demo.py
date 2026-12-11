"""Independent Z-step workflow using the unchanged sequential API."""
from __future__ import annotations
import math
from TipVoxel_API import Simulator
from TipVoxel_Dynamics_Plots import Snapshot
MAX_RECORDS=10001

class DemoCancelled(Exception):pass

def demo_count(duration_ms, interval_ms):
    duration_ms,interval_ms=float(duration_ms),float(interval_ms)
    if not all(math.isfinite(v) and v>0 for v in (duration_ms,interval_ms)):
        raise ValueError('Duration and sampling interval must be finite and positive.')
    ratio=duration_ms/interval_ms
    if not math.isfinite(ratio) or ratio>MAX_RECORDS-1+1e-9:
        raise ValueError(f'Demo is limited to {MAX_RECORDS:,} records including initialization.')
    nearest=round(ratio)
    steps=nearest if nearest>=1 and math.isclose(ratio,nearest,rel_tol=0,abs_tol=1e-9) else math.ceil(ratio)
    return steps+1

def run_z_step(data_path, settings, x, y, initial_z, final_z, duration_ms=240.,interval_ms=1., *, cancelled=lambda:False, progress=lambda n,total:None):
    duration_ms,interval_ms=float(duration_ms),float(interval_ms)
    count=demo_count(duration_ms,interval_ms)
    if cancelled():raise DemoCancelled('Demo cancelled.')
    with Simulator(data_path,**settings) as session:
        session.reset(x,y,initial_z)
        progress(1,count)
        for i in range(1,count):
            if cancelled():raise DemoCancelled('Demo cancelled.')
            end=duration_ms if i==count-1 else i*interval_ms
            start=(i-1)*interval_ms
            session.measure(x,y,final_z,(end-start)/1000.)
            progress(i+1,count)
        if cancelled():raise DemoCancelled('Demo cancelled.')
        snap=Snapshot.from_session(session)
        snap.metadata['demo']={'type':'Z step','duration_ms':duration_ms,'sampling_interval_ms':interval_ms,'initial_xyz_a':[x,y,initial_z],'target_xyz_a':[x,y,final_z]}
        return snap
