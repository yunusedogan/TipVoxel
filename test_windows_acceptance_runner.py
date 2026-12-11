"""Cross-platform supervisor tests using actual spawn processes and fake GUI/input."""
import copy
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import test_windows_multimonitor as runner
import windows_test_automation as automation
from test_spanning_geometry import A,L


def complete_report(current_only=False,monitors=None):
    r=dict(status='pass',current_only=current_only,monitors=monitors or [A,L],cases=[])
    for name,(count,target) in runner.expected_cases(r).items():
        case=dict(name=name,status='pass',observations=[dict(pass_=True,placement={'status':'native_verified'},samples=[{'checkpoint_s':t} for t in (0,.5,1.)]) for _ in range(count)])
        for o in case['observations']:o['pass']=o.pop('pass_')
        if target is not None:case.update(spanning_setup={'accepted':True,'expected_monitor':target,'stable_samples':[{}, {}, {}]},parent_after_cleanup={})
        r['cases'].append(case)
    return r


def fake_gui_success(conn,cancel,current_only,report):
    report.update(complete_report(current_only));conn.send(('done',report));conn.close()


def fake_gui_partial(conn,cancel,current_only,report):
    report.update(monitors=[A,L],cases=[{'name':'Monitor 1 restored / Plot','status':'pass','observations':[]}]);conn.send(('case_complete',report));conn.close()


def fake_gui_drag(conn,cancel,current_only,report):
    report.update(monitors=[A,L],cases=[{'name':'Monitor 1 / spanning parent / Plot','status':'running','observations':[]}]);conn.send(('case_start',report));conn.send(('drag',{'token':'demo','pid':os.getpid(),'hwnd':42,'deadline':time.monotonic()+5}))
    # Represents a blocked GUI loop; the helper independently completes.
    time.sleep(.15);token,result=conn.recv();report.update(complete_report(current_only));report['fake_helper_result']=result;report['fake_gui_pid']=os.getpid();conn.send(('done',report));conn.close()


def fake_helper(req,owner,cancel,connection):
    connection.send({'status':'pass','helper_pid':os.getpid(),'worker_pid':req['pid']});connection.close()


def fake_helper_hang(req,owner,cancel,connection):
    time.sleep(20)


def fake_gui_short_drag(conn,cancel,current_only,report):
    report.update(monitors=[A,L],cases=[{'name':'Monitor 1 / spanning parent / Plot','status':'running','observations':[]}]);conn.send(('case_start',report));conn.send(('drag',{'token':'timeout','pid':os.getpid(),'hwnd':42,'deadline':time.monotonic()+.4}))
    token,result=conn.recv();report.update(complete_report(current_only));report['fake_helper_result']=result;conn.send(('done',report));conn.close()


def fake_gui_timeout(conn,cancel,current_only,report):
    report.update(monitors=[A,L],cases=[{'name':'Monitor 1 restored / Plot','status':'pass','observations':[]},{'name':'Monitor 1 restored / Demo','status':'running','observations':[]}]);conn.send(('case_start',report));time.sleep(20)


