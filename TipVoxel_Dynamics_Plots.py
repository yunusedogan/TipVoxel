"""Scientific plots and collision-safe export of immutable simulation snapshots."""
from __future__ import annotations
import csv
import json
import math
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.ticker import ScalarFormatter, MaxNLocator, FixedLocator
from matplotlib.offsetbox import TextArea, DrawingArea, HPacker, VPacker, AnnotationBbox
from matplotlib.lines import Line2D
import numpy as np
from TipVoxel_API import MeasurementResult, DiagnosticResult

PLOT_TYPES = ('Probe Response', 'Scanner & Drift', 'Measurement Signals')
PLOT_SLUGS = ('Probe_Response', 'Scanner_Drift', 'Measurement_Signals')
GRAY, BLUE, GREEN, RUST, PURPLE, GOLD = '#62666B', '#106B9F', '#138477', '#A34125', '#7953A2', '#B07C20'

@dataclass(frozen=True)
class Snapshot:
    measurements: tuple
    diagnostics: tuple
    metadata: dict

    @classmethod
    def from_session(cls, session):
        m, d = session.get_history(), session.get_diagnostic_history()
        return cls(m, d, {'software':'TipVoxel 1.1', **session.get_metadata(),
            'bounds':session.get_bounds(), 'instrument_parameters':asdict(session.get_settings()),
            'measurement_count':session.measurement_count, 'total_simulated_time_s':session.elapsed_time_s,
            'noise_applied':False, 'sampling_method':'end-of-dwell', 'initialization_cost_s':0,
            'diagnostics_included':True})


def full_y_limits(ax):
    lo,hi=map(float,ax.dataLim.intervaly)
    if hi>lo:
        pad=.05*(hi-lo);return lo-pad,hi+pad
    floor,relative=getattr(ax,'_tip_constant',(.05,True))
    pad=max(floor,abs(lo)*.01 if relative else 0)
    return lo-pad,lo+pad


def set_sample_markers(fig):
    times=getattr(fig,'_tip_times',np.array([]))
    if not fig.axes:return 0
    lo,hi=fig.axes[0].get_xlim();count=int(np.count_nonzero((times>=lo)&(times<=hi)))
    show=0<count<=30
    for ax in fig.axes:
        for line in ax.lines:
            if getattr(line,'_tip_recorded',False):
                line.set_marker('o' if show else 'None');line.set_markevery(slice(1,None) if show else None)
        for mark in getattr(ax,'_tip_init',[]):mark.set_visible(show and len(times)>0 and lo<=times[0]<=hi)
    return count


def _inline_title(ax,title,series,fontsize):
    ax._tip_title=(title,tuple(series),fontsize)
    title_box=TextArea(title,textprops={'fontsize':fontsize,'fontweight':'medium','fontfamily':'DejaVu Sans'})
    items=[]
    for i,(label,line) in enumerate(series):
        sample=DrawingArea(18,9,0,0)
        stroke=Line2D([0,18],[4.5,4.5],color=line.get_color(),linewidth=line.get_linewidth(),linestyle=line.get_linestyle())
        sample.add_artist(stroke)
        items.extend([sample,TextArea(label+(',' if i<len(series)-1 else ')'),textprops={'fontsize':fontsize-1,'fontfamily':'DejaVu Sans'})])
    if items:items.insert(0,TextArea('(',textprops={'fontsize':fontsize-1}))
    legend=HPacker(children=items,align='center',pad=0,sep=2.5) if items else None
    group=HPacker(children=[title_box,legend] if legend else [title_box],align='center',pad=0,sep=3)
    artist=AnnotationBbox(group,(.5,1),xycoords='axes fraction',xybox=(0,5),boxcoords='offset points',box_alignment=(.5,0),frameon=False,pad=0,annotation_clip=False)
    ax.add_artist(artist);ax._tip_heading=artist;ax._tip_title_box=title_box;ax._tip_legend_box=legend


