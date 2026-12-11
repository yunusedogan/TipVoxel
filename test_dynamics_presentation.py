"""New title, sample and display-only formatting regressions."""
import tempfile, unittest
from pathlib import Path
from dataclasses import replace
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.lines import Line2D
from matplotlib.offsetbox import DrawingArea
from TipVoxel_Dynamics_Plots import Snapshot,populate_figure,layout_figure,layout_export_figure,set_sample_markers,PLOT_TYPES,GRAY,_export_boxes
from TipVoxel_API import Simulator
from test_probe_dynamics import fixture

class Presentation(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        with Simulator(fixture(Path(tmp.name)/'data.h5'),drift_velocity_a_per_s=(0,0,.1)) as s:
            s.reset(10,10,1);s.measure(10,10,3,.05);s.hold(.05);self.snap=Snapshot.from_session(s)
    def make(self,kind=PLOT_TYPES[0],snap=None,compact=True):
        fig=Figure(figsize=(12,5),dpi=100);FigureCanvasAgg(fig);populate_figure(fig,snap or self.snap,kind,compact=compact);fig.canvas.draw();return fig
    def test_inline_headers_match_artists(self):
        for kind in PLOT_TYPES:
            fig=self.make(kind)
            for ax in fig.axes:
                self.assertIsNone(ax.get_legend());self.assertTrue(ax._tip_heading)
                title,series,_=ax._tip_title
                for label,l in series:
                    self.assertIsInstance(l,Line2D);self.assertIn(l,ax.lines)
                if series:
                    children=ax._tip_legend_box.get_children();strokes=[a.get_children()[0] for a in children if isinstance(a,DrawingArea)]
                    self.assertEqual(len(strokes),len(series))
                    for stroke,(_,l) in zip(strokes,series):
                        self.assertEqual(stroke.get_color(),l.get_color());self.assertEqual(stroke.get_linestyle(),l.get_linestyle());self.assertEqual(stroke.get_linewidth(),l.get_linewidth())
                box=ax._tip_heading.get_window_extent(fig.canvas.get_renderer());self.assertLess(abs(box.x0+box.width/2-(ax.bbox.x0+ax.bbox.width/2)),1)
    def test_constant_and_equal_signals(self):
        fig=self.make(PLOT_TYPES[1]);ax=fig.axes[0]
        self.assertIn('Target = Actual',ax._tip_title[0]);lo,hi=ax.get_ylim();self.assertAlmostEqual((lo+hi)/2,10);self.assertIn(10,ax.get_yticks())
        # Exact zero X and Y coincide; Z remains distinct.
        self.assertEqual([l.get_linestyle() for l in fig.axes[3].lines],['-','-.'])
        self.assertEqual([label for label,_ in fig.axes[3]._tip_title[1]],['X = Y','Z'])
        self.assertEqual(len(ax.lines),1)
        self.assertIn('Before drift',[label for label,_ in fig.axes[2]._tip_title[1]])
    def test_marker_threshold_visible_not_total(self):
        m=tuple(replace(self.snap.measurements[-1],measurement_index=i,time_s=i*.001) for i in range(241));d=tuple(replace(self.snap.diagnostics[-1],measurement_index=i,time_s=i*.001) for i in range(241));snap=Snapshot(m,d,self.snap.metadata)
        fig=self.make(snap=snap);ax=fig.axes[1];line=ax.lines[1]
        self.assertEqual(set_sample_markers(fig),241);self.assertEqual(line.get_marker(),'None')
        ax.set_xlim(-.1,29.1);self.assertEqual(set_sample_markers(fig),30);self.assertEqual(line.get_marker(),'o');self.assertTrue(ax._tip_init[1].get_visible())
        ax.set_xlim(-.1,30.1);self.assertEqual(set_sample_markers(fig),31);self.assertEqual(line.get_marker(),'None')
        ax.set_xlim(30.1,59.1);self.assertEqual(set_sample_markers(fig),29);self.assertFalse(ax._tip_init[1].get_visible())
        self.assertEqual(len(line.get_xdata()),241)
    def test_gui_title_and_geometry(self):
        fig=self.make();self.assertIsNone(fig._suptitle)
        before=[a.get_position().bounds for a in fig.axes];fig.axes[0].set_xlim(10,50);set_sample_markers(fig);fig.canvas.draw()
        self.assertEqual(before,[a.get_position().bounds for a in fig.axes])
        fig=self.make(compact=False);self.assertIn('TipVoxel 1.1',fig._suptitle.get_text())
    def test_title_no_false_equality_for_steps(self):
        # X moves instantaneously: recorded command equals actual but plotted step differs from interpolation.
        m=list(self.snap.measurements);d=list(self.snap.diagnostics)
        m[1]=replace(m[1],command_x_a=11);d[1]=replace(d[1],actual_x_a=11)
        fig=self.make(PLOT_TYPES[1],Snapshot(tuple(m),tuple(d),self.snap.metadata));self.assertEqual(len(fig.axes[0]._tip_title[1]),2)

    def test_exact_drift_grouping(self):
        for values,expected in [((0,0,0),1),((.1,.1,.1),1),((.1,.2,.1),2),((.1,.2,.3),3),((0,0,1e-16),2)]:
            d=tuple(replace(r,drift_x_a=values[0]*r.time_s,drift_y_a=values[1]*r.time_s,drift_z_a=values[2]*r.time_s) for r in self.snap.diagnostics)
            fig=self.make(PLOT_TYPES[1],Snapshot(self.snap.measurements,d,self.snap.metadata));ax=fig.axes[3]
            self.assertEqual(len(ax.lines),expected);self.assertEqual(len(ax._tip_init),expected)
            if expected==1:self.assertEqual(ax.lines[0].get_color(),GRAY)
            for l in ax.lines:
                k=l.get_label()[0].lower();self.assertEqual(list(l.get_ydata()),[getattr(r,'drift_'+k+'_a') for r in d])
    def test_renderer_bounds(self):
        for kind in PLOT_TYPES:
            for snap in (self.snap,Snapshot(self.snap.measurements[:1],self.snap.diagnostics[:1],self.snap.metadata),Snapshot(self.snap.measurements,self.snap.diagnostics,dict(self.snap.metadata,dataset_filename='long_filename_'*16+'.h5'))):
                with self.subTest(kind=kind,records=len(snap.measurements)):
                    fig=Figure(figsize=(12,8),dpi=300);FigureCanvasAgg(fig);populate_figure(fig,snap,kind);layout_export_figure(fig)
                    renderer=fig.canvas.get_renderer()
                    for b in _export_boxes(fig,renderer)+[t.get_window_extent(renderer) for t in fig.texts]:
                        self.assertGreaterEqual(b.x0,59.99);self.assertGreaterEqual(b.y0,59.99);self.assertLessEqual(b.x1,3540.01);self.assertLessEqual(b.y1,2340.01)
                    from PIL import Image,ImageChops
                    im=Image.fromarray(np.asarray(fig.canvas.buffer_rgba())).convert('RGB');box=ImageChops.difference(im,Image.new('RGB',im.size,'white')).getbbox()
                    self.assertGreaterEqual(min(box[0],box[1],3600-box[2],2400-box[3]),60)
    def test_footer_and_metadata(self):
        fig=self.make(compact=False);self.assertIn('Open markers',fig._tip_export_text[2].get_text());self.assertIn('2 measurements',fig._tip_export_text[1].get_text())
        m=tuple(replace(self.snap.measurements[-1],measurement_index=i,time_s=i*.001) for i in range(31));d=tuple(replace(self.snap.diagnostics[-1],measurement_index=i,time_s=i*.001) for i in range(31))
        fig=self.make(snap=Snapshot(m,d,self.snap.metadata),compact=False);self.assertEqual(fig._tip_export_text[2].get_text(),'Lines connect recorded samples for visualization only.')
        fig=self.make(snap=Snapshot(m[:1],d[:1],self.snap.metadata),compact=False);self.assertIn('initialization only',fig._tip_export_text[2].get_text())

if __name__=='__main__':unittest.main(verbosity=2)
