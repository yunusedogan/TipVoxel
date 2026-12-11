"""Geometry math and mocked native adapter; real Windows testing remains separate."""
import unittest
import re
from unittest.mock import patch
from TipVoxel_Window_Geometry import (placement, _native_place, place_popup,
    _physical_context, _DpiRestoreError, _contains, _target_geometry, _scale_and_frame, _absolute_geometry, _sync_geometry)

class Geometry(unittest.TestCase):
    def test_desktop_matrix(self):
        for screen in [(1920,1080),(2560,1600),(1366,768),(1280,720),(800,480),(3840,2160)]:
            for side in ['top','bottom','left','right']:
                for scale in [1,1.25,1.5,1.75,2,2.25]:
                    for offset in [(0,0),(-screen[0],0),(0,-screen[1]),(screen[0],-137),(-83,screen[1])]:
                        w,h=screen;x,y=offset
                        work=(x+(80 if side=='left' else 0),y+(60 if side=='top' else 0),x+w-(80 if side=='right' else 0),y+h-(60 if side=='bottom' else 0))
                        for pref,minimum in [((1200,850),(650,480)),((1200,850),(760,620)),((720,650),(540,420))]:
                            for parent in [(x,y,x+w,y+h),(x-150,y-50,x+50,y+100),(x+w-80,y+h-60,x+w+80,y+h+60)]:
                                with self.subTest(screen=screen,side=side,scale=scale,offset=offset,pref=pref,parent=parent):
                                    frame=(round(16*scale),round(40*scale));margin=round(12*scale)
                                    p=tuple(round(v*scale) for v in pref);m=tuple(round(v*scale) for v in minimum)
                                    (a,b,c,d),(mw,mh)=placement(work,parent,p,m,frame,margin)
                                    self.assertGreaterEqual(a,work[0]+margin);self.assertGreaterEqual(b,work[1]+margin)
                                    self.assertLessEqual(a+c,work[2]-margin);self.assertLessEqual(b+d,work[3]-margin)
                                    self.assertLessEqual(mw,c-frame[0]);self.assertLessEqual(mh,d-frame[1])
                                    self.assertEqual(c-frame[0],min(p[0],work[2]-work[0]-2*margin-frame[0]))
                                    self.assertEqual(d-frame[1],min(p[1],work[3]-work[1]-2*margin-frame[1]))
    def test_centers_parent_when_space(self):
        self.assertEqual(placement((0,0,2000,1400),(100,100,1500,1100),(720,500),(540,420),(16,40))[0],(432,330,736,540))
    def test_negative_origin(self):
        rect,_=placement((-1920,-100,0,940),(-1900,0,-20,900),(1200,850),(650,480),(16,40))
        self.assertLess(rect[0],0);self.assertGreaterEqual(rect[1],-88)
    def test_invalid_work_area(self):
        with self.assertRaises(ValueError):placement((0,0,0,0),(0,0,1,1),(1,1),(1,1))

class FakeWindow:
    def __init__(self):
        self.width=800;self.height=600;self.min=(1,1);self.alpha=1.;self.mapped=False
        self.clock=0.;self.events={};self.serial=0;self.bindings={};self.geom='800x600';self.api=None
    def update_idletasks(self):pass
    def winfo_width(self):return self.width
    def winfo_height(self):return self.height
    def minsize(self,*args):self.min=args
    def winfo_toplevel(self):return self
    def deiconify(self):self.mapped=True
    def geometry(self,s=None):
        if s is None:return self.geom
        self.geom=s
        m=re.fullmatch(r'(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?',s)
        self.width,self.height=map(int,m.groups()[:2])
        if m.group(3) is not None and self.api is not None:
            self.api.tk_move((int(m.group(3)),int(m.group(4))),(self.width,self.height))
    def attributes(self,key,*value):
        if value:self.alpha=value[0]
        return self.alpha
    def bind(self,event,callback,add=None):
        self.serial+=1;self.bindings[self.serial]=(event,callback);return self.serial
    def unbind(self,event,token):self.bindings.pop(token,None)
    def after(self,delay,callback):
        self.serial+=1;self.events[self.serial]=(self.clock+delay/1000,callback);return self.serial
    def after_idle(self,callback):return self.after(0,callback)
    def after_cancel(self,token):self.events.pop(token,None)
    def step(self):
        token=min(self.events,key=lambda k:(self.events[k][0],k));when,callback=self.events.pop(token)
        self.clock=max(self.clock,when);callback()
    def drain(self):
        for _ in range(80):
            if not self.events:return
            self.step()
        raise AssertionError('unbounded callbacks')
    def destroy(self):
        from types import SimpleNamespace
        for event,callback in list(self.bindings.values()):
            if event=='<Destroy>':callback(SimpleNamespace(widget=self))
        self.mapped=False


