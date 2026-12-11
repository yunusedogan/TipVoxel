"""Tk refinement integration, using a synthetic fixture; native picker is mocked."""
from pathlib import Path
from dataclasses import replace
import tempfile,time,traceback,os,json
from unittest.mock import patch
from types import SimpleNamespace
from PIL import ImageGrab
from TipVoxel_1_1 import launch_gui
from TipVoxel_Dynamics_Export import ExportDialog,default_destination
from test_probe_dynamics import fixture
from test_window_geometry_gui import wait_popup


def run():
    with tempfile.TemporaryDirectory() as tmp:
        directory=Path(tmp);path=fixture(directory/'data.h5');other=fixture(directory/'other.h5');errors=[]
        def hook(app):
            p=app.dynamics_frame
            def wait():
                deadline=time.monotonic()+25
                while p.busy:
                    app.root.update();time.sleep(.01)
                    if time.monotonic()>deadline:raise RuntimeError('Worker timeout')
                app.root.update()
            def export_dialog():
                p.export();app.root.update();dialog=next(w for w in p.winfo_children() if isinstance(w,ExportDialog));wait_popup(app.root,dialog);return dialog
            def capture(name):
                target=os.environ.get('TIPVOXEL_REFINEMENT_CAPTURE')
                if target:
                    app.root.update();ImageGrab.grab().save(Path(target)/name)
            try:
                app.root.geometry('1600x900+0+0');app._set_mode('Probe Dynamics');wait()
                assert 'start a run' in p.settings_message.get()
                for k,v in zip('xyz',(10,10,1)):p.initial[k].set(str(v))
                p.reset();wait();assert 'match' in p.settings_message.get()
                for k,v in zip('xyz',(10,10,3)):p.target[k].set(str(v))
                p.measure();wait();p.hold();wait();before=p._snapshot()
                p.settings['q'].set('0');assert 'Invalid' in p.settings_message.get();assert p.move_btn.instate(['disabled'])
                p.settings['q'].set('4000');assert 'changed' in p.settings_message.get();assert p.move_btn.instate(['disabled'])
                p.notebook.select(p.plots);app.root.update();capture('Refinement_Pending_Settings.png')
                p.open_demo();app.root.update();wait_popup(app.root,p._demo_window);assert p._demo_settings['quality_factor']==4000
                p._demo_vars[-2].set('12');p._demo_vars[-1].set('3');p._run_demo();wait()
                assert p._demo_snapshot.metadata['instrument_parameters']['quality_factor']==4000
                assert p._snapshot()==before;p._close_demo();app.root.update()
                dialog=export_dialog();assert Path(dialog.folder.get())==default_destination(path)
                with patch('TipVoxel_Dynamics_Export.filedialog.askdirectory',return_value='') as picker:dialog.browse();assert Path(picker.call_args.kwargs['initialdir'])==directory
                assert not default_destination(path).parent.exists();assert Path(dialog.folder.get())==default_destination(path)
                alternate=directory/'alternate';alternate.mkdir()
                with patch('TipVoxel_Dynamics_Export.filedialog.askdirectory',return_value=str(alternate)):dialog.browse()
                dialog.select_all(True);app.root.update();capture('Refinement_Export_Dialog.png')
                assert abs((dialog.winfo_rootx()+dialog.winfo_width()/2)-(app.root.winfo_rootx()+app.root.winfo_width()/2))<50
                dialog.select_all(False);dialog.data.set(True);dialog.prefix.set('run');dialog.run();assert dialog.completed
                assert json.loads((alternate/'run.json').read_text())['instrument_parameters']['quality_factor']==3000
                with patch('TipVoxel_Dynamics_Export.export_selected') as mocked:dialog.run();mocked.assert_not_called()
                dialog.enter(SimpleNamespace(widget=dialog.save));app.root.update()
                dialog=export_dialog();assert Path(dialog.folder.get())==alternate
                dialog.folder.set(str(directory/'failed'));dialog.prefix.set('failed')
                with patch('TipVoxel_Dynamics_Export.export_selected',side_effect=OSError('test failure')):dialog.run()
                assert not dialog.completed and p._export_destination.last==alternate
                dialog.close();p.settings['q'].set('3000');assert 'match' in p.settings_message.get() and not p.move_btn.instate(['disabled'])
                # Real table widget: records remain intact when the displayed tail rolls.
                p.notebook.select(1);app.root.update();assert 'initial' in p.tree.item('0','tags')
                m,d=before.measurements[-1],before.diagnostics[-1]
                for i in range(3,500):p._display(replace(m,measurement_index=i,time_s=i*.05),replace(d,measurement_index=i,time_s=i*.05))
                app.root.update();assert len(p.tree.get_children())==500;p.tree.yview_moveto(.2);p.tree.selection_set('105');app.root.update();first=round(p.tree.yview()[0]*500)
                p._display(replace(m,measurement_index=500,time_s=25.),replace(d,measurement_index=500,time_s=25.));app.root.update()
                assert len(p.tree.get_children())==500 and not p.tree.exists('0') and p.tree.selection()==('105',)
                now=p.tree.get_children()[round(p.tree.yview()[0]*500)];assert abs(int(now)-first)<=1
                p.tree.yview_moveto(1);app.root.update();p._display(replace(m,measurement_index=501,time_s=25.05),replace(d,measurement_index=501,time_s=25.05));app.root.update();assert p.tree.yview()[1]>=.999
                capture('Refinement_History.png')
                with patch('tkinter.messagebox.askokcancel',return_value=True):app.load_file(other)
                wait();assert p._export_destination.last is None
                print('PASS: refinement GUI: settings validation, pending demo provenance, browse initialdir/cancel, centered dialog, completed export, folder memory/failure/reset, history selection/scroll/500-row rollover.')
            except BaseException:errors.append(traceback.format_exc())
            finally:app.close()
        launch_gui(initial_file=path,_test_hook=hook)
        if errors:raise RuntimeError('\n'.join(errors))
if __name__=='__main__':run()
