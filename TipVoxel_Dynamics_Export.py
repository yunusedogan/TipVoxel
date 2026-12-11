"""Explicit, snapshot-based selection of simulation output files."""
from __future__ import annotations
import os, re, subprocess, sys
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from TipVoxel_Dynamics_Plots import PLOT_TYPES,PLOT_SLUGS,write_snapshot_files
from TipVoxel_Window_Geometry import place_popup, ScrollableForm


def output_plan(folder,prefix,data,plots):
    prefix=prefix.strip()
    if not prefix or prefix.endswith('.') or re.search(r'[<>:"/\\|?*\x00-\x1f]',prefix) or re.match(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)',prefix,re.I):
        raise ValueError('Enter a valid file name prefix (no path or reserved characters).')
    if Path(prefix).suffix.lower() in ('.csv','.json','.png'):raise ValueError('Enter a prefix without a file extension.')
    folder=Path(folder).expanduser().resolve()
    if any(p.exists() and not p.is_dir() for p in (folder,*folder.parents)):raise ValueError('Destination must be a folder.')
    if not set(plots)<=set(PLOT_TYPES):raise ValueError('Unknown plot type.')
    plan=[]
    if data:plan.extend([('csv',folder/(prefix+'.csv')),('json',folder/(prefix+'.json'))])
    plan.extend((kind,folder/(prefix+'_'+slug+'.png')) for kind,slug in zip(PLOT_TYPES,PLOT_SLUGS) if kind in plots)
    if not plan:raise ValueError('Select at least one output.')
    return tuple(plan)


def export_selected(snapshot,folder,prefix,data,plots):
    plan=output_plan(folder,prefix,data,plots)
    if any(p.exists() for _,p in plan):raise FileExistsError('An output already exists. Choose another prefix.')
    plan[0][1].parent.mkdir(parents=True,exist_ok=True)
    return write_snapshot_files(snapshot,plan)


def default_destination(dataset):
    return Path(dataset).resolve().parent/'TipVoxel_1_1_exports'/'Probe_Dynamics'


def browse_initial_directory(value,dataset):
    """Never create directories just to open the native folder picker."""
    try:
        if value.strip():
            candidate=Path(value).expanduser().resolve()
            for path in (candidate,*candidate.parents):
                if path.is_dir():return str(path)
    except (OSError,ValueError,RuntimeError):pass
    for path in (Path(dataset).resolve().parent,Path.home(),Path.cwd()):
        if path.is_dir():return str(path)
    return str(Path.cwd())


class ExportDestination:
    """Shared, in-memory destination for the current dataset only."""
    def __init__(self):self.last=None
    def reset(self):self.last=None
    def get(self,dataset):return self.last or default_destination(dataset)
    def remember(self,folder):self.last=Path(folder).resolve()


def center_dialog(window,parent,width=720,activate=None,abort=None):
    window.update_idletasks()
    return place_popup(window,parent,(max(width,window.winfo_reqwidth()),window.winfo_reqheight()),(540,420),activate=activate,abort=abort)


