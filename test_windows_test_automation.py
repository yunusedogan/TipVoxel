"""Pure and mocked input safety tests; no actual mouse actions outside Windows CLI."""
import ctypes
import math
import unittest
from types import SimpleNamespace
from windows_test_automation import (InputError,input_types,bounds,normalized,drag_path,visible,caption_candidates,perform_drag,release_owned,near)
from test_spanning_geometry import A,L,R,V


class Clock:
    def __init__(self):self.now=0.
    def __call__(self):return self.now
    def sleep(self,t):self.now+=t


class FakeInput:
    def __init__(self,monitors):
        self.layout=monitors;self.pt=(800,600);self.pressed=False;self.events=[];self.active=True;self.valid_window=True;self.caption_ok=True;self.other_button=False;self.swap=False;self.restored_window=True;self.fail_press=False;self.fail_release=False;self.move_failure=False;self.external_motion=False;self.external_release=False;self.lose_foreground=False;self.activate_ok=True;self.press_modifier=False;self.change_layout=False;self.own_press=False;self.rectangle=(300,100,1516,939)
    def valid(self,h,pid):return self.valid_window and h==42 and pid==100
    def restored(self,h):return self.restored_window
    def foreground(self,h):return self.active
    def activate(self,h):self.active=self.activate_ok
    def cursor(self):return self.pt
    def down(self):return self.pressed
    def other_input(self):return self.other_button
    def busy_input(self):return self.pressed or self.other_input()
    def swapped(self):return self.swap
    def rect(self,h):return self.rectangle
    def monitors(self):return self.layout
    def caption(self,h,p,timeout):self.events.append(('caption',p,timeout));return self.caption_ok
    def move(self,p,desktop):
        if self.move_failure and self.pressed:raise InputError('move failure')
        self.pt=tuple(p);self.events.append(('move',self.pt))
        if self.pressed and self.external_motion:self.pt=(p[0]+20,p[1])
        if self.pressed and self.lose_foreground:self.active=False
        if self.pressed and self.external_release:self.pressed=False
        if self.pressed and self.press_modifier:self.other_button=True
        if self.pressed and self.change_layout:self.layout=[A,R]
    def press(self):
        self.events.append(('down',));
        if self.fail_press:raise InputError('SendInput down failed')
        self.pressed=True;self.own_press=True
    def release(self):
        self.events.append(('up',))
        if self.fail_release:raise InputError('SendInput up failed')
        self.pressed=False


class Geometry(unittest.TestCase):
    def test_abi_32(self):
        m,i=input_types(4);self.assertEqual(ctypes.sizeof(m),24);self.assertEqual(ctypes.sizeof(i),28);self.assertEqual(i.data.offset,4)
    def test_abi_64(self):
        m,i=input_types(8);self.assertEqual(ctypes.sizeof(m),32);self.assertEqual(ctypes.sizeof(i),40);self.assertEqual(i.data.offset,8);self.assertEqual(m.dwExtraInfo.offset,24)
    def test_normalized_edges(self):
        rect=bounds([A,L]);self.assertEqual(normalized((rect[0],rect[1]),rect),(0,0));self.assertEqual(normalized((rect[2]-1,rect[3]-1),rect),(65535,65535))
    def test_negative_offset(self):
        rect=bounds([A,L]);u,v=normalized((-1200,-100),rect);self.assertGreater(u,0);self.assertGreater(v,0)
    def test_outside_desktop(self):
        with self.assertRaises(InputError):normalized((-9999,0),bounds([A,L]))
    def test_path_shared_edge(self):
        path=drag_path((1000,500),(-1000,500),[A,L]);self.assertEqual(path[-1],(-1000,500));self.assertTrue(all(visible(p,[A,L]) for p in path));self.assertLessEqual(max(math.dist(a,b) for a,b in zip([(1000,500)]+path,path)),65)
    def test_path_avoids_gap(self):
        # Direct line crosses an off-display region; route via common boundary.
        path=drag_path((-2000,-150),(100,20),[A,L]);self.assertTrue(all(visible(p,[A,L]) for p in path))
    def test_path_rejects_disconnected(self):
        distant={'monitor':2,'monitor_rect':(3000,0,4000,1000),'work':(3000,0,4000,1000),'primary':False}
        with self.assertRaises(InputError):drag_path((100,100),(3500,100),[A,distant])
    def test_vertical(self):self.assertEqual(drag_path((100,100),(100,-700),[A,V])[-1],(100,-700))
    def test_caption_central_and_safe(self):
        st={'outer':(300,100,1516,939),'content':(308,131,1508,931)}
        out=caption_candidates(st,(-365,0),[A,L]);self.assertTrue(out)
        for p,q,path in out:
            self.assertTrue(300+1216*.29<p[0]<300+1216*.71);self.assertTrue(100<p[1]<131);self.assertEqual(path[-1],q)
    def test_missing_caption(self):
        with self.assertRaises(InputError):caption_candidates({'outer':(0,0,500,500),'content':(0,0,500,500)},(0,0),[A,L])


