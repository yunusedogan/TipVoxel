"""Selectable full-view export and collision/rollback tests."""
import tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from TipVoxel_API import Simulator
from TipVoxel_Dynamics_Plots import Snapshot,PLOT_TYPES,export_snapshot
from TipVoxel_Dynamics_Export import output_plan,export_selected,browse_initial_directory,ExportDestination,default_destination
from test_probe_dynamics import fixture

class Exports(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.folder=Path(tmp.name)
        with Simulator(fixture(self.folder/'data.h5')) as s:
            s.reset(10,10,1);s.measure(10,10,3,.05);self.snap=Snapshot.from_session(s)
            s.export_history(self.folder/'api.csv',include_diagnostics=True)
    def test_all_and_preview(self):
        expected=tuple(p for _,p in output_plan(self.folder,'run',True,PLOT_TYPES))
        paths=export_selected(self.snap,self.folder,'run',True,PLOT_TYPES)
        self.assertEqual(paths,expected);self.assertEqual(len(paths),5)
        self.assertEqual(paths[0].read_bytes(),(self.folder/'api.csv').read_bytes())
        self.assertEqual(json.loads(paths[1].read_text()),json.loads((self.folder/'api.json').read_text()))
        for k,p in zip(PLOT_TYPES,paths[2:]):
            with Image.open(p) as image:
                self.assertEqual(image.size,(3600,2400));self.assertAlmostEqual(image.info['dpi'][0],300,places=1)
                self.assertEqual(json.loads(image.info['Description'])['plot_type'],k)
    def test_data_only(self):self.assertEqual(len(export_selected(self.snap,self.folder,'data',True,())),2)
    def test_plot_only(self):
        for i,k in enumerate(PLOT_TYPES):
            paths=export_selected(self.snap,self.folder,'fig'+str(i),False,[k]);self.assertEqual(len(paths),1);self.assertEqual(paths[0].suffix,'.png')
    def test_collision_and_rollback(self):
        old=self.folder/'run_Measurement_Signals.png';old.write_bytes(b'original')
        with self.assertRaises(FileExistsError):export_selected(self.snap,self.folder,'run',True,PLOT_TYPES)
        self.assertEqual(old.read_bytes(),b'original');self.assertEqual(list(self.folder.glob('run*')),[old])
        from matplotlib.figure import Figure
        real=Figure.savefig;count=[0]
        def fail_on_second(fig,*a,**kw):
            count[0]+=1
            if count[0]==2:raise OSError('simulated write error')
            return real(fig,*a,**kw)
        with patch.object(Figure,'savefig',fail_on_second):
            with self.assertRaises(OSError):export_selected(self.snap,self.folder,'failed',True,PLOT_TYPES)
        self.assertFalse(list(self.folder.glob('failed*')));self.assertEqual(old.read_bytes(),b'original')
    def test_invalid_prefix_and_empty_selection(self):
        for name in ('','..','a/b','a\\b','CON','NUL.foo','COM1','a?b','a.png','a.'):
            with self.subTest(name=name),self.assertRaises(ValueError):output_plan(self.folder,name,True,())
        with self.assertRaises(ValueError):output_plan(self.folder,'valid',False,())
    def test_legacy_data_equivalence(self):
        a=export_snapshot(self.snap,self.folder/'legacy.csv',mode='history')
        b=export_selected(self.snap,self.folder,'new',True,())
        for x,y in zip(a,b):self.assertEqual(x.read_bytes(),y.read_bytes())

    def test_browse_nearest_existing(self):
        dataset=self.folder/'data.h5';dest=default_destination(dataset)
        self.assertEqual(Path(browse_initial_directory(str(dest),dataset)),self.folder)
        self.assertFalse(dest.parent.exists())
        dest.parent.mkdir();self.assertEqual(Path(browse_initial_directory(str(dest),dataset)),dest.parent)
        dest.mkdir();self.assertEqual(Path(browse_initial_directory(str(dest),dataset)),dest)
        self.assertEqual(Path(browse_initial_directory('bad\x00path',dataset)),self.folder)
        self.assertEqual(Path(browse_initial_directory('',dataset)),self.folder)
    def test_session_destination(self):
        state=ExportDestination();dataset=self.folder/'data.h5';self.assertEqual(state.get(dataset),default_destination(dataset))
        state.remember(self.folder);self.assertEqual(state.get(dataset),self.folder)
        state.reset();self.assertEqual(state.get(dataset),default_destination(dataset))

if __name__=='__main__':unittest.main(verbosity=2)
