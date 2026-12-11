"""Viewport math tests plus real Matplotlib mouse-event tests (requires Tk display)."""
import math
import unittest
import tkinter as tk
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.backend_bases import MouseEvent, KeyEvent
from TipVoxel_Plot_Controls import bounded_interval, minimum_time_span, PlotControls

class Bounds(unittest.TestCase):
    def test_pan_preserves_span(self):
        self.assertEqual(bounded_interval(-9,-5,(0,10)),(0,4))
        self.assertEqual(bounded_interval(9,13,(0,10)),(6,10))
        self.assertEqual(bounded_interval(-20,30,(0,10)),(0,10))
    def test_zoom_minimum_and_anchor(self):
        self.assertEqual(bounded_interval(4,5,(0,10),5),(2,7))
        self.assertEqual(bounded_interval(4,5,(0,10),5,4),(4,9))
        self.assertEqual(minimum_time_span(list(range(241)),249.6),5)
        self.assertEqual(minimum_time_span([0,50,100,150,200,250],260),50)
    def test_invalid_limits(self):
        for lo,hi in [(0,0),(math.nan,1),(0,math.inf)]:
            with self.assertRaises(ValueError):bounded_interval(lo,hi,(0,10))
    def test_repeated_pan(self):
        x=(3.,5.)
        for _ in range(300):x=bounded_interval(x[0]+.37,x[1]+.37,(0,10))
        self.assertAlmostEqual(x[1],10);self.assertAlmostEqual(x[1]-x[0],2)
        y=bounded_interval(x[0]-.1,x[1]-.1,(0,10));self.assertAlmostEqual(y[1],9.9)