def layout_figure(fig):
    """Fit inline titles to the actual renderer. Freeze axes during navigation."""
    if not fig.axes:return
    compact=getattr(fig,'_tip_compact',False)
    # Physical margins are in inches, independent of device pixel ratio.
    w,h=fig.get_size_inches()
    if w<2 or h<2:return
    left=min(.20,.84/max(w,1));right=1-min(.05,.16/max(w,1))
    bottom=min(.23,.49/max(h,1));top=1-min(.28,(.43 if compact else .91)/max(h,1))
    fig.subplots_adjust(left=left,right=right,bottom=bottom,top=top,wspace=.24,hspace=(.72 if h<3.2 else .44) if compact else .39)
    renderer=fig.canvas.get_renderer() if hasattr(fig.canvas,'get_renderer') else None
    if renderer is not None:
        wrapped=False
        for ax in fig.axes:
            if not hasattr(ax,'_tip_heading'):continue
            artist=ax._tip_heading;title=ax._tip_title_box;legend=ax._tip_legend_box
            if legend is None:continue
            inline=HPacker(children=[title,legend],align='center',pad=0,sep=3)
            inline.set_figure(fig)
            width=inline.get_window_extent(renderer).width
            if width>ax.bbox.width*.98:
                artist.offsetbox=VPacker(children=[title,legend],align='center',pad=0,sep=1);wrapped=True
            else:artist.offsetbox=inline
            artist.offsetbox.set_figure(fig)
        if wrapped:
            fig.subplots_adjust(top=top-min(.07,.14/max(h,1)),hspace=(.95 if h<3.2 else .70) if compact else .55)


def _export_boxes(fig, renderer):
    from matplotlib.transforms import Bbox
    return [Bbox.union([ax.get_tightbbox(renderer),ax._tip_heading.get_window_extent(renderer)]) for ax in fig.axes]


def layout_export_figure(fig):
    """Measure all annotations at output DPI, retain equal 2x2 axes and exact canvas size."""
    dpi=fig.dpi; W,H=fig.bbox.width,fig.bbox.height
    margin=.20*dpi; gap=.10*dpi; guard=10.0
    fig.canvas.draw();renderer=fig.canvas.get_renderer()
    dataset,summary,footer=fig._tip_export_text
    # Wrap even an unbroken filename at actual rendered width; preserve characters.
    source=dataset.get_text();parts=[];rest=source
    while rest:
        lo,hi=1,len(rest);best=0
        while lo<=hi:
            mid=(lo+hi)//2;dataset.set_text(rest[:mid])
            if dataset.get_window_extent(renderer).width<=W-2*(margin+guard):best=mid;lo=mid+1
            else:hi=mid-1
        if not best:raise ValueError('Dataset name cannot fit the export figure.')
        parts.append(rest[:best]);rest=rest[best:]
    dataset.set_text('\n'.join(parts))
    title=fig._suptitle;title.set_va('top');title.set_y(1-(margin+guard)/H)
    dataset.set_y((title.get_window_extent(renderer).y0-gap/2)/H)
    summary.set_y((dataset.get_window_extent(renderer).y0-gap/2)/H)
    footer.set_y((margin+guard)/H)
    top=summary.get_window_extent(renderer).y0-gap-guard
    bottom=footer.get_window_extent(renderer).y1+gap+guard
    # Expand margins monotonically to avoid tick locator oscillations.
    extras=np.zeros((4,4)) # left, right, bottom, top
    for iteration in range(6):
        fig.canvas.draw();renderer=fig.canvas.get_renderer()
        boxes=_export_boxes(fig,renderer)
        for i,(ax,b) in enumerate(zip(fig.axes,boxes)):
            a=ax.bbox;extras[i]=np.maximum(extras[i],[a.x0-b.x0,b.x1-a.x1,a.y0-b.y0,b.y1-a.y1])
        left=margin+guard+max(extras[0,0],extras[2,0]);right=W-margin-guard-max(extras[1,1],extras[3,1])
        hgap=gap+guard+max(extras[0,1],extras[2,1])+max(extras[1,0],extras[3,0])
        low=bottom+max(extras[2,2],extras[3,2]);high=top-max(extras[0,3],extras[1,3])
        vgap=gap+guard+max(extras[0,2],extras[1,2])+max(extras[2,3],extras[3,3])
        aw=(right-left-hgap)/2;ah=(high-low-vgap)/2
        if aw<1.5*dpi or ah<.8*dpi:raise ValueError('Figure labels cannot fit the fixed export size.')
        fig.subplots_adjust(left=left/W,right=right/W,bottom=low/H,top=high/H,wspace=hgap/aw,hspace=vgap/ah)
        # Re-evaluate heading wrapping for the actual axes width.
        for ax in fig.axes:
            legend=ax._tip_legend_box
            if legend is None:continue
            inline=HPacker(children=[ax._tip_title_box,legend],align='center',pad=0,sep=3);inline.set_figure(fig)
            ax._tip_heading.offsetbox=(VPacker(children=[ax._tip_title_box,legend],align='center',pad=0,sep=1) if inline.get_window_extent(renderer).width>ax.bbox.width*.98 else inline)
            ax._tip_heading.offsetbox.set_figure(fig)
        fig.canvas.draw();renderer=fig.canvas.get_renderer();boxes=_export_boxes(fig,renderer)
        textboxes=[a.get_window_extent(renderer) for a in (title,dataset,summary,footer)]
        inside=all(b.x0>=margin-.01 and b.x1<=W-margin+.01 and b.y0>=margin-.01 and b.y1<=H-margin+.01 for b in boxes+textboxes)
        separated=(all(boxes[i].x1+gap<=boxes[i+1].x0 for i in (0,2)) and
                   all(boxes[i+2].y1+gap<=boxes[i].y0 for i in (0,1)) and
                   max(b.y1 for b in boxes[:2])+gap<=textboxes[2].y0 and
                   min(b.y0 for b in boxes[2:])>=textboxes[3].y1+gap)
        if inside and separated:return
    raise ValueError('Could not fit all plot labels within the fixed PNG size.')


