"""Bounded, linked scientific plot navigation. No simulation or export mutations."""
from __future__ import annotations
import math
from statistics import median
import tkinter as tk
from tkinter import ttk
from matplotlib.patches import Rectangle
from matplotlib.path import Path
from matplotlib.ticker import MaxNLocator, FixedLocator
import numpy as np
from TipVoxel_Dynamics_Plots import set_sample_markers, full_y_limits, layout_figure


def bounded_interval(lo, hi, bounds, minimum=0.0, anchor=None):
    """Translate an interval into bounds without shrinking it; limit zoom span."""
    a,b=map(float,bounds);lo,hi=sorted((float(lo),float(hi)))
    if not all(map(math.isfinite,(a,b,lo,hi,minimum))) or b<=a or hi<=lo:
        raise ValueError('Invalid viewport interval.')
    full=b-a; span=min(full,max(hi-lo,minimum))
    if span>=full:return (a,b)
    center=lo+(hi-lo)/2 if anchor is None else float(anchor)
    if not math.isfinite(center):raise ValueError('Invalid zoom anchor.')
    fraction=min(1.,max(0.,(center-lo)/(hi-lo)))
    start=min(max(center-fraction*span,a),b-span)
    return (start,min(b,start+span))


def minimum_time_span(times,full):
    if len(times)<2:return full
    steps=[b-a for a,b in zip(times,times[1:]) if b>a]
    if not steps:return full
    return min(full,max(math.ulp(max(abs(times[0]),abs(times[-1])))*16,min(5*median(steps),(times[-1]-times[0])/5)))


def clipped_y_ranges(line, lo, hi):
    """Y intervals of the actual polyline inside a closed X interval.

    The Line2D path includes its drawstyle (including steps-pre). Boundary
    intersections are display geometry only, never new measurement samples.
    Keep intervals separate for exact visibility tests across disconnected paths.
    """
    if not line.get_visible() or getattr(line, '_tip_reference', False):
        return np.empty((0, 2))
    path = line.get_path()
    v = path.vertices
    if not len(v):
        return np.empty((0, 2))
    x, y = v.T
    finite = np.isfinite(x) & np.isfinite(y)
    inside = finite & (x >= lo) & (x <= hi)
    points = y[inside]
    # Include isolated finite samples, even where a NaN breaks the path.
    parts = [np.column_stack((points, points))]
    if len(v) > 1 and line.get_linestyle() not in ('None', 'none', '', ' '):
        valid = finite[:-1] & finite[1:]
        if path.codes is not None:
            valid &= path.codes[1:] == Path.LINETO
        valid &= (np.minimum(x[:-1], x[1:]) <= hi) & (np.maximum(x[:-1], x[1:]) >= lo)
        a, b = v[:-1][valid], v[1:][valid]
        dx = b[:, 0] - a[:, 0]
        vertical = dx == 0
        t0, t1 = np.zeros(len(a)), np.ones(len(a))
        nz = ~vertical
        u = (lo - a[nz, 0]) / dx[nz]
        w = (hi - a[nz, 0]) / dx[nz]
        t0[nz] = np.maximum(0, np.minimum(u, w))
        t1[nz] = np.minimum(1, np.maximum(u, w))
        ya = a[:, 1] + t0 * (b[:, 1] - a[:, 1])
        yb = a[:, 1] + t1 * (b[:, 1] - a[:, 1])
        parts.append(np.column_stack((np.minimum(ya, yb), np.maximum(ya, yb))))
    return np.concatenate(parts, axis=0)


def visible_signal_ranges(ax, lo, hi):
    parts = [clipped_y_ranges(line, lo, hi) for line in ax.lines]
    return np.concatenate(parts, axis=0) if parts else np.empty((0, 2))