class ReportTests(unittest.TestCase):
    def test_exact_coverage(self):
        r=complete_report();self.assertTrue(runner.complete_coverage(r));self.assertEqual(r['summary']['total'],28);self.assertEqual(r['popup_observations'],38);self.assertEqual(r['geometry_samples'],114)
    def test_current_only(self):
        r=complete_report(True);self.assertTrue(runner.complete_coverage(r));self.assertEqual(r['summary']['total'],5);self.assertEqual(r['popup_observations'],7)
    def test_single_monitor(self):
        r=complete_report(monitors=[A]);self.assertTrue(runner.complete_coverage(r));self.assertEqual(r['summary']['total'],10)
    def test_missing_case(self):
        r=complete_report();r['cases'].pop();self.assertFalse(runner.complete_coverage(r));self.assertEqual(r['not_run'],1)
    def test_duplicate_case(self):
        r=complete_report();r['cases'][-1]=copy.deepcopy(r['cases'][-2]);self.assertFalse(runner.complete_coverage(r))
    def test_wrong_spanning_target(self):
        r=complete_report();r['cases'][-1]['spanning_setup']['expected_monitor']=1;self.assertFalse(runner.complete_coverage(r))
    def test_missing_parent_check(self):
        r=complete_report();del r['cases'][-1]['parent_after_cleanup'];self.assertFalse(runner.complete_coverage(r))
    def test_setup_fail_not_pass(self):
        r=complete_report();r['cases'][-1]['status']='setup_fail';self.assertFalse(runner.complete_coverage(r));self.assertEqual(r['summary']['setup_failed'],1)
    def test_bad_sample(self):
        r=complete_report();r['cases'][0]['observations'][0]['samples'][0]['error']='test';self.assertFalse(runner.complete_coverage(r))
    def test_native_fallback_rejected(self):
        r=complete_report();r['cases'][0]['observations'][0]['placement']['status']='native_fallback';self.assertFalse(runner.complete_coverage(r))
    def test_atomic_replace_preserves_previous_if_serialization_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'r.json';runner.atomic_report(p,{'x':1})
            with self.assertRaises(TypeError):runner.atomic_report(p,{'x':object()})
            self.assertEqual(json.loads(p.read_text()),{'x':1});self.assertEqual(len(list(Path(td).iterdir())),1)
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'r.json';runner.reserve_report(p,{'x':1})
            with self.assertRaises(FileExistsError):runner.reserve_report(p,{'x':2})
            self.assertEqual(json.loads(p.read_text()),{'x':1})
    def test_production_hashes(self):self.assertGreaterEqual(len(runner.source_hashes()),12)
    def test_hash_mismatch(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);(p/'docs').mkdir();(p/'source.py').write_bytes(b'changed');(p/'docs/production_baseline_sha256.json').write_text(json.dumps({'files':{'source.py':hashlib.sha256(b'original').hexdigest()}}))
            with self.assertRaises(RuntimeError):runner.source_hashes(p)


class SupervisorTests(unittest.TestCase):
    def supervise(self,worker,helper=fake_helper,watchdog=5):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'r.json';p.write_text('{}');report={'status':'not completed','cases':[],'current_only':False}
            with patch.object(runner,'worker_entry',worker),patch.object(automation,'helper_entry',helper),patch.object(runner,'WATCHDOG',watchdog):
                result=runner.supervise(p,report,False)
            self.assertEqual(json.loads(p.read_text())['status'],result['status']);return result
    def test_spawn_success(self):
        r=self.supervise(fake_gui_success);self.assertEqual(r['status'],'pass',r.get('error'));self.assertTrue(r['supervisor_cleanup']['worker_stopped']);self.assertFalse(r['automation_events'])
    def test_spawn_helper_separate(self):
        r=self.supervise(fake_gui_drag);self.assertEqual(r['status'],'pass',r.get('error'));h=r['fake_helper_result'];self.assertNotEqual(h['helper_pid'],r['fake_gui_pid']);self.assertEqual(h['worker_pid'],r['fake_gui_pid']);self.assertTrue(h['supervisor_cleanup']['mouse_released']);self.assertEqual(len(r['automation_events']),2)
    def test_partial_report_survives_disconnect(self):
        r=self.supervise(fake_gui_partial);self.assertEqual(r['status'],'aborted');self.assertEqual(r['summary']['passed'],1)
    def test_helper_watchdog_cannot_be_pass(self):
        r=self.supervise(fake_gui_short_drag,helper=fake_helper_hang,watchdog=6);self.assertEqual(r['status'],'aborted');self.assertEqual(r['fake_helper_result']['status'],'aborted');self.assertTrue(r['fake_helper_result']['supervisor_cleanup']['helper_stopped'])
    def test_watchdog_preserves_completed_case(self):
        r=self.supervise(fake_gui_timeout,watchdog=1.5);self.assertEqual(r['status'],'aborted');self.assertEqual(r['summary']['passed'],1);self.assertEqual(r['summary']['aborted'],1);self.assertTrue(r['supervisor_cleanup']['worker_stopped'])

if __name__=='__main__':unittest.main(verbosity=2)