def populate_figure(fig, snapshot, plot_type=PLOT_TYPES[0], *, compact=False):
    """Recorded values only. Titles contain actual line-style samples, not legends."""
    if plot_type not in PLOT_TYPES:raise ValueError('Unknown plot type.')
    fig.clear();fig.set_facecolor('white');fig.set_layout_engine(None);fig._tip_compact=compact
    fig._tip_times=np.array([])
    if snapshot is None or not snapshot.measurements:
        fig.text(.5,.5,'Start a run to view measurement plots.',ha='center',va='center',fontsize=12,color=GRAY)
        return fig
    m,d=snapshot.measurements,snapshot.diagnostics
    if len(m)!=len(d) or any(a.measurement_index!=b.measurement_index or a.time_s!=b.time_s for a,b in zip(m,d)):
        raise ValueError('Measurement and diagnostic histories do not align.')
    scale=1000 if m[-1].time_s<=1 else 1
    time=np.array([a.time_s*scale for a in m]);fig._tip_times=time;unit='ms' if scale==1000 else 's'
    ax=list(fig.subplots(2,2,sharex=True).flat)
    for a in ax:a._tip_init=[]
    def line(a,rows,field,label,color,ls='-',step=False,factor=1):
        v=[getattr(r,field)*factor for r in rows]
        l,=a.plot(time,v,color=color,lw=1.5 if ls=='--' else 1.8,ls=ls,label=label,drawstyle='steps-pre' if step else 'default',markersize=3.5)
        l._tip_recorded=not step;l._tip_step=step
        if not step:
            # A separate collection avoids inserting fake time-series lines.
            a._tip_init.append(a.scatter([time[0]],[v[0]],s=15,facecolors='white',edgecolors=color,zorder=5,visible=False))
        return l
    def reference(a,value,label):
        l=a.axhline(value,color=GRAY,lw=1.5,ls='--',label=label);l._tip_reference=True;return l
    def position(a,k):
        target=line(a,m,f'command_{k}_a','Target',GRAY,'--',True)
        if k=='z':
            drift=any(r.actual_z_a!=r.stage_z_a for r in d)
            stage=line(a,d,'stage_z_a','Before drift' if drift else 'Actual',BLUE)
            series=[('Target',target),('Before drift' if drift else 'Actual',stage)]
            if drift:series.append(('Actual',line(a,d,'actual_z_a','Actual',GREEN,':')))
        else:series=[('Target',target),('Actual',line(a,d,f'actual_{k}_a','Actual',GREEN))]
        # Only constant target and matching constant actual are geometrically identical.
        if len(series)==2 and np.all(target.get_ydata()==target.get_ydata()[0]) and np.array_equal(target.get_ydata(),series[1][1].get_ydata()):
            target.remove()
            return (f'{k.upper()} position (Target = Actual)',[])
        return (f'{k.upper()} position',series)
    def frequency(a):
        return ('Frequency shift',[('Equilibrium (map)',line(a,d,'equilibrium_shift_hz','Equilibrium (map)',GRAY,'--')),('PLL readout',line(a,m,'frequency_shift_hz','PLL readout',RUST))])
    if plot_type==PLOT_TYPES[0]:
        labels=[(*position(ax[0],'z'),'Relative Z (Å)',(.05,True)),(*frequency(ax[1]),'Δf (Hz)',(.05,True))]
        r=reference(ax[2],snapshot.metadata['instrument_parameters']['reference_amplitude_pm'],'Reference');l=line(ax[2],m,'amplitude_pm','Simulated',BLUE)
        labels.append(('Oscillation amplitude',[('Reference',r),('Simulated',l)],'Amplitude (pm)',(.01,False)))
        reference(ax[3],0,'Zero phase');line(ax[3],m,'phase_error_rad','PLL phase error',RUST,factor=180/math.pi)
        labels.append(('PLL phase error',[],'Phase (°)',(.05,True)))
    elif plot_type==PLOT_TYPES[1]:
        labels=[(*position(a,k),('Relative Z' if k=='z' else k.upper())+' (Å)',(.05,True)) for a,k in zip(ax,'xyz')]
        groups=[]
        for k,c,ls in zip('xyz',(BLUE,GREEN,RUST),('-','--','-.')):
            values=np.array([getattr(r,f'drift_{k}_a') for r in d])
            group=next((g for g in groups if np.array_equal(g[3],values)),None)
            if group is None:groups.append([k,c,ls,values])
            else:group[0]+=k
        same=len(groups)==1
        series=[]
        for keys,color,ls,values in groups:
            label=' = '.join(keys.upper())
            l=line(ax[3],d,f'drift_{keys[0]}_a',label,GRAY if same else color,ls)
            series.append((label,l))
        title='Drift displacement'
        if same:title+=' (X = Y = Z'+(' = 0' if np.all(groups[0][3]==0) else '')+')'
        labels.append((title,[] if same else series,'Displacement (Å)',(.05,True)))
    else:
        line(ax[0],m,'current_na','Current at actual position',PURPLE)
        line(ax[2],m,'resonance_readout_hz','PLL frequency readout',RUST)
        reference(ax[3],0,'Zero error');line(ax[3],d,'pll_tracking_error_hz','PLL tracking error',GOLD)
        labels=[('Tunneling current (map value)',[],'Current (nA)',(.001,True)),(*frequency(ax[1]),'Δf (Hz)',(.05,True)),('PLL frequency readout',[],'Frequency (Hz)',(.05,False)),('PLL tracking error',[],'Error (Hz)',(.001,True))]
    panel_size,axis_size,tick_size=(9,9,8) if compact else (12,11,10)
    for i,(a,(title,series,ylabel,constant)) in enumerate(zip(ax,labels)):
        _inline_title(a,title,series,panel_size);a._tip_constant=constant
        a.set_ylabel(ylabel,fontsize=axis_size);a.tick_params(labelsize=tick_size,labelbottom=True)
        a.grid(alpha=.18,color='#9CA3AF',lw=.65);a.set_axisbelow(True);a.spines[['top','right']].set_visible(False)
        fmt=ScalarFormatter(useOffset=False);fmt.set_powerlimits((-4,7));a.yaxis.set_major_formatter(fmt)
        a.xaxis.set_major_locator(MaxNLocator(nbins=5,steps=[1,2,2.5,5,10]));a.yaxis.set_major_locator(MaxNLocator(nbins=4 if compact else 5))
        y=full_y_limits(a);a.set_ylim(y)
        if a.dataLim.y0==a.dataLim.y1:
            a._tip_constant_center=float(a.dataLim.y0);a.yaxis.set_major_locator(FixedLocator(np.linspace(*y,5)))
        if i>=2:a.set_xlabel(f'Elapsed time ({unit})',fontsize=axis_size)
    span=time[-1]-time[0];ax[0].set_xlim(time[0]-.02*span,time[-1]+.02*span) if span>0 else ax[0].set_xlim(0,1)
    if not compact:
        title='TipVoxel 1.1 | '+('Z-Step Demo — ' if 'demo' in snapshot.metadata else '')+plot_type
        fig.suptitle(title,fontsize=16,fontweight='medium',fontfamily='DejaVu Sans')
        dataset=str(snapshot.metadata.get('dataset_filename','—'))
        summary=f'{len(m)-1:,} measurements · {len(m):,} records · {time[-1]:.6g} {unit}'
        footer=('Equilibrium initialization only; no measurement dwell.' if len(m)==1 else
                'Open markers: initialization. Filled markers: recorded measurements. Lines are visual guides.' if len(m)<=30 else
                'Lines connect recorded samples for visualization only.')
        fig._tip_export_text=(fig.text(.5,.94,dataset,ha='center',va='top',fontsize=11,fontfamily='DejaVu Sans',color='#505050'),
            fig.text(.5,.91,summary,ha='center',va='top',fontsize=10,fontfamily='DejaVu Sans',color='#505050'),
            fig.text(.5,.02,footer,ha='center',va='bottom',fontsize=9,fontfamily='DejaVu Sans',color='#505050'))
    set_sample_markers(fig);layout_figure(fig)
    return fig


