"""Synthetic physics and unchanged-model tests; no experimental data required."""
import math, tempfile, unittest
from pathlib import Path
import h5py, numpy as np
from TipVoxel_1_1 import CleanDataReader
from probe_dynamics import ProbeSettings, ProbeDynamics

def fixture(path, metadata=True):
    x=np.linspace(0,20,5);y=np.linspace(0,24,6);z=np.linspace(0,6,7)
    yy,xx,zz=np.meshgrid(y,x,z,indexing='ij')
    with h5py.File(path,'w') as h:
        for k,v in [('x',x),('y',y),('z',z),('Current',1+.02*xx+.01*yy-.1*zz),('FrequencyShift',-12+.1*xx+.05*yy+2*zz)]:h[k]=v
        for k in ('Current','FrequencyShift'):
            h[f'Noise/{k}/zMeasured']=z;h[f'Noise/{k}/sigmaMeasured']=np.ones_like(z)*.01
        h.attrs.update(axis_order='y,x,z',data_description='Clean synthetic test fixture')
        if metadata:h.attrs.update(resonance_frequency=28520.,resonance_frequency_unit='Hz',oscillation_amplitude=40.,oscillation_amplitude_unit='pm')
    return path

class Physics(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.reader=CleanDataReader(fixture(Path(self.tmp.name)/'fixture.h5'));self.reader.__enter__();self.addCleanup(self.reader.__exit__)
    def probe(self,**kw):return ProbeDynamics(self.reader,ProbeSettings.from_hdf5(self.reader.h5.attrs,**kw),10,10,1)
    def test_equilibrium(self):
        p=self.probe();r=p.advance(10,10,1,.1)
        self.assertAlmostEqual(r.drive_shift_hz,r.equilibrium_shift_hz,places=10);self.assertAlmostEqual(r.amplitude_pm,40,places=9)
    def test_z_step(self):
        p=self.probe();r=p.advance(10,10,3,.05)
        self.assertAlmostEqual(r.stage_z_a,3-2*math.exp(-.05/.015),places=10)
    def test_drift(self):
        p=self.probe(drift_velocity_a_per_s=(.5,-.25,.1));p.advance(10,10,3,.05);r=p.advance(10,10,3,.15)
        np.testing.assert_allclose([r.x_a,r.y_a,r.actual_z_a-r.stage_z_a],[10.1,9.95,.02],atol=1e-10,rtol=1e-10)
    def test_fixed_drive(self):
        p=self.probe(pll_kp_hz_per_rad=0,pll_ki_hz_per_rad_s=0);v=p.reading.drive_shift_hz
        self.assertEqual(p.advance(10,10,3,.2).drive_shift_hz,v)
    def test_long_dwell(self):
        p=self.probe();r=p.advance(10,10,3,2.0);self.assertAlmostEqual(r.drive_shift_hz,r.equilibrium_shift_hz,delta=.001)
    def test_split_dwell(self):
        p=self.probe();q=self.probe();r=p.advance(10,10,3,.2);q.advance(10,10,3,.1);s=q.advance(10,10,3,.1)
        for k,t in [('drive_shift_hz',1e-4),('amplitude_pm',1e-4),('phase_error_rad',1e-5)]:self.assertAlmostEqual(getattr(r,k),getattr(s,k),delta=t)
    def test_reproducible(self):
        p=self.probe();q=self.probe();self.assertEqual(p.advance(11,10,2,.1),q.advance(11,10,2,.1))
    def test_hashes(self):
        import json
        from scientific_source_hash import definition_hashes
        folder = Path(__file__).parent
        expected = json.loads((folder/'docs'/'core_hashes.json').read_text(encoding='utf-8'))
        for file, items in expected.items():
            actual = definition_hashes((folder/file).read_text(encoding='utf-8'))
            for name, digest in items.items():
                self.assertIn(name, actual)
                self.assertEqual(actual[name], digest, f'{file}: {name}')

if __name__=='__main__':unittest.main(verbosity=2)
