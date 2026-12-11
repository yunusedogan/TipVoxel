"""Regression tests for typed conversion failure and physical spanning setup."""
import copy,json,unittest
from pathlib import Path
from unittest.mock import patch
from TipVoxel_Window_Geometry import (_CoordinateConversionError,_DpiRestoreError,_sync_geometry,_parent_target,_contains,_near_rect)
from spanning_test_geometry import (SetupError,area,expected_target,shared_edge,candidates,validate_span)
from test_window_geometry import FakeAPI,FakeWindow,start_fake


def fail_conversion(forward=True):
    return _CoordinateConversionError('PhysicalToLogicalPointForPerMonitorDPI' if forward else 'LogicalToPhysicalPointForPerMonitorDPI',87)


class LogicalAPI(FakeAPI):
    def __init__(self,*args,fail_forward=True,**kwargs):
        super().__init__(*args,**kwargs);self.fail_forward=fail_forward;self.failure=True
    def state(self,w):
        st=super().state(w)
        if w is self.window:
            lo=tuple(v for p in (st['outer'][:2],st['outer'][2:]) for v in super(LogicalAPI,self).convert(2,p))
            lc=tuple(v for p in (st['content'][:2],st['content'][2:]) for v in super(LogicalAPI,self).convert(2,p))
            st.update(logical_outer=lo,logical_content=lc,logical_matches_context=True,thread_awareness=0,window_awareness=0,thread_context=42,window_context=42,child_hwnd=3)
        return st
    def convert(self,h,p,to_logical=True):
        if self.failure and to_logical==self.fail_forward:raise fail_conversion(to_logical)
        return super().convert(h,p,to_logical)
    def tk_move(self,point,size):
        old=self.failure;self.failure=False
        try:super().tk_move(point,size)
        finally:self.failure=old


class Conversion(unittest.TestCase):
    def build(self,scale=1.,work=(0,0,1920,1032),forward=True):
        w,p=FakeWindow(),FakeWindow();a=LogicalAPI(w,p,scale,work,fail_forward=forward);r={'attempts':[]};return w,p,a,r
    def verified(self,scale=1.,work=(0,0,1920,1032),forward=True,event=None):
        w,p,a,r=self.build(scale,work,forward)
        if event=='grab':start_fake(w,p,a,r,activate=(('grab',a.jump_primary),))
        elif event=='reveal':
            original=w.attributes
            def attr(key,*value):
                result=original(key,*value)
                if value and value[0]==1. and not getattr(w,'jumped',False):w.jumped=True;a.jump_primary()
                return result
            w.attributes=attr;start_fake(w,p,a,r)
        else:start_fake(w,p,a,r)
        self.assertEqual(r['status'],'native_verified',r.get('error'))
        self.assertEqual(r['attempts'][0]['synchronization']['synchronization_method'],'measured_logical')
        self.assertTrue(_contains(work,r['final']['outer']));return r
    def test_forward_failure(self):self.verified()
    def test_reverse_failure(self):self.verified(forward=False)
    def test_100_percent(self):self.verified(1.)
    def test_175_percent(self):self.verified(1.75,(1920,-280,4480,1236))
    def test_negative_xy(self):self.verified(1.75,(-2560,-204,0,1312))
    def reject(self,mutator):
        w,p,a,r=self.build();original=a.state
        def state(win):
            st=original(win)
            if win is w and len(a.moves)>=2:mutator(st)
            return st
        a.state=state;start_fake(w,p,a,r)
        self.assertEqual(r['status'],'native_fallback');self.assertFalse(w.events)
    def test_context_mismatch(self):self.reject(lambda st:st.update(logical_matches_context=False))
    def test_invalid_logical_rectangle(self):self.reject(lambda st:st.update(logical_outer=(0,0,1,1)))
    def test_unstable_second_measurement(self):
        calls=[0]
        def mutate(st):
            calls[0]+=1
            if calls[0]==2:st['logical_outer']=tuple(v+20 for v in st['logical_outer'])
        self.reject(mutate)
    def test_handle_change(self):
        calls=[0]
        def mutate(st):
            calls[0]+=1
            if calls[0]==2:st['hwnd']=99
        self.reject(mutate)
    def test_bad_roundtrip_no_alternative(self):
        w,p,a,r=self.build();a.failure=False;a.convert=lambda h,p,to_logical=True:p if to_logical else (90000,90000)
        start_fake(w,p,a,r);self.assertEqual(r['status'],'native_fallback');self.assertIn('round trip',r['error'])
    def test_converted_origin_disagreement(self):
        w,p,a,r=self.build();a.failure=False;old=a.convert
        a.convert=lambda h,p,to_logical=True:tuple(v+25 for v in p) if to_logical else tuple(v-25 for v in p)
        start_fake(w,p,a,r);self.assertEqual(r['status'],'native_fallback');self.assertIn('Converted origin',r['error'])
    def test_error_record(self):
        r=self.verified(forward=False);self.assertEqual(r['attempts'][0]['conversion_error'],{'function':'LogicalToPhysicalPointForPerMonitorDPI','winerror':87})
    def test_delayed_activation_change(self):self.verified(1.75,(-2560,-204,0,1312),event='grab')
    def test_reveal_change(self):self.verified(1.75,(-2560,-204,0,1312),event='reveal')


