"""Opt-in Windows acceptance; real GUI, synthetic HDF5, no user window moves.

Keep the desktop unlocked and do not use mouse/keyboard during this run.
If native positioning fails, the test can use bounded Win32 caption drags.
No process DPI policy, registry, display arrangement or global setting changes.
"""
import argparse
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import secrets
import sys
import time
import traceback
from datetime import datetime

BASE=Path(__file__).resolve().parent
REVISION='automated_acceptance'
WATCHDOG=120


def source_hashes(base=BASE):
    manifest=json.loads((base/'docs/production_baseline_sha256.json').read_text(encoding='utf-8'))
    actual={name:hashlib.sha256((base/name).read_bytes()).hexdigest() for name in manifest['files']}
    if actual!=manifest['files']:
        raise RuntimeError('Production baseline mismatch: '+', '.join(k for k,v in actual.items() if v!=manifest['files'][k]))
    return actual


def reserve_report(dest,report):
    with dest.open('x',encoding='utf-8') as f:json.dump(report,f)


def atomic_report(dest,report):
    tmp=dest.with_name(dest.name+'.'+secrets.token_hex(6)+'.tmp')
    try:
        with tmp.open('x',encoding='utf-8') as f:
            json.dump(report,f,indent=2,ensure_ascii=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,dest)
    finally:
        if tmp.exists():tmp.unlink()


def summarize(report):
    cases=report.get('cases',[])
    report['summary']={'total':len(cases),'passed':sum(c['status']=='pass' for c in cases),'failed':sum(c['status']=='fail' for c in cases),'setup_failed':sum(c['status']=='setup_fail' for c in cases),'aborted':sum(c['status']=='aborted' for c in cases),'running':sum(c['status']=='running' for c in cases)}
    report['planned_cases']=len(expected_cases(report))
    report['not_run']=max(0,report['planned_cases']-len(cases))
    report['popup_observations']=sum(len(c.get('observations',[])) for c in cases)
    report['geometry_samples']=sum(len(o.get('samples',[])) for c in cases for o in c.get('observations',[]))
    # A monitor is covered only if all three distinct spanning cases passed.
    monitors=report.get('monitors',[]);coverage=[]
    for m in monitors:
        found={c['name'].split(' / ')[-1] for c in cases if c['status']=='pass' and c.get('spanning_setup',{}).get('expected_monitor')==m['monitor']}
        if found=={'Plot','Demo','Main Export'}:coverage.append(m['monitor'])
    report['spanning_coverage']=sorted(coverage)
    report['missing_spanning_coverage']=[m['monitor'] for m in monitors if m['monitor'] not in coverage] if not report.get('current_only') and len(monitors)>1 else []
    return report['summary']


def expected_cases(report):
    labels=('Plot','Demo','Main Export','Plot Export','Demo Export')
    expected={};monitors=report.get('monitors',[])
    for label in labels:
        if report.get('current_only'):expected['Current monitor / '+label]=(2 if label in ('Plot Export','Demo Export') else 1,None)
    if report.get('current_only'):return expected
    for i,m in enumerate(monitors,1):
        for mode in ('restored','maximized'):
            for label in labels:expected[f'Monitor {i} {mode} / {label}']=(2 if label in ('Plot Export','Demo Export') else 1,None)
        if len(monitors)>1:
            expected[f'Monitor {i} / moved Plot Export']=(2,None)
            for label in labels[:3]:expected[f'Monitor {i} / spanning parent / {label}']=(1,m['monitor'])
    return expected


def complete_coverage(report):
    s=summarize(report);expected=expected_cases(report);cases=report.get('cases',[])
    if not expected or not report.get('monitors') or s['total']!=s['passed'] or len(cases)!=len(expected) or set(c['name'] for c in cases)!=set(expected) or report['missing_spanning_coverage']:return False
    for case in cases:
        count,target=expected[case['name']];obs=case.get('observations',[])
        if len(obs)!=count:return False
        if target is not None:
            setup=case.get('spanning_setup',{})
            if not setup.get('accepted') or setup.get('expected_monitor')!=target or len(setup.get('stable_samples',[]))<3 or 'parent_after_cleanup' not in case:return False
        for o in obs:
            if o.get('pass') is not True or o.get('placement',{}).get('status')!='native_verified' or [sample.get('checkpoint_s') for sample in o.get('samples',[])]!=[0,.5,1.] or any('error' in sample for sample in o['samples']):return False
    return True


