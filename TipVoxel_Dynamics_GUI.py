"""Tk dynamics panel. One worker owns the simulator; Tk runs on the main thread."""
from __future__ import annotations
import math, queue, threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font
from dataclasses import asdict
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from TipVoxel_Plot_Controls import PlotControls
from TipVoxel_Window_Geometry import place_popup, ScrollableForm
from TipVoxel_Dynamics_Plots import PLOT_TYPES, PLOT_SLUGS, Snapshot, populate_figure, export_snapshot, export_directory
from TipVoxel_Dynamics_Export import ExportDialog, ExportDestination
from TipVoxel_Dynamics_Demo import run_z_step, demo_count, DemoCancelled
from TipVoxel_API import Simulator
from probe_dynamics import ProbeSettings

class DynamicsCanvas(FigureCanvasTkAgg):
    """Keep physical pixels equal to the actual allocated Tk canvas size.

    A device-pixel-ratio change on Map can otherwise enlarge the figure without
    a Configure event when the parent fixes the canvas dimensions.
    """
    def _update_device_pixel_ratio(self,event=None):
        super()._update_device_pixel_ratio(event)
        w=self.get_tk_widget();width,height=w.winfo_width(),w.winfo_height()
        if width>1 and height>1:self.resize(SimpleNamespace(width=width,height=height))

class Tooltip:
    """Short native tooltip; pending callbacks and windows are cleaned up."""
    def __init__(self,widget,text):
        self.widget=widget;self.text=text;self.pending=None;self.win=None
        widget.bind('<Enter>',self.schedule,add='+')
        for event in ('<Leave>','<KeyPress>','<ButtonPress>','<Destroy>','<Unmap>'):
            widget.bind(event,self.hide,add='+')
    def schedule(self,event=None):
        self.hide();self.pending=self.widget.after(500,self.show)
    def show(self):
        self.pending=None
        if not self.widget.winfo_ismapped():return
        w=self.win=tk.Toplevel(self.widget);w.overrideredirect(True)
        ttk.Label(w,text=self.text,wraplength=310,padding=6,relief='solid').pack()
        w.update_idletasks();x=min(self.widget.winfo_rootx()+8,self.widget.winfo_screenwidth()-w.winfo_reqwidth()-8)
        y=self.widget.winfo_rooty()+self.widget.winfo_height()+5
        if y+w.winfo_reqheight()>self.widget.winfo_screenheight():y=self.widget.winfo_rooty()-w.winfo_reqheight()-5
        w.geometry(f'+{max(0,x)}+{max(0,y)}')
    def hide(self,event=None):
        if self.pending is not None:self.widget.after_cancel(self.pending);self.pending=None
        if self.win is not None:self.win.destroy();self.win=None