class Safety(unittest.TestCase):
    def run_drag(self,mutate=lambda a:None,deadline=5,cancel=False):
        api=FakeInput([A,L]);mutate(api);clock=Clock();owner=SimpleNamespace(value=0);event=SimpleNamespace(is_set=lambda:cancel)
        req=dict(hwnd=42,pid=100,deadline=deadline,monitors=[A,L],state={'outer':(300,100,1516,939),'content':(308,131,1508,931)},position=(-365,0))
        result=perform_drag(req,api,owner,event,clock,clock.sleep)
        return result,api,owner
    def assert_no_down(self,mutate):
        result,api,owner=self.run_drag(mutate);self.assertNotEqual(result['status'],'pass');self.assertNotIn(('down',),api.events);self.assertEqual(owner.value,0)
    def test_success(self):
        r,a,o=self.run_drag();self.assertEqual(r['status'],'pass',r);self.assertEqual(o.value,0);self.assertEqual(a.events.count(('down',)),1);self.assertEqual(a.events.count(('up',)),1);self.assertEqual(a.pt,(800,600));self.assertTrue(r['cleanup']['cursor_restored'])
    def test_wrong_hwnd_or_pid(self):self.assert_no_down(lambda a:setattr(a,'valid_window',False))
    def test_hit_test_rejection(self):self.assert_no_down(lambda a:setattr(a,'caption_ok',False))
    def test_foreground_rejection(self):
        def f(a):a.active=False;a.activate_ok=False
        self.assert_no_down(f)
    def test_existing_pressed_button(self):self.assert_no_down(lambda a:setattr(a,'pressed',True))
    def test_existing_modifier(self):self.assert_no_down(lambda a:setattr(a,'other_button',True))
    def test_swapped_buttons(self):self.assert_no_down(lambda a:setattr(a,'swap',True))
    def test_not_restored(self):self.assert_no_down(lambda a:setattr(a,'restored_window',False))
    def test_changed_rectangle(self):self.assert_no_down(lambda a:setattr(a,'rectangle',(0,0,1216,839)))
    def test_changed_topology(self):self.assert_no_down(lambda a:setattr(a,'layout',[A,R]))
    def test_failed_press(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'fail_press',True));self.assertEqual(r['status'],'fail');self.assertEqual(o.value,0);self.assertFalse(a.pressed)
    def test_failed_move_after_press(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'move_failure',True));self.assertEqual(r['status'],'fail');self.assertEqual(o.value,0);self.assertFalse(a.pressed);self.assertIn(('up',),a.events)
    def test_foreground_loss_during_drag(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'lose_foreground',True));self.assertEqual(r['status'],'aborted');self.assertFalse(a.pressed);self.assertIsNone(r['cleanup']['cursor_restored'])
    def test_external_cursor_movement(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'external_motion',True));self.assertEqual(r['status'],'aborted');self.assertFalse(a.pressed);self.assertIsNone(r['cleanup']['cursor_restored'])
    def test_external_button_release(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'external_release',True));self.assertEqual(r['status'],'aborted');self.assertEqual(o.value,0)
    def test_modifier_during_drag(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'press_modifier',True));self.assertEqual(r['status'],'aborted');self.assertFalse(a.pressed)
    def test_topology_during_drag(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'change_layout',True));self.assertEqual(r['status'],'aborted');self.assertFalse(a.pressed)
    def test_timeout(self):
        r,a,o=self.run_drag(deadline=.05);self.assertNotEqual(r['status'],'pass');self.assertNotIn(('down',),a.events)
    def test_cancel(self):
        r,a,o=self.run_drag(cancel=True);self.assertEqual(r['status'],'aborted');self.assertNotIn(('down',),a.events)
    def test_failed_release(self):
        r,a,o=self.run_drag(lambda a:setattr(a,'fail_release',True));self.assertEqual(r['status'],'aborted');self.assertFalse(r['cleanup']['released']);self.assertEqual(o.value,2)
    def test_emergency_release(self):
        a=FakeInput([A,L]);a.pressed=True;o=SimpleNamespace(value=2);self.assertTrue(release_owned(a,o,lambda t:None));self.assertEqual(o.value,0);self.assertFalse(a.pressed)
    def test_interrupted_intent_releases_even_if_async_state_lags(self):
        a=FakeInput([A,L]);o=SimpleNamespace(value=1);self.assertTrue(release_owned(a,o,lambda t:None));self.assertIn(('up',),a.events);self.assertEqual(o.value,0)
    def test_never_release_unowned_input(self):
        a=FakeInput([A,L]);a.pressed=True;o=SimpleNamespace(value=0);self.assertTrue(release_owned(a,o,lambda t:None));self.assertTrue(a.pressed);self.assertFalse(a.events)


if __name__=='__main__':unittest.main(verbosity=2)