class PlotControls(ttk.Frame):
    """Shared controller for a TkAgg canvas; all axes share X, Y stays local.

    Uses Matplotlib's event system and display/data transforms, not toolbar
    navigation history. A drag is incremental so reversing at a bound is immediate.
    """
    def __init__(self,parent,canvas,readout_parent=None,compact=False):
        super().__init__(parent)
        self.compact=compact;self.canvas=canvas;self.figure=canvas.figure;self.axes=[];self.mode=None
        self.busy=False;self.available=False;self.drag=None;self.rect=None;self._full={};self._mins={}
        self.zoom_btn=ttk.Button(self,text='Zoom Area',command=lambda:self.toggle('zoom'))
        self.pan_btn=ttk.Button(self,text='Pan',command=lambda:self.toggle('pan'))
        self.fit_btn=ttk.Button(self,text='Fit Y',command=self.fit_y)
        self.reset_btn=ttk.Button(self,text='Reset View',command=self.reset)
        for b in (self.zoom_btn,self.pan_btn,self.fit_btn,self.reset_btn):b.pack(side='left',padx=(0,3))
        if compact:
            for b in (self.zoom_btn,self.pan_btn,self.fit_btn,self.reset_btn):b.configure(width=0,padding=(5,3))
        self.hint=tk.StringVar(value='Scroll to zoom • Linked time axes')
        if not compact:ttk.Label(self,textvariable=self.hint).pack(side='left',padx=4)
        self.readout=tk.StringVar(value='')
        self.readout_label=ttk.Frame(readout_parent or parent)
        self.samples=tk.StringVar(value='')
        ttk.Label(self.readout_label,textvariable=self.samples).pack(side='right')
        self._footer_text=tk.StringVar(value='')
        def update_footer(*_):self._footer_text.set(self.readout.get() or (self.hint.get() if compact else ''))
        self.readout.trace_add('write',update_footer);self.hint.trace_add('write',update_footer);update_footer()
        ttk.Label(self.readout_label,textvariable=self._footer_text,anchor='w').pack(side='left',fill='x',expand=True)
        self._scale=1;self._times=[]
        self._connections=[canvas.mpl_connect(name,fn) for name,fn in (
            ('button_press_event',self.press),('button_release_event',self.release),
            ('motion_notify_event',self.motion),('scroll_event',self.wheel),
            ('figure_leave_event',self.leave),('axes_leave_event',self.axes_leave),
            ('key_press_event',self.key),('resize_event',self.resized))]
        self.bind('<Destroy>',self._destroy,add='+');self._sync()

    def _destroy(self,event):
        if event.widget is self:
            for cid in self._connections:self.canvas.mpl_disconnect(cid)
            self._connections=[]
            self.drag=None;self.rect=None

    def new_plot(self,times,state=None):
        self.cancel();self.axes=list(self.figure.axes);self._full={};self._mins={}
        self._times=list(times);self._scale=1000 if len(times) and times[-1]<=1 else 1
        self.available=len(times)>1 and bool(self.axes) and times[-1]>times[0]
        if self.available:
            scale=1000 if times[-1]<=1 else 1
            t=[v*scale for v in times];span=t[-1]-t[0]
            x=(t[0]-.02*span,t[-1]+.02*span)
            self._min_x=minimum_time_span(t,x[1]-x[0]);self._x=x
            for ax in self.axes:
                lo,hi=ax.dataLim.intervaly
                if math.isfinite(lo) and math.isfinite(hi) and hi>lo:
                    pad=.05*(hi-lo);y=(lo-pad,hi+pad)
                else:y=full_y_limits(ax) if hasattr(ax,'_tip_constant') else tuple(ax.get_ylim())
                self._full[ax]=y
                self._mins[ax]=min(y[1]-y[0],max((y[1]-y[0])/100,math.ulp(max(abs(y[0]),abs(y[1])))*16 if hasattr(math,'ulp') else 0))
                ax.set_ylim(y)
            self.axes[0].set_xlim(x)
            if state:
                if not state['full_x']:
                    self.axes[0].set_xlim(bounded_interval(*(v*self._scale for v in state['x']),x,self._min_x))
                for i,ax in enumerate(self.axes):
                    if i<len(state['ys']) and not state['full_y'][i]:ax.set_ylim(bounded_interval(*state['ys'][i],self._full[ax],self._mins[ax]))
        self._sync();self.canvas.draw_idle()

    def snapshot_view(self):
        if not self.available:return None
        def same(a,b):return np.allclose(a,b,rtol=0,atol=max((b[1]-b[0])*1e-10,math.ulp(max(abs(v) for v in b))*4))
        return {'x':tuple(v/self._scale for v in self.axes[0].get_xlim()),'ys':[tuple(a.get_ylim()) for a in self.axes],
                'full_x':same(self.axes[0].get_xlim(),self._x),'full_y':[same(a.get_ylim(),self._full[a]) for a in self.axes]}

    def fit_y(self):
        if not self.available or self.busy:return
        lo,hi=self.axes[0].get_xlim()
        for ax in self.axes:
            ranges=visible_signal_ranges(ax,lo,hi)
            if not len(ranges):continue
            a,b=float(ranges[:,0].min()),float(ranges[:,1].max());pad=.05*(b-a)
            if a==b:pad=self._mins[ax]/2
            ax.set_ylim(bounded_interval(a-pad,b+pad,self._full[ax],self._mins[ax]))
        self._sync();self.canvas.draw_idle()

    def _update_display(self):
        count=set_sample_markers(self.figure)
        self.samples.set(('1 initialization record · No measurements yet' if len(self._times)==1 else f'{count} recorded samples in view · Markers '+('on' if 0<count<=30 else 'off')) if self.axes and count else ('No recorded samples in view' if self.axes else ''))
        for ax in self.axes:
            if hasattr(ax,'_tip_constant_center'):
                lo,hi=ax.get_ylim();center=ax._tip_constant_center
                if self.available and tuple(ax.get_ylim())==self._full[ax]:ax.yaxis.set_major_locator(FixedLocator(np.linspace(lo,hi,5)))
                else:ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
            if not hasattr(ax,'_tip_heading'):continue
            old=getattr(ax,'_tip_empty_note',None)
            if old is not None:old.remove();ax._tip_empty_note=None
            x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
            ranges=visible_signal_ranges(ax,x0,x1)
            if len(ranges) and not np.any((ranges[:,0]<=y1)&(ranges[:,1]>=y0)):
                ax._tip_empty_note=ax.text(.5,.5,'Signal outside visible Y range — use Fit Y.',transform=ax.transAxes,ha='center',va='center',fontsize=8,color='#62666B',wrap=True)



    def _changed(self):
        if not self.available:return False
        def different(a,b):return any(abs(x-y)>max((b[1]-b[0])*1e-10,math.ulp(max(abs(x),abs(y)))*4) for x,y in zip(a,b))
        return different(self.axes[0].get_xlim(),self._x) or any(different(ax.get_ylim(),self._full[ax]) for ax in self.axes)

    def _sync(self):
        enabled=self.available and not self.busy
        changed=self._changed() if enabled else False
        if not enabled or (self.mode=='pan' and not changed):self.mode=None
        for b,ok,selected in ((self.zoom_btn,enabled,self.mode=='zoom'),(self.pan_btn,enabled and changed,self.mode=='pan')):
            b.state(('!disabled' if ok else 'disabled','pressed' if selected else '!pressed'))
            b.configure(text=('✓ ' if selected else '')+('Zoom Area' if b is self.zoom_btn else 'Pan'))
        self.reset_btn.state(('!disabled' if enabled and changed else 'disabled',));self.fit_btn.state(('!disabled' if enabled else 'disabled',))
        self._update_display()
        self.hint.set('Drag to zoom. Esc exits.' if self.mode=='zoom' else 'Drag to pan. Esc exits.' if self.mode=='pan' else 'Scroll to zoom • Linked time axes')
        try:self.canvas.get_tk_widget().configure(cursor='crosshair' if self.mode=='zoom' else 'fleur' if self.mode=='pan' else '')
        except tk.TclError:pass

    def set_busy(self,busy):
        self.busy=bool(busy)
        if busy:self.cancel()
        self._sync()

    def toggle(self,mode):
        if not self.available or self.busy or (mode=='pan' and not self._changed()):return
        old=self.mode;self.cancel();self.mode=None if old==mode else mode;self._sync()

    def cancel(self):
        self.drag=None;self.mode=None;self._remove_rect();self.readout.set('');self._sync()

    def _remove_rect(self):
        if self.rect is not None:
            try:self.rect.remove()
            except (ValueError,NotImplementedError):pass
            self.rect=None;self.canvas.draw_idle()

    def reset(self):
        if not self.available or self.busy:return
        self.cancel();self.axes[0].set_xlim(self._x)
        for a in self.axes:a.set_ylim(self._full[a])
        self._sync();self.canvas.draw_idle()

    def _set(self,ax,x,y,anchor=None):
        if not self.available or self.busy:return
        try:
            x=bounded_interval(*x,self._x,self._min_x,None if anchor is None else anchor[0])
            y=bounded_interval(*y,self._full[ax],self._mins[ax],None if anchor is None else anchor[1])
        except ValueError:return
        ax.set_xlim(x);ax.set_ylim(y);self._sync();self.canvas.draw_idle()

    @staticmethod
    def _point(ax,event):
        box=ax.bbox
        return (min(max(event.x,box.x0),box.x1),min(max(event.y,box.y0),box.y1))

    def press(self,event):
        if self.busy or not self.available or self.mode is None or event.inaxes not in self.axes or event.button!=1:return
        self.canvas.get_tk_widget().focus_set()
        ax=event.inaxes;point=self._point(ax,event);self.drag=(ax,point,point)
        if self.mode=='zoom':
            self._remove_rect();p=ax.transData.inverted().transform(point)
            self.rect=Rectangle(p,0,0,facecolor='#106B9F',edgecolor='#106B9F',alpha=.18,linewidth=1,zorder=20)
            ax.add_patch(self.rect);self.canvas.draw_idle()

    def motion(self,event):
        if event.inaxes in self.axes and event.xdata is not None and event.ydata is not None:
            ax=event.inaxes;unit=self.axes[-1].get_xlabel().split('(')[-1].rstrip(')')
            self.readout.set(f'Cursor: {event.xdata:.6g} {unit} | {ax.get_ylabel()}: {event.ydata:.6g}')
        else:self.readout.set('')
        if not self.drag or self.busy:return
        ax,start,previous=self.drag
        point=self._point(ax,event)
        if self.mode=='pan':
            x=ax.get_xlim();y=ax.get_ylim()
            dx=(previous[0]-point[0])*(x[1]-x[0])/max(ax.bbox.width,1)
            dy=(previous[1]-point[1])*(y[1]-y[0])/max(ax.bbox.height,1)
            self._set(ax,(x[0]+dx,x[1]+dx),(y[0]+dy,y[1]+dy))
            self.drag=(ax,start,point)
        elif self.mode=='zoom' and self.rect is not None:
            a,b=ax.transData.inverted().transform([start,point]);self.rect.set_bounds(min(a[0],b[0]),min(a[1],b[1]),abs(b[0]-a[0]),abs(b[1]-a[1]));self.canvas.draw_idle()

    def release(self,event):
        if not self.drag or event.button!=1:return
        ax,start,_=self.drag;point=self._point(ax,event)
        if self.mode=='pan':self.motion(event)
        elif self.mode=='zoom':
            if abs(point[0]-start[0])>=8 and abs(point[1]-start[1])>=8:
                a,b=ax.transData.inverted().transform([start,point]);self._set(ax,(a[0],b[0]),(a[1],b[1]));self.mode=None
            self._remove_rect()
        self.drag=None;self._sync()

    def wheel(self,event):
        if self.busy or not self.available or self.drag or event.inaxes not in self.axes or event.xdata is None or event.ydata is None:return
        if not event.step:return
        factor=1.2**(-max(-30,min(30,event.step)));ax=event.inaxes
        def scale(limits,center):return tuple(center+(v-center)*factor for v in limits)
        self._set(ax,scale(ax.get_xlim(),event.xdata),scale(ax.get_ylim(),event.ydata),(event.xdata,event.ydata))

    def leave(self,event):
        self.readout.set('');self.drag=None;self._remove_rect()

    def axes_leave(self,event):self.readout.set('')
    def resized(self,event):
        self.drag=None;self._remove_rect();layout_figure(self.figure)
    def key(self,event):
        if event.key=='escape':self.cancel()
