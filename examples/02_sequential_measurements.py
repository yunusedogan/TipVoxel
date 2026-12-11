"""Sequential Z commands, drift, and history export without diagnostics."""
import argparse, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from TipVoxel_API import Simulator
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path);p.add_argument('--output',type=Path,default=Path('sequence.csv'));args=p.parse_args()
with Simulator(args.data) as s:
    b=s.get_bounds()
# Choose drift scaled to map width to stay inside arbitrary valid datasets.
with Simulator(args.data,drift_velocity_a_per_s=((b['x'][1]-b['x'][0])*.02,0,0)) as s:
    x,y=[sum(b[k])/2 for k in 'xy'];lo,hi=b['z'];s.reset(x,y,hi)
    for frac in (.75,.5,.25):
        r=s.measure(x,y,lo+frac*(hi-lo),.05);print(r)
    print(s.hold(.10));print('History:',s.export_history(args.output))