class Events(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:cls.root=tk.Tk()
        except tk.TclError as exc:raise unittest.SkipTest('Display required: '+str(exc))
        cls.root.geometry('900x650+0+0')
    @classmethod
    def tearDownClass(cls):cls.root.destroy()
    def setUp(self):
        self.fig=Figure(figsize=(8,5));self.canvas=FigureCanvasTkAgg(self.fig,master=self.root)
        self.c=PlotControls(self.root,self.canvas);self.c.pack();self.canvas.get_tk_widget().pack(fill='both',expand=True)
        self.ax=list(self.fig.subplots(2,2,sharex=True).flat)
        for i,a in enumerate(self.ax):a.plot([0,50,100,150,200,240],[0,1+i,2+i,1,0,0]);a.set_ylabel('Value');a.set_xlabel('Elapsed time (ms)')
        self.c.new_plot([i/1000 for i in range(241)]);self.root.update();self.canvas.draw()
    def tearDown(self):
        self.c.destroy();self.c.readout_label.destroy();self.canvas.get_tk_widget().destroy();self.fig.clear();self.root.update()
    def event(self,name,ax,fx,fy,button=None,step=0):
        x=ax.bbox.x0+fx*ax.bbox.width;y=ax.bbox.y0+fy*ax.bbox.height
        e=MouseEvent(name,self.canvas,x,y,button=button,step=step)
        self.canvas.callbacks.process(name,e)
    def zoom(self):
        a=self.ax[0];self.c.toggle('zoom');self.event('button_press_event',a,.2,.2,1);self.event('motion_notify_event',a,.7,.7,1);self.event('button_release_event',a,.7,.7,1);self.canvas.draw()
    def assertBounded(self):
        for a in self.ax:
            x=a.get_xlim();y=a.get_ylim();self.assertGreaterEqual(x[0],self.c._x[0]-1e-9);self.assertLessEqual(x[1],self.c._x[1]+1e-9)
            self.assertGreaterEqual(y[0],self.c._full[a][0]-1e-9);self.assertLessEqual(y[1],self.c._full[a][1]+1e-9)
    def test_rectangle_linked_and_reset(self):
        original=[a.get_ylim() for a in self.ax];self.zoom();a=self.ax[0];self.assertLess(a.get_xlim()[1]-a.get_xlim()[0],150)
        self.assertLess(a.get_ylim()[1]-a.get_ylim()[0],original[0][1]-original[0][0]);self.assertEqual(self.c.mode,None)
        for i,b in enumerate(self.ax[1:],1):self.assertEqual(b.get_xlim(),a.get_xlim());self.assertEqual(b.get_ylim(),original[i])
        self.c.reset();self.assertEqual(a.get_xlim(),self.c._x);self.assertEqual(a.get_ylim(),original[0]);self.assertBounded()
    def test_pan_bound_reverse_and_width(self):
        self.zoom();a=self.ax[0];width=a.get_xlim()[1]-a.get_xlim()[0];height=a.get_ylim()[1]-a.get_ylim()[0];self.c.toggle('pan')
        self.event('button_press_event',a,.95,.95,1);self.event('motion_notify_event',a,.01,.01,1);self.event('motion_notify_event',a,-.5,-.5,1)
        self.assertBounded();self.assertAlmostEqual(a.get_xlim()[1]-a.get_xlim()[0],width);self.assertAlmostEqual(a.get_ylim()[1]-a.get_ylim()[0],height)
        end=a.get_xlim()[1];self.event('motion_notify_event',a,.2,.2,1);self.assertLess(a.get_xlim()[1],end)
        self.event('button_release_event',a,.2,.2,1);self.assertEqual(self.c.mode,'pan');self.assertBounded()
    def test_wheel_cursor_minimum_and_out(self):
        a=self.ax[0];self.event('scroll_event',a,.5,.5,step=1);self.assertLess(a.get_xlim()[1]-a.get_xlim()[0],249.6)
        for _ in range(80):self.event('scroll_event',a,.5,.5,step=1)
        self.assertAlmostEqual(a.get_xlim()[1]-a.get_xlim()[0],5);self.assertBounded()
        for _ in range(80):self.event('scroll_event',a,.5,.5,step=-1)
        self.assertEqual(a.get_xlim(),self.c._x);self.assertEqual(a.get_ylim(),self.c._full[a]);self.assertBounded()
    def test_tiny_reverse_escape_busy(self):
        a=self.ax[0];self.c.toggle('zoom');self.event('button_press_event',a,.5,.5,1);self.event('button_release_event',a,.501,.501,1)
        self.assertEqual(a.get_xlim(),self.c._x)
        self.event('button_press_event',a,.8,.8,1);self.event('motion_notify_event',a,.2,.2,1);self.event('button_release_event',a,.2,.2,1);self.assertTrue(self.c._changed())
        self.c.toggle('pan');self.c.toggle('zoom');self.assertEqual(self.c.mode,'zoom');self.assertFalse(self.c.pan_btn.instate(['selected']))
        self.canvas.callbacks.process('key_press_event',KeyEvent('key_press_event',self.canvas,key='escape'));self.assertIsNone(self.c.mode)
        old=a.get_xlim();self.c.set_busy(True);self.event('scroll_event',a,.5,.5,step=1);self.assertEqual(old,a.get_xlim())
    def test_empty_and_constant(self):
        self.c.new_plot([0]);self.assertTrue(self.c.zoom_btn.instate(['disabled']));self.assertTrue(self.c.reset_btn.instate(['disabled']))
        self.fig.clear();a=self.fig.add_subplot();a.plot([0,240],[0,0]);self.c.new_plot([0,.24]);self.assertTrue(all(map(math.isfinite,a.get_ylim())));self.assertGreater(a.get_ylim()[1],a.get_ylim()[0])

    def test_fit_y_and_no_sample_interval(self):
        self.fig.clear();a=self.fig.add_subplot();times=[0,.05,.10,.15,.20,.25]
        l,=a.plot([t*1000 for t in times],[0,10,9,.5,.2,0]);l._tip_recorded=True
        r=a.axhline(0);r._tip_reference=True
        self.c.new_plot(times);a.set_xlim(190,245);a.set_ylim(5,10);before=a.get_xlim()
        self.c.fit_y();self.assertEqual(a.get_xlim(),before);self.assertLess(a.get_ylim()[1],1);self.assertGreaterEqual(a.get_ylim()[1],.2)
        a.set_xlim(205,245);before=a.get_xlim();self.c.fit_y();self.assertEqual(a.get_xlim(),before)
        self.assertLessEqual(a.get_ylim()[0],.02);self.assertGreaterEqual(a.get_ylim()[1],.18)
        after=a.get_ylim();self.c.fit_y();self.assertEqual(a.get_ylim(),after)
        a.set_xlim(251,255);self.c.fit_y();self.assertEqual(a.get_ylim(),after)
    def test_visibility_note_without_sample_and_reference_only(self):
        self.fig.clear();a=self.fig.add_subplot();times=[0,.05,.1,.15,.2,.25]
        l,=a.plot([t*1000 for t in times],[0,1,2,3,4,5]);l._tip_recorded=True
        a.axhline(4)._tip_reference=True;a._tip_heading=True
        self.fig._tip_times=[t*1000 for t in times]
        import numpy as np
        self.fig._tip_times=np.asarray(self.fig._tip_times)
        self.c.new_plot(times);a.set_xlim(110,120);a.set_ylim(3.9,4.1);self.c._sync()
        self.assertEqual(self.c.samples.get(),'No recorded samples in view')
        self.assertIsNotNone(a._tip_empty_note)
        self.c.fit_y();self.assertIsNone(a._tip_empty_note)
        self.assertEqual(a.get_xlim(),(110,120));self.assertLessEqual(a.get_ylim()[0],2.2);self.assertGreaterEqual(a.get_ylim()[1],2.4)
        a.set_xlim(251,255);self.c._sync();self.assertIsNone(a._tip_empty_note)
    def test_viewport_state_unit_conversion_and_expansion(self):
        self.fig.clear();a=self.fig.add_subplot();a.plot([0,50,100,150,200,250,900],[0,1,2,3,4,5,6]);self.c.new_plot([0,.05,.10,.15,.20,.25,.9]);a.set_xlim(100,500);a.set_ylim(1,4);state=self.c.snapshot_view()
        self.fig.clear();a=self.fig.add_subplot();a.plot([0,.05,.10,.15,.20,.25,.9,1.1],[0,1,2,3,4,5,6,7]);self.c.new_plot([0,.05,.10,.15,.20,.25,.9,1.1],state)
        self.assertAlmostEqual(a.get_xlim()[0],.1);self.assertAlmostEqual(a.get_xlim()[1],.5);self.assertEqual(a.get_ylim(),(1,4))
        self.c.reset();state=self.c.snapshot_view();self.fig.clear();a=self.fig.add_subplot();a.plot([0,.05,.10,.15,.20,.25,.9,1.1,1.5],[0,1,2,3,4,5,6,7,8]);self.c.new_plot([0,.05,.10,.15,.20,.25,.9,1.1,1.5],state)
        self.assertEqual(a.get_xlim(),self.c._x);self.assertEqual(a.get_ylim(),self.c._full[a]);self.assertGreater(a.get_xlim()[1],1.5)

if __name__=='__main__':unittest.main(verbosity=2)
