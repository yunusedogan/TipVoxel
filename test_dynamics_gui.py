"""Native Tk smoke test. Requires a display (Linux: xvfb-run -a)."""
import csv, tempfile, traceback, time
from pathlib import Path
from unittest.mock import patch
from PIL import ImageGrab
import os
from types import SimpleNamespace
from matplotlib.backend_bases import MouseEvent
from TipVoxel_1_1 import launch_gui
from TipVoxel_API import Simulator
from test_probe_dynamics import fixture
from test_window_geometry_gui import wait_popup

def run():
    with tempfile.TemporaryDirectory() as folder:
        path=fixture(Path(folder)/'data.h5');other=fixture(Path(folder)/'other.h5',False)
        out=Path(folder)/'history.csv';errors=[]
        def hook(app):
            p=app.dynamics_frame;app._set_mode('Probe Dynamics')
            def wait():
                deadline=time.monotonic()+15
                while p.busy:
                    app.root.update();time.sleep(.01)
                    if time.monotonic()>deadline:raise RuntimeError('Dynamics worker timeout')
                app.root.update()
            try:
                wait();assert p.start_btn['text']=='Start Run' and 'Start Run' in p.guidance.get()
                assert 'Dataset ranges' in p.bounds_text.get() and len(p._setting_entries)==7
                assert all(e.winfo_ismapped() for e in p._setting_entries)
                for k,v in zip('xyz',(10,10,1)):p.initial[k].set(str(v))
                p.reset();wait();assert p.ready,p.status.get();assert p.start_btn['text']=='Reset Run' and 'Move & Measure' in p.guidance.get()
                for k,v in zip('xyz',(10,10,3)):p.target[k].set(str(v))
                p.measure();wait();assert p.result_vars['Measurements'].get()=='1',p.status.get()
                with Simulator(path) as s:
                    s.reset(10,10,1);r=s.measure(10,10,3,.05)
                    assert abs(float(p.result_vars['PLL Δf (Hz)'].get())-r.frequency_shift_hz)<1e-7
                p.hold();wait();assert p.result_vars['Measurements'].get()=='2';assert 'Continue measuring' in p.guidance.get()
                app._set_mode('Point Query');app._set_mode('Image Viewer');app._set_mode('Probe Dynamics')
                assert p.result_vars['Measurements'].get()=='2'
                p.target['z'].set('999');p.measure();wait();assert p.status.get().startswith('Error:');assert p.result_vars['Measurements'].get()=='2'
                # View all three plot types using the same recorded history.
                p.notebook.select(p.plots);app.root.update()
                for plot in ('Probe Response','Scanner & Drift','Measurement Signals'):
                    p.plot_type.set(plot);p._refresh_plot(force=True);app.root.update();assert len(p.figure.axes)==4
                assert 'Target X (Å)' in p.tree['columns']
                p.plot_type.set('Probe Response');p._refresh_plot(force=True);app.root.update()
                if os.environ.get('TIPVOXEL_CAPTURE_GUI'):
                    p.target['z'].set('3');p.status.set('Ready.');app.root.update()
                    ImageGrab.grab().save(os.environ['TIPVOXEL_CAPTURE_GUI'])
                # Actual mouse-wheel event, zoom across linked time axes, and preservation.
                ctrl=p.plot_canvas._tipvoxel_controls;ax=p.figure.axes[0];p.plot_canvas.draw()
                def wheel(c,a,step=1):
                    event=MouseEvent('scroll_event',c,a.bbox.x0+a.bbox.width*.5,a.bbox.y0+a.bbox.height*.5,step=step)
                    c.callbacks.process('scroll_event',event)
                wheel(p.plot_canvas,ax);assert ctrl._changed();limits=ax.get_xlim(),ax.get_ylim();before_view=p._snapshot()
                p.notebook.select(0);app.root.update();p.notebook.select(p.plots);app.root.update();assert (ax.get_xlim(),ax.get_ylim())==limits
                app._set_mode('Image Viewer');app.root.update();app._set_mode('Probe Dynamics');app.root.update();assert (ax.get_xlim(),ax.get_ylim())==limits
                p.measure();wait();assert (ax.get_xlim(),ax.get_ylim())==limits and p._snapshot()==before_view
                # Enter in a settings entry must not record a measurement.
                with patch.object(p,'measure') as measure:
                    p.handle_enter(SimpleNamespace(widget=p._setting_entries[0]));measure.assert_not_called()
                with patch('TipVoxel_Dynamics_GUI.messagebox.askokcancel',return_value=False):p.reset()
                assert p._snapshot()==before_view and (ax.get_xlim(),ax.get_ylim())==limits
                # Cancel save dialog: no files or state changes; verify default directory.
                p.export();app.root.update()
                from TipVoxel_Dynamics_Export import ExportDialog
                dialog=next(w for w in p.winfo_children() if isinstance(w,ExportDialog));wait_popup(app.root,dialog);assert Path(dialog.folder.get())==Path(folder)/'TipVoxel_1_1_exports'/'Probe_Dynamics'
                assert 'Export 3 Files'==dialog.save['text'];dialog.select_all(True);assert dialog.save['text']=='Export 5 Files';dialog.close();assert not Path(folder,'TipVoxel_1_1_exports').exists()
                p.export(Path(folder)/'bundle.csv',mode='all');assert (Path(folder)/'bundle_Probe_Response.png').exists()
                p.export(Path(folder)/'plot.png',mode='plot');assert (Path(folder)/'plot.png').exists();assert (ax.get_xlim(),ax.get_ylim())==limits and p._snapshot()==before_view
                # Plot-type state and independent full-size snapshot.
                p.plot_type.set('Scanner & Drift');p._refresh_plot(True);app.root.update();p.plot_type.set('Probe Response');p._refresh_plot(True);app.root.update()
                ax=p.figure.axes[0];assert all(abs(a-b)<1e-9 for a,b in zip(ax.get_xlim(),limits[0]))
                p.open_full_plot();app.root.update();wait_popup(app.root,p._full_window);assert p._full_window is not None;p._full_window.event_generate('<<Close>>');p._full_window.destroy();p._full_window=None
                # Demo must neither reset nor advance the active session.
                before=p._snapshot();p.open_demo();app.root.update();wait_popup(app.root,p._demo_window);p._demo_vars[-2].set('12');p._demo_vars[-1].set('3');p._run_demo();wait()
                assert p._demo_snapshot is not None,p._demo_status.get();assert len(p._demo_snapshot.measurements)==5
                assert p._snapshot()==before;assert len(p._demo_fig.axes)==4
                p._demo_canvas.draw();dw=p._demo_canvas.get_tk_widget();assert abs(p._demo_fig.bbox.width-dw.winfo_width())<1.1
                old_demo=p._demo_snapshot;p._demo_vars[-2].set('30');assert 'Inputs changed' in p._demo_status.get();assert p._demo_snapshot==old_demo
                p._save_snapshot(p._demo_snapshot,Path(folder)/'old_demo.csv','all','Probe Response',p._demo_window,False)
                import json
                assert json.loads((Path(folder)/'old_demo.json').read_text(encoding='utf-8'))['demo']['duration_ms']==12
                wheel(p._demo_canvas,p._demo_fig.axes[0]);assert p._demo_canvas._tipvoxel_controls._changed();p._demo_canvas._tipvoxel_controls.reset()
                assert p._snapshot()==before
                p._demo_vars[-2].set('1000');p._demo_vars[-1].set('1');p._run_demo();p._demo_cancel.set();wait()
                assert p._demo_snapshot==old_demo and 'cancel' in p._demo_status.get().lower();assert p._snapshot()==before
                p._demo_vars[-2].set('1000');p._run_demo();p._close_demo();wait();assert p._demo_window is None and p._snapshot()==before
                p.settings['q'].set('4000');assert str(p.move_btn['state'])=='disabled' 
                p.export(out);wait();assert out.exists() and out.with_suffix('.json').exists()
                with out.open() as f:assert len(list(csv.DictReader(f)))==3
                with patch('TipVoxel_Dynamics_GUI.messagebox.askokcancel',return_value=True):p.reset()
                wait();assert p.ready and p.result_vars['Measurements'].get()=='0'
                with patch('tkinter.messagebox.askokcancel',return_value=True):app.load_file(other)
                wait();assert not p.ready
                assert str(p.start_btn['state'])=='disabled' and p.status.get().startswith('Dynamics unavailable:')
                assert not p.figure.axes and p._snapshot() is None
                p.reset();wait();assert not p.ready
                app._set_mode('Image Viewer');assert app.path==other
                print('PASS: Dynamics GUI reset/move/hold, API consistency, mode switch, rollback, settings, all three plots, default export path, export cancellation, PNG/bundle, independent demo, demo cancellation/close, linked zoom, viewport preservation, guided workflow, reset cancellation, stale demo export, keyboard safety, dataset change, missing metadata.')
            except BaseException:errors.append(traceback.format_exc())
            finally:app.close()
        launch_gui(initial_file=path,_test_hook=hook)
        if errors:raise RuntimeError('\n'.join(errors))

if __name__=='__main__':run()