def export_snapshot(snapshot, path, *, mode='all', plot_type=PLOT_TYPES[0]):
    """Exclusive output creation. On failure remove only files created here."""
    if mode not in ('history','plot','all'):raise ValueError('Unknown export mode.')
    if not snapshot.measurements:raise ValueError('No simulation records to export.')
    path=Path(path).expanduser().resolve()
    if mode=='plot':
        if path.suffix.lower()!='.png':raise ValueError('Choose a .png filename.')
        targets=[path]
    else:
        if path.suffix.lower()!='.csv':raise ValueError('Choose a .csv filename.')
        targets=[path,path.with_suffix('.json')]
        if mode=='all':targets.append(path.with_name(path.stem+'_'+PLOT_SLUGS[PLOT_TYPES.index(plot_type)]+'.png'))
    plan=[]
    if mode!='plot':plan.extend([('csv',targets[0]),('json',targets[1])])
    if mode!='history':plan.append((plot_type,targets[-1]))
    return write_snapshot_files(snapshot,plan)


def write_snapshot_files(snapshot,plan):
    """Shared exclusive-write transaction for legacy and selectable exports."""
    if not snapshot.measurements:raise ValueError('No simulation records to export.')
    if len(snapshot.measurements)!=len(snapshot.diagnostics) or any(m.measurement_index!=d.measurement_index or m.time_s!=d.time_s for m,d in zip(snapshot.measurements,snapshot.diagnostics)):
        raise ValueError('Measurement and diagnostic histories do not align.')
    plan=tuple(plan)
    if not plan:raise ValueError('Select at least one output.')
    if len({p for _,p in plan})!=len(plan):raise ValueError('Duplicate output paths.')
    if any(p.exists() for _,p in plan):raise FileExistsError('An output file already exists; choose a new name.')
    created=[]
    try:
        for kind,path in plan:
            if kind=='csv':
                keys=[f.name for f in fields(MeasurementResult)]
                extra=[f.name for f in fields(DiagnosticResult) if f.name not in keys]
                with path.open('x',encoding='utf-8',newline='') as f:
                    created.append(path);w=csv.DictWriter(f,fieldnames=keys+extra);w.writeheader()
                    for m,d in zip(snapshot.measurements,snapshot.diagnostics):
                        row=asdict(m);row.update({k:getattr(d,k) for k in extra});w.writerow(row)
            elif kind=='json':
                with path.open('x',encoding='utf-8') as f:
                    created.append(path);json.dump(snapshot.metadata,f,indent=2,allow_nan=False);f.write('\n')
            else:
                fig=Figure(figsize=(12,8),dpi=300);FigureCanvasAgg(fig)
                try:
                    populate_figure(fig,snapshot,kind)
                    layout_export_figure(fig)
                    with path.open('xb') as f:
                        created.append(path);fig.savefig(f,format='png',dpi=300,facecolor='white',metadata={'Software':'TipVoxel 1.1','Description':json.dumps(dict(snapshot.metadata,plot_type=kind),allow_nan=False)})
                finally:fig.clear()
    except BaseException:
        for path in created:path.unlink(missing_ok=True)
        raise
    return tuple(p for _,p in plan)


def export_directory(dataset):
    path=Path(dataset).resolve().parent/'TipVoxel_1_1_exports'/'Probe_Dynamics'
    path.mkdir(parents=True,exist_ok=True)
    return path
