"""Recorded-sample plot and export tests."""
import csv, json, math, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from matplotlib.figure import Figure
from TipVoxel_API import Simulator
from TipVoxel_Dynamics_Plots import Snapshot, populate_figure, export_snapshot, export_directory, PLOT_TYPES
from test_probe_dynamics import fixture

class Plots(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name);self.data=fixture(self.folder/'data.h5')
        with Simulator(self.data,drift_velocity_a_per_s=(.5,-.25,.1)) as s:
            s.reset(10,10,1);s.measure(10,10,3,.05);s.hold(.05)
            self.snap=Snapshot.from_session(s);s.export_history(self.folder/'api.csv',include_diagnostics=True)
    def test_probe_response_data_and_command_timing(self):
        f=populate_figure(Figure(),self.snap);a=f.axes
        self.assertEqual(len(a),4);self.assertEqual(a[0].lines[0].get_drawstyle(),'steps-pre')
        self.assertEqual(list(a[0].lines[0].get_xdata()),[0,50,100]);self.assertEqual(list(a[0].lines[0].get_ydata()),[1,3,3]);self.assertEqual(list(a[1].lines[1].get_ydata()),[m.frequency_shift_hz for m in self.snap.measurements])
        self.assertEqual(a[3].lines[-1].get_ydata()[-1],self.snap.measurements[-1].phase_error_rad*(180/math.pi))
    def test_drift_and_current_data(self):
        a=populate_figure(Figure(),self.snap,PLOT_TYPES[1]).axes
        for line,k in zip(a[3].lines,'xyz'):self.assertEqual(list(line.get_ydata()),[getattr(d,'drift_'+k+'_a') for d in self.snap.diagnostics])
        a=populate_figure(Figure(),self.snap,PLOT_TYPES[2]).axes
        self.assertEqual(list(a[0].lines[0].get_ydata()),[m.current_na for m in self.snap.measurements])
    def test_export_png_and_data(self):
        paths=export_snapshot(self.snap,self.folder/'all.csv')
        self.assertEqual(paths[0].read_bytes(),(self.folder/'api.csv').read_bytes())
        self.assertEqual(json.loads(paths[1].read_text()),json.loads((self.folder/'api.json').read_text()))
        with Image.open(paths[2]) as im:
            self.assertEqual(im.size,(3600,2400));self.assertAlmostEqual(im.info['dpi'][0],300,places=1)
    def test_no_overwrite(self):
        old=self.folder/'run_Probe_Response.png';old.write_bytes(b'original')
        with self.assertRaises(FileExistsError):export_snapshot(self.snap,self.folder/'run.csv')
        self.assertEqual(old.read_bytes(),b'original');self.assertFalse((self.folder/'run.csv').exists())
    def test_rollback_on_png_error(self):
        with patch('TipVoxel_Dynamics_Plots.Figure.savefig',side_effect=RuntimeError('test failure')):
            with self.assertRaises(RuntimeError):export_snapshot(self.snap,self.folder/'fail.csv')
        self.assertFalse(list(self.folder.glob('fail*')))
    def test_default_directory(self):
        self.assertEqual(export_directory(self.data),self.folder/'TipVoxel_1_1_exports'/'Probe_Dynamics')
        self.assertTrue(export_directory(self.data).is_dir())
    def test_long_history(self):
        from dataclasses import replace
        m=tuple(replace(self.snap.measurements[-1],measurement_index=i,time_s=i*.05) for i in range(701));d=tuple(replace(self.snap.diagnostics[-1],measurement_index=i,time_s=i*.05) for i in range(701));snap=Snapshot(m,d,self.snap.metadata)
        a=populate_figure(Figure(),snap).axes
        self.assertEqual(len(a[1].lines[1].get_xdata()),701);self.assertEqual(a[2].get_xlabel(),'Elapsed time (s)');self.assertIn(a[1].lines[1].get_marker(),(None,'None','')) # no markers for dense runs
    def test_empty_and_initial_only(self):
        self.assertEqual(len(populate_figure(Figure(),None).axes),0)
        snap=Snapshot(self.snap.measurements[:1],self.snap.diagnostics[:1],self.snap.metadata)
        self.assertEqual(len(populate_figure(Figure(),snap).axes),4)
if __name__=='__main__':unittest.main(verbosity=2)