class FakeAPI:
    """Physical wrapper/child bounds with a deliberately logical client size."""
    def __init__(self,window,parent,scale=1.75,work=(-2560,-100,0,1460),faults=()):
        self.window,self.parent=window,parent;window.api=self;self.ratio=1.;self.target_scale=scale
        self.work=work;self.parent_outer=work;self.monitor=1;self.outer=(20,20,356,300);self.moves=[];self.faults=faults
    def state(self,w):
        if w is self.parent:
            return {'hwnd':1,'monitor':2,'work':self.work,'outer':self.parent_outer}
        x,y,r,b=self.outer;fw,fh=round(16*self.ratio),round(40*self.ratio)
        return {'hwnd':2,'monitor':self.monitor,'work':self.work,'outer':self.outer,
                'content':(x+fw//2,y+fh-fw//2,r-(fw-fw//2),b-fw//2),
                'native_local_client':(0,0,w.width,w.height),'tk_size':(w.width,w.height)}
    def move(self,hwnd,rect):
        self.moves.append(rect);self.monitor=2;self.ratio=self.target_scale
        x,y,w,h=rect;fw,fh=round(16*self.ratio),round(40*self.ratio)
        if len(self.moves) in self.faults:x+=4000;self.monitor=1
        self.outer=(x,y,x+w,y+h)
        self.window.width=max(1,round((w-fw)/self.ratio));self.window.height=max(1,round((h-fh)/self.ratio))

    def convert(self,hwnd,point,to_logical=True):
        origin=self.work[:2]
        if to_logical:return tuple(round(o+(v-o)/self.ratio) for o,v in zip(origin,point))
        return tuple(round(o+(v-o)*self.ratio) for o,v in zip(origin,point))
    def tk_move(self,point,size):
        self.monitor=2;self.ratio=self.target_scale
        x,y=self.convert(2,point,False);fw,fh=round(16*self.ratio),round(40*self.ratio)
        w,h=round(size[0]*self.ratio)+fw,round(size[1]*self.ratio)+fh
        self.outer=(x,y,x+w,y+h)
    def jump_primary(self):
        self.monitor=1;self.ratio=1.;self.outer=(315,0,1605,1044)
        self.window.width,self.window.height=1274,1005


def start_fake(w,p,api,report,activate=None,drain=True):
    with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock),patch('TipVoxel_Window_Geometry._fallback',return_value=(500,400)):
        _native_place(w,p,(1200,850),(760,620),api,report,activate)
        if drain:w.drain()


