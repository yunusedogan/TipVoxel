"""One end-of-dwell measurement, using coordinates valid for the supplied map."""
import argparse, sys
from pathlib import Path
from dataclasses import asdict
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from TipVoxel_API import Simulator
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path);args=p.parse_args()
with Simulator(args.data) as microscope:
    b=microscope.get_bounds();x,y,z=[sum(b[k])/2 for k in 'xyz']
    microscope.reset(x,y,b['z'][1])
    result=microscope.measure(x,y,z,.05)
    for k,v in asdict(result).items():print(f'{k}: {v}')