def worker_entry(conn,cancel,current_only,report):
    from spanning_test_geometry import AutomationAbort
    def progress(kind,state):
        conn.send((kind,state))
        if cancel.is_set():raise AutomationAbort('Supervisor cancelled GUI worker')
    def drag(req,pump):
        if cancel.is_set():raise AutomationAbort('Supervisor cancelled GUI worker')
        req.update(pid=os.getpid(),token=secrets.token_hex(16));conn.send(('drag',req))
        # Tk must dispatch its own window messages while the independent helper
        # performs caption drag, including a possible synchronous move/size loop.
        while not conn.poll():
            if cancel.is_set():raise AutomationAbort('Supervisor cancelled input request')
            pump(.01)
        token,result=conn.recv()
        if token!=req['token']:raise AutomationAbort('Input response token mismatch')
        return result
    try:
        from test_window_geometry_gui import run
        report['production_source_hashes']=source_hashes()
        run(all_monitors=not current_only,report=report,progress=progress,drag_request=drag)
    except BaseException:
        if report.get('status')!='aborted':report['status']='fail'
        report['error']=traceback.format_exc()
    finally:
        try:conn.send(('done',report))
        finally:conn.close()


def stop_helper(helper,event,ownership,cleanup):
    """Supervisor owns the helper; never attempt emergency release concurrently."""
    from windows_test_automation import WinInput,release_owned
    if helper is not None and helper.pid is not None:
        event.set();helper.join(1.0)
        if helper.is_alive():
            cleanup['helper_terminated']=True;helper.terminate();helper.join(1.0)
        if helper.is_alive():
            cleanup['helper_stopped']=False;return False
    cleanup['helper_stopped']=True
    if ownership.value:
        cleanup['emergency_release_attempted']=True
        try:
            api=WinInput()
            with api.physical():released=release_owned(api,ownership)
        except BaseException:
            cleanup['emergency_release_error']=traceback.format_exc();released=False
    else:released=True
    cleanup['mouse_released']=released
    return released