class NativeAdapter(unittest.TestCase):
    def run_fake(self,scale=1.75,work=(-2560,-100,0,1460),faults=()):
        window=FakeWindow();parent=FakeWindow();api=FakeAPI(window,parent,scale,work,faults)
        report={'attempts':[]}
        start_fake(window,parent,api,report)
        self.assertEqual(window.alpha,1.);self.assertEqual(report['status'],'native_verified')
        self.assertTrue(_contains(work,report['final']['outer']))
        self.assertEqual(report['final']['monitor'],2)
        self.assertLessEqual(len(report['attempts']),4)
        return api,window,report
    def test_remeasure_after_monitor_change(self):
        for scale in (100/175,.8,1,1.25,1.5,1.75,2,2.25):
            with self.subTest(scale=scale):
                api,window,report=self.run_fake(scale)
                sx,sy=report['attempts'][0]['scale']
                self.assertAlmostEqual(sx,scale,delta=.03);self.assertAlmostEqual(sy,scale,delta=.03)
                self.assertEqual(len(api.moves),2)
    def test_system_aware_175_to_100_ratio(self):
        # A system-aware process started at 168 DPI may be bitmap-scaled down
        # on a 96-DPI monitor: a ratio below one is just as legitimate.
        api,w,report=self.run_fake(96/168,(2560,0,4480,1040))
        attempt=report['attempts'][0];frame=attempt['frame']
        self.assertAlmostEqual(attempt['requested'][2]-frame[0],1200*96/168,delta=5)
        self.assertAlmostEqual(attempt['requested'][3]-frame[1],850*96/168,delta=5)
    def test_secondary_monitor_positive_offset(self):
        self.run_fake(1.,(2560,140,4480,1180))
    def test_negative_vertical_offset(self):
        self.run_fake(1.25,(-100,-1080,1820,-40))
    def test_retry_wrong_monitor(self):
        api,w,report=self.run_fake(faults=(2,))
        self.assertGreaterEqual(len(report['attempts']),2)
    def test_four_attempts_then_failure(self):
        w,p=FakeWindow(),FakeWindow();api=FakeAPI(w,p,faults=(2,3,4,5));report={'attempts':[]}
        start_fake(w,p,api,report);self.assertEqual(report['status'],'native_fallback')
        self.assertEqual(len(api.moves),5);self.assertEqual(w.alpha,1.)
    def test_seed_failure_restores_alpha(self):
        w,p=FakeWindow(),FakeWindow();api=FakeAPI(w,p,faults=(1,));report={'attempts':[]}
        start_fake(w,p,api,report);self.assertEqual(report['status'],'native_fallback')
        self.assertEqual(w.alpha,1.);self.assertEqual(len(api.moves),1)
    def test_small_work_area_lowers_minimum(self):
        api,w,report=self.run_fake(2.25,(-800,-600,0,0))
        self.assertLess(w.min[0],760);self.assertLess(w.min[1],620)
    def test_native_logical_size_avoids_stale_tk_configure(self):
        state={'outer':(100,100,1828,1220),'content':(114,150,1814,1200),
               'tk_size':(320,240),'logical_content':(0,0,1000,600),
               'logical_matches_context':True}
        scale,frame=_scale_and_frame(state)
        self.assertEqual(scale,(1.7,1.75));self.assertEqual(frame,(28,70))
    def test_wrong_monitor_does_not_supply_next_scale(self):
        w,p=FakeWindow(),FakeWindow();api=FakeAPI(w,p,faults=(2,));original=api.state
        def state(window):
            result=original(window)
            if window is w and len(api.moves)==2:
                result['tk_size']=(10000,10000) # incompatible scale on wrong monitor
            return result
        api.state=state;report={'attempts':[]}
        start_fake(w,p,api,report)
        self.assertEqual(report['attempts'][0]['scale'],report['attempts'][1]['scale'])
    def test_reveal_geometry_change_is_corrected(self):
        w,p=FakeWindow(),FakeWindow();api=FakeAPI(w,p);original=w.attributes
        def attributes(key,*value):
            result=original(key,*value)
            if value and value[0]==1. and not getattr(w,'revealed_once',False):
                w.revealed_once=True;api.jump_primary()
            return result
        w.attributes=attributes;report={'attempts':[]}
        start_fake(w,p,api,report)
        self.assertEqual(len(report['attempts']),2)
        self.assertTrue(any(e['stage']=='after_reveal' and e['state']['monitor']==1 for e in report['timeline']))
        self.assertEqual(report['final']['monitor'],2)
    def test_native_failure_uses_fallback(self):
        w=FakeWindow()
        with patch('TipVoxel_Window_Geometry.sys.platform','win32'),patch('TipVoxel_Window_Geometry._Windows',side_effect=OSError('mock')),patch('TipVoxel_Window_Geometry._fallback',return_value=(500,400)) as fallback:
            self.assertEqual(place_popup(w,FakeWindow(),(720,600),(540,420)),(500,400));self.assertEqual(fallback.call_count,2)
        self.assertEqual(w._tipvoxel_placement['status'],'native_fallback')
        self.assertEqual(w._tipvoxel_placement['error'],'mock')
    def test_native_path_never_calls_portable_fallback(self):
        w,p=FakeWindow(),FakeWindow();api=FakeAPI(w,p)
        with patch('TipVoxel_Window_Geometry.sys.platform','win32'),patch('TipVoxel_Window_Geometry._Windows',return_value=api),patch('TipVoxel_Window_Geometry._fallback') as fallback:
            with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock):
                place_popup(w,p,(1200,850),(760,620));w.drain()
            fallback.assert_not_called()
        self.assertEqual(w._tipvoxel_placement['status'],'native_verified')


