"""Real Tk popup acceptance on the current display; optional Windows monitor sweep."""
from pathlib import Path
import tempfile,time,traceback,sys,platform
from TipVoxel_1_1 import launch_gui
from TipVoxel_Dynamics_Export import ExportDialog
from test_probe_dynamics import fixture
from TipVoxel_Window_Geometry import _contains, _near_rect, _absolute_geometry, _scale_and_frame, _DpiRestoreError
from spanning_test_geometry import (SetupError, AutomationAbort, expected_target, shared_edge,
    monitor_signature, check_baseline, establish_span)


def _dwm_visible_frame(hwnd):
    """Independent physical visible-frame check; optional on remote desktops."""
    import ctypes as c
    from ctypes import wintypes as w
    try:
        dwm=c.WinDLL('dwmapi');fn=dwm.DwmGetWindowAttribute
        fn.argtypes=[w.HWND,w.DWORD,c.c_void_p,w.DWORD];fn.restype=c.c_long
        rect=w.RECT()
        if fn(hwnd,9,c.byref(rect),c.sizeof(rect))==0:  # DWMWA_EXTENDED_FRAME_BOUNDS
            result=rect.left,rect.top,rect.right,rect.bottom
            if result[2]>result[0] and result[3]>result[1]:return result
    except (OSError,AttributeError):pass
    return None


def wait_popup(root,window):
    """Test-only event pumping; production never calls update() to settle."""
    end=time.monotonic()+3
    while getattr(window,'_tipvoxel_placement',{}).get('status')=='native_pending':
        root.update();time.sleep(.01)
        if time.monotonic()>end:raise RuntimeError('Popup lifecycle timeout')
    root.update()