def monitor(i,rect):return {'monitor':i,'monitor_rect':rect,'work':rect,'primary':i==1}
A=monitor(1,(0,0,1920,1080));L=monitor(2,(-2560,-204,0,1396));R=monitor(2,(1920,-280,4480,1320));V=monitor(2,(-250,-1600,2310,0))
class Spanning(unittest.TestCase):
    def check(self,first,second,size):
        xy=candidates(first,second,size,.7)[0];rect=(*xy,xy[0]+size[0],xy[1]+size[1]);before={'outer':(0,0,*size)};after={'outer':rect,'monitor':second['monitor']}
        self.assertGreaterEqual(validate_span(before,after,first,second)['target_fraction'],.6)
        self.assertEqual(expected_target(after,[first,second])['monitor'],first['monitor'])
        self.assertEqual(_parent_target(after,[first,second])['monitor'],first['monitor'])
        return after
    def test_left_laptop_dominant(self):self.check(L,A,(1813,1206))
    def test_left_external_dominant(self):self.check(A,L,(1216,839))
    def test_right_laptop_dominant(self):self.check(R,A,(1813,1206))
    def test_right_external_dominant(self):self.check(A,R,(1216,839))
    def test_vertical(self):self.check(V,A,(1813,1206));self.check(A,V,(1216,839))
    def test_negative_y_offset(self):self.check(monitor(2,(-2560,-800,0,800)),A,(1813,1206))
    def test_native_disagreement(self):
        st=self.check(L,A,(1813,1206));result=_parent_target(st,[A,L]);self.assertEqual(result['native_monitor'],1);self.assertEqual(result['selection_method'],'physical_intersection')
    def test_equal_area(self):self.assertEqual(_parent_target({'outer':(-100,0,100,100),'monitor':1},[A,L])['monitor'],1)
    def test_offscreen(self):self.assertEqual(_parent_target({'outer':(9000,9000,9100,9100),'monitor':2},[A,L])['monitor'],2)
    def test_minimum_size_preserved(self):self.check(L,A,(1813,1206))
    def test_size_change_rejected(self):
        st=self.check(L,A,(1813,1206))
        with self.assertRaises(SetupError):validate_span({'outer':(0,0,1813,1000)},st,L,A)
    def test_setup_fail(self):
        with self.assertRaises(SetupError):candidates(A,monitor(3,(4000,0,5000,1000)),(1200,800),.7)
        with self.assertRaises(SetupError):validate_span({'outer':(0,0,1000,800)},{'outer':(0,0,1000,800)},A,L)
    def test_both_targets(self):
        for other in (L,R,V):
            for first,second,size in ((A,other,(1216,839)),(other,A,(1813,1206))):self.check(first,second,size)

class RealFixtures(unittest.TestCase):
    def run_fixture(self,index):
        fixture=json.loads((Path(__file__).parent/'docs/test_fixtures/spanning_conversion_failures.json').read_text())['cases'][index]
        st=fixture['state'];rect=fixture['requested'];w=FakeWindow();w.width,w.height=st['tk_size']
        class API:
            def convert(self,*args):raise fail_conversion()
            def state(self,w):return copy.deepcopy(st)
        result=_sync_geometry(w,API(),st,rect,fixture['scale'],fixture['frame'],fixture['parent'])
        self.assertEqual(result['synchronization_method'],'measured_logical');self.assertEqual(result['geometry'],f'1200x850+{st["outer"][0]}+{st["outer"][1]}')
    def test_actual_failure_one(self):self.run_fixture(0)
    def test_actual_failure_two(self):self.run_fixture(1)