class ExportDialog(tk.Toplevel):
    def __init__(self,parent,snapshot,dataset,plot_type,demo=False,destination=None):
        super().__init__(parent);self.withdraw();self.title('TipVoxel 1.1 — '+('Export Demo Results' if demo else 'Export Results'));self.transient(parent.winfo_toplevel());self.snapshot=snapshot;self.running=False;self.completed=False;self.dataset=dataset;self.destination=destination if destination is not None else ExportDestination();self.previous_grab=parent.grab_current()
        self.protocol('WM_DELETE_WINDOW',self.close);self.bind('<Escape>',lambda e:self.close());self.bind('<Return>',self.enter)
        form_holder=ScrollableForm(self,padding=(12,12,12,0));form_holder.pack(fill='both',expand=True)
        frame=form_holder.content;frame.columnconfigure(0,weight=1)
        ttk.Label(frame,text=f'{"Completed demo" if demo else "Run snapshot"} · {len(snapshot.measurements)-1:,} measurements · {len(snapshot.measurements):,} records including initialization\nDataset: {snapshot.metadata.get("dataset_filename","—")} · {snapshot.measurements[-1].time_s:.6g} s',wraplength=570).grid(row=0,columnspan=2,sticky='w')
        self.data=tk.BooleanVar(value=True);self.plots={k:tk.BooleanVar(value=k==plot_type) for k in (PLOT_TYPES[:1] if demo else PLOT_TYPES)}
        ttk.Checkbutton(frame,text='Measurement data & metadata (CSV + JSON)',variable=self.data).grid(row=1,columnspan=2,sticky='w',pady=(9,0))
        ttk.Label(frame,text='All recorded samples, diagnostics and simulation settings.').grid(row=2,columnspan=2,sticky='w',padx=22)
        desc=('Z position, frequency shift, amplitude and phase','XYZ positions and drift displacement','Current, frequency shift, PLL readout and tracking error')
        row=3
        for k,v in self.plots.items():
            ttk.Checkbutton(frame,text=k+' (PNG)',variable=v).grid(row=row,columnspan=2,sticky='w',pady=(5,0));ttk.Label(frame,text=desc[PLOT_TYPES.index(k)]).grid(row=row+1,columnspan=2,sticky='w',padx=22);row+=2
        ttk.Label(frame,text='Figures: full recorded range · 3600 × 2400 px · 300 DPI').grid(row=row,columnspan=2,sticky='w',pady=5);row+=1
        buttons=ttk.Frame(frame);buttons.grid(row=row,columnspan=2,sticky='w');row+=1
        for text,value in [('Select All',True),('Clear Selection',False)]:ttk.Button(buttons,text=text,command=lambda v=value:self.select_all(v)).pack(side='left',padx=(0,5))
        prefix='TipVoxel_1_1_Z_Step_' if demo else 'TipVoxel_1_1_Dynamics_'
        self.prefix=tk.StringVar(value=prefix+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));self.folder=tk.StringVar(value=str(self.destination.get(dataset)))
        ttk.Label(frame,text='File name prefix').grid(row=row,columnspan=2,sticky='w',pady=(8,0));row+=1
        ttk.Entry(frame,textvariable=self.prefix,width=56).grid(row=row,columnspan=2,sticky='ew');row+=1
        ttk.Label(frame,text='Destination folder').grid(row=row,columnspan=2,sticky='w',pady=(6,0));row+=1
        ttk.Entry(frame,textvariable=self.folder,width=50).grid(row=row,column=0,sticky='ew');ttk.Button(frame,text='Browse',command=self.browse).grid(row=row,column=1,padx=(5,0));row+=1
        self.preview=tk.StringVar();preview_frame=ttk.Frame(frame);preview_frame.grid(row=row,columnspan=2,sticky='nsew',pady=8);frame.rowconfigure(row,weight=1);preview_frame.columnconfigure(0,weight=1);preview_frame.rowconfigure(0,weight=1)
        self.preview_text=tk.Text(preview_frame,height=6,width=65,wrap='none',font='TkDefaultFont',relief='solid',borderwidth=1,takefocus=True)
        scroll=ttk.Scrollbar(preview_frame,orient='horizontal',command=self.preview_text.xview);ys=ttk.Scrollbar(preview_frame,orient='vertical',command=self.preview_text.yview)
        self.preview_text.configure(xscrollcommand=scroll.set,yscrollcommand=ys.set);self.preview_text.grid(row=0,column=0,sticky='nsew');scroll.grid(row=1,column=0,sticky='ew');ys.grid(row=0,column=1,sticky='ns')
        self.preview_text.configure(state='disabled');self.preview.trace_add('write',self._preview_changed);row+=1
        self.status=tk.StringVar();ttk.Label(frame,textvariable=self.status,wraplength=570).grid(row=row,columnspan=2,sticky='w');row+=1
        actions=ttk.Frame(self,padding=(12,5,12,12));actions.pack(side='bottom',anchor='e',before=form_holder);self.cancel_btn=ttk.Button(actions,text='Cancel',command=self.close);self.cancel_btn.pack(side='left',padx=5);self.save=ttk.Button(actions,text='Export',command=self.run,style='Primary.TButton');self.save.pack(side='left')
        for v in (self.data,self.prefix,self.folder,*self.plots.values()):v.trace_add('write',self.refresh)
        self.refresh();form_holder.prepare();center_dialog(self,parent,activate=(('grab',self.grab_set),('focus',self.focus_set)),abort=self.close)
    def _preview_changed(self,*_):
        self.preview_text.configure(state='normal');self.preview_text.delete('1.0','end');self.preview_text.insert('1.0',self.preview.get());self.preview_text.configure(state='disabled')
    def enter(self,event):
        if self.running:return 'break'
        if self.completed:self.close();return 'break'
        widget=event.widget
        if isinstance(widget,(ttk.Button,ttk.Checkbutton)):
            if not widget.instate(['disabled']):widget.invoke()
        elif isinstance(widget,ttk.Entry) and not self.save.instate(['disabled']):self.run()
        return 'break'
    def select_all(self,value):
        if self.completed or self.running:return
        self.data.set(value)
        for v in self.plots.values():v.set(value)
    def selected(self):return [k for k,v in self.plots.items() if v.get()]
    def browse(self):
        folder=filedialog.askdirectory(parent=self,initialdir=browse_initial_directory(self.folder.get(),self.dataset))
        if folder:self.folder.set(folder)
    def refresh(self,*_):
        if self.running or self.completed:return
        try:
            if not self.folder.get().strip():raise ValueError('Choose a destination folder.')
            plan=output_plan(self.folder.get(),self.prefix.get(),self.data.get(),self.selected());self.preview.set('Files to be created:\n'+'\n'.join(p.name for _,p in plan));self.save.configure(text=f'Export {len(plan)} File'+('s' if len(plan)!=1 else ''),state='normal');self.status.set('')
            if any(p.exists() for _,p in plan):raise FileExistsError('An output already exists. Choose another prefix.')
        except (ValueError,OSError,RuntimeError) as e:self.preview.set('No valid output plan.');self.status.set(str(e));self.save.configure(state='disabled')
    def close(self):
        if self.running:return
        self.grab_release();self.destroy()
        if self.previous_grab is not None and self.previous_grab.winfo_exists():self.previous_grab.grab_set()
    def run(self):
        if self.running or self.completed or self.save.instate(['disabled']):return
        self.running=True;self.save.configure(state='disabled');self.cancel_btn.configure(state='disabled');self.status.set('Writing selected files…');self.update_idletasks()
        try:paths=export_selected(self.snapshot,self.folder.get(),self.prefix.get(),self.data.get(),self.selected())
        except Exception as exc:
            self.running=False;self.cancel_btn.configure(state='normal');self.refresh();self.status.set(str(exc));return
        self.running=False;self.completed=True;self.destination.remember(paths[0].parent);self.preview.set(f'Export complete — {len(paths)} files saved.\n'+'\n'.join(p.name for p in paths));self.status.set(str(paths[0].parent));self.cancel_btn.configure(text='Close',state='normal');self.save.configure(text='Open Folder',state='normal',command=lambda:self.open_folder(paths[0].parent))
        for child in self.winfo_children():self._freeze(child)
    def _freeze(self,w):
        if isinstance(w,ttk.Entry):w.configure(state='readonly')
        elif w not in (self.cancel_btn,self.save) and isinstance(w,(ttk.Button,ttk.Checkbutton)):w.configure(state='disabled')
        for child in w.winfo_children():self._freeze(child)
    def open_folder(self,folder):
        try:
            if sys.platform=='win32':os.startfile(str(folder))
            else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(folder)])
        except OSError as exc:messagebox.showerror('Open Folder',str(exc),parent=self)