class DynamicsPanel(ttk.Frame):
    def __init__(self,parent):
        super().__init__(parent,padding=6)
        self._export_destination=ExportDestination();self.path=None; self.metadata_error=None; self.busy=False; self.ready=False; self._closing=False
        self._active_settings=None; self._measurements=[]; self._diagnostics=[]; self._snapshot_metadata=None; self._bounds=None
        self._measurement_entries=[]; self._demo_close_pending=False; self._demo_window=None; self._demo_cancel=threading.Event(); self._demo_snapshot=None; self._plot_dirty=True
        self._tasks=queue.Queue(); self._results=queue.Queue()
        self.initial={k:tk.StringVar(value='0') for k in 'xyz'}
        self.target={k:tk.StringVar(value='0') for k in 'xyz'}
        self.dwell=tk.StringVar(value='50')
        self.settings={k:tk.StringVar(value=v) for k,v in [('q','3000'),('tau','15'),('kp','8'),('ki','300'),('vx','0'),('vy','0'),('vz','0')]}
        self.status=tk.StringVar(value='Open a dataset to start.')
        self.guidance=tk.StringVar();self.bounds_text=tk.StringVar(value='Open a dataset to view coordinate ranges.')
        self.metadata=tk.StringVar(value='No dataset loaded.')
        self.result_vars={k:tk.StringVar(value='—') for k in ['Time (s)','Measurements','Current (nA)','PLL Δf (Hz)','PLL readout (Hz)','Amplitude (pm)','Phase error (°)','Equilibrium Δf (Hz)','Tracking error (Hz)','Command XYZ (Å)','Actual XYZ (Å)','Stage Z (Å)']}
        self._build()
        for v in self.settings.values(): v.trace_add('write',self._settings_changed)
        self._thread=threading.Thread(target=self._worker,daemon=True,name='TipVoxelDynamics')
        self._thread.start(); self.after(50,self._poll); self._sync()
    def _build(self):
        self._views={};self._rendered_type=None;self._full_window=None
        ttk.Style(self).configure('DynamicsPrimary.TButton',padding=(8,3),font=('TkDefaultFont',10,'bold'))
        self.columnconfigure(1,weight=1);self.rowconfigure(1,weight=1)
        header=ttk.Frame(self);header.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,5))
        ttk.Label(header,text='Probe Dynamics',style='PaneHeading.TLabel').pack(side='left',padx=(0,12))
        self.demo_btn=ttk.Button(header,text='Open Z-Step Demo',command=self.open_demo);self.demo_btn.pack(side='left',padx=(0,8))
        ttk.Label(header,text='Explore the response to a height change; independent of your run.').pack(side='left')
        left=ttk.Frame(self);left.grid(row=1,column=0,sticky='nsew',padx=(0,10))
        left_width=max(350,2*max(font.nametofont('TkDefaultFont').measure(label) for label in ('PLL Ki (Hz/rad/s)','Z time constant (ms)'))+44)
        canvas=tk.Canvas(left,width=min(left_width,int(self.winfo_screenwidth()*.42)),highlightthickness=0);scroll=ttk.Scrollbar(left,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set);canvas.pack(side='left',fill='both',expand=True)
        controls=ttk.Frame(canvas);window=canvas.create_window((0,0),window=controls,anchor='nw')
        def adjust_left(event=None):
            canvas.itemconfigure(window,width=canvas.winfo_width());height=controls.winfo_reqheight()
            canvas.configure(scrollregion=(0,0,canvas.winfo_width(),height))
            if height>canvas.winfo_height()+2:
                if not scroll.winfo_ismapped():scroll.pack(side='right',fill='y')
            elif scroll.winfo_ismapped():scroll.pack_forget();canvas.yview_moveto(0)
        controls.bind('<Configure>',adjust_left);canvas.bind('<Configure>',adjust_left)
        def scroll_left(event):
            if scroll.winfo_ismapped():canvas.yview_scroll(-1 if getattr(event,'num',None)==4 or event.delta>0 else 1,'units')
            return 'break'
        def bind_scroll(widget):
            for ev in ('<MouseWheel>','<Button-4>','<Button-5>'):widget.bind(ev,scroll_left,add='+')
            for child in widget.winfo_children():bind_scroll(child)
        def section(title):
            f=ttk.LabelFrame(controls,text=title,padding=4);f.pack(fill='x',pady=(0,3));return f
        def fields(parent,items):
            f=ttk.Frame(parent);f.pack(fill='x',pady=(0,1));entries=[]
            for i,(label,var,tip) in enumerate(items):
                f.columnconfigure(i,weight=1,uniform='fields');lab=ttk.Label(f,text=label);lab.grid(row=0,column=i,sticky='w',padx=3)
                entry=ttk.Entry(f,textvariable=var,width=8);entry.grid(row=1,column=i,sticky='ew',padx=3);entries.append(entry)
                if tip:Tooltip(lab,tip);Tooltip(entry,tip)
            return entries
        init=section('1. Initialize simulation')
        fields(init,[(k.upper()+' (Å)',self.initial[k],'Initial equilibrium position; Z is relative, not absolute separation.') for k in 'xyz'])
        self.start_btn=ttk.Button(init,text='Start Run',style='DynamicsPrimary.TButton',command=self.reset);self.start_btn.pack(fill='x',pady=(2,0))
        Tooltip(self.start_btn,'Initialize at the chosen XYZ, or reset the current run.')
        cmd=section('2. Move and measure')
        self._measurement_entries.extend(fields(cmd,[('Target '+k.upper()+' (Å)',self.target[k],'Requested position; Z is relative, not absolute separation.') for k in 'xyz']))
        dwell=ttk.Frame(cmd);dwell.pack(fill='x',pady=3);ttk.Label(dwell,text='Dwell time (ms)').pack(side='left');entry=ttk.Entry(dwell,textvariable=self.dwell,width=12);entry.pack(side='right');self._measurement_entries.append(entry);Tooltip(entry,'Simulated time allowed for the instrument to respond before recording.')
        self.move_btn=ttk.Button(cmd,text='Move & Measure',style='DynamicsPrimary.TButton',command=self.measure);self.move_btn.pack(fill='x',pady=1)
        self.hold_btn=ttk.Button(cmd,text='Hold & Measure',command=self.hold);self.hold_btn.pack(fill='x',pady=1)
        Tooltip(self.hold_btn,'Keep the last target XYZ (ignore edited target fields) and measure for the specified dwell time.')
        ttk.Label(cmd,text='Hold uses the last target position.').pack(anchor='w')
        cfg=section('3. Instrument settings (illustrative)')
        ttk.Label(cfg,textvariable=self.metadata,wraplength=left_width-20).pack(anchor='w',pady=(0,4))
        self._setting_entries=fields(cfg,[('Quality factor (Q)',self.settings['q'],'Controls mechanical damping of the cantilever.'),('Z time constant (ms)',self.settings['tau'],'First-order Z-scanner response time constant. After one time constant, approximately 63.2% of a commanded step is completed.')])
        self._setting_entries+=fields(cfg,[('PLL Kp (Hz/rad)',self.settings['kp'],'Proportional gain of the phase-locked loop.'),('PLL Ki (Hz/rad/s)',self.settings['ki'],'Integral gain of the phase-locked loop.')])
        ttk.Label(cfg,text='Drift velocity (Å/s)').pack(anchor='w',pady=(3,0))
        self._setting_entries+=fields(cfg,[(k.upper(),self.settings['v'+k],'Constant drift velocity accumulated over simulated time.') for k in 'xyz'])
        self.settings_message=tk.StringVar();note_frame=ttk.Frame(cfg,height=2*font.nametofont('TkDefaultFont').metrics('linespace')+2);note_frame.pack(fill='x');note_frame.pack_propagate(False);self.settings_note=ttk.Label(note_frame,textvariable=self.settings_message,wraplength=left_width-25);self.settings_note.pack(anchor='w');Tooltip(cfg,'Illustrative model parameters, not calibrated to the experimental microscope.')
        ttk.Label(controls,textvariable=self.bounds_text,wraplength=left_width-15,justify='left').pack(anchor='w');bind_scroll(left)
        right=ttk.Frame(self);right.grid(row=1,column=1,sticky='nsew');right.columnconfigure(0,weight=1);right.rowconfigure(2,weight=1)
        ttk.Label(right,textvariable=self.guidance,wraplength=750).grid(row=0,column=0,sticky='w',pady=(0,4))
        self.summary=ttk.Frame(right,padding=(4,3));self.summary.grid(row=1,column=0,sticky='ew')
        self._summary_vars={k:tk.StringVar(value='0' if k=='Measurements' else '—') for k in ('Current (nA)','PLL Δf (Hz)','Time (s)','Measurements')}
        for i,(k,v) in enumerate(self._summary_vars.items()):
            self.summary.columnconfigure(i,weight=1,uniform='summary');ttk.Label(self.summary,text='Elapsed time (s)' if k=='Time (s)' else k).grid(row=0,column=i,sticky='w');ttk.Label(self.summary,textvariable=v,style='PaneHeading.TLabel').grid(row=1,column=i,sticky='w')
        style=ttk.Style(self);style.configure('Dynamics.TNotebook.Tab',padding=(14,4));bold=font.nametofont('TkDefaultFont').copy();bold.configure(weight='bold');self._tab_font=bold;style.map('Dynamics.TNotebook.Tab',font=[('selected',str(bold)),('!selected','TkDefaultFont')]);self.notebook=ttk.Notebook(right,style='Dynamics.TNotebook');self.notebook.grid(row=2,column=0,sticky='nsew',pady=(4,0))
        res=ttk.Frame(self.notebook,padding=10);self.res=res;self.notebook.add(res,text='Results')
        positions=ttk.LabelFrame(res,text='Probe position (Å)',padding=8);positions.pack(fill='x',pady=(0,8))
        self._position_vars={}
        for i,label in enumerate(('Axis','Target','Actual')):positions.columnconfigure(i,weight=1);ttk.Label(positions,text=label).grid(row=0,column=i,sticky='w')
        for i,k in enumerate('xyz',1):
            ttk.Label(positions,text=k.upper()).grid(row=i,column=0,sticky='w',pady=3)
            for j,role in enumerate(('target','actual'),1):
                var=tk.StringVar(value='—');self._position_vars[role,k]=var;ttk.Label(positions,textvariable=var).grid(row=i,column=j,sticky='w')
        diag=ttk.LabelFrame(res,text='Instrument diagnostics',padding=8);diag.pack(fill='x');diag.columnconfigure(1,weight=1);diag.columnconfigure(3,weight=1)
        for i,(key,label) in enumerate([('Stage Z (Å)','Scanner Z (before drift) (Å)'),('Equilibrium Δf (Hz)','Equilibrium Δf (map) (Hz)'),('PLL readout (Hz)','PLL frequency readout (Hz)'),('Tracking error (Hz)','PLL tracking error (Hz)'),('Amplitude (pm)','Oscillation amplitude (pm)'),('Phase error (°)','PLL phase error (°)')]):
            row,col=divmod(i,2);ttk.Label(diag,text=label).grid(row=row,column=2*col,sticky='w',padx=(0,6),pady=5);ttk.Label(diag,textvariable=self.result_vars[key]).grid(row=row,column=2*col+1,sticky='w',padx=(0,10))
        ttk.Label(res,text='Current is the data-map value at actual XYZ. No current amplifier dynamics or temporal noise.',wraplength=580).pack(anchor='w',pady=8)
        hist=ttk.Frame(self.notebook,padding=4);self.notebook.add(hist,text='History');hist.rowconfigure(1,weight=1);hist.columnconfigure(0,weight=1)
        ttk.Label(hist,text='Latest 500 records; export includes all. Index 0 = initialization (no dwell).').grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,4))
        columns=('Index','Time (s)','Target X (Å)','Target Y (Å)','Target Z (Å)','Current (nA)','PLL Δf (Hz)')
        style.configure('Dynamics.Treeview',rowheight=font.nametofont('TkDefaultFont').metrics('linespace')+6);style.configure('Dynamics.Treeview.Heading',font=str(bold));self.tree=ttk.Treeview(hist,columns=columns,show='headings',height=7,style='Dynamics.Treeview');self.tree.tag_configure('even',background='#FFFFFF');self.tree.tag_configure('odd',background='#F3F5F7');self.tree.tag_configure('initial',foreground='#62666B')
        for col in columns:
            minimum=max(50,font.nametofont('TkDefaultFont').measure(col)+14);width=minimum if col=='Index' else max(minimum,125 if col in ('Current (nA)','PLL Δf (Hz)') else 95);self.tree.heading(col,text=col);self.tree.column(col,width=width,minwidth=minimum,anchor='center' if col=='Index' else 'e',stretch=col!='Index')
        ys=ttk.Scrollbar(hist,orient='vertical',command=self.tree.yview);xs=ttk.Scrollbar(hist,orient='horizontal',command=self.tree.xview)
        def autoscroll(bar,first,last):
            bar.set(first,last)
            if float(first)<=1e-9 and float(last)>=1-1e-9:bar.grid_remove()
            elif not bar.grid_info():bar.grid()
        self.tree.grid(row=1,column=0,sticky='nsew');ys.grid(row=1,column=1,sticky='ns');xs.grid(row=2,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=lambda a,b:autoscroll(ys,a,b),xscrollcommand=lambda a,b:autoscroll(xs,a,b))
        self.history_empty=ttk.Label(hist,text='No measurements yet.\nStart a run, then record your first measurement.',justify='center',anchor='center');self.history_empty.grid(row=1,column=0,sticky='nsew')
        plots=ttk.Frame(self.notebook,padding=3);self.notebook.add(plots,text='Plots');self.plots=plots
        self.plot_type=tk.StringVar(value=PLOT_TYPES[0]);bar=ttk.Frame(plots);bar.pack(fill='x')
        self.plot_select=ttk.Combobox(bar,textvariable=self.plot_type,values=PLOT_TYPES,state='readonly',width=21);self.plot_select.grid(row=0,column=0,sticky='w',padx=(0,4));self.plot_select.bind('<<ComboboxSelected>>',lambda e:self._refresh_plot(force=True))
        self.full_btn=ttk.Button(bar,text='Open Full-Size Plot',command=self.open_full_plot);self.full_btn.grid(row=0,column=2,sticky='e')
        bar.columnconfigure(1,weight=1)
        self.figure,self.plot_canvas=self._make_plot_area(plots,toolbar_parent=bar)
        toolbar=self.plot_canvas._tipvoxel_controls
        def fit_toolbar(event):
            wide=event.width>=self.plot_select.winfo_reqwidth()+toolbar.winfo_reqwidth()+self.full_btn.winfo_reqwidth()+12
            desired=0 if wide else 1
            if int(toolbar.grid_info().get('row',-1))!=desired:toolbar.grid(row=desired,column=1 if wide else 0,columnspan=1 if wide else 3,sticky='w')
        bar.bind('<Configure>',fit_toolbar)
        self.notebook.bind('<<NotebookTabChanged>>',lambda e:self._tab_changed())
        buttons=ttk.Frame(right);buttons.grid(row=3,column=0,sticky='ew',pady=(4,0))
        self.export_btn=ttk.Button(buttons,text='Export Results',command=self.export,style='DynamicsPrimary.TButton');self.export_btn.pack(side='right')
        ttk.Label(buttons,text='Full history and full-view figures.').pack(side='right',padx=8)
    def handle_enter(self,event):
        widget=event.widget
        if self._demo_window is not None:return 'break'
        if isinstance(widget,(ttk.Button,ttk.Checkbutton)):
            if not widget.instate(['disabled']):widget.invoke()
        elif widget in self._measurement_entries:self.measure()
        return 'break'
    def handle_escape(self,event=None):
        self.plot_canvas._tipvoxel_controls.cancel();return 'break'
    def _settings_values(self):
        s={k:float(v.get()) for k,v in self.settings.items()}
        if not all(math.isfinite(v) for v in s.values()):raise ValueError('Instrument parameters must be finite.')
        if s['q']<=0 or s['tau']<=0:raise ValueError('Q and Z time constant must be positive.')
        if s['kp']<0 or s['ki']<0:raise ValueError('PLL gains must be nonnegative.')
        return dict(quality_factor=s['q'],z_settling_tau_s=s['tau']/1000,pll_kp_hz_per_rad=s['kp'],pll_ki_hz_per_rad_s=s['ki'],drift_velocity_a_per_s=(s['vx'],s['vy'],s['vz']))
    def _settings_changed(self,*_):
        if self.ready and not self.busy:self.status.set('Settings changed — start/reset to apply.' if self._dirty() else 'Ready.')
        self._sync()
    def _dirty(self):
        try:return self._settings_values()!=self._active_settings
        except ValueError:return True
    def _sync(self):
        available=bool(self.path and self.metadata_error is None and not self._closing)
        idle=not self.busy and self._demo_window is None
        try:
            self._settings_values();valid=True
        except ValueError:valid=False
        note=('Invalid settings. Correct the input.' if not valid else 'Settings will be applied when you start a run.' if not self.ready else 'Settings changed. Reset run to apply.' if self._dirty() else 'Settings match the active run.')
        self.settings_message.set(note);self.settings_note.configure(foreground='#8A5100' if not valid or (self.ready and self._dirty()) else '')
        self.start_btn.configure(text=('Reset Run' if self.ready else 'Start Run') if not (self.busy and getattr(self,'_operation',None)=='reset') else ('Resetting…' if self.ready else 'Starting…'),state='normal' if available and idle else 'disabled')
        state='normal' if self.ready and idle and not self._dirty() and not self._closing else 'disabled'
        self.move_btn.configure(state=state);self.hold_btn.configure(state=state)
        export_state='normal' if self.ready and idle and not self._closing else 'disabled'
        self.export_btn.configure(state=export_state);self.full_btn.configure(state=export_state)
        self.demo_btn.configure(state='normal' if available and idle else 'disabled')
        self.plot_canvas._tipvoxel_controls.set_busy(not idle or self._closing)
        if self._measurements:self.history_empty.grid_remove()
        else:self.history_empty.grid()
        if not self.path:msg='Open an HDF5 dataset to begin.'
        elif self.metadata_error:msg='Probe Dynamics requires valid resonance frequency and amplitude metadata.'
        elif self.busy:msg='Simulating the microscope response…' if getattr(self,'_operation',None)!='dataset' else 'Preparing dataset…'
        elif self.status.get().startswith('Error:'):msg='Correct the input and try again. Previous measurements are preserved.'
        elif self.ready and self._dirty():msg='Instrument settings changed. Reset the run to apply them.'
        elif not self.ready:msg='Set initial XYZ and select Start Run.'
        elif len(self._measurements)<=1:msg='Set target XYZ and dwell time, then select Move & Measure.'
        else:msg='Continue measuring or explore your results.'
        self.guidance.set(msg)
    def _submit(self,kind,*args):
        if self.busy or self._closing:return False
        self.busy=True;self._operation=kind;self.status.set('Working…');self._sync();self._tasks.put((kind,args));return True
    def dataset_changed(self,path,axes,attrs):
        if self._demo_window is not None and not self.busy:self._close_demo()
        self._export_destination.reset();self.path=Path(path);self.ready=False;self._active_settings=None;self._clear()
        if self._full_window is not None:self._full_window.destroy();self._full_window=None
        self._bounds={k:(float(axes[k][0]),float(axes[k][-1])) for k in "xyz"}
        self.bounds_text.set('Dataset ranges (Å): '+ ' · '.join(f'{k.upper()}: {a:.8g}–{b:.8g}' for k,(a,b) in self._bounds.items())+' (Z relative)')
        for k in 'xyz':
            v=float(axes[k][-1] if k=='z' else (axes[k][0]+axes[k][-1])/2)
            value=self._coordinate_text(v,self._bounds[k]);self.initial[k].set(value);self.target[k].set(value)
        try:
            meta=ProbeSettings.from_hdf5(attrs)
            self.metadata_error=None
            self.metadata.set(f'f₀: {meta.resonance_hz:g} Hz; A: {meta.reference_amplitude_pm:g} pm')
        except (TypeError,ValueError,OverflowError) as exc:
            self.metadata_error=str(exc)
            self.metadata.set('Dynamics unavailable: '+self.metadata_error)
        self._submit('dataset')
    def _clear(self):
        self.tree.delete(*self.tree.get_children())
        self._measurements.clear();self._diagnostics.clear();self._snapshot_metadata=None;self._plot_dirty=True;self._views.clear();self._rendered_type=None
        self._refresh_plot(force=True)
        for k,v in self.result_vars.items():v.set('0' if k=='Measurements' else '—')
        for k,v in self._summary_vars.items():v.set('0' if k=='Measurements' else '—')
        for v in self._position_vars.values():v.set('—')
    def _xyz(self,variables,label):
        values=[]
        for k in 'xyz':
            value=float(variables[k].get());lo,hi=self._bounds[k]
            if not math.isfinite(value) or not lo<=value<=hi:raise ValueError(f'{label} {k.upper()} is outside the dataset range. Enter {lo:.9g} to {hi:.9g} Å.')
            values.append(value)
        return tuple(values)
    def _dwell_value(self):
        value=float(self.dwell.get())/1000
        if not math.isfinite(value) or value<=0:raise ValueError('Dwell time must be finite and positive.')
        return value
    def _input_error(self,e):self.status.set('Error: '+str(e));self._sync()
    def reset(self):
        if not self.path or self.busy or self.metadata_error is not None or self._demo_window is not None:return
        try:
            settings=self._settings_values();xyz=self._xyz(self.initial,'Initial')
            if len(self._measurements)>1 and not messagebox.askokcancel('Reset current run?','Resetting clears the current measurement history and restarts simulated time. Export results first if you want to keep them.',parent=self):return
            self._submit('reset',self.path,settings,xyz)
        except ValueError as e:self._input_error(e)
    def measure(self):
        if not self.ready or self.busy or self._dirty() or self._demo_window is not None:return
        try:self._submit('measure',self._xyz(self.target,'Target'),self._dwell_value())
        except ValueError as e:self._input_error(e)
    def hold(self):
        if not self.ready or self.busy or self._dirty() or self._demo_window is not None:return
        try:self._submit('hold',self._dwell_value())
        except ValueError as e:self._input_error(e)
    @staticmethod
    def _coordinate_text(value,bounds):
        text=f'{value:.15g}'
        return text if bounds[0]<=float(text)<=bounds[1] else repr(value)
    @staticmethod
    def _make_plot_area(parent,toolbar_parent=None):
        fig=Figure(figsize=(8,5),dpi=100,layout='constrained')
        # Keep the figure itself readable even in a short application window.
        holder=ttk.Frame(parent);holder.rowconfigure(0,weight=1);holder.columnconfigure(0,weight=1)
        viewport=tk.Canvas(holder,highlightthickness=0,width=1,height=1,background='white');viewport.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(holder,orient='vertical',command=viewport.yview);viewport.configure(yscrollcommand=scroll.set)
        canvas=DynamicsCanvas(fig,master=viewport)
        controls=PlotControls(toolbar_parent or parent,canvas,readout_parent=parent,compact=toolbar_parent is not None)
        if toolbar_parent is not None:controls.grid(row=0,column=1,sticky='w')
        else:controls.pack(side='top',fill='x')
        controls.readout_label.pack(side='bottom',fill='x')
        for child in controls.readout_label.winfo_children():Tooltip(child,'Markers appear automatically when 30 or fewer recorded samples are visible. Open circles indicate initialization; filled circles indicate measurements recorded at the end of a dwell. Connecting lines are visual guides, not additional simulated measurements.' if str(child.cget('textvariable'))==str(controls.samples) else 'Cursor coordinates describe the mouse position on the axes, not a recorded measurement.')
        canvas._tipvoxel_controls=controls
        holder.pack(fill='both',expand=True)
        window=viewport.create_window(0,0,window=canvas.get_tk_widget(),anchor='nw',width=1,height=1)
        def resize(event):
            width=max(1,event.width);height=max(260,event.height)
            if event.height<260 and not scroll.winfo_ismapped():scroll.grid(row=0,column=1,sticky='ns')
            elif event.height>=260 and scroll.winfo_ismapped():scroll.grid_remove()
            viewport.itemconfigure(window,width=width,height=height);viewport.configure(scrollregion=(0,0,width,height))
            if event.height>=260:viewport.yview_moveto(0)
        viewport.bind('<Configure>',resize)
        populate_figure(fig,None);controls.new_plot([])
        return fig,canvas
    def _snapshot(self):
        if not self._measurements or self._snapshot_metadata is None:return None
        meta=dict(self._snapshot_metadata,measurement_count=len(self._measurements)-1,total_simulated_time_s=self._measurements[-1].time_s)
        return Snapshot(tuple(self._measurements),tuple(self._diagnostics),meta)
    def _tab_changed(self):
        if not self._closing and self.notebook.select()==str(self.plots):self.after_idle(self._refresh_plot)
    def _refresh_plot(self,force=False):
        if not hasattr(self,'notebook') or self._closing:return
        if not force and self.notebook.select()!=str(self.plots):return
        if force or self._plot_dirty:
            ctrl=self.plot_canvas._tipvoxel_controls
            if self._rendered_type is not None:self._views[self._rendered_type]=ctrl.snapshot_view()
            kind=self.plot_type.get();populate_figure(self.figure,self._snapshot(),kind,compact=True)
            ctrl.new_plot([m.time_s for m in self._measurements],self._views.get(kind));self._rendered_type=kind;self._plot_dirty=False
    def open_full_plot(self):
        if self.busy or not self.ready:return
        if self._full_window is not None:self._full_window.lift();return
        snapshot=self._snapshot();kind=self.plot_type.get();win=tk.Toplevel(self);self._full_window=win
        win.withdraw();win.title('TipVoxel 1.1 — Plot snapshot')
        def close():win.destroy();self._full_window=None
        win.protocol('WM_DELETE_WINDOW',close)
        head=ttk.Frame(win,padding=6);head.pack(fill='x');ttk.Label(head,text=f'{kind} · Snapshot: {len(snapshot.measurements)} records · {snapshot.measurements[-1].time_s:.6g} s').pack(side='left')
        action=lambda:ExportDialog(win,snapshot,self.path,kind,destination=self._export_destination)
        ttk.Button(head,text='Export Results',command=action).pack(side='right')
        body=ttk.Frame(win,padding=4);body.pack(fill='both',expand=True);fig,canvas=self._make_plot_area(body)
        populate_figure(fig,snapshot,kind,compact=True);canvas._tipvoxel_controls.new_plot([m.time_s for m in snapshot.measurements],self.plot_canvas._tipvoxel_controls.snapshot_view() if self._rendered_type==kind else self._views.get(kind))
        win.bind('<Control-s>',lambda e:action() or 'break');win.bind('<Escape>',lambda e:canvas._tipvoxel_controls.cancel() or 'break')
        place_popup(win,self.winfo_toplevel(),(1200,850),(650,480),abort=close)
    def _choose_export(self,parent,mode,plot_type,prefix):
        directory=self._export_destination.get(self.path);directory.mkdir(parents=True,exist_ok=True)
        stem=prefix+datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        ext='.png' if mode=='plot' else '.csv'
        if mode=='plot':stem+='_'+PLOT_SLUGS[PLOT_TYPES.index(plot_type)]
        return filedialog.asksaveasfilename(parent=parent,title='Save simulation output',initialdir=str(directory),defaultextension=ext,filetypes=[('PNG image','*.png')] if mode=='plot' else [('CSV','*.csv')],initialfile=stem+ext)
    def _save_snapshot(self,snapshot,path,mode,plot_type,parent,interactive):
        if not snapshot:return
        try:
            if path is None:path=self._choose_export(parent,mode,plot_type,'TipVoxel_1_1_Z_Step_' if 'demo' in snapshot.metadata else 'TipVoxel_1_1_Dynamics_')
            if not path:return
            paths=export_snapshot(snapshot,path,mode=mode,plot_type=plot_type)
            self._export_destination.remember(paths[0].parent);self.status.set('Exported: '+str(paths[0]))
            if interactive:messagebox.showinfo('Export complete','Saved:\n'+'\n'.join(str(p) for p in paths),parent=parent)
        except Exception as exc:
            self.status.set('Error: '+str(exc))
            if interactive:messagebox.showerror('Export failed',str(exc),parent=parent)
    def export(self,path=None,mode='history'):
        if not self.ready or self.busy or self._demo_window is not None:return
        if path is None:ExportDialog(self,self._snapshot(),self.path,self.plot_type.get(),destination=self._export_destination)
        else:self._save_snapshot(self._snapshot(),path,mode,self.plot_type.get(),self,False)
    def open_demo(self):
        if self.busy or not self.path or self.metadata_error or self._demo_window is not None:return
        try:settings=self._settings_values()
        except ValueError as exc:self._input_error(exc);return
        win=tk.Toplevel(self);win.withdraw();self._demo_window=win;self._demo_snapshot=None;win.title('TipVoxel 1.1 — Z-Step Demo');win.transient(self.winfo_toplevel())
        self._demo_close_pending=False;self._demo_completed_inputs=None
        win.protocol('WM_DELETE_WINDOW',self._close_demo)
        form_holder=ScrollableForm(win,padding=(9,9,9,0));form_holder.grid(row=0,column=0,sticky='ew');win.columnconfigure(0,weight=1);win.rowconfigure(2,weight=1)
        form=form_holder.content
        ttk.Label(form,text='Z-Step Response Demonstration',style='PaneHeading.TLabel').grid(row=0,columnspan=3,sticky='w')
        ttk.Label(form,text='Explore the response to a sudden height change. Uses the entered settings, even if not applied to the main run.',wraplength=700).grid(row=1,columnspan=3,sticky='w',pady=(0,5))
        vals=[]
        for k,preferred in [('x',10),('y',10),('z',1),('z',3)]:
            lo,hi=self._bounds[k];fallback=(lo+hi)/2 if k!='z' else lo+(hi-lo)*(.25 if preferred==1 else .75)
            # If either preferred Z is outside the map, use a consistent increasing pair.
            if k=='z' and not (lo<=1<3<=hi):value=fallback
            else:value=preferred if lo<=preferred<=hi else fallback
            vals.append(self._coordinate_text(float(value),(lo,hi)))
        self._demo_vars=[tk.StringVar(value=v) for v in (*vals,'240','1')]
        self._demo_entries=[]
        for i,(label,var) in enumerate(zip(('X (Å)','Y (Å)','Initial Z (Å)','Final Z (Å)','Duration (ms)','Sampling interval (ms)'),self._demo_vars)):
            row,col=divmod(i,3);ttk.Label(form,text=label).grid(row=row*2+2,column=col,sticky='w',padx=5)
            entry=ttk.Entry(form,textvariable=var,width=15);entry.grid(row=row*2+3,column=col,sticky='ew',padx=5,pady=(0,5));self._demo_entries.append(entry)
            form.columnconfigure(col,weight=1)
        Tooltip(self._demo_entries[-1],'Time between recorded samples, not the solver internal integration step.')
        self._demo_status=tk.StringVar(value='Choose parameters, then run the demo.')
        self._demo_summary=tk.StringVar()
        self._demo_settings=settings
        q=self._demo_settings
        ttk.Label(form,text=f"Q: {q['quality_factor']:g} · Z time constant: {q['z_settling_tau_s']*1000:g} ms · Kp: {q['pll_kp_hz_per_rad']:g} · Ki: {q['pll_ki_hz_per_rad_s']:g} · Drift: {q['drift_velocity_a_per_s']} Å/s").grid(row=6,columnspan=3,sticky='w')
        ttk.Label(form,textvariable=self._demo_summary,wraplength=700).grid(row=7,columnspan=3,sticky='w')
        ttk.Label(form,textvariable=self._demo_status,wraplength=700).grid(row=8,columnspan=3,sticky='w',pady=2)
        progress_slot=ttk.Frame(form,height=16);progress_slot.grid(row=9,columnspan=3,sticky='ew');progress_slot.pack_propagate(False)
        self._demo_progress=ttk.Progressbar(progress_slot,mode='determinate')
        actions=ttk.Frame(win,padding=(9,3,9,12));actions.grid(row=1,column=0,sticky='ew')
        self._demo_run=ttk.Button(actions,text='Run Demo & Plot',style='Primary.TButton',padding=(8,4),command=self._run_demo);self._demo_run.pack(side='left',padx=(0,5))
        self._demo_stop=ttk.Button(actions,text='Cancel',command=self._cancel_demo,state='disabled');self._demo_stop.pack(side='left',padx=(0,5))
        self._demo_save=ttk.Button(actions,text='Export Demo Results',command=self._export_demo,state='disabled');self._demo_save.pack(side='left',padx=(0,5))
        ttk.Button(actions,text='Close',command=self._close_demo).pack(side='right')
        body=ttk.Frame(win,padding=4);body.grid(row=2,column=0,sticky='nsew')
        self._demo_fig,self._demo_canvas=self._make_plot_area(body)
        self._demo_fig.texts[0].set_text('Choose parameters and select Run Demo & Plot.');self._demo_canvas.draw_idle()
        for var in self._demo_vars:var.trace_add('write',lambda *_:self._demo_sample_label())
        win.bind('<Escape>',lambda e:self._demo_canvas._tipvoxel_controls.cancel() or 'break')
        win.bind('<Control-s>',lambda e:self._export_demo() or 'break')
        win.bind('<Return>',self._demo_enter)
        self._demo_sample_label();self._sync()
        form_holder.prepare()
        # Keep a plotting area and fixed actions accessible on short displays.
        def fit_form(event=None):
            if event is not None and event.widget is not win:return
            height=win.winfo_height()
            wanted=min(form.winfo_reqheight(),max(48,height-actions.winfo_reqheight()-220))
            if int(form_holder.canvas.cget('height'))!=wanted:form_holder.canvas.configure(height=wanted)
        win.bind('<Configure>',fit_form,add='+')
        place_popup(win,self.winfo_toplevel(),(1200,850),(760,620),activate=(('grab',win.grab_set),),abort=self._close_demo)
        if win.winfo_exists():fit_form();win.update_idletasks()
    def _demo_enter(self,event):
        if isinstance(event.widget,(ttk.Button,ttk.Checkbutton)) and not event.widget.instate(['disabled']):event.widget.invoke()
        return 'break'
    def _export_demo(self):
        if not self.busy and self._demo_snapshot is not None:ExportDialog(self._demo_window,self._demo_snapshot,self.path,PLOT_TYPES[0],demo=True,destination=self._export_destination)
    def _demo_sample_label(self):
        if self._demo_window is None or self.busy:return
        try:
            values=tuple(float(v.get()) for v in self._demo_vars);n=demo_count(*values[-2:])
            self._demo_summary.set(f'Z target: {values[2]:g} → {values[3]:g} Å   ·   {values[-2]:g} ms   ·   {n:,} records (including initialization)')
            if self._demo_snapshot is not None:
                self._demo_status.set(f'Inputs changed. Plot/export: last completed demo ({self._demo_completed_inputs[2]:g} → {self._demo_completed_inputs[3]:g} Å, {self._demo_completed_inputs[-2]:g} ms). Run again to apply.' if values!=self._demo_completed_inputs else f'Completed: {len(self._demo_snapshot.measurements):,} records. Main run unchanged.')
        except ValueError as exc:
            self._demo_summary.set(str(exc));self._demo_status.set('Correct the inputs. Any visible plot is from the last completed demo.')
    def _run_demo(self):
        if self.busy:return
        try:
            values=tuple(float(v.get()) for v in self._demo_vars);n=demo_count(*values[-2:]);settings=self._demo_settings
            for k,v in zip('xyzz',values[:4]):
                lo,hi=self._bounds[k]
                if not math.isfinite(v) or not lo<=v<=hi:raise ValueError(f'{k.upper()} must be between {lo:.9g} and {hi:.9g} Å.')
            self._demo_cancel.clear();self._demo_save.configure(state='disabled');self._demo_pending_inputs=values
            if self._demo_snapshot is None:
                populate_figure(self._demo_fig,None);self._demo_fig.texts[0].set_text('Running independent demo…');self._demo_canvas._tipvoxel_controls.new_plot([])
            self._demo_progress.configure(maximum=n,value=0)
            if self._submit('demo',self.path,settings,values):
                self._demo_canvas._tipvoxel_controls.set_busy(True);self._demo_progress.pack(fill='x');self._demo_run.configure(state='disabled');self._demo_stop.configure(state='normal')
                for e in self._demo_entries:e.configure(state='disabled')
                self._demo_status.set('Running independent demo…'+(' Previous completed plot remains visible.' if self._demo_snapshot is not None else ''))
        except ValueError as exc:self._demo_status.set(str(exc))
    def _cancel_demo(self):
        self._demo_cancel.set();self._demo_status.set('Cancelling after current sample…');self._demo_stop.configure(state='disabled')
    def _close_demo(self):
        if self.busy:self._demo_close_pending=True;self._cancel_demo();return
        if self._demo_window is not None:
            self._demo_window.grab_release();self._demo_window.destroy();self._demo_window=None;self._demo_snapshot=None;self._sync()
    def _demo_finished(self,payload,error):
        if self._demo_window is None:return
        if self._demo_close_pending:self._close_demo();return
        self._demo_progress.pack_forget();self._demo_run.configure(state='normal');self._demo_stop.configure(state='disabled')
        for e in self._demo_entries:e.configure(state='normal')
        controls=self._demo_canvas._tipvoxel_controls;controls.set_busy(False)
        if error:
            self._demo_status.set(error);self.status.set('Demo: '+error)
            if self._demo_snapshot is None:self._demo_fig.texts[0].set_text('Demo not completed. Run again to view results.');self._demo_canvas.draw_idle()
            else:self._demo_save.configure(state='normal');self._demo_status.set(error+f' — showing last completed demo ({self._demo_completed_inputs[2]:g} → {self._demo_completed_inputs[3]:g} Å, {self._demo_completed_inputs[-2]:g} ms).')
        else:
            self._demo_snapshot=payload;self._demo_completed_inputs=self._demo_pending_inputs;populate_figure(self._demo_fig,payload,PLOT_TYPES[0],compact=True);controls.new_plot([m.time_s for m in payload.measurements])
            self._demo_save.configure(state='normal');self._demo_status.set(f'Completed: {len(payload.measurements):,} records. Main run unchanged.');self.status.set('Demo completed; main run unchanged.')
    def _worker(self):
        session=None
        try:
            while True:
                kind,args=self._tasks.get()
                if kind=='close':break
                try:
                    if kind=='dataset':
                        if session:session.close();session=None
                        payload=None
                    elif kind=='reset':
                        path,settings,xyz=args;new=Simulator(path,**settings)
                        try:m=new.reset(*xyz);d=new.get_diagnostics()
                        except BaseException:new.close();raise
                        if session:session.close()
                        session=new;payload=(m,d,settings,Snapshot.from_session(session).metadata)
                    elif kind=='measure':
                        m=session.measure(*args[0],args[1]);payload=(m,session.get_diagnostics())
                    elif kind=='hold':
                        m=session.hold(args[0]);payload=(m,session.get_diagnostics())
                    elif kind=='demo':
                        path,settings,values=args
                        payload=run_z_step(path,settings,*values,cancelled=self._demo_cancel.is_set,progress=lambda n,total:self._results.put(('demo_progress',(n,total),None)))
                    self._results.put((kind,payload,None))
                except Exception as exc:self._results.put((kind,None,str(exc)))
        finally:
            if session:session.close()
    def _poll(self):
        try:
            while True:
                kind,payload,error=self._results.get_nowait()
                if kind=='demo_progress':
                    if self._demo_window is not None:
                        self._demo_progress.configure(value=payload[0])
                        if not self._demo_cancel.is_set():self._demo_status.set(f'{payload[0]:,} / {payload[1]:,} records')
                    continue
                self.busy=False
                if kind=='demo':self._demo_finished(payload,error);self._sync();continue
                if error:self.status.set('Error: '+error)
                elif kind=='dataset':self.status.set('Dynamics unavailable: '+self.metadata_error if self.metadata_error else 'Dataset loaded. Start a run.');self.ready=False
                else:
                    if kind=='reset':self._clear();self._active_settings=payload[2];self._snapshot_metadata=payload[3];self.ready=True
                    m,d=payload[:2];self._display(m,d)
                    self.status.set('Settings changed — start/reset to apply.' if self._dirty() else 'Ready.')
                self._sync()
        except queue.Empty:pass
        if not self._closing:self.after(50,self._poll)
    def _display(self,m,d):
        self._measurements.append(m);self._diagnostics.append(d);self._plot_dirty=True
        f=lambda n:'0' if n==0 else f'{n:.9g}'
        xyz=lambda *v:', '.join(f(n) for n in v)
        values=[m.time_s,m.measurement_index,m.current_na,m.frequency_shift_hz,m.resonance_readout_hz,m.amplitude_pm,math.degrees(m.phase_error_rad),d.equilibrium_shift_hz,d.pll_tracking_error_hz,xyz(m.command_x_a,m.command_y_a,m.command_z_a),xyz(d.actual_x_a,d.actual_y_a,d.actual_z_a),d.stage_z_a]
        for var,v in zip(self.result_vars.values(),values):var.set(v if isinstance(v,str) else f(v))
        for k,v in zip(('Current (nA)','PLL Δf (Hz)','Time (s)','Measurements'),(m.current_na,m.frequency_shift_hz,m.time_s,m.measurement_index)):self._summary_vars[k].set('0' if v==0 else f'{v:.6g}')
        for k in 'xyz':
            self._position_vars['target',k].set(f(getattr(m,'command_'+k+'_a')));self._position_vars['actual',k].set(f(getattr(d,'actual_'+k+'_a')))
        children=self.tree.get_children();first,last=self.tree.yview();at_end=not children or last>=1-1e-9
        # Preserve the first visible record rather than a fraction when the 500-row window rolls.
        anchor_index=min(len(children)-1,max(0,round(first*len(children)))) if children else 0
        anchor=children[anchor_index] if children else None
        row=self.tree.insert('','end',iid=str(m.measurement_index),values=[f(v) for v in (m.measurement_index,m.time_s,m.command_x_a,m.command_y_a,m.command_z_a,m.current_na,m.frequency_shift_hz)],tags=(('even' if m.measurement_index%2==0 else 'odd'),)+(('initial',) if m.measurement_index==0 else ()))
        children=self.tree.get_children()
        if len(children)>500:self.tree.delete(children[0])
        if at_end:self.tree.see(row)
        elif anchor:
            remaining=self.tree.get_children();self.tree.yview_moveto(remaining.index(anchor)/len(remaining) if anchor in remaining else 0)
        self._refresh_plot()
    def shutdown(self,callback):
        if self._closing:return
        self._closing=True;self._demo_cancel.set();self._sync();self.status.set('Closing simulation…');self._tasks.put(('close',()))
        def check():
            if self._thread.is_alive():self.after(50,check)
            else:callback()
        check()
