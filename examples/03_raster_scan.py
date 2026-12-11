"""10 × 10 serpentine acquisition. Not an official hackathon scoring baseline."""
import argparse, sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from TipVoxel_API import Simulator
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path);p.add_argument('--output',type=Path,default=Path('raster.csv'));args=p.parse_args()
with Simulator(args.data) as s:
    b=s.get_bounds();xs=np.linspace(*b['x'],10);ys=np.linspace(*b['y'],10);z=sum(b['z'])/2
    s.reset(xs[0],ys[0],z)
    for j,y in enumerate(ys):
        for x in xs if j%2==0 else xs[::-1]:s.measure(x,y,z,.05)
    print('Measurements:',s.measurement_count,'Simulated dwell time:',s.elapsed_time_s,'s')
    print('History:',s.export_history(args.output))