def run(all_monitors=False, report=None, progress=None, drag_request=None):
    report={} if report is None else report
    report.update(platform=platform.platform(),python=sys.version,cases=[])
    if all_monitors and sys.platform!='win32':raise RuntimeError('Native monitor sweep requires Windows')
    with tempfile.TemporaryDirectory() as tmp:
        path=fixture(Path(tmp)/'data.h5');errors=[]
        def hook(app):
            p=app.dynamics_frame;root=app.root
            report['tk']=str(root.tk.call('info','patchlevel'))
            report['tk_scaling']=float(root.tk.call('tk','scaling'))
            api=None;case=None
            def pump(seconds):
                end=time.monotonic()+seconds
                while time.monotonic()<end:
                    root.update();time.sleep(.01)
                root.update()
            def wait():
                end=time.monotonic()+30
                while p.busy:
                    root.update();time.sleep(.01)
                    if time.monotonic()>end:raise RuntimeError('Worker timeout')
                root.update()
            def check_topology():
                if api and monitor_signature(api.monitors())!=monitor_signature(report['monitors']):
                    raise AutomationAbort('Monitor configuration changed during acceptance')
            def parent_state():
                check_topology()
                return dict(api.state(root),window_state=root.state(),sample_monotonic=time.monotonic())
            def parent_checkpoint():
                setup=case.get('spanning_setup',{})
                if not setup.get('accepted'):return None
                state=parent_state();check_baseline(state,setup,report['monitors']);return state
            def target(parent):
                root.update()
                if not api:return None
                check_topology()
                state=parent_checkpoint() if parent is root else None
                if state is None:state=api.state(parent.winfo_toplevel())
                return expected_target(state,report['monitors'])
            def inside(window,expected,label):
                obs={'name':label,'title':window.title(),'expected_parent':expected,'samples':[]}
                case['observations'].append(obs)
                wait_popup(root,window)
                started=time.monotonic()
                obs['placement']=getattr(window,'_tipvoxel_placement',None)
                checkpoints=(0,.5,1.) if api else (0,)
                failures=[]
                for seconds in checkpoints:
                    pump(max(0,started+seconds-time.monotonic()))
                    sample=dict(checkpoint_s=seconds,elapsed_s=time.monotonic()-started,tk_geometry=window.winfo_geometry())
                    obs['samples'].append(sample)
                    try:
                        if api:
                            check_topology();current=api.state(window);visible=_dwm_visible_frame(current['hwnd'])
                            parent_now=parent_checkpoint()
                            if parent_now is not None:sample['parent']=parent_now
                            sample.update(actual=current,dwm_visible_frame=visible)
                            assert current['monitor']==expected['monitor'],'Wrong target monitor'
                            assert _contains(expected['work'],current['outer']),'Native rectangle outside work area'
                            if visible is not None:assert _contains(expected['work'],visible),'DWM visible frame outside work area'
                            assert api.u.AreDpiAwarenessContextsEqual(current['thread_context'],expected['thread_context']),'DPI context changed'
                            assert obs['placement']['status']=='native_verified',obs['placement']['status']
                            assert obs['placement']['target']['monitor']==expected['monitor'],'Placement target differs'
                            life=getattr(window,'_tipvoxel_lifecycle',None)
                            assert life is not None and not life.active and life.pending is None,'Startup callback still active'
                            assert min(current['tk_size'])>0,'Invalid client dimensions'
                            if current['logical_matches_context']:
                                lc=current['logical_content'];logical_size=(lc[2]-lc[0],lc[3]-lc[1])
                                assert max(abs(a-b) for a,b in zip(logical_size,current['tk_size']))<=2,'Logical/Tk size mismatch'
                            last=obs['placement']['attempts'][-1]
                            assert _near_rect(current['outer'],last['requested'],last['scale']),'Final geometry changed after startup'
                        else:
                            x,y=window.winfo_rootx(),window.winfo_rooty();w,h=window.winfo_width(),window.winfo_height()
                            assert x>=0 and y>=0 and x+w<=window.winfo_screenwidth() and y+h<=window.winfo_screenheight(),(x,y,w,h)
                    except (AutomationAbort,_DpiRestoreError):raise
                    except Exception:
                        sample['error']=traceback.format_exc();failures.append(sample['error'])
                if failures:obs['pass']=False;raise AssertionError("Popup checks failed: "+"; ".join(f.splitlines()[-1] for f in failures))
                parent_now=parent_checkpoint()
                if parent_now is not None:obs['parent_after']=parent_now
                obs['pass']=True
                print(label,window.winfo_geometry(),flush=True)
            def accessible(widget,window):
                root.update();assert widget.winfo_ismapped()
                x,y=widget.winfo_rootx()-window.winfo_rootx(),widget.winfo_rooty()-window.winfo_rooty()
                assert x>=0 and y>=0 and x+widget.winfo_width()<=window.winfo_width() and y+widget.winfo_height()<=window.winfo_height(),(str(widget),x,y,widget.winfo_width(),widget.winfo_height(),window.winfo_geometry())
            def move_to(window,monitor,preferred):
                # Setup only. The expected target is captured independently of
                # the production popup placer. Ensure the parent stays there.
                root.update();state=api.state(window);l,t,r,b=monitor['work']
                width=min(preferred[0],r-l-32);height=min(preferred[1],b-t-32)
                rect=(l+(r-l-width)//2,t+(b-t-height)//2,width,height)
                api.move(state['hwnd'],rect);root.update()
                state=api.state(window)
                if state['monitor']!=monitor['monitor']:
                    api.move(state['hwnd'],rect);root.update_idletasks();state=api.state(window)
                if state['monitor']==monitor['monitor']:
                    # Synchronize the TEST parent, not the popup under test.
                    logical=state['logical_content'];size=(logical[2]-logical[0],logical[3]-logical[1])
                    x,y=state['logical_outer'][:2]
                    window.geometry(_absolute_geometry(size,(x,y)))
                pump(.15);state=api.state(window)
                assert state['monitor']==monitor['monitor'],('Test parent setup failed',state,monitor)
                return state
            def arrange(monitor,maximized):
                root.state('normal');root.update()
                move_to(root,monitor,(1400,850))
                if maximized:root.state('zoomed');pump(.15)
                assert api.state(root)['monitor']==monitor['monitor'],'Main parent setup failed'
            def descendant_windows(widget):
                import tkinter as tk
                for child in widget.winfo_children():
                    if isinstance(child,tk.Toplevel):yield child
                    yield from descendant_windows(child)
            def cleanup():
                # Close nested dialogs first and restore any previous grab.
                for child in reversed(list(descendant_windows(root))):
                    if not child.winfo_exists():continue
                    if isinstance(child,ExportDialog):child.close()
                if p._demo_window is not None:
                    if p.busy:p._cancel_demo();wait()
                    p._close_demo()
                if p._full_window is not None:
                    if p._full_window.winfo_exists():p._full_window.destroy()
                    p._full_window=None
                root.update()
                grab=root.grab_current()
                if grab is not None:grab.grab_release()
            def scenario(label,fn,setup=None):
                nonlocal case
                case={'name':label,'status':'running','observations':[]};report['cases'].append(case)
                if progress:progress('case_start',report)
                try:
                    if setup:
                        try:setup()
                        except (AutomationAbort,_DpiRestoreError):raise
                        except Exception as exc:raise SetupError(str(exc)) from exc
                    fn();case.update(status='pass',**{'pass':True})
                except (AutomationAbort,_DpiRestoreError):
                    case.update(status='aborted',**{'pass':False},error=traceback.format_exc());raise
                except SetupError:
                    case.update(status='setup_fail',**{'pass':False},error=traceback.format_exc());errors.append(label+': '+case['error'])
                    print('SETUP_FAIL:',label,flush=True)
                except Exception:
                    case.update(status='fail',**{'pass':False},error=traceback.format_exc());errors.append(label+': '+case['error'])
                    print('FAIL:',label,flush=True)
                finally:
                    try:
                        cleanup()
                        if case['status']=='pass':
                            state=parent_checkpoint()
                            if state is not None:case['parent_after_cleanup']=state
                    except (AutomationAbort,_DpiRestoreError):
                        case.update(status='aborted',**{'pass':False},error=traceback.format_exc());raise
                    except Exception:
                        case['cleanup_error']=traceback.format_exc();case.update(status='fail',**{'pass':False});errors.append(label+' cleanup: '+case['cleanup_error'])
                    finally:
                        if progress:progress('case_complete',report)
            def plot(check=True):
                from TipVoxel_Plot_Controls import PlotControls
                def descendants(w):
                    for child in w.winfo_children():yield child;yield from descendants(child)
                p.notebook.select(p.plots);root.update();p._refresh_plot(True);root.update()
                ctrl=p.plot_canvas._tipvoxel_controls;ax=p.figure.axes[0];ax.set_xlim(25,75);ctrl.fit_y();view=ctrl.snapshot_view()
                expected=target(root);p.open_full_plot();win=p._full_window
                if check:inside(win,expected,'Plot')
                else:wait_popup(root,win)
                full=next(w for w in descendants(win) if isinstance(w,PlotControls));assert full.snapshot_view()==view
                return win,full,view
            def plot_export(destination=None):
                win,full,view=plot()
                if destination:
                    move_to(win,destination,(900,700));full.fit_y();root.update()
                    assert full.snapshot_view()['x']==view['x']
                    assert not win._tipvoxel_lifecycle.active
                expected=target(win);dialog=ExportDialog(win,p._snapshot(),path,'Probe Response')
                inside(dialog,expected,'Plot Export');accessible(dialog.save,dialog);accessible(dialog.cancel_btn,dialog);assert dialog.grab_current()==dialog
                dialog.close()
            def demo(export=False):
                snapshot=p._snapshot();expected=target(root);p.open_demo();win=p._demo_window
                inside(win,expected,'Demo');accessible(p._demo_run,win);accessible(p._demo_save,win);assert win.grab_current()==win
                p._demo_vars[-2].set('12');p._demo_vars[-1].set('3');p._run_demo();wait()
                assert p._demo_snapshot is not None and len(p._demo_snapshot.measurements)==5
                assert p._snapshot()==snapshot
                if export:
                    expected=target(win);p._export_demo();root.update()
                    dialog=next(w for w in win.winfo_children() if isinstance(w,ExportDialog))
                    inside(dialog,expected,'Demo Export');accessible(dialog.save,dialog);assert dialog.grab_current()==dialog
                    dialog.close();assert win.grab_current()==win
                assert p._snapshot()==snapshot
            def main_export():
                expected=target(root);p.export();root.update()
                dialog=next(w for w in p.winfo_children() if isinstance(w,ExportDialog));inside(dialog,expected,'Main Export')
                accessible(dialog.save,dialog);accessible(dialog.cancel_btn,dialog);assert dialog.grab_current()==dialog;dialog.close()
            def spanning(first,second):
                setup={'first':first,'second':second,'attempts':[],'accepted':False};case['spanning_setup']=setup
                if second is None or shared_edge(first,second) is None:
                    raise SetupError('No adjacent monitor for spanning coverage')
                deadline=time.monotonic()+30
                def measure(end):
                    stop=min(end,time.monotonic()+3);samples=[]
                    while time.monotonic()<stop:
                        pump(.1);samples.append(parent_state());samples=samples[-3:]
                        if len(samples)==3 and all(s['window_state']==samples[-1]['window_state'] and s['tk_size']==samples[-1]['tk_size'] and s['hwnd']==samples[-1]['hwnd'] for s in samples) and all(max(v)-min(v)<=4 for v in zip(*(s['outer'] for s in samples))):
                            if time.monotonic()>end:raise SetupError('Spanning setup deadline exceeded')
                            return samples
                    raise SetupError('Parent did not settle in the allowed time')
                def initialize():
                    arrange(first,False)
                    initial=api.state(root);scale,frame=_scale_and_frame(initial)
                    l,t,r,b=first['work'];minimum=root.minsize()
                    size=tuple(max(m,min(p,int((available-64-f)/k))) for m,p,available,f,k in zip(minimum,(1200,800),(r-l,b-t),frame,scale))
                    root.geometry(f'{size[0]}x{size[1]}');pump(.15)
                    current=api.state(root);w,h=(current['outer'][i+2]-current['outer'][i] for i in (0,1))
                    if w>r-l or h>b-t:raise SetupError('Legal parent size does not fit target work area')
                    api.move_position(current['hwnd'],l+(r-l-w)//2,t+(b-t-h)//2);pump(.2)
                    before=api.state(root)
                    if _contains(first['work'],before['outer']) and before.get('logical_matches_context'):
                        root.geometry(_absolute_geometry(before['tk_size'],before['logical_outer'][:2]));pump(.15)
                    samples=measure(deadline);before=samples[-1]
                    if not all(_contains(first['work'],s['outer']) and s['window_state']=='normal' for s in samples) or any(max(v)-min(v)>4 for v in zip(*(s['outer'] for s in samples))):
                        raise SetupError('Initial parent is not stable and contained')
                    return before
                def move(state,xy):
                    check_topology();api.move_position(state['hwnd'],*xy);pump(.2)
                def drag(state,xy,end):
                    if drag_request is None:return {'status':'fail','error':'Input helper available only via Windows acceptance CLI'}
                    # Test-only activation; no foreground-lock bypass or global settings.
                    root.lift();root.focus_set();root.update()
                    return drag_request(dict(hwnd=state['hwnd'],state=state,position=xy,monitors=report['monitors'],deadline=end),pump)
                initial=initialize()
                establish_span(setup,report['monitors'],initial,measure,move,drag,initialize,time.monotonic,deadline)
            try:
                if sys.platform=='win32':
                    from TipVoxel_Window_Geometry import _Windows
                    api=_Windows();report['monitors']=api.monitors()
                else:
                    root.geometry(f'{min(1600,root.winfo_screenwidth()-20)}x{min(850,root.winfo_screenheight()-60)}+0+0')
                app._set_mode('Probe Dynamics');wait()
                for k,v in zip('xyz',(10,10,1)):p.initial[k].set(str(v))
                p.reset();wait()
                for k,v in zip('xyz',(10,10,3)):p.target[k].set(str(v))
                p.measure();wait();p.hold();wait()
                if all_monitors:
                    monitors=report['monitors'];report['mixed_monitor_coverage']=len(monitors)>1
                    for i,monitor in enumerate(monitors):
                        for maximized in (False,True):
                            prefix=f'Monitor {i+1} '+('maximized' if maximized else 'restored')
                            setup=lambda:arrange(monitor,maximized)
                            for label,fn in [('Plot',plot),('Demo',demo),('Main Export',main_export),('Plot Export',plot_export),('Demo Export',lambda:demo(True))]:
                                scenario(prefix+' / '+label,fn,setup)
                        other=next((m for m in monitors if m['monitor']!=monitor['monitor']),None)
                        if other:
                            scenario(f'Monitor {i+1} / moved Plot Export',lambda:plot_export(other),lambda:arrange(monitor,False))
                            neighbor=next((m for m in monitors if m['monitor']!=monitor['monitor'] and shared_edge(monitor,m)),None)
                            for label,fn in [('Plot',plot),('Demo',demo),('Main Export',main_export)]:
                                scenario(f'Monitor {i+1} / spanning parent / '+label,fn,lambda:spanning(monitor,neighbor))
                else:
                    for label,fn in [('Plot',plot),('Demo',demo),('Main Export',main_export),('Plot Export',plot_export),('Demo Export',lambda:demo(True))]:scenario('Current monitor / '+label,fn)
                report['summary']={'total':len(report['cases']),'passed':sum(c['status']=='pass' for c in report['cases']),'failed':sum(c['status']=='fail' for c in report['cases']),'setup_failed':sum(c['status']=='setup_fail' for c in report['cases'])}
                if all_monitors:
                    covered={c['spanning_setup']['expected_monitor'] for c in report['cases'] if c.get('spanning_setup',{}).get('accepted') and c['status']=='pass'}
                    report['spanning_coverage']=sorted(covered)
                    report['missing_spanning_coverage']=[m['monitor'] for m in report['monitors'] if m['monitor'] not in covered]
                    if len(report['monitors'])>1 and report['missing_spanning_coverage']:errors.append('Missing spanning monitor coverage')
                    if len(report['monitors'])==1:report['spanning_status']='skipped: single monitor'
                report['status']='fail' if errors else 'pass'
                print('Popup acceptance:',report['summary'],flush=True)
            except (AutomationAbort,_DpiRestoreError):
                errors.append(traceback.format_exc());report.update(status='aborted',error=errors[-1])
            except BaseException:
                errors.append(traceback.format_exc());report.update(status='fail',error=errors[-1])
            finally:app.close()
        launch_gui(initial_file=path,_test_hook=hook)
        if errors:raise RuntimeError('\n'.join(errors))
        if report.get('status')!='pass':raise RuntimeError('GUI test did not complete')
    return report
if __name__=='__main__':run()
