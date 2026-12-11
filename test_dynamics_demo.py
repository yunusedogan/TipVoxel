"""Independent demonstration workflow and cancellation tests."""
import tempfile, unittest
from pathlib import Path
from TipVoxel_API import Simulator
from TipVoxel_Dynamics_Demo import demo_count, run_z_step, DemoCancelled
from test_probe_dynamics import fixture

class Demo(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.data=fixture(Path(self.tmp.name)/'data.h5')
    def test_count(self):
        self.assertEqual(demo_count(240,1),241);self.assertEqual(demo_count(10,3),5);self.assertEqual(demo_count(1,10),2);self.assertEqual(demo_count(10000,1),10001)
        for a,b in [(0,1),(1,0),(float('nan'),1),(10001,1)]:
            with self.assertRaises(ValueError):demo_count(a,b)
    def test_reference_and_isolation(self):
        with Simulator(self.data) as s:
            s.reset(10,10,2);s.hold(.1);before=s.get_history()
            snap=run_z_step(self.data,{},10,10,1,3,10,3)
            self.assertEqual(s.get_history(),before);self.assertEqual(len(snap.measurements),5);self.assertAlmostEqual(snap.measurements[-1].time_s,.01)
            with Simulator(self.data) as r:
                r.reset(10,10,1)
                for dt in [.003,.003,.003,.001]:r.measure(10,10,3,dt)
                for a,b in zip(r.get_history(),snap.measurements):self.assertAlmostEqual(a.frequency_shift_hz,b.frequency_shift_hz,places=10)
    def test_cancel(self):
        progress=[]
        with self.assertRaises(DemoCancelled):run_z_step(self.data,{},10,10,1,3,20,1,cancelled=lambda:len(progress)>=3,progress=lambda n,t:progress.append(n))
        self.assertEqual(progress,[1,2,3])
    def test_default_sampling(self):
        # Short test also checks progress count and initial record semantics.
        progress=[];snap=run_z_step(self.data,{},10,10,1,3,4,1,progress=lambda n,t:progress.append((n,t)))
        self.assertEqual(progress[-1],(5,5));self.assertEqual(snap.measurements[0].dwell_s,0);self.assertEqual(snap.metadata['measurement_count'],4)
if __name__=='__main__':unittest.main(verbosity=2)