class ActualSetup(unittest.TestCase):
    def state(self,rect,monitor=1,tk=(1200,800)):
        return dict(outer=rect,monitor=monitor,tk_size=tk,hwnd=1,child_hwnd=2,thread_context=42,window_context=42,window_state='normal')
    def test_real_setup_fixtures(self):
        from spanning_test_geometry import actual_coverage
        data=json.loads((Path(__file__).parent/'docs/test_fixtures/spanning_setup_attempts.json').read_text())['cases'];self.assertEqual(len(data),24)
        accepted=[]
        for c in data:
            monitors=c['monitors'];first=next(m for m in monitors if m['monitor']==c['target']);second=next(m for m in monitors if m is not first)
            with self.subTest(layout=c['layout'],scenario=c['scenario'],attempt=c['attempt']):
                if c['layout']=='right' and c['attempt'] in (2,4):
                    self.assertGreaterEqual(actual_coverage(c['settled'],first,second,monitors)['target_fraction'],.6);accepted.append(c)
                else:
                    with self.assertRaises(SetupError):actual_coverage(c['settled'],first,second,monitors)
        self.assertEqual(len(accepted),6)
    def test_bounds(self):
        from spanning_test_geometry import actual_coverage
        for x in (-400,-100):actual_coverage(self.state((x,100,x+1000,600)),A,L,[A,L])
        for x in (-401,-99,0,-1000):
            with self.assertRaises(SetupError):actual_coverage(self.state((x,100,x+1000,600)),A,L,[A,L])
    def test_three_monitor_fraction(self):
        from spanning_test_geometry import actual_coverage
        c=monitor(3,(1920,0,3000,1080))
        with self.assertRaises(SetupError):actual_coverage(self.state((-400,100,3000,600)),A,L,[A,L,c])
    def test_actual_size_change_accepted(self):
        from spanning_test_geometry import stable_span
        st=self.state((-300,100,700,600),tk=(800,400));self.assertAlmostEqual(stable_span([st,st,st],A,L,[A,L])['target_fraction'],.7)
    def test_unstable_rejected(self):
        from spanning_test_geometry import stable_span
        a=self.state((-300,100,700,600));b=self.state((-305,100,695,600))
        with self.assertRaises(SetupError):stable_span([a,a,b],A,L,[A,L])
    def test_not_restored(self):
        from spanning_test_geometry import stable_span
        a=self.state((-300,100,700,600));b={**a,'window_state':'zoomed'}
        with self.assertRaises(SetupError):stable_span([a,a,b],A,L,[A,L])
    def test_handle_change(self):
        from spanning_test_geometry import stable_span
        a=self.state((-300,100,700,600));b={**a,'hwnd':2}
        with self.assertRaises(SetupError):stable_span([a,a,b],A,L,[A,L])
    def test_baseline_post_setup(self):
        from spanning_test_geometry import check_baseline
        a=self.state((-300,100,700,600));setup={'after':a,'first':A,'second':L};check_baseline(a,setup,[A,L])
        with self.assertRaises(AssertionError):check_baseline(self.state((-310,100,690,600)),setup,[A,L])
    def controller(self,outcomes,drag_result='pass',deadline=30):
        from spanning_test_geometry import establish_span
        state=[self.state((300,100,1516,939))];calls=[];clock=[0]
        setup={'first':A,'second':L,'attempts':[],'accepted':False}
        def move(st,xy):
            calls.append(('native',xy));state[0]=outcomes.pop(0) if outcomes else self.state((300,100,1516,939))
        def drag(st,xy,end):
            calls.append(('drag',xy));state[0]=self.state((-300,100,700,600));return {'status':drag_result,'error':'mock abort'}
        def measure(end):clock[0]+=.3;return [state[0]]*3
        return setup,calls,lambda:establish_span(setup,[A,L],state[0],measure,move,drag,lambda:state[0],lambda:clock[0],deadline)
    def test_native_success_no_mouse(self):
        setup,calls,run=self.controller([self.state((-300,100,700,600))]);run();self.assertEqual(setup['setup_method'],'native');self.assertEqual(len(calls),1)
    def test_feedback_second_attempt(self):
        setup,calls,run=self.controller([self.state((-1000,100,0,600)),self.state((-300,100,700,600))]);run();self.assertEqual(len(calls),2);self.assertNotEqual(calls[0],calls[1])
    def test_drag_fallback(self):
        setup,calls,run=self.controller([]);run();self.assertEqual(setup['setup_method'],'automated_drag');self.assertLessEqual(sum(c[0]=='native' for c in calls),4)
    def test_drag_abort(self):
        from spanning_test_geometry import AutomationAbort
        setup,calls,run=self.controller([],drag_result='aborted')
        with self.assertRaises(AutomationAbort):run()
    def test_deadline(self):
        setup,calls,run=self.controller([],deadline=0)
        with self.assertRaises(SetupError):run()
        self.assertFalse(calls)
    def test_bounded_retries(self):
        setup,calls,run=self.controller([],drag_result='fail')
        with self.assertRaises(SetupError):run()
        self.assertLessEqual(len(calls),12);self.assertFalse(setup['accepted'])

if __name__=='__main__':unittest.main(verbosity=2)