class Lifecycle(unittest.TestCase):
    def build(self,work=(-2560,-125,0,1391),scale=1.75):
        w,p=FakeWindow(),FakeWindow();return w,p,FakeAPI(w,p,scale,work),{'attempts':[]}
    def run_event(self,stage,work=(-2560,-125,0,1391)):
        w,p,api,report=self.build(work)
        api.parent_outer=(-1730,283,-564,1191) if work[0]<0 else (2750,128,3916,1036)
        actions=(('grab',lambda:api.jump_primary() if stage=='grab' else None),
                 ('focus',lambda:api.jump_primary() if stage=='focus' else None))
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock):
            _native_place(w,p,(720,587),(540,420),api,report,actions)
            self.assertEqual(report['status'],'native_pending');self.assertEqual(w.alpha,0.)
            if stage=='idle':api.jump_primary()
            elif stage=='50ms':w.step();api.jump_primary()
            w.drain()
        self.assertEqual(report['status'],'native_verified');self.assertTrue(_contains(work,report['final']['outer']))
        self.assertEqual(report['final']['monitor'],2);self.assertEqual(w.alpha,1.)
        self.assertFalse(w.events);self.assertFalse(w.bindings)
        return w,api,report
    def test_actual_left_fixture(self):
        _,_,r=self.run_event('idle');self.assertEqual(r['attempts'][1]['method'],'tk_retry')
        self.assertAlmostEqual(r['final']['outer'][0],-1792,delta=5)
    def test_actual_right_fixture(self):
        _,_,r=self.run_event('idle',(1920,-280,4480,1236));self.assertAlmostEqual(r['final']['outer'][0],2688,delta=5)
    def test_tk_retry_then_native(self):
        w,p,api,r=self.build();original=api.tk_move
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock):
            _native_place(w,p,(720,587),(540,420),api,r)
            api.jump_primary()
            def failed_once(point,size):
                api.tk_move=original;api.jump_primary()
            api.tk_move=failed_once;w.drain()
        self.assertEqual(r['status'],'native_verified');self.assertEqual([a['method'] for a in r['attempts']],['native_and_tk','tk_retry','native_and_tk'])
    def test_hidden_input_guard(self):
        w,p,api,r=self.build();start_fake(w,p,api,r,drain=False)
        self.assertEqual(w._tipvoxel_lifecycle._interaction(None),'break');self.assertEqual(r['status'],'native_pending');w.destroy()
    def test_user_input_after_reveal_stops_callbacks(self):
        w,p,api,r=self.build()
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock):
            _native_place(w,p,(720,587),(540,420),api,r)
            while w.alpha==0.:w.step()
            w._tipvoxel_lifecycle._interaction(None);w.drain()
        self.assertEqual(r['status'],'native_user_interrupted');self.assertFalse(w.events)
    def test_activation_order(self):
        w,p,api,r=self.build();calls=[]
        start_fake(w,p,api,r,activate=(('grab',lambda:calls.append('grab')),('focus',lambda:calls.append('focus'))))
        self.assertEqual(calls,['grab','focus']);timeline=[e['stage'] for e in r['timeline']]
        self.assertLess(timeline.index('after_grab'),timeline.index('before_focus'))
        self.assertLess(timeline.index('after_focus'),timeline.index('after_idle'))
    def test_bad_roundtrip_is_not_verified(self):
        w,p,api,r=self.build();orig=api.convert
        api.convert=lambda h,point,to_logical=True:orig(h,point,to_logical) if to_logical else (99999,99999)
        start_fake(w,p,api,r);self.assertEqual(r['status'],'native_fallback');self.assertIn('round trip',r['error'])
    def test_fatal_context_cleanup(self):
        w,p,api,r=self.build();calls=[]
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock):
            _native_place(w,p,(720,587),(540,420),api,r,abort=lambda:(calls.append('abort'),w.destroy()))
            api.state=lambda *_:(_ for _ in ()).throw(_DpiRestoreError('restore failure'));w.drain()
        self.assertEqual(calls,['abort']);self.assertEqual(r['status'],'native_fatal');self.assertFalse(w.events)
    def test_retains_contained_geometry_on_timeout(self):
        w,p,api,r=self.build()
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock),patch('TipVoxel_Window_Geometry._fallback') as fallback:
            _native_place(w,p,(720,587),(540,420),api,r);w.clock=1.1;w.step()
            fallback.assert_not_called()
        self.assertEqual(r['fallback_strategy'],'retained_contained_native');self.assertEqual(w.alpha,1.)
    def test_bad_logical_origin_falls_back(self):
        w,p,api,r=self.build();original=api.state
        def state(window):
            result=original(window)
            if window is w:result.update(logical_matches_context=True,logical_outer=(100000,100000,100010,100010))
            return result
        api.state=state;start_fake(w,p,api,r)
        self.assertEqual(r['status'],'native_fallback');self.assertIn('Converted origin',r['error'])
    def test_destruction_does_not_remove_unrelated_binding(self):
        w,p,api,r=self.build();token=w.bind('<Configure>',lambda e:None)
        start_fake(w,p,api,r,drain=False);w.destroy()
        self.assertIn(token,w.bindings);self.assertFalse(w.events)
    def test_fallback_activation_not_repeated(self):
        w,p,api,r=self.build();calls=[]
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock),patch('TipVoxel_Window_Geometry._fallback',return_value=(500,400)):
            _native_place(w,p,(720,587),(540,420),api,r,activate=(('grab',lambda:calls.append('grab')),('focus',lambda:calls.append('focus'))))
            w.clock=1.1;w.step()
        self.assertEqual(calls,['grab','focus']);self.assertEqual(r['status'],'native_fallback')

    def test_grab_changes_geometry(self):self.run_event('grab')
    def test_focus_changes_geometry(self):self.run_event('focus')
    def test_late_configure_changes_geometry(self):self.run_event('50ms')
    def test_absolute_signed_geometry(self):
        self.assertEqual(_absolute_geometry((720,587),(-1500,-40)),'720x587+-1500+-40')
    def test_conversion_roundtrip(self):
        for scale in (1,1.75,96/168):
            w,p,api,r=self.build(scale=scale);api.ratio=scale
            for point in ((-1792,189),(-100,-100),(2688,34)):
                back=api.convert(2,api.convert(2,point),False)
                self.assertLessEqual(max(abs(a-b) for a,b in zip(point,back)),2)
    def test_geometry_synchronization_record(self):
        w,api,r=self.run_event('none');self.assertIn('synchronization',r['attempts'][0]);self.assertIn('after_tk_synchronization',[e['stage'] for e in r['timeline']])
    def test_no_early_pass(self):
        w,p,api,r=self.build()
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock):
            _native_place(w,p,(720,587),(540,420),api,r);w.step();self.assertEqual(r['status'],'native_pending');w.step();self.assertEqual(r['status'],'native_pending');w.drain()
        self.assertEqual(r['status'],'native_verified');self.assertGreaterEqual(w.clock,.34)
    def test_destroy_cancels(self):
        w,p,api,r=self.build();start_fake(w,p,api,r,drain=False);w.destroy();self.assertEqual(r['status'],'native_cancelled');self.assertFalse(w.events);self.assertFalse(w.bindings)
    def test_user_motion_after_settle_not_corrected(self):
        w,api,r=self.run_event('none');count=len(api.moves);api.jump_primary();w.drain();self.assertEqual(len(api.moves),count)
    def test_timeout_visible_fallback(self):
        w,p,api,r=self.build()
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock),patch('TipVoxel_Window_Geometry._fallback',return_value=(500,400)):
            _native_place(w,p,(720,587),(540,420),api,r);w.clock=1.1;w.step()
        self.assertEqual(r['status'],'native_fallback');self.assertEqual(w.alpha,1.);self.assertFalse(w.events)
    def test_conversion_failure_fallback(self):
        w,p,api,r=self.build();api.convert=lambda *args:(_ for _ in ()).throw(OSError('conversion failure'));start_fake(w,p,api,r)
        self.assertEqual(r['status'],'native_fallback');self.assertEqual(w.alpha,1.)
    def test_continuous_drift_capped(self):
        w,p,api,r=self.build()
        with patch('TipVoxel_Window_Geometry.time.monotonic',side_effect=lambda:w.clock),patch('TipVoxel_Window_Geometry._fallback',return_value=(500,400)):
            _native_place(w,p,(720,587),(540,420),api,r)
            while w.events:api.jump_primary();w.step()
        self.assertEqual(r['status'],'native_fallback');self.assertEqual(len(r['attempts']),4);self.assertEqual(w.alpha,1.)


class DpiContext(unittest.TestCase):
    def test_restore_normal_and_exception(self):
        for error in (False,True):
            calls=[]
            def setter(v):calls.append(v);return 123
            try:
                with _physical_context(setter):
                    if error:raise ValueError('test')
            except ValueError:self.assertTrue(error)
            self.assertEqual(calls,[-4,123])
    def test_pm_v1_fallback(self):
        calls=[]
        def setter(v):calls.append(v);return 0 if v==-4 else 123
        with _physical_context(setter):pass
        self.assertEqual(calls,[-4,-3,123])
    def test_context_unavailable(self):
        with self.assertRaises(OSError):
            with _physical_context(lambda v:0):self.fail('must not enter')
    def test_restore_retries_and_reports_failure(self):
        calls=[]
        def setter(v):calls.append(v);return 123 if v==-4 else 0
        with self.assertRaises(_DpiRestoreError):
            with _physical_context(setter):pass
        self.assertEqual(calls,[-4,123,123])

if __name__=='__main__':unittest.main(verbosity=2)
