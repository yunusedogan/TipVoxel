import csv, hashlib, json, math, tempfile, unittest
from pathlib import Path
from dataclasses import FrozenInstanceError
from unittest.mock import patch
import h5py
from TipVoxel_API import Simulator
from test_probe_dynamics import fixture

class API(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=fixture(Path(self.tmp.name)/'test.h5');self.s=Simulator(self.path);self.addCleanup(self.s.close)
    def start(self):return self.s.reset(10,10,1)
    def test_initial(self):
        self.assertFalse(self.s.is_initialized);self.assertEqual(self.s.measurement_count,0)
        with self.assertRaises(RuntimeError):self.s.hold(.05)
        r=self.start();self.assertEqual(r.measurement_index,0);self.assertEqual(r.time_s,0);self.assertTrue(self.s.is_initialized)
        with self.assertRaises(FrozenInstanceError):r.time_s=1
    def test_measure_hold(self):
        self.start();r=self.s.measure(11,10,3,.05);t=self.s.hold(.1)
        self.assertEqual(t.command_x_a,11);self.assertAlmostEqual(t.time_s,.15);self.assertEqual(self.s.measurement_count,2)
        self.assertEqual(len(self.s.get_history()),3);self.assertEqual(t.resonance_readout_hz,28520+t.frequency_shift_hz)
        self.assertFalse(hasattr(r,'actual_x_a'));self.assertEqual(self.s.get_diagnostics().actual_x_a,11)
    def test_bounds_metadata(self):
        self.assertEqual(self.s.get_bounds()['z'],(0.,6.));self.assertEqual(self.s.get_metadata()['oscillation_amplitude'],40)
    def test_invalid_and_rollback(self):
        r=self.start()
        for args in [(10,10,7,.1),(10,10,-1,.1),(math.nan,10,1,.1),(10,10,1,0),(10,10,1,-1),(10,10,1,math.inf)]:
            with self.assertRaises(ValueError):self.s.measure(*args)
        with self.assertRaises(ValueError):self.s.reset(100,10,1)
        self.assertEqual(self.s.get_history(),(r,));self.assertEqual(self.s.elapsed_time_s,0)
    def test_solver_failure(self):
        r=self.start()
        with patch('probe_dynamics.solve_ivp',side_effect=RuntimeError('test failure')):
            with self.assertRaises(RuntimeError):self.s.measure(10,10,3,.05)
        self.assertEqual(self.s.get_history(),(r,));self.assertEqual(self.s.hold(.05).measurement_index,1)
    def test_drift_bounds(self):
        with Simulator(self.path,drift_velocity_a_per_s=(1,0,0)) as s:
            s.reset(19.9,10,1)
            with self.assertRaises(ValueError):s.hold(1)
            self.assertEqual(s.measurement_count,0)
    def test_reset(self):
        self.start();self.s.hold(.05);self.s.reset(10,10,2);self.assertEqual(self.s.measurement_count,0);self.assertEqual(len(self.s.get_history()),1)
    def test_export(self):
        self.start();self.s.hold(.05);p=Path(self.tmp.name)/'out.csv';self.s.export_history(p)
        with p.open() as f:rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),2);self.assertNotIn('actual_x_a',rows[0]);self.assertFalse(json.loads(p.with_suffix('.json').read_text())['noise_applied'])
        with self.assertRaises(FileExistsError):self.s.export_history(p)
        q=p.with_name('diagnostic.csv');self.s.export_history(q,include_diagnostics=True)
        self.assertIn('actual_x_a',q.read_text().splitlines()[0])
    def test_metadata_error(self):
        p=fixture(Path(self.tmp.name)/'missing.h5',False)
        with self.assertRaises(ValueError):Simulator(p)
        with h5py.File(p,'r+') as h:h.attrs['resonance_frequency']=1
        with self.assertRaises(ValueError):Simulator(p)
    def test_close_and_read_only(self):
        old=hashlib.sha256(self.path.read_bytes()).digest();self.start();self.s.hold(.05);self.s.close();self.s.close()
        self.assertTrue(self.s.is_closed)
        with self.assertRaises(RuntimeError):self.s.reset(10,10,1)
        self.assertEqual(old,hashlib.sha256(self.path.read_bytes()).digest())
    def test_nonfinite_data(self):
        path=fixture(Path(self.tmp.name)/'nonfinite.h5')
        with h5py.File(path,'r+') as h:h['FrequencyShift'][2,2,1]=math.nan
        with Simulator(path) as s:
            r=s.reset(10,12,3)
            with self.assertRaises(ValueError):s.reset(10,9.6,1)
            self.assertEqual(s.get_history(),(r,))
    def test_result_types(self):
        self.start();r=self.s.measure(11,10,3,.05)
        self.assertIs(type(r.frequency_shift_hz),float)
        self.assertIs(type(r.measurement_index),int)
    def test_independent_sessions(self):
        self.start()
        with Simulator(self.path) as s:s.reset(10,10,2);s.hold(.05);self.assertEqual(self.s.measurement_count,0)

if __name__=='__main__':unittest.main(verbosity=2)
