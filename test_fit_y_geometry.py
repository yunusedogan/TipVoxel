"""Polyline clipping, step discontinuities, finite gaps and controller Fit Y."""
import unittest
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from TipVoxel_Plot_Controls import clipped_y_ranges, visible_signal_ranges, PlotControls

class Segments(unittest.TestCase):
    def bounds(self,line,lo,hi):
        a=clipped_y_ranges(line,lo,hi)
        return (a[:,0].min(),a[:,1].max()) if len(a) else None
    def test_linear_without_samples(self):
        self.assertEqual(self.bounds(Line2D([0,10],[0,20]),2,4),(4,8))
    def test_reverse(self):np.testing.assert_allclose(self.bounds(Line2D([10,0],[20,0]),2,4),(4,8))
    def test_single_sample_with_neighbors(self):
        np.testing.assert_allclose(self.bounds(Line2D([0,5,10],[0,10,0]),2,8),(4,10))
    def test_multiple_samples(self):self.assertEqual(self.bounds(Line2D([0,2,4,6],[0,2,4,6]),1,5),(1,5))
    def test_step_and_vertical_boundary(self):
        l=Line2D([0,5,10],[0,3,7],drawstyle='steps-pre')
        self.assertEqual(self.bounds(l,1,4),(3,3));self.assertEqual(self.bounds(l,5,5),(3,7))
        self.assertEqual(self.bounds(l,5.1,6),(7,7))
    def test_nan_inf_no_connection(self):
        for bad in (np.nan,np.inf):self.assertIsNone(self.bounds(Line2D([0,5,10],[0,bad,10]),2,8))
    def test_outside_no_extrapolation(self):self.assertIsNone(self.bounds(Line2D([0,10],[0,20]),11,12))
    def test_reference_and_hidden(self):
        l=Line2D([0,1],[2,3]);l._tip_reference=True;self.assertIsNone(self.bounds(l,0,1));l._tip_reference=False;l.set_visible(False);self.assertIsNone(self.bounds(l,0,1))
    def test_visibility_not_bounding_box(self):
        ranges=clipped_y_ranges(Line2D([0,10],[0,10]),0,2)
        self.assertFalse(np.any((ranges[:,0]<=9)&(ranges[:,1]>=8)))
    def test_disconnected_segments_not_global_envelope(self):
        ranges=clipped_y_ranges(Line2D([0,10,np.nan,0,10],[1,1,np.nan,9,9]),2,8)
        self.assertFalse(np.any((ranges[:,0]<=6)&(ranges[:,1]>=4)))
    def test_marker_only(self):self.assertIsNone(self.bounds(Line2D([0,10],[0,10],linestyle='None',marker='o'),2,8))
    def test_reference_only_not_a_signal(self):
        f=Figure();a=f.add_subplot();l=a.axhline(2);l._tip_reference=True;self.assertEqual(len(visible_signal_ranges(a,0,10)),0)

class Controller(unittest.TestCase):
    def setUp(self):
        self.fig=Figure();self.canvas=FigureCanvasAgg(self.fig);self.ax=list(self.fig.subplots(2,2,sharex=True).flat)
        for i,a in enumerate(self.ax):
            a.plot([0,50,100,150,200,250],[0,1,2,3,4,5]);a.axhline(100)._tip_reference=True
        # Headless controller harness exercising the real fit_y method.
        class Harness:
            fit_y=PlotControls.fit_y
            def _sync(self):pass
        c=self.c=Harness();c.available=True;c.busy=False;c.axes=self.ax;c.canvas=self.canvas;c._full={a:(-1,101) for a in self.ax};c._mins={a:.05 for a in self.ax}
        self.ax[0].set_xlim(127,177)
    def test_fit_padding_linked_x_idempotence(self):
        self.c.fit_y();expected=(2.49,3.59)
        for a in self.ax:np.testing.assert_allclose(a.get_ylim(),expected);self.assertEqual(a.get_xlim(),(127,177))
        old=[a.get_ylim() for a in self.ax];self.c.fit_y();self.assertEqual(old,[a.get_ylim() for a in self.ax])
    def test_no_sample_and_no_line(self):
        self.ax[0].set_xlim(110,120);self.c.fit_y();np.testing.assert_allclose(self.ax[0].get_ylim(),(2.19,2.41))
        old=self.ax[0].get_ylim();self.ax[0].set_xlim(260,270);self.c.fit_y();self.assertEqual(old,self.ax[0].get_ylim())
    def test_constant_bounded_minimum(self):
        a=self.ax[0];a.lines[0].set_ydata([2]*6);self.c.fit_y();np.testing.assert_allclose(a.get_ylim(),(1.975,2.025))
        self.c._full[a]=(2,3);self.c.fit_y();np.testing.assert_allclose(a.get_ylim(),(2,2.05))
    def test_unavailable_busy(self):
        old=self.ax[0].get_ylim();self.c.available=False;self.c.fit_y();self.assertEqual(old,self.ax[0].get_ylim());self.c.available=True;self.c.busy=True;self.c.fit_y();self.assertEqual(old,self.ax[0].get_ylim())

if __name__=='__main__':unittest.main(verbosity=2)