def supervise(dest,report,current_only):
    from windows_test_automation import helper_entry
    ctx=mp.get_context('spawn');cancel=ctx.Event();ownership=ctx.RawValue('i',0)
    conn,child=ctx.Pipe();worker=ctx.Process(target=worker_entry,args=(child,cancel,current_only,report),name='TipVoxel-GUI-Test')
    helper=None;helper_event=None;helper_recv=None;req=None;latest=report;deadline=time.monotonic()+WATCHDOG
    audit=[];cleanup={};done=False
    try:
        worker.start();child.close()
        while not done:
            now=time.monotonic()
            if now>=deadline:raise TimeoutError('GUI scenario watchdog expired')
            if conn.poll(.02):
                try:kind,payload=conn.recv()
                except EOFError:raise RuntimeError('GUI worker disconnected before final report')
                if kind in ('case_start','case_complete','done'):
                    latest=payload;latest['automation_events']=audit
                    if kind=='case_start':deadline=time.monotonic()+WATCHDOG
                    summarize(latest);atomic_report(dest,latest)
                    if kind=='done':done=True
                elif kind=='drag':
                    if helper is not None or ownership.value or payload['pid']!=worker.pid:raise RuntimeError('Invalid or overlapping input request')
                    req=payload;helper_event=ctx.Event();helper_recv,send=ctx.Pipe(duplex=False)
                    helper=ctx.Process(target=helper_entry,args=(req,ownership,helper_event,send),name='TipVoxel-Input-Helper')
                    helper.start();send.close()
                    audit.append({'token':req['token'],'event':'helper_started','pid':helper.pid,'target_hwnd':req['hwnd']})
                else:raise RuntimeError('Unknown worker message: '+kind)
            if helper is not None:
                result=None
                if helper_recv.poll():
                    try:result=helper_recv.recv()
                    except EOFError:result={'status':'aborted','error':'Input helper disconnected'}
                elif time.monotonic()>req['deadline']+.2:result={'status':'aborted','error':'Input helper watchdog expired'}
                elif not helper.is_alive():result={'status':'aborted','error':'Input helper exited without result'}
                if result is not None:
                    release={};safe=stop_helper(helper,helper_event,ownership,release);result['supervisor_cleanup']=release
                    if release.get('helper_terminated'):
                        result.update(status='aborted',error='Input helper required forced termination')
                    audit.append({'token':req['token'],'event':'helper_complete','result':result});helper_recv.close();helper_recv=None
                    if not safe:raise RuntimeError('Unable to ensure safe mouse cleanup; aborting session')
                    helper=None;conn.send((req['token'],result));req=None
            if not worker.is_alive() and not done and not conn.poll():raise RuntimeError('GUI worker exited without a final report')
        if helper is not None:raise RuntimeError('GUI finished while helper still active')
        if any(e.get('result',{}).get('status')=='aborted' for e in audit):
            latest.update(status='aborted',error=latest.get('error','Input helper aborted'))
        if latest['status']=='pass' and not complete_coverage(latest):latest.update(status='fail',error='Incomplete independent scenario/popup coverage')
    except BaseException:
        latest.update(status='aborted',error=traceback.format_exc());cancel.set()
    finally:
        cancel.set()
        safe=stop_helper(helper,helper_event,ownership,cleanup)
        if helper_recv is not None:helper_recv.close()
        if worker.pid is not None:
            worker.join(2.0)
            if worker.is_alive():
                cleanup['worker_terminated']=True;worker.terminate();worker.join(2.0)
        cleanup['worker_stopped']=worker.pid is None or not worker.is_alive()
        if cleanup.get('worker_terminated') and latest['status']=='pass':latest.update(status='aborted',cleanup_error='GUI worker required forced termination')
        if not safe or not cleanup['worker_stopped']:latest.update(status='aborted',cleanup_error='Process or mouse cleanup not verified')
        conn.close();child.close()
        for case in latest.get('cases',[]):
            if case['status']=='running':case.update(status='aborted',**{'pass':False})
        latest['automation_events']=audit;latest['supervisor_cleanup']=cleanup
        summarize(latest);atomic_report(dest,latest)
    return latest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=None,help='New JSON diagnostic file (no overwrite)')
    parser.add_argument('--current-only',action='store_true',help='Only check the current main-window monitor')
    args=parser.parse_args()
    if sys.platform!='win32':parser.exit(2,'Native Windows test requires Windows.\n')
    dest=args.report or Path(f'TipVoxel_Windows_Geometry_{datetime.now():%Y%m%d_%H%M%S_%f}.json')
    report={'test':'TipVoxel 1.1 native popup acceptance','status':'not completed','schema_version':4,'revision':REVISION,'current_only':args.current_only,'cases':[],'automation_environment':{'supervisor_pid':os.getpid(),'spawn':True,'watchdog_s':WATCHDOG}}
    # Exclusive reservation: never replace an existing report from another run.
    reserve_report(dest,report)
    try:
        report['production_source_hashes']=source_hashes();atomic_report(dest,report)
        print('Keep the desktop unlocked; do not use mouse/keyboard while the test runs.',flush=True)
        report=supervise(dest,report,args.current_only)
        if report.get('production_source_hashes')!=source_hashes():raise RuntimeError('Production sources changed during test')
    except BaseException:
        report.update(status='aborted',error=traceback.format_exc());atomic_report(dest,report)
    print('Native acceptance:',report['status'],report.get('summary'),flush=True)
    print(f'Diagnostic report: {dest.resolve()}')
    return 0 if report['status']=='pass' else 1


if __name__=='__main__':
    mp.freeze_support();sys.exit(main())
